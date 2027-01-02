"""手机伴侣 /mobile/v1/* 业务路由与处理器（与 HTTP 传输解耦）。

特性：
- 结构化错误码 MobileError(status, code, message)，移动端无需靠中文字符串猜错误；
- 统一幂等封装（client_id 去重），保障离线队列重试零重复；
- 能力声明列表（CAPABILITIES），便于 V2/V3 渐进演进而不破坏旧版客户端。
"""
from __future__ import annotations

import datetime
import hashlib
import logging
import os
import re
import secrets as pysecrets
import threading
import time
import uuid
from urllib.parse import parse_qs, urlsplit

from .. import __version__
from ..settings_contract import mobile_settings
from .auth import PROTOCOL_VERSION
from .remote import (
    ALLOWED_REMOTE_ACTIONS,
    capture_screen_preview,
    collect_sysinfo,
    detect_primary_mac,
    execute_remote_action,
    open_http_url,
)

log = logging.getLogger("vigil.mobile.handlers")

CAPABILITIES = [
    "files",
    "files.range",
    "workbench",
    "clipboard",
    "open_url",
    "ocr",
    "todos",
    "inbox",
    "daily",
    "devlog",
    "notes",
    "voice",
    "ai",
    "dashboard",
    "remote",
    "auto",
    "browse",
    "totp",
    "idempotency",
    "sse",
    "ai_stream",
    "home",
    "countdowns",
    "note_images",
    "alerts_sse",
]

_TAG_RE = re.compile(r"#([^\s#]{1,24})")
_PRI_MAP = {"!高": 2, "!中": 1, "!低": 0, "!high": 2, "!med": 1, "!low": 0}


class MobileError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = int(status)
        self.code = str(code)
        self.message = str(message)


def _day_bounds_ms() -> tuple[int, int]:
    now = datetime.datetime.now()
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    end = start + datetime.timedelta(days=1)
    return int(start.timestamp() * 1000), int(end.timestamp() * 1000)


def _parse_quick_todo(raw_title: str, explicit_tags=None, explicit_priority=None) -> tuple[str, str, int]:
    """解析 `#标签` 与 `!高/!中/!低` 快捷语法，同时保留显式字段优先级。"""
    text = str(raw_title or "").strip()
    found_tags = [m.group(1).strip() for m in _TAG_RE.finditer(text) if m.group(1).strip()]
    clean = _TAG_RE.sub("", text)

    parsed_pri = None
    tokens = []
    for tok in clean.split():
        low = tok.lower()
        if low in _PRI_MAP:
            parsed_pri = _PRI_MAP[low]
        else:
            tokens.append(tok)
    title = " ".join(tokens).strip() or text

    tags_list: list[str] = []
    if isinstance(explicit_tags, list):
        tags_list.extend(str(t).strip() for t in explicit_tags if str(t).strip())
    elif isinstance(explicit_tags, str) and explicit_tags.strip():
        tags_list.extend(t.strip() for t in explicit_tags.split(",") if t.strip())
    for t in found_tags:
        if t not in tags_list:
            tags_list.append(t)

    if explicit_priority is not None and explicit_priority != "":
        try:
            pri = int(explicit_priority)
        except (TypeError, ValueError):
            pri = 1
    elif parsed_pri is not None:
        pri = parsed_pri
    else:
        pri = 1
    pri = max(0, min(2, pri))
    return title[:200], ",".join(tags_list)[:200], pri


class MobileRouter:
    """/mobile/v1/* 业务分发器。"""

    def __init__(self, bridge) -> None:
        self.bridge = bridge
        self._ai_lock = threading.Lock()
        self._ai_jobs: dict[str, dict] = {}

    @property
    def storage(self):
        return self.bridge.storage

    def _require_perm(self, device: dict, perm: str, label: str) -> None:
        perms = device.get("permissions") or {}
        if not perms.get(perm):
            raise MobileError(
                403,
                "PERMISSION_DENIED",
                f"请在电脑端「手机伴侣」中为当前设备开启「{label}」权限",
            )

    def _idempotent(self, client_id: str, kind: str, fn):
        cid = str(client_id or "").strip()[:120]
        if cid:
            hit = self.storage.get_mobile_idempotent(cid)
            if hit is not None:
                res = dict(hit.get("result") or {})
                res["deduplicated"] = True
                return res
        result = fn()
        if cid:
            self.storage.save_mobile_idempotent(cid, kind, result)
        return result

    # ---------- 公开接口（免设备签名） ----------

    def handle_ping(self) -> dict:
        cfg = mobile_settings(self.storage)
        return {
            "ok": True,
            "v": PROTOCOL_VERSION,
            "pc_id": cfg["pc_id"],
            "pc_name": cfg["device_name"],
            "version": __version__,
            "port": self.bridge.port,
            "ts": int(time.time()),
            "capabilities": CAPABILITIES,
        }

    def handle_pair(self, body: dict, remote_ip: str) -> dict:
        code = str((body or {}).get("code") or (body or {}).get("pair_code") or "").strip()
        sess = self.bridge.pairing.current()
        ok, err_code, err_msg = self.bridge.pairing.consume(code)
        if not ok:
            status = 429 if err_code == "PAIR_LOCKED" else 400
            raise MobileError(status, err_code, err_msg)

        try:
            name = str((body or {}).get("device_name") or "Android 手机").strip()[:80] or "Android 手机"
            model = str((body or {}).get("device_model") or "").strip()[:80]
            app_ver = str((body or {}).get("app_version") or "1.0.0").strip()[:32]

            cfg = mobile_settings(self.storage)
            device_id = "m_" + pysecrets.token_hex(8)
            device_secret = pysecrets.token_hex(32)
            perms = {
                "files": True,
                "clipboard": True,
                "ocr": True,
                "records": True,
                "ai": True,
                "remote": bool(cfg.get("allow_remote")),
                "auto": False,
                "browse": False,
                "totp": False,
            }
            device = self.storage.save_mobile_device(
                device_id,
                name,
                device_secret,
                model=model,
                app_version=app_ver,
                permissions=perms,
                ip=remote_ip,
            )
            log.info("手机伴侣配对成功：%s (%s) from %s", name, device_id, remote_ip)
            active_ip = self.bridge.active_ip()
            return {
                "ok": True,
                "v": PROTOCOL_VERSION,
                "device_id": device["device_id"],
                "device_secret": device_secret,
                "pc_id": cfg["pc_id"],
                "pc_name": cfg["device_name"],
                "host": active_ip,
                "port": self.bridge.port,
                "wol_mac": detect_primary_mac(active_ip),
                "permissions": device["permissions"],
                "capabilities": CAPABILITIES,
            }
        except Exception:
            self.bridge.pairing.restore(sess)
            raise

    # ---------- 已鉴权分发 ----------

    def dispatch(self, method: str, raw_path: str, body: dict | None, device: dict) -> dict:
        parts = urlsplit(raw_path)
        path = parts.path
        query = parse_qs(parts.query)
        b = body if isinstance(body, dict) else {}

        if method == "GET" and path == "/mobile/v1/status":
            return self._status(device)
        if method == "GET" and path == "/mobile/v1/home":
            return self._home_snapshot(device)
        if method == "GET" and path == "/mobile/v1/countdowns":
            return self._list_countdowns(query)

        # 文件互传
        if method == "POST" and path == "/mobile/v1/files/upload-ticket":
            self._require_perm(device, "files", "文件互传")
            return self._issue_upload_ticket(device, b)
        if method == "GET" and path == "/mobile/v1/files/shared":
            self._require_perm(device, "files", "文件互传")
            return {"ok": True, "files": self.bridge.shared_public()}
        if method == "GET" and path == "/mobile/v1/files/received":
            self._require_perm(device, "files", "文件互传")
            limit = _q_int(query, "limit", 50, 1, 200)
            return {"ok": True, "files": self.bridge.received_list(limit)}

        # 剪贴板 & 打开链接
        if method == "GET" and path == "/mobile/v1/clipboard":
            self._require_perm(device, "clipboard", "双向剪贴板")
            return {"ok": True, "items": self.bridge.recent_clips()}
        if method == "POST" and path == "/mobile/v1/clipboard":
            self._require_perm(device, "clipboard", "双向剪贴板")
            return self._push_clipboard(b)
        if method == "POST" and path == "/mobile/v1/open-url":
            self._require_perm(device, "clipboard", "电脑打开链接")
            return self._open_url(b)

        # 拍照 OCR
        if method == "POST" and path == "/mobile/v1/ocr":
            self._require_perm(device, "ocr", "拍照 OCR")
            return self._ocr(b)

        # 待办
        if method == "GET" and path == "/mobile/v1/todos":
            self._require_perm(device, "records", "待办与记录")
            return self._list_todos(query)
        if method == "POST" and path == "/mobile/v1/todos":
            self._require_perm(device, "records", "待办与记录")
            return self._create_todo(b)
        m = re.fullmatch(r"/mobile/v1/todos/(\d+)/toggle", path)
        if method == "POST" and m:
            self._require_perm(device, "records", "待办与记录")
            return self._toggle_todo(int(m.group(1)))

        # 收件箱
        if method == "GET" and path == "/mobile/v1/inbox":
            self._require_perm(device, "records", "待办与记录")
            return self._list_inbox(query)
        if method == "POST" and path == "/mobile/v1/inbox":
            self._require_perm(device, "records", "待办与记录")
            return self._create_inbox(b)
        m = re.fullmatch(r"/mobile/v1/inbox/([A-Za-z0-9_-]{4,64})/action", path)
        if method == "POST" and m:
            self._require_perm(device, "records", "待办与记录")
            return self._inbox_action(m.group(1), b)

        # 日报与开发日志
        if method == "GET" and path == "/mobile/v1/daily":
            self._require_perm(device, "records", "待办与记录")
            return self._list_daily(query)
        if method == "POST" and path == "/mobile/v1/daily":
            self._require_perm(device, "records", "待办与记录")
            return self._create_daily(b)
        if method == "GET" and path == "/mobile/v1/devlog":
            self._require_perm(device, "records", "待办与记录")
            return self._list_devlog(query)
        m = re.fullmatch(r"/mobile/v1/devlog/(\d{4}-\d{2}-\d{2})", path)
        if method == "GET" and m:
            self._require_perm(device, "records", "待办与记录")
            return self._get_devlog(m.group(1))

        # 笔记浏览与全文搜索（只读）
        if method == "GET" and path == "/mobile/v1/notes":
            self._require_perm(device, "records", "待办与记录")
            return self._list_notes(query)
        m = re.fullmatch(r"/mobile/v1/notes/([A-Za-z0-9_-]{4,64})", path)
        if method == "GET" and m:
            self._require_perm(device, "records", "待办与记录")
            return self._get_note(m.group(1))

        # 状态看板（电脑资源 / 站点监控 / 后台媒体任务 / 告警摘要，无敏感凭据）
        if method == "GET" and path == "/mobile/v1/dashboard":
            return self._dashboard()

        # 随身 AI 知识库问答（复用电脑 Copilot、写操作审批确认与双向会话历史同步）
        if method == "POST" and path == "/mobile/v1/ai/ask":
            self._require_perm(device, "ai", "AI 知识库问答")
            return self._ai_ask(device, b)
        if method == "GET" and path == "/mobile/v1/ai/result":
            self._require_perm(device, "ai", "AI 知识库问答")
            return self._ai_result(device, query)
        if method == "POST" and path == "/mobile/v1/ai/stop":
            self._require_perm(device, "ai", "AI 知识库问答")
            return self._ai_stop(device, b)
        if method == "POST" and path == "/mobile/v1/ai/execute":
            self._require_perm(device, "ai", "AI 知识库问答")
            self._require_perm(device, "records", "待办与记录")
            return self._ai_execute(b)
        if method == "GET" and path == "/mobile/v1/ai/sessions":
            self._require_perm(device, "ai", "AI 知识库问答")
            return self._ai_sessions_list(query)
        if method == "POST" and path == "/mobile/v1/ai/sessions":
            self._require_perm(device, "ai", "AI 知识库问答")
            return self._ai_sessions_save(b)
        m = re.fullmatch(r"/mobile/v1/ai/sessions/([A-Za-z0-9_.:-]{2,80})", path)
        if method == "DELETE" and m:
            self._require_perm(device, "ai", "AI 知识库问答")
            return self._ai_sessions_delete(m.group(1))

        # 语音速记 + 规则/AI 智能分流（M14）
        if method == "POST" and path == "/mobile/v1/voice/triage":
            self._require_perm(device, "records", "待办与记录")
            return self._voice_triage(b)

        # 自动化任务遥控（M18，受控权限）
        if method == "GET" and path == "/mobile/v1/auto/tasks":
            self._require_perm(device, "auto", "自动化任务遥控")
            return self._list_auto_tasks()
        m = re.fullmatch(r"/mobile/v1/auto/tasks/(\d+)/run", path)
        if method == "POST" and m:
            self._require_perm(device, "auto", "自动化任务遥控")
            return self._trigger_auto_task(int(m.group(1)))

        # 授权目录只读浏览（M19，受控权限 + 白名单防穿越）
        if method == "GET" and path == "/mobile/v1/browse/roots":
            self._require_perm(device, "browse", "授权目录只读浏览")
            return self._browse_roots()
        if method == "GET" and path == "/mobile/v1/browse/list":
            self._require_perm(device, "browse", "授权目录只读浏览")
            return self._browse_list(query)
        if method == "GET" and path == "/mobile/v1/browse/preview":
            self._require_perm(device, "browse", "授权目录只读浏览")
            return self._browse_preview(query)

        # 指纹查 2FA 动态码（M20，高敏双闸门：设备权限 + 电脑密码库已解锁，绝不暴露明文密码）
        if method == "GET" and path == "/mobile/v1/totp/items":
            self._require_perm(device, "totp", "指纹查 2FA 动态码")
            return self._totp_items()
        m = re.fullmatch(r"/mobile/v1/totp/items/([A-Za-z0-9_-]{4,64})/code", path)
        if method == "GET" and m:
            self._require_perm(device, "totp", "指纹查 2FA 动态码")
            return self._totp_code(m.group(1))

        # 电脑遥控
        if method == "POST" and path == "/mobile/v1/remote":
            self._require_perm(device, "remote", "电脑遥控")
            return self._remote(b)
        if method == "GET" and path == "/mobile/v1/remote/sysinfo":
            self._require_perm(device, "remote", "电脑遥控")
            return {"ok": True, **collect_sysinfo(self.bridge.active_ip())}
        if method == "GET" and path == "/mobile/v1/remote/screen":
            self._require_perm(device, "remote", "电脑遥控")
            w = _q_int(query, "max_width", 960, 320, 1440)
            q = _q_int(query, "quality", 68, 40, 85)
            try:
                return {"ok": True, **capture_screen_preview(max_width=w, quality=q)}
            except Exception as exc:
                raise MobileError(500, "SCREEN_FAILED", f"获取屏幕预览失败：{exc}") from exc

        raise MobileError(404, "NOT_FOUND", f"未找到接口：{method} {path}")

    # ---------- 各域实现 ----------

    def _status(self, device: dict) -> dict:
        cfg = mobile_settings(self.storage)
        day_start, day_end = _day_bounds_ms()
        counts = self.storage.todo_counts(day_start, day_end) or {}
        inbox_res = self.storage.list_inbox_items("pending", "", 1, 0) or {}
        shared = self.bridge.shared_public()
        received = self.bridge.received_list(50)
        active_ip = self.bridge.active_ip()
        return {
            "ok": True,
            "v": PROTOCOL_VERSION,
            "pc_id": cfg["pc_id"],
            "pc_name": cfg["device_name"],
            "version": __version__,
            "host": active_ip,
            "port": self.bridge.port,
            "wol_mac": detect_primary_mac(active_ip),
            "device": {
                "device_id": device["device_id"],
                "name": device["name"],
                "model": device["model"],
            },
            "permissions": device["permissions"],
            "capabilities": CAPABILITIES,
            "stats": {
                "todo_today": int(counts.get("today") or 0),
                "todo_overdue": int(counts.get("overdue") or 0),
                "todo_all": int(counts.get("all") or 0),
                "inbox_pending": int(inbox_res.get("total") or 0),
                "shared_count": len(shared),
                "received_count": len(received),
            },
        }

    def _list_countdowns(self, query: dict) -> dict:
        from .. import countdowns as cd_mod

        limit = _q_int(query, "limit", 20, 1, 60)
        today = datetime.date.today()
        rows = self.storage.list_countdowns(include_deleted=False) or []
        enriched = []
        for item in rows:
            kind = str(item.get("kind") or "countdown")
            next_dt = cd_mod.next_occurrence(item, today)
            until = (next_dt - today).days if next_dt is not None else None
            since = cd_mod.days_since(item, today) if kind == "anniversary" else None
            raw_left = cd_mod.days_left(item.get("day"), kind, today)
            lunar_label = ""
            if item.get("lunar") and item.get("lunar_m") and item.get("lunar_d"):
                lunar_label = cd_mod.lunar_text(item["lunar_m"], item["lunar_d"])
            # 排序键：未来/今天事件优先（按剩余天数升序），已过期一次性倒数排后
            if until is not None and until >= 0:
                sort_key = (0, until, str(item.get("title") or ""))
            elif raw_left is not None:
                sort_key = (1, abs(raw_left), str(item.get("title") or ""))
            else:
                sort_key = (2, 999999, str(item.get("title") or ""))
            enriched.append((
                sort_key,
                {
                    "uid": str(item.get("uid") or ""),
                    "title": str(item.get("title") or "").strip() or "未命名倒数日",
                    "day": str(item.get("day") or ""),
                    "kind": kind,
                    "repeat": cd_mod.effective_repeat(item),
                    "lunar": bool(item.get("lunar")),
                    "lunar_label": lunar_label,
                    "next_day": next_dt.isoformat() if next_dt is not None else "",
                    "days_until": until,
                    "days_since": since,
                    "days_left": raw_left,
                    "note": str(item.get("note") or "")[:200],
                },
            ))
        enriched.sort(key=lambda x: x[0])
        items = [x[1] for x in enriched[:limit]]
        return {"ok": True, "today": today.isoformat(), "items": items, "total": len(enriched)}

    def _home_snapshot(self, device: dict) -> dict:
        """首页单次聚合接口：把原先 6 次并发 HTTP 请求合并为 1 次低延迟响应，显著降低握手与锁竞争。"""
        status = self._status(device)
        perms = device.get("permissions") or {}
        can_records = bool(perms.get("records"))
        today_todos: list[dict] = []
        inbox_items: list[dict] = []
        inbox_total = int((status.get("stats") or {}).get("inbox_pending") or 0)
        recent_notes: list[dict] = []
        daily_count = 0
        week_series: list[dict] = []

        if can_records:
            todo_res = self._list_todos({"view": ["today"], "limit": ["6"], "offset": ["0"]})
            today_todos = [t for t in (todo_res.get("items") or []) if not t.get("done")][:5]
            inbox_res = self._list_inbox({"state": ["pending"], "limit": ["3"], "offset": ["0"]})
            inbox_items = inbox_res.get("items") or []
            inbox_total = int(inbox_res.get("total") or inbox_total)
            notes_res = self._list_notes({"page": ["1"], "page_size": ["3"]})
            recent_notes = notes_res.get("items") or []
            today_date = datetime.date.today()
            today_str = today_date.strftime("%Y-%m-%d")
            daily_rows = self.storage.report_entries(day=today_str, order="desc", limit=50) or []
            daily_count = len(daily_rows)
            try:
                monday = today_date - datetime.timedelta(days=today_date.weekday())
                sunday = monday + datetime.timedelta(days=6)
                raw_series = self.storage.stats_series(monday.isoformat(), sunday.isoformat()) or []
                by_day = {str(r.get("day") or ""): r for r in raw_series}
                for offset in range(7):
                    d_str = (monday + datetime.timedelta(days=offset)).isoformat()
                    hit = by_day.get(d_str) or {}
                    week_series.append({
                        "day": d_str,
                        "manual": int(hit.get("manual") or 0),
                        "git": int(hit.get("git") or 0),
                        "todos_done": int(hit.get("todos_done") or 0),
                    })
            except Exception as exc:
                log.debug("读取本周活动序列跳过：%s", exc)

        dashboard = self._dashboard()
        countdowns_res = self._list_countdowns({"limit": ["4"]})
        return {
            "ok": True,
            "status": status,
            "today_todos": today_todos,
            "inbox_items": inbox_items,
            "inbox_total": inbox_total,
            "recent_notes": recent_notes,
            "daily_count": daily_count,
            "week_series": week_series,
            "dashboard": dashboard,
            "countdowns": countdowns_res.get("items") or [],
        }

    def _issue_upload_ticket(self, device: dict, body: dict) -> dict:
        next_action = str(body.get("next_action") or "inbox").strip().lower()
        if next_action not in (
            "inbox", "files", "screenshot", "clipboard",
            "image_work", "pdf_work", "media_work",
        ):
            next_action = "inbox"
        source = str(body.get("source") or "app").strip().lower()[:32] or "app"
        batch_id = str(body.get("batch_id") or "").strip()[:48]
        try:
            batch_total = max(1, min(100, int(body.get("batch_total") or 1)))
        except (TypeError, ValueError):
            batch_total = 1
        ticket = self.bridge.tickets.issue(
            device["device_id"],
            next_action=next_action,
            source=source,
            batch_id=batch_id,
            batch_total=batch_total,
        )
        return {
            "ok": True,
            "ticket": ticket.ticket,
            "expires_in": max(1, int(ticket.expires_at - time.time())),
        }

    def _push_clipboard(self, body: dict) -> dict:
        text = str(body.get("text") or "").strip()
        if not text:
            raise MobileError(400, "INVALID_INPUT", "剪贴板文本不能为空")
        if len(text) > 128 * 1024:
            raise MobileError(413, "PAYLOAD_TOO_LARGE", "剪贴板文本不能超过 128KB")
        from .. import clipboard as clip_mod

        ok = clip_mod.write_text(text)
        try:
            self.storage.add_clipboard_item("text", content=text[:20000], text_preview=text[:200])
        except Exception as exc:
            log.debug("记录手机剪贴板历史跳过：%s", exc)
        return {"ok": True, "written": bool(ok), "message": "已写入电脑剪贴板"}

    def _open_url(self, body: dict) -> dict:
        raw_url = str(body.get("url") or "").strip()
        try:
            safe = open_http_url(raw_url)
        except ValueError as exc:
            raise MobileError(400, "INVALID_URL", str(exc)) from exc
        except Exception as exc:
            raise MobileError(500, "OPEN_FAILED", f"打开链接失败：{exc}") from exc
        return {"ok": True, "url": safe, "message": "已在电脑默认浏览器打开"}

    def _ocr(self, body: dict) -> dict:
        from ..tools import ocr_tools

        raw = str(body.get("image") or "").strip()
        if not raw:
            raise MobileError(400, "INVALID_INPUT", "缺少图片数据")
        if len(raw) > 28 * 1024 * 1024:
            raise MobileError(413, "PAYLOAD_TOO_LARGE", "图片超过 20MB 上限")
        try:
            png = ocr_tools.base64_to_bytes(raw)
            res = ocr_tools.ocr_image(png)
        except ocr_tools.OcrError as exc:
            raise MobileError(exc.status, "OCR_FAILED", exc.message) from exc

        text = str(res.get("text") or "").strip()
        translated = ""
        translate_error = ""
        if bool(body.get("translate")) and text:
            try:
                from .. import translate as trans_mod

                tr = trans_mod.translate_text(self.storage, text)
                translated = str((tr or {}).get("translated") or "").strip()
            except Exception as exc:
                translate_error = str(exc)
                log.warning("手机拍照 OCR 附带翻译失败：%s", exc)

        target = str(body.get("target") or "none").strip().lower()
        saved_target = "none"
        final_text = translated or text
        if final_text and target == "clipboard":
            from .. import clipboard as clip_mod

            clip_mod.write_text(final_text)
            saved_target = "clipboard"
        elif final_text and target == "inbox":
            from .. import inbox as inbox_mod

            inbox_mod.capture_ocr(self.storage, png, final_text)
            saved_target = "inbox"
        elif final_text and target == "note":
            from .. import ocr_notes

            ocr_notes.save_ocr_note(self.storage, png, final_text)
            saved_target = "note"

        return {
            "ok": True,
            "text": text,
            "translated": translated,
            "translate_error": translate_error,
            "engine": str(res.get("engine") or ""),
            "saved_target": saved_target,
        }

    def _list_todos(self, query: dict) -> dict:
        view = _q_str(query, "view", "today")
        q = _q_str(query, "q", "")
        limit = _q_int(query, "limit", 20, 1, 100)
        offset = _q_int(query, "offset", 0, 0, 10000)
        day_start, day_end = _day_bounds_ms()
        if view == "overdue":
            all_open = self.storage.todos(
                view="all", q=q or None, limit=500, offset=0, day_end=day_end, sort="due"
            )
            matched = [
                t for t in all_open
                if not t.get("done") and t.get("due_at") and int(t["due_at"]) < day_start
            ]
            total = len(matched)
            items = matched[offset : offset + limit]
            has_more = offset + len(items) < total
        else:
            mapped = view if view in ("all", "today", "upcoming", "done") else "today"
            rows = self.storage.todos(
                view=mapped, q=q or None, limit=limit + 1, offset=offset, day_end=day_end, sort="smart"
            )
            has_more = len(rows) > limit
            items = rows[:limit]
            total = None
        counts = self.storage.todo_counts(day_start, day_end) or {}
        if total is None and not q:
            total = counts.get(view)
        return {
            "ok": True,
            "items": items,
            "counts": counts,
            "has_more": bool(has_more),
            "offset": offset,
            "limit": limit,
            "total": int(total) if total is not None else None,
        }

    def _create_todo(self, body: dict) -> dict:
        raw_title = str(body.get("title") or "").strip()
        if not raw_title:
            raise MobileError(400, "INVALID_INPUT", "待办标题不能为空")
        client_id = str(body.get("client_id") or "").strip()
        title, tags, pri = _parse_quick_todo(
            raw_title,
            explicit_tags=body.get("tags"),
            explicit_priority=body.get("priority"),
        )
        notes = str(body.get("notes") or "")[:2000]
        due_at = body.get("due_at")
        if due_at in ("", None):
            due_val = None
        else:
            try:
                due_val = int(due_at)
            except (TypeError, ValueError) as exc:
                raise MobileError(400, "INVALID_INPUT", "截止时间格式无效") from exc

        def _do():
            tid = self.storage.add_todo(
                title,
                notes=notes,
                priority=pri,
                tags=tags,
                due_at=due_val,
                source="mobile",
            )
            return {"ok": True, "item": self.storage.get_todo(tid)}

        return self._idempotent(client_id, "todo", _do)

    def _toggle_todo(self, tid: int) -> dict:
        item = self.storage.toggle_todo(tid)
        if not item:
            raise MobileError(404, "NOT_FOUND", "待办不存在或已被删除")
        return {"ok": True, "item": item}

    def _list_inbox(self, query: dict) -> dict:
        state = _q_str(query, "state", "pending")
        if state not in ("pending", "processed", "archived"):
            state = "pending"
        q = _q_str(query, "q", "")[:200]
        limit = _q_int(query, "limit", 20, 1, 100)
        offset = _q_int(query, "offset", 0, 0, 10000)
        data = self.storage.list_inbox_items(state, q, limit, offset) or {}
        items = data.get("items") or []
        total = int(data.get("total") or 0)
        return {
            "ok": True,
            "items": items,
            "total": total,
            "offset": offset,
            "limit": limit,
            "has_more": offset + len(items) < total,
        }

    def _create_inbox(self, body: dict) -> dict:
        text = str(body.get("text") or "").strip()
        title = str(body.get("title") or "").strip()
        if not text and not title:
            raise MobileError(400, "INVALID_INPUT", "内容不能为空")
        client_id = str(body.get("client_id") or "").strip()
        source = str(body.get("source") or "mshare").strip()[:32] or "mshare"

        def _do():
            from .. import inbox as inbox_mod

            item = inbox_mod.capture_external(
                self.storage,
                source=source,
                title=(title or text)[:100],
                text=text or title,
                source_ref=str(body.get("source_ref") or "")[:300],
            )
            self.bridge.fire_event(
                "inbox.created",
                {"id": item.get("id"), "source": source, "title": item.get("title") or ""},
            )
            return {"ok": True, "item": item}

        return self._idempotent(client_id, "inbox", _do)

    def _inbox_action(self, item_id: str, body: dict) -> dict:
        action = str(body.get("action") or "").strip().lower()
        if action in ("todo", "note"):
            from .. import inbox as inbox_mod

            try:
                res = inbox_mod.convert(
                    self.storage, item_id, action, title=str(body.get("title") or "")
                )
            except LookupError as exc:
                raise MobileError(404, "NOT_FOUND", str(exc)) from exc
            except ValueError as exc:
                raise MobileError(400, "INVALID_INPUT", str(exc)) from exc
            return {"ok": True, "action": action, **res}
        if action == "archive":
            with self.storage.transaction():
                item = self.storage.get_inbox_item(item_id)
                if item is None:
                    raise MobileError(404, "NOT_FOUND", "收件记录不存在")
                if item["state"] == "pending":
                    self.storage.finish_inbox_item(item_id, "archived")
            return {"ok": True, "action": "archive"}
        if action == "delete":
            self.storage.delete_inbox_item(item_id)
            return {"ok": True, "action": "delete"}
        raise MobileError(400, "INVALID_INPUT", "action 必须是 todo / note / archive / delete")

    def _list_daily(self, query: dict) -> dict:
        day = _q_str(query, "day", "")
        if day and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
            raise MobileError(400, "INVALID_INPUT", "day 格式应为 YYYY-MM-DD")
        day = day or datetime.date.today().strftime("%Y-%m-%d")
        limit = _q_int(query, "limit", 30, 1, 100)
        rows = self.storage.report_entries(day=day, order="desc", limit=limit) or []
        return {"ok": True, "day": day, "entries": rows}

    def _create_daily(self, body: dict) -> dict:
        content = str(body.get("content") or "").strip()
        if not content:
            raise MobileError(400, "INVALID_INPUT", "日报内容不能为空")
        day = str(body.get("day") or "").strip()
        if day and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
            raise MobileError(400, "INVALID_INPUT", "day 格式应为 YYYY-MM-DD")
        day = day or datetime.date.today().strftime("%Y-%m-%d")
        title = str(body.get("title") or "").strip()[:100]
        raw_tags = body.get("tags") or []
        if isinstance(raw_tags, list):
            tags = ",".join(str(t).strip() for t in raw_tags if str(t).strip())[:200]
        else:
            tags = str(raw_tags)[:200]
        client_id = str(body.get("client_id") or "").strip()

        def _do():
            eid = self.storage.add_report_entry(
                day=day,
                content=content[:2000],
                source="manual",
                title=title,
                tags=tags,
            )
            return {"ok": True, "entry": self.storage.get_report_entry(eid)}

        return self._idempotent(client_id, "daily", _do)

    def _list_devlog(self, query: dict) -> dict:
        page = _q_int(query, "page", 1, 1, 1000)
        page_size = _q_int(query, "page_size", 15, 1, 50)
        q = _q_str(query, "q", "")[:200]
        rows = self.storage.list_devlogs(
            q=q or None,
            has_content=True,
            limit=page_size + 1,
            offset=(page - 1) * page_size,
        )
        has_more = len(rows) > page_size
        return {
            "ok": True,
            "entries": rows[:page_size],
            "page": page,
            "page_size": page_size,
            "has_more": has_more,
        }

    def _get_devlog(self, day: str) -> dict:
        row = self.storage.get_devlog(day)
        if not row:
            raise MobileError(404, "NOT_FOUND", "开发日志不存在")
        return {"ok": True, "entry": row}

    def _list_notes(self, query: dict) -> dict:
        from .. import notes as notes_mod

        q = _q_str(query, "q", "")[:200]
        folder_param = query.get("folder")
        folder = str(folder_param[0]).strip()[:60] if folder_param is not None else None
        if folder == "":
            folder = None
        page = _q_int(query, "page", 1, 1, 1000)
        page_size = _q_int(query, "page_size", 20, 1, 50)
        offset = (page - 1) * page_size
        rows = self.storage.notes(
            view="all",
            q=q or None,
            folder=folder,
            limit=page_size + 1,
            offset=offset,
        ) or []
        has_more = len(rows) > page_size
        items = []
        for n in rows[:page_size]:
            raw_tags = str(n.get("tags") or "")
            tag_list = [t.strip() for t in raw_tags.split(",") if t.strip()]
            items.append({
                "uid": str(n.get("uid") or ""),
                "title": str(n.get("title") or "").strip() or "无标题笔记",
                "folder": str(n.get("folder") or ""),
                "tags": tag_list,
                "pinned": bool(n.get("pinned")),
                "word_count": int(n.get("word_count") or 0),
                "excerpt": notes_mod.md_excerpt(n.get("body") or "", 160),
                "updated_at": int(n.get("updated_at") or n.get("created_at") or 0),
            })
        total = int(self.storage.count_notes(view="all", q=q or None, folder=folder) or 0)
        raw_groups = self.storage.note_group_list() or []
        folders = [
            {"name": str(g.get("name") or ""), "count": int(g.get("count") or 0)}
            for g in raw_groups
            if str(g.get("name") or "").strip()
        ]
        return {
            "ok": True,
            "items": items,
            "total": total,
            "page": page,
            "page_size": page_size,
            "has_more": bool(has_more),
            "folders": folders,
        }

    def _get_note(self, uid: str) -> dict:
        note = self.storage.get_note(uid)
        if not note or note.get("deleted"):
            raise MobileError(404, "NOT_FOUND", "笔记不存在或已删除")
        raw_tags = str(note.get("tags") or "")
        tag_list = [t.strip() for t in raw_tags.split(",") if t.strip()]
        return {
            "ok": True,
            "note": {
                "uid": str(note.get("uid") or ""),
                "title": str(note.get("title") or "").strip() or "无标题笔记",
                "body": str(note.get("body") or ""),
                "folder": str(note.get("folder") or ""),
                "tags": tag_list,
                "pinned": bool(note.get("pinned")),
                "word_count": int(note.get("word_count") or 0),
                "created_at": int(note.get("created_at") or 0),
                "updated_at": int(note.get("updated_at") or 0),
            },
        }

    def _dashboard(self) -> dict:
        now_ms = int(time.time() * 1000)
        sys_info = collect_sysinfo(self.bridge.active_ip())

        # 1. 站点监控汇总（不含 headers / renew_cmd 等敏感配置）
        monitors = self.storage.list_monitors() or []
        beats_map = self.storage.recent_beats_all(1) or {}
        expiry_map = self.storage.expiry_map(now_ms) or {}
        open_inc = self.storage.open_incident_map() or {}
        u24, _, _ = self.storage.uptime_maps(
            now_ms - 86_400_000,
            now_ms - 7 * 86_400_000,
            now_ms - 30 * 86_400_000,
        )

        mon_items = []
        up_cnt = down_cnt = degraded_cnt = paused_cnt = exp_cnt = 0
        alerts: list[dict] = []
        for m in monitors:
            mid = m["id"]
            active = bool(m.get("active", True))
            beats = beats_map.get(mid) or []
            last = beats[-1] if beats else None
            if not active:
                state = "paused"
                paused_cnt += 1
            elif last is None:
                state = "pending"
            elif int(last.get("status") or 0) == 0:
                state = "down"
                down_cnt += 1
            elif int(last.get("status") or 0) == 2:
                state = "degraded"
                degraded_cnt += 1
            else:
                state = "up"
                up_cnt += 1

            exp = expiry_map.get(mid)
            cert_days = int(exp["days"]) if exp and exp.get("days") is not None else None
            warn_days = int((m.get("config") or {}).get("warn_days") or 30)
            if active and cert_days is not None and cert_days <= warn_days:
                exp_cnt += 1

            mon_items.append({
                "id": mid,
                "name": str(m.get("name") or m.get("target") or ""),
                "type": str(m.get("type") or "http"),
                "target": str(m.get("target") or ""),
                "state": state,
                "active": active,
                "latency_ms": round(float(last["latency"]), 1) if last and last.get("latency") is not None else None,
                "msg": str((last or {}).get("msg") or "")[:160],
                "uptime_24h": u24.get(mid),
                "cert_days": cert_days,
                "has_incident": mid in open_inc,
            })

            if state == "down":
                alerts.append({
                    "key": f"mon_down:{mid}",
                    "level": "error",
                    "kind": "monitor",
                    "title": f"站点故障：{m.get('name') or m.get('target')}",
                    "detail": str((last or {}).get("msg") or "探测不可达")[:120],
                })
            elif active and cert_days is not None and cert_days <= min(14, warn_days):
                alerts.append({
                    "key": f"mon_cert:{mid}:{cert_days}",
                    "level": "warning",
                    "kind": "cert",
                    "title": f"证书/域名临期：{m.get('name') or m.get('target')}",
                    "detail": f"剩余 {cert_days} 天到期" if cert_days >= 0 else "已过期",
                })

        # 2. 后台媒体任务（绝不暴露本机路径或 PDF 密码字段）
        task_res = self.storage.list_media_tasks(None, 12, 0) or {}
        raw_tasks = task_res.get("items") or []
        active_tasks = 0
        task_items = []
        recent_cutoff = now_ms - 24 * 3600 * 1000
        for t in raw_tasks:
            st = str(t.get("status") or "")
            if st in ("queued", "running"):
                active_tasks += 1
            task_items.append({
                "id": str(t.get("id") or ""),
                "kind": str(t.get("kind") or ""),
                "tool": str(t.get("tool") or ""),
                "status": st,
                "percent": int(t.get("percent") or 0),
                "error": str(t.get("error") or "")[:160],
                "created_at": int(t.get("created_at") or 0),
                "finished_at": int(t.get("finished_at") or 0),
            })
            if st == "error" and int(t.get("finished_at") or 0) >= recent_cutoff:
                alerts.append({
                    "key": f"media_err:{t.get('id')}",
                    "level": "warning",
                    "kind": "media",
                    "title": f"媒体任务失败：{t.get('kind')}/{t.get('tool')}",
                    "detail": str(t.get("error") or "处理中断")[:120],
                })

        digest_src = "|".join(sorted(a["key"] for a in alerts))
        alert_digest = hashlib.sha256(digest_src.encode("utf-8")).hexdigest()[:16] if alerts else ""

        return {
            "ok": True,
            "ts": int(time.time()),
            "system": sys_info,
            "monitors": {
                "total": len(mon_items),
                "up": up_cnt,
                "down": down_cnt,
                "degraded": degraded_cnt,
                "paused": paused_cnt,
                "expiring_soon": exp_cnt,
                "items": mon_items[:40],
            },
            "media_tasks": {
                "active_count": active_tasks,
                "total": int(task_res.get("total") or len(task_items)),
                "items": task_items,
            },
            "alerts": alerts[:20],
            "alert_digest": alert_digest,
        }

    # ---------- 随身 AI 知识库问答（按 device_id 隔离，只读工具查证） ----------

    def _prune_ai_jobs_locked(self) -> None:
        stale = time.time() - 1800
        for jid in list(self._ai_jobs):
            j = self._ai_jobs[jid]
            th = j.get("thread")
            alive = bool(th and th.is_alive())
            last = max(float(j.get("created") or 0), float(j.get("touch") or 0))
            if not alive and last < stale:
                self._ai_jobs.pop(jid, None)
        while len(self._ai_jobs) > 20:
            evicted = False
            for jid in list(self._ai_jobs):
                if self._ai_jobs[jid].get("done"):
                    self._ai_jobs.pop(jid, None)
                    evicted = True
                    break
            if not evicted:
                break

    def _ai_ask(self, device: dict, body: dict) -> dict:
        from .. import global_copilot, history_qa, reports as reports_mod
        from ..settings_contract import ai_scene_settings, llm_config

        question = str(body.get("question") or "").strip()[:2000]
        if not question:
            raise MobileError(400, "INVALID_INPUT", "请输入你想提问的内容")

        use_history = body.get("use_history", True) is not False
        enable_tools = body.get("enable_tools", True) is not False
        scopes = body.get("scopes") if isinstance(body.get("scopes"), list) else None
        try:
            days = max(0, min(365, int(body.get("days") or 0)))
        except (TypeError, ValueError):
            days = 0

        raw_hist = body.get("history") if isinstance(body.get("history"), list) else []
        history = []
        for item in raw_hist[-12:]:
            if not isinstance(item, dict):
                continue
            role = str(item.get("role") or "").strip()
            content = str(item.get("content") or "").strip()[:4000]
            if role in ("user", "assistant") and content:
                history.append({"role": role, "content": content})

        if use_history:
            retrieval = history_qa.retrieve_history(
                self.storage, question, scopes=scopes, days=days, limit=8,
            )
        else:
            retrieval = {
                "query": question, "terms": [], "citations": [],
                "context": "", "total_scanned": 0, "total_matched": 0,
                "project_name": "",
            }

        cfg = llm_config(self.storage, "notes")
        cfg["enabled"] = True
        if not cfg.get("api_key"):
            return {
                "ok": True,
                "no_ai_key": True,
                "citations": _slim_citations(retrieval["citations"]),
                "terms": retrieval["terms"],
                "total_scanned": int(retrieval["total_scanned"] or 0),
                "total_matched": int(retrieval["total_matched"] or 0),
                "message": "电脑端尚未配置 AI 模型 Key，已为你先检索本地知识库命中结果；请到电脑「设置 → AI 设置」添加后即可完整对话。",
            }

        memories = history_qa.list_global_memory(self.storage)
        scene_cfg = ai_scene_settings(self.storage, "notes")
        messages = history_qa.build_qa_messages(
            question, retrieval, history=history,
            use_history=use_history, page_context="手机伴侣客户端",
            memories=memories,
        )
        temperature = scene_cfg.get("temperature")
        eff_temp = temperature if temperature is not None and temperature >= 0 else 0.25

        job_id = uuid.uuid4().hex
        job_lock = threading.Lock()
        job = {
            "device_id": device["device_id"],
            "text": "",
            "reasoning": "",
            "done": False,
            "error": None,
            "stop": False,
            "created": time.time(),
            "touch": time.time(),
            "lock": job_lock,
            "cond": threading.Condition(job_lock),
            "events": [],
            "activity": None,
            "history_filter": {"enabled": use_history, "scopes": scopes, "days": days, "project_id": 0},
            "meta": {
                "scene": "history_qa",
                "citations": retrieval["citations"],
                "proposals": [],
                "terms": retrieval["terms"],
                "total_scanned": int(retrieval["total_scanned"] or 0),
                "total_matched": int(retrieval["total_matched"] or 0),
                "model": str(cfg.get("model") or ""),
            },
        }
        with self._ai_lock:
            self._prune_ai_jobs_locked()
            self._ai_jobs[job_id] = job

        def _work():
            if enable_tools:
                global_copilot.run_copilot_job(
                    self.storage, reports_mod, job, messages, cfg,
                    temperature=eff_temp,
                    max_tokens=scene_cfg.get("max_tokens"),
                )
                return

            def on_delta(text, reasoning):
                with job["lock"]:
                    job["text"] = text
                    job["reasoning"] = reasoning
                    job["touch"] = time.time()
                    job["cond"].notify_all()

            try:
                _, _, err = reports_mod.llm_call_stream(
                    messages, cfg,
                    temperature=eff_temp,
                    max_tokens=scene_cfg.get("max_tokens"),
                    on_delta=on_delta,
                    usage_scene="history_qa",
                )
            except Exception as exc:  # noqa: BLE001
                log.exception("手机伴侣 AI 问答任务 %s 异常", job_id[:8])
                err = f"问答任务异常终止：{exc}"
            with job["lock"]:
                if err and not job["text"]:
                    job["error"] = err
                job["done"] = True
                job["cond"].notify_all()

        th = threading.Thread(target=_work, name=f"mobile-ai-{job_id[:6]}", daemon=True)
        job["thread"] = th
        th.start()
        return {
            "ok": True,
            "job_id": job_id,
            "model": str(cfg.get("model") or ""),
            "terms": retrieval["terms"],
            "total_scanned": int(retrieval["total_scanned"] or 0),
            "total_matched": int(retrieval["total_matched"] or 0),
        }

    def get_ai_job(self, device: dict, job_id: str) -> dict:
        clean = str(job_id or "").strip()
        if not clean:
            raise MobileError(400, "INVALID_INPUT", "缺少 job_id")
        with self._ai_lock:
            job = self._ai_jobs.get(clean)
        if not job or job.get("device_id") != device["device_id"]:
            raise MobileError(404, "NOT_FOUND", "问答任务不存在或已过期")
        return job

    def notify_all_ai_jobs(self) -> None:
        """服务停止时唤醒全部等待中的 AI SSE 流线程，避免 server.shutdown 阻塞。"""
        with self._ai_lock:
            jobs = list(self._ai_jobs.values())
        for job in jobs:
            cond = job.get("cond")
            if cond is not None:
                with job["lock"]:
                    cond.notify_all()

    @staticmethod
    def snapshot_ai_job_locked(job_id: str, job: dict) -> dict:
        """调用方须已持有 job['lock']：读取当前任务的结构化快照。"""
        from ..history_qa import answer_citations

        job["touch"] = time.time()
        text = str(job.get("text") or "")
        reasoning = str(job.get("reasoning") or "")
        done = bool(job.get("done"))
        error = job.get("error")
        stop = bool(job.get("stop"))
        activity = job.get("activity")
        events = list(job.get("events") or [])
        meta = dict(job.get("meta") or {})

        pool = meta.get("citations") or []
        cited = answer_citations(text, pool) if (done and text and pool) else pool[:8]
        slim_events = [
            {
                "label": str(ev.get("label") or ev.get("tool") or ""),
                "status": str(ev.get("status") or ""),
                "summary": str(ev.get("summary") or "")[:120],
            }
            for ev in events[-10:]
            if isinstance(ev, dict)
        ]
        act_label = ""
        if isinstance(activity, dict):
            act_label = str(activity.get("text") or activity.get("label") or "")
        proposals = meta.get("proposals") if isinstance(meta.get("proposals"), list) else []
        return {
            "ok": True,
            "job_id": job_id,
            "text": text,
            "reasoning": reasoning,
            "done": done,
            "error": str(error) if error else "",
            "stop": stop,
            "activity": act_label,
            "events": slim_events,
            "citations": _slim_citations(cited),
            "proposals": proposals[:20],
            "model": str(meta.get("model") or ""),
        }

    def _ai_result(self, device: dict, query: dict) -> dict:
        job_id = _q_str(query, "job_id", "")
        job = self.get_ai_job(device, job_id)
        with job["lock"]:
            return self.snapshot_ai_job_locked(job_id, job)

    def _ai_stop(self, device: dict, body: dict) -> dict:
        job_id = str(body.get("job_id") or "").strip()
        job = self.get_ai_job(device, job_id)
        with job["lock"]:
            job["stop"] = True
            done = bool(job.get("done"))
            cond = job.get("cond")
            if cond is not None:
                cond.notify_all()
        return {"ok": True, "done": done}

    def _ai_execute(self, body: dict) -> dict:
        """执行用户在手机端确认卡片勾选批准的 Copilot 写操作（严格复用电脑端白名单校验）。"""
        from .. import global_copilot

        actions = body.get("actions")
        if not isinstance(actions, list) or not actions:
            raise MobileError(400, "INVALID_INPUT", "请先勾选至少一项待确认操作")
        try:
            res = global_copilot.execute_approved_actions(
                self.storage,
                actions,
                scheduler=getattr(self.bridge, "scheduler", None),
            )
        except ValueError as exc:
            raise MobileError(400, "INVALID_INPUT", str(exc)) from exc
        return {"ok": bool(res.get("ok")), **res}

    def _ai_sessions_list(self, query: dict) -> dict:
        limit = _q_int(query, "limit", 40, 1, 80)
        sessions = self.storage.list_global_chat_sessions(limit=limit) or []
        return {"ok": True, "sessions": sessions}

    def _ai_sessions_save(self, body: dict) -> dict:
        sess = body.get("session") if isinstance(body.get("session"), dict) else body
        try:
            saved = self.storage.upsert_global_chat_session(sess)
        except ValueError as exc:
            raise MobileError(400, "INVALID_INPUT", str(exc)) from exc
        return {"ok": True, "session": saved}

    def _ai_sessions_delete(self, session_id: str) -> dict:
        removed = bool(self.storage.delete_global_chat_session(session_id))
        return {"ok": True, "removed": removed}

    # ---------- M14：语音速记 + 规则 / AI 智能分流 ----------

    def _voice_triage(self, body: dict) -> dict:
        raw_text = str(body.get("text") or "").strip()[:4000]
        if not raw_text:
            raise MobileError(400, "INVALID_INPUT", "语音文字不能为空")

        mode = str(body.get("mode") or "auto").strip().lower()
        if mode not in ("auto", "todo", "daily", "inbox", "note"):
            mode = "auto"
        preview = bool(body.get("preview"))
        use_ai = body.get("use_ai", True) is not False
        client_id = str(body.get("client_id") or "").strip()

        if mode == "auto":
            triage = _classify_voice_text(self.storage, raw_text, use_ai=use_ai)
        else:
            title, tags, pri = _parse_quick_todo(raw_text)
            triage = {
                "target": mode,
                "title": str(body.get("title") or title)[:100] or raw_text[:48],
                "content": raw_text,
                "tags": tags,
                "priority": pri,
                "reason": "已按手动选择的目标归类",
                "engine": "manual",
            }

        if preview:
            return {"ok": True, "preview": True, **triage}

        target = str(body.get("target") or triage["target"]).strip().lower()
        if target not in ("todo", "daily", "inbox", "note"):
            target = triage["target"]
        title = str(body.get("title") or triage["title"]).strip()[:120] or raw_text[:48]
        content = str(body.get("content") or triage["content"]).strip()[:4000] or raw_text
        tags = str(body.get("tags") or triage.get("tags") or "").strip()[:200]
        try:
            priority = max(0, min(2, int(body.get("priority") if body.get("priority") is not None else triage.get("priority", 1))))
        except (TypeError, ValueError):
            priority = 1

        def _commit():
            if target == "todo":
                tid = self.storage.add_todo(
                    title[:200],
                    notes=content if content != title else "",
                    priority=priority,
                    tags=tags,
                    source="mobile_voice",
                )
                return {
                    "ok": True,
                    "target": "todo",
                    "id": str(tid),
                    "title": title,
                    "engine": triage["engine"],
                    "reason": triage["reason"],
                    "message": f"已存入待办：{title[:28]}",
                }
            if target == "daily":
                day = datetime.date.today().strftime("%Y-%m-%d")
                eid = self.storage.add_report_entry(
                    day=day,
                    content=content[:2000],
                    source="manual",
                    title=title[:100],
                    tags=tags,
                )
                return {
                    "ok": True,
                    "target": "daily",
                    "id": str(eid),
                    "title": title,
                    "engine": triage["engine"],
                    "reason": triage["reason"],
                    "message": f"已记入今日日报：{title[:28]}",
                }
            if target == "note":
                note = self.storage.add_note(
                    title=title[:120],
                    body=content,
                    tags=tags or "语音速记",
                )
                return {
                    "ok": True,
                    "target": "note",
                    "id": str(note.get("uid") or ""),
                    "title": title,
                    "engine": triage["engine"],
                    "reason": triage["reason"],
                    "message": f"已保存为笔记：{title[:28]}",
                }
            from .. import inbox as inbox_mod

            item = inbox_mod.capture_external(
                self.storage,
                source="mshare",
                title=title[:100],
                text=content,
            )
            self.bridge.fire_event(
                "inbox.created",
                {"id": item.get("id"), "source": "mshare", "title": item.get("title") or ""},
            )
            return {
                "ok": True,
                "target": "inbox",
                "id": str(item.get("id") or ""),
                "title": title,
                "engine": triage["engine"],
                "reason": triage["reason"],
                "message": f"已存入收件箱：{title[:28]}",
            }

        return self._idempotent(client_id, f"voice_{target}", _commit)

    # ---------- M18：自动化任务遥控 ----------

    def _list_auto_tasks(self) -> dict:
        tasks = self.storage.list_auto_tasks() or []
        out = []
        for t in tasks[:50]:
            tid = int(t["id"])
            runs = self.storage.list_auto_runs(tid, 4) or []
            sched = t.get("schedule") if isinstance(t.get("schedule"), dict) else {}
            sched_kind = str(sched.get("kind") or "manual")
            sched_label = (
                str(sched.get("expr") or sched.get("time") or sched.get("event") or "").strip()
                or ("手动触发" if sched_kind == "manual" else sched_kind)
            )
            is_running = any(str(r.get("status") or "") == "running" for r in runs)
            slim_runs = [
                {
                    "id": int(r.get("id") or 0),
                    "status": str(r.get("status") or ""),
                    "trigger": str(r.get("trigger") or ""),
                    "started_at": int(r.get("started_at") or 0),
                    "finished_at": int(r.get("finished_at") or 0),
                    "summary": str(r.get("output") or "").strip()[:180],
                    "error": str(r.get("error") or "").strip()[:160],
                }
                for r in runs[:3]
            ]
            out.append({
                "id": tid,
                "name": str(t.get("name") or f"任务 #{tid}"),
                "goal": str(t.get("goal") or "").strip()[:160],
                "enabled": bool(t.get("enabled")),
                "schedule_label": sched_label,
                "last_run": int(t.get("last_run") or 0),
                "last_status": str(t.get("last_status") or ""),
                "running": is_running,
                "recent_runs": slim_runs,
            })
        return {"ok": True, "tasks": out}

    def _trigger_auto_task(self, task_id: int) -> dict:
        task = self.storage.get_auto_task(task_id)
        if not task:
            raise MobileError(404, "NOT_FOUND", "自动化任务不存在")
        runs = self.storage.list_auto_runs(task_id, 5) or []
        if any(str(r.get("status") or "") == "running" for r in runs):
            raise MobileError(409, "ALREADY_RUNNING", "该自动化任务正在运行中，请稍候")
        sched = getattr(self.bridge, "scheduler", None)
        if sched is None or not hasattr(sched, "submit_auto_run"):
            raise MobileError(503, "SCHEDULER_UNAVAILABLE", "电脑端调度器未就绪，请稍后重试")
        run_id = self.storage.start_auto_run(task_id, "manual")
        sched.submit_auto_run(task_id, run_id, "manual")
        return {
            "ok": True,
            "task_id": task_id,
            "run_id": int(run_id),
            "name": str(task.get("name") or ""),
            "message": f"已触发「{task.get('name') or f'任务 #{task_id}'}」开始执行",
        }

    # ---------- M19：授权目录只读浏览 ----------

    def _browse_roots(self) -> dict:
        roots = self.bridge.browse_roots()
        return {
            "ok": True,
            "roots": [
                {"id": r["id"], "name": r["name"], "path_hint": os.path.basename(r["path"]) or r["name"]}
                for r in roots
            ],
        }

    def _browse_list(self, query: dict) -> dict:
        from . import browse as browse_mod

        root_id = _q_str(query, "root", "")
        rel = _q_str(query, "rel", "")
        q = _q_str(query, "q", "")[:120]
        limit = _q_int(query, "limit", 120, 1, 200)
        roots = self.bridge.browse_roots()
        try:
            return browse_mod.list_directory(roots, root_id, rel=rel, query=q, limit=limit)
        except PermissionError as exc:
            raise MobileError(403, "PATH_DENIED", str(exc)) from exc
        except FileNotFoundError as exc:
            raise MobileError(404, "NOT_FOUND", str(exc)) from exc
        except ValueError as exc:
            raise MobileError(404, "ROOT_NOT_FOUND", str(exc)) from exc

    def _browse_preview(self, query: dict) -> dict:
        from . import browse as browse_mod

        root_id = _q_str(query, "root", "")
        rel = _q_str(query, "rel", "")
        roots = self.bridge.browse_roots()
        try:
            return browse_mod.read_text_preview(roots, root_id, rel)
        except PermissionError as exc:
            raise MobileError(403, "PATH_DENIED", str(exc)) from exc
        except FileNotFoundError as exc:
            raise MobileError(404, "FILE_NOT_FOUND", str(exc)) from exc
        except ValueError as exc:
            raise MobileError(404, "ROOT_NOT_FOUND", str(exc)) from exc
        except TypeError as exc:
            raise MobileError(415, "UNSUPPORTED_MEDIA", str(exc)) from exc

    # ---------- M20：指纹查 2FA 动态码（双闸门保护，零密码明文暴露） ----------

    def _totp_items(self) -> dict:
        from .. import passwords as pw

        st = pw.status(self.storage)
        if not st.get("has_vault"):
            return {"ok": True, "has_vault": False, "locked": True, "items": []}
        if st.get("locked"):
            return {"ok": True, "has_vault": True, "locked": True, "items": []}
        try:
            data = pw.list_entries(self.storage)
        except pw.PasswordError as exc:
            raise MobileError(exc.status, exc.code.upper(), exc.message) from exc
        items = []
        for entry in data.get("items") or []:
            if not entry.get("has_totp"):
                continue
            items.append({
                "id": str(entry.get("id") or ""),
                "title": str(entry.get("title") or "未命名条目")[:80],
                "username_masked": _mask_username(str(entry.get("username") or "")),
                "favorite": bool(entry.get("favorite")),
                "tags": list(entry.get("tags") or [])[:4],
            })
        items.sort(key=lambda x: (not x["favorite"], x["title"].lower()))
        return {"ok": True, "has_vault": True, "locked": False, "items": items}

    def _totp_code(self, entry_id: str) -> dict:
        from .. import passwords as pw

        st = pw.status(self.storage)
        if not st.get("has_vault") or st.get("locked"):
            raise MobileError(423, "VAULT_LOCKED", "电脑端密码库已锁定，请先在电脑端解锁后再查看 2FA 动态码")
        try:
            res = pw.totp_entry(self.storage, entry_id)
        except pw.PasswordError as exc:
            raise MobileError(exc.status, exc.code.upper(), exc.message) from exc
        return {
            "ok": True,
            "id": str(res.get("id") or entry_id),
            "code": str(res.get("code") or ""),
            "period": int(res.get("period") or 30),
            "remaining": int(res.get("remaining") or 0),
        }

    def _remote(self, body: dict) -> dict:
        action = str(body.get("action") or "").strip().lower()
        if action not in ALLOWED_REMOTE_ACTIONS:
            raise MobileError(400, "INVALID_ACTION", f"不支持的遥控动作：{action}")
        minutes_raw = body.get("minutes")
        minutes = None
        if minutes_raw not in (None, ""):
            try:
                minutes = int(minutes_raw)
            except (TypeError, ValueError) as exc:
                raise MobileError(400, "INVALID_INPUT", "定时关机时长无效") from exc
        try:
            res = execute_remote_action(action, minutes=minutes)
        except ValueError as exc:
            raise MobileError(400, "INVALID_INPUT", str(exc)) from exc
        except Exception as exc:
            raise MobileError(500, "REMOTE_FAILED", f"执行遥控失败：{exc}") from exc
        return {"ok": True, **res}


def _mask_username(raw: str) -> str:
    s = str(raw or "").strip()
    if not s:
        return ""
    if "@" in s:
        local, dom = s.split("@", 1)
        head = local[:2] if len(local) > 2 else local[:1]
        return f"{head}***@{dom}"
    if len(s) <= 3:
        return s[0] + "**"
    return f"{s[:2]}***{s[-2:]}"


def _classify_voice_text(storage, text: str, *, use_ai: bool = True) -> dict:
    """语音速记智能分流：优先轻量 AI（可用时），不可用或超时秒级回落本机确定性规则。"""
    import json as _json

    clean = str(text or "").strip()
    parsed_title, parsed_tags, parsed_pri = _parse_quick_todo(clean)

    # 先算零延迟本地规则结论，同时作为无 AI Key 时的兜底
    low = clean.lower()
    if any(k in clean for k in ("提醒我", "待办", "记得", "别忘了", "需要处理", "明天", "下周", "截止")) or "!高" in low or "!中" in low:
        rule_target = "todo"
        rule_reason = "识别到任务/提醒关键词，建议归入待办"
    elif any(k in clean for k in ("今天完成", "完成了", "修复了", "推进了", "上线了", "解决了", "记日报", "日报")):
        rule_target = "daily"
        rule_reason = "识别到工作进展表述，建议记入今日日报"
    elif any(k in clean for k in ("记笔记", "存笔记", "总结一下", "思路如下")) or len(clean) >= 140:
        rule_target = "note"
        rule_reason = "内容较完整或明确提到笔记，建议保存为笔记"
    else:
        rule_target = "inbox"
        rule_reason = "暂存到统一收件箱，便于后续整理"

    fallback = {
        "target": rule_target,
        "title": parsed_title[:80] or clean[:48],
        "content": clean,
        "tags": parsed_tags,
        "priority": parsed_pri,
        "reason": rule_reason,
        "engine": "rules",
    }
    if not use_ai:
        return fallback

    try:
        from .. import reports as reports_mod, settings_contract

        cfg = settings_contract.llm_config(storage, "inbox")
        if not reports_mod._has_key_or_local(cfg):
            cfg = settings_contract.llm_config(storage, "notes")
        if not reports_mod._has_key_or_local(cfg):
            return fallback

        sys_prompt = (
            "你是效率工具的语音速记智能分流助手。根据用户的口语速记，只输出合法 JSON 对象（不要代码块或多余解释）：\n"
            '{"target":"todo|daily|inbox|note","title":"不超过40字的清晰短标题","content":"润色整理后的正文（保留全部原意）",'
            '"priority":1,"tags":"逗号分隔标签，可空","reason":"一句话说明归类理由"}\n'
            "规则：要执行的事项/提醒→todo（紧急设为 priority=2）；今天已完成的工作进展→daily；知识/想法/长文沉淀→note；其余随手摘录→inbox。"
        )
        out, err = reports_mod.llm_call(
            [{"role": "system", "content": sys_prompt}, {"role": "user", "content": clean[:2000]}],
            cfg,
            temperature=0.2,
            max_tokens=500,
            json_mode=True,
        )
        if err or not out:
            return fallback
        raw = reports_mod.strip_code_fence(str(out).strip())
        obj = _json.loads(raw) if raw.startswith("{") else _json.loads(raw[raw.find("{"):raw.rfind("}") + 1])
        if not isinstance(obj, dict):
            return fallback
        target = str(obj.get("target") or rule_target).strip().lower()
        if target not in ("todo", "daily", "inbox", "note"):
            target = rule_target
        pri = obj.get("priority", parsed_pri)
        try:
            pri_val = max(0, min(2, int(pri)))
        except (TypeError, ValueError):
            pri_val = parsed_pri
        return {
            "target": target,
            "title": str(obj.get("title") or fallback["title"]).strip()[:100] or fallback["title"],
            "content": str(obj.get("content") or clean).strip()[:4000] or clean,
            "tags": str(obj.get("tags") or parsed_tags).strip()[:200],
            "priority": pri_val,
            "reason": str(obj.get("reason") or "AI 已完成语义分流").strip()[:120],
            "engine": "ai",
        }
    except Exception as exc:  # noqa: BLE001
        log.debug("语音速记 AI 分流失败，已回落本地规则：%s", exc)
        return fallback


def _slim_citations(items: list) -> list[dict]:
    out = []
    for c in (items or [])[:12]:
        if not isinstance(c, dict):
            continue
        out.append({
            "ref": str(c.get("ref") or c.get("id") or ""),
            "source": str(c.get("source_label") or c.get("source") or ""),
            "title": str(c.get("title") or "")[:120],
            "snippet": str(c.get("snippet") or c.get("excerpt") or "")[:240],
            "day": str(c.get("day") or c.get("date") or "")[:32],
        })
    return out


def _q_str(query: dict, key: str, default: str = "") -> str:
    return str((query.get(key) or [default])[0] or default).strip()


def _q_int(query: dict, key: str, default: int, lo: int, hi: int) -> int:
    try:
        v = int((query.get(key) or [default])[0])
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, v))
