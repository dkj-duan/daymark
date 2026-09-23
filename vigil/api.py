"""REST API：所有 /api/* 请求的处理逻辑，JSON 进 JSON 出。

handle(method, path, query, body) -> (status:int, data:dict)
参数不合法抛 ApiError，由 HTTP 层转成错误响应。
"""
import datetime
import hashlib
import json
import os
import re
import secrets
import sqlite3
import threading
import traceback

from .checker import check, parse_headers, split_host_port
from .storage import now_ms

MONITOR_TYPES = ("http", "tcp", "ping")
HTTP_METHODS = ("GET", "HEAD", "POST", "PUT", "DELETE", "OPTIONS")
RANGES = {"1h": 3_600_000, "24h": 86_400_000, "7d": 7 * 86_400_000}
SAMPLE_MONITORS = None  # 延迟初始化（需要 self_port）


class ApiError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def _clamp(value, lo, hi, default):
    try:
        v = float(value)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, v))


def _clamp_int(value, lo, hi, default):
    return int(_clamp(value, lo, hi, default))


# 状态的"严重程度"，用于降采样时取桶内最坏状态（down 最坏，up 最好）
_SEVERITY = {0: 0, 2: 1, 1: 2}

# 会话滑动有效期：连续 30 天没再用才要求重新输密码，天天用的人永远不会被踢下线
SESSION_TTL_MS = 30 * 24 * 3600 * 1000


class Api:
    def __init__(self, storage, scheduler, notifier, self_port: int = 0):
        self.storage = storage
        self.scheduler = scheduler
        self.notifier = notifier
        self.self_port = self_port
        self.sessions = {}  # token -> 最近一次使用时间（毫秒）；重启需重新登录
        self.routes = [
            ("GET", re.compile(r"^/api/overview$"), self.overview),
            ("POST", re.compile(r"^/api/seed$"), self.seed),
            ("GET", re.compile(r"^/api/monitors$"), self.list_monitors),
            ("POST", re.compile(r"^/api/monitors$"), self.create_monitor),
            ("PUT", re.compile(r"^/api/monitors/(\d+)$"), self.update_monitor),
            ("DELETE", re.compile(r"^/api/monitors/(\d+)$"), self.delete_monitor),
            ("POST", re.compile(r"^/api/monitors/(\d+)/pause$"), self.pause_monitor),
            ("POST", re.compile(r"^/api/monitors/(\d+)/resume$"), self.resume_monitor),
            ("POST", re.compile(r"^/api/monitors/(\d+)/check$"), self.force_check),
            ("GET", re.compile(r"^/api/monitors/(\d+)/heartbeats$"), self.heartbeats),
            ("GET", re.compile(r"^/api/monitors/(\d+)/beats$"), self.beats),
            ("GET", re.compile(r"^/api/incidents$"), self.incidents),
            ("GET", re.compile(r"^/api/notices$"), self.notices),
            ("GET", re.compile(r"^/api/notices/timeline$"), self.notices_timeline),
            ("GET", re.compile(r"^/api/stats$"), self.stats),
            ("GET", re.compile(r"^/api/export$"), self.export_data),
            ("POST", re.compile(r"^/api/export/save$"), self.export_save),
            ("POST", re.compile(r"^/api/test$"), self.test_check),
            ("GET", re.compile(r"^/api/settings$"), self.get_settings),
            ("POST", re.compile(r"^/api/settings$"), self.save_settings),
            ("POST", re.compile(r"^/api/profile/avatar$"), self.upload_avatar),
            ("DELETE", re.compile(r"^/api/profile/avatar$"), self.delete_avatar),
            ("POST", re.compile(r"^/api/images/process$"), self.images_process),
            ("POST", re.compile(r"^/api/notify/test$"), self.notify_test),
            ("GET", re.compile(r"^/api/report/entries$"), self.report_entries),
            ("GET", re.compile(r"^/api/report/authors$"), self.report_authors),
            ("POST", re.compile(r"^/api/report/entries$"), self.report_add_entry),
            ("PUT", re.compile(r"^/api/report/entries/(\d+)$"), self.report_update_entry),
            ("DELETE", re.compile(r"^/api/report/entries/(\d+)$"), self.report_del_entry),
            ("GET", re.compile(r"^/api/report/projects$"), self.report_projects),
            ("POST", re.compile(r"^/api/report/projects$"), self.report_add_project),
            ("PUT", re.compile(r"^/api/report/projects/(\d+)$"), self.report_update_project),
            ("DELETE", re.compile(r"^/api/report/projects/(\d+)$"), self.report_del_project),
            ("POST", re.compile(r"^/api/report/projects/(\d+)/sync$"), self.report_sync_project),
            ("GET", re.compile(r"^/api/report/list$"), self.report_list),
            ("GET", re.compile(r"^/api/report/view$"), self.report_view),
            ("POST", re.compile(r"^/api/report/generate$"), self.report_generate),
            ("POST", re.compile(r"^/api/report/refine$"), self.report_refine),
            ("POST", re.compile(r"^/api/report/save$"), self.report_save),
            ("POST", re.compile(r"^/api/report/send$"), self.report_send),
            ("GET", re.compile(r"^/api/report/llm/providers$"), self.llm_providers),
            ("POST", re.compile(r"^/api/report/llm/test$"), self.llm_test),
            ("GET", re.compile(r"^/api/devlogs$"), self.devlog_list),
            ("GET", re.compile(r"^/api/devlog/month$"), self.devlog_month),
            ("GET", re.compile(r"^/api/devlog$"), self.devlog_get),
            ("POST", re.compile(r"^/api/devlog$"), self.devlog_save),
            ("POST", re.compile(r"^/api/devlog/auto$"), self.devlog_auto),
            ("DELETE", re.compile(r"^/api/devlog/(\d+)$"), self.devlog_delete),
            ("GET", re.compile(r"^/api/home$"), self.home),
            ("GET", re.compile(r"^/api/search$"), self.search),
            ("GET", re.compile(r"^/api/ports$"), self.list_ports),
            ("POST", re.compile(r"^/api/ports/kill$"), self.kill_port),
            ("GET", re.compile(r"^/api/data-dir$"), self.get_data_dir),
            ("POST", re.compile(r"^/api/data-dir/move$"), self.move_data_dir),
            ("POST", re.compile(r"^/api/app/restart$"), self.restart_app),
            ("GET", re.compile(r"^/api/update/check$"), self.update_check),
            ("POST", re.compile(r"^/api/update/download$"), self.update_download),
            ("GET", re.compile(r"^/api/update/progress$"), self.update_progress),
            ("POST", re.compile(r"^/api/update/install$"), self.update_install),
            ("GET", re.compile(r"^/api/clipboard/list$"), self.clipboard_list),
            ("POST", re.compile(r"^/api/clipboard/clear$"), self.clipboard_clear),
            ("POST", re.compile(r"^/api/clipboard/(\d+)/copy$"), self.clipboard_copy),
            ("POST", re.compile(r"^/api/clipboard/(\d+)/pin$"), self.clipboard_pin),
            ("DELETE", re.compile(r"^/api/clipboard/(\d+)$"), self.clipboard_delete),
            ("GET", re.compile(r"^/api/todos$"), self.todo_list),
            ("POST", re.compile(r"^/api/todos/clear-done$"), self.todo_clear_done),
            ("POST", re.compile(r"^/api/todos$"), self.todo_create),
            ("PUT", re.compile(r"^/api/todos/(\d+)$"), self.todo_update),
            ("POST", re.compile(r"^/api/todos/(\d+)/toggle$"), self.todo_toggle),
            ("POST", re.compile(r"^/api/todos/(\d+)/pin$"), self.todo_pin),
            ("DELETE", re.compile(r"^/api/todos/(\d+)$"), self.todo_delete),
            ("GET", re.compile(r"^/api/notes/tags$"), self.note_tags_list),
            ("GET", re.compile(r"^/api/notes/blobs/orphans$"), self.note_orphan_stats),
            ("POST", re.compile(r"^/api/notes/blobs/purge$"), self.note_orphan_purge),
            ("GET", re.compile(r"^/api/notes$"), self.note_list),
            ("POST", re.compile(r"^/api/notes$"), self.note_create),
            ("GET", re.compile(r"^/api/notes/([\w\-]{8,64})$"), self.note_get),
            ("PUT", re.compile(r"^/api/notes/([\w\-]{8,64})$"), self.note_update),
            ("DELETE", re.compile(r"^/api/notes/([\w\-]{8,64})$"), self.note_delete),
            ("GET", re.compile(r"^/api/notes/([\w\-]{8,64})/revisions$"), self.note_rev_list),
            ("POST", re.compile(r"^/api/notes/([\w\-]{8,64})/revisions/(\d+)/restore$"),
             self.note_rev_restore),
            ("POST", re.compile(r"^/api/notes/att/([\w\-]{8,64})/fetch$"), self.note_att_fetch),
            ("PUT", re.compile(r"^/api/notes/att/([\w\-]{8,64})$"), self.note_att_update),
            ("DELETE", re.compile(r"^/api/notes/att/([\w\-]{8,64})$"), self.note_att_delete),
            ("GET", re.compile(r"^/api/sync/status$"), self.sync_status),
            ("POST", re.compile(r"^/api/sync/push$"), self.sync_push),
            ("POST", re.compile(r"^/api/sync/pull$"), self.sync_pull),
            ("GET", re.compile(r"^/api/sync/progress$"), self.sync_progress),
            ("POST", re.compile(r"^/api/sync/discover$"), self.sync_discover),
            ("POST", re.compile(r"^/api/sync/clean-cloud$"), self.sync_clean_cloud),
            ("POST", re.compile(r"^/api/login$"), self.login),
        ]
        self.hotkey_listeners = []  # 桌面模式注入：功能热键，保存设置后热重载
        self.hotkey_listener = None  # 兼容旧注入方式
        self.clipboard_hotkey_listener = None
        self.todo_hotkey_listener = None
        self.restart_callback = None  # 桌面模式注入，支持自动重启
        self.app_exit_callback = None  # 桌面模式注入，升级时优雅退出
        self._update_state = {"status": "idle", "percent": 0,
                              "downloaded": 0, "total": 0, "error": "", "path": ""}
        # 上一次 /api/update/check 从清单里读到的下载地址与校验和：
        # 下载只认这两个值，客户端传什么都不作数（防被指到别处的 exe）
        self._update_target = {"url": "", "sha256": ""}

    def handle(self, method: str, path: str, query: dict, body: dict):
        for m, pattern, fn in self.routes:
            if m != method:
                continue
            match = pattern.match(path)
            if match:
                return fn(match, query, body or {})
        raise ApiError(404, "接口不存在")

    # ---------- 参数规范化 ----------

    def _normalize(self, payload: dict) -> dict:
        mtype = payload.get("type")
        if mtype not in MONITOR_TYPES:
            raise ApiError(400, f"监控类型必须是 {'/'.join(MONITOR_TYPES)}")
        target = str(payload.get("target") or "").strip()
        if not target:
            raise ApiError(400, "监控目标不能为空")
        if mtype == "http":
            if "://" not in target:
                target = "http://" + target
        elif mtype == "tcp":
            try:
                split_host_port(target)
            except ValueError as e:
                raise ApiError(400, f"TCP 目标格式应为 主机:端口（{e}）")

        cfg_in = payload.get("config") or {}
        cfg = {
            "interval": _clamp_int(cfg_in.get("interval", 60), 5, 86400, 60),
            "retries": _clamp_int(cfg_in.get("retries", 2), 1, 10, 2),
            "timeout": _clamp(cfg_in.get("timeout", 10), 1, 300, 10),
        }
        if mtype in ("http", "tcp"):
            cfg["degraded_ms"] = _clamp(cfg_in.get("degraded_ms", 1500), 0, 600000, 1500)
        if mtype == "http":
            method = str(cfg_in.get("method") or "GET").upper()
            if method not in HTTP_METHODS:
                raise ApiError(400, f"请求方法必须是 {'/'.join(HTTP_METHODS)}")
            cfg.update(
                method=method,
                expected=str(cfg_in.get("expected") or "200-299").strip() or "200-299",
                keyword=str(cfg_in.get("keyword") or "").strip(),
                invert_keyword=bool(cfg_in.get("invert_keyword", False)),
                follow_redirects=bool(cfg_in.get("follow_redirects", True)),
                ignore_tls=bool(cfg_in.get("ignore_tls", False)),
                headers=parse_headers(cfg_in.get("headers")),
                body=str(cfg_in.get("body") or ""),
            )
        return {
            "name": str(payload.get("name") or "").strip() or target,
            "type": mtype,
            "target": target,
            "config": cfg,
            "notify": bool(payload.get("notify", True)),
        }

    # ---------- 监控 CRUD ----------

    def list_monitors(self, match, query, body):
        return 200, {"monitors": self.storage.list_monitors()}

    def create_monitor(self, match, query, body):
        data = self._normalize(body)
        mid = self.storage.add_monitor(
            data["name"], data["type"], data["target"], data["config"], notify=data["notify"])
        self.scheduler.refresh_soon()
        return 200, {"monitor": self.storage.get_monitor(mid)}

    def update_monitor(self, match, query, body):
        mid = int(match.group(1))
        if not self.storage.get_monitor(mid):
            raise ApiError(404, "监控不存在")
        data = self._normalize(body)
        self.storage.update_monitor(mid, **data)
        self.scheduler.refresh_soon()
        return 200, {"monitor": self.storage.get_monitor(mid)}

    def delete_monitor(self, match, query, body):
        mid = int(match.group(1))
        if not self.storage.get_monitor(mid):
            raise ApiError(404, "监控不存在")
        self.storage.delete_monitor(mid)
        self.scheduler.refresh_soon()
        return 200, {"ok": True}

    def pause_monitor(self, match, query, body):
        mid = int(match.group(1))
        if not self.storage.get_monitor(mid):
            raise ApiError(404, "监控不存在")
        self.storage.update_monitor(mid, active=False)
        self.scheduler.refresh_soon()
        return 200, {"ok": True}

    def resume_monitor(self, match, query, body):
        mid = int(match.group(1))
        if not self.storage.get_monitor(mid):
            raise ApiError(404, "监控不存在")
        self.storage.update_monitor(mid, active=True)
        self.scheduler.refresh_soon()
        return 200, {"ok": True}

    def force_check(self, match, query, body):
        mid = int(match.group(1))
        started = self.scheduler.force_check(mid)
        return 200, {"started": started}

    # ---------- 仪表盘 ----------

    def overview(self, match, query, body):
        t = now_ms()
        monitors = self.storage.list_monitors()
        up24 = self.storage.uptime_map(t - 86_400_000)
        up7 = self.storage.uptime_map(t - 7 * 86_400_000)
        up30 = self.storage.uptime_map(t - 30 * 86_400_000)
        sparks = self.storage.recent_beats_all(30)
        out = []
        down_count = degraded_count = active_count = 0
        for m in monitors:
            st = self.scheduler.get_state(m["id"])
            if m["active"]:
                active_count += 1
                if st["state"] == "down":
                    down_count += 1
                elif st["state"] == "degraded":
                    degraded_count += 1
            out.append({
                **m,
                "state": st["state"],
                "latency": st["latency"],
                "last_check": st["last_check"],
                "message": st["message"],
                "uptime": {"24h": up24.get(m["id"]), "7d": up7.get(m["id"]), "30d": up30.get(m["id"])},
                "spark": [{"t": b["time"], "s": b["status"], "l": b["latency"]}
                          for b in sparks.get(m["id"], [])],
            })
        overall = "down" if down_count else ("degraded" if degraded_count else "up")
        return 200, {
            "monitors": out,
            "incidents": self.storage.incidents(limit=15),
            "overall": overall,
            "down_count": down_count,
            "degraded_count": degraded_count,
            "active_count": active_count,
        }

    def seed(self, match, query, body):
        samples = [
            {"name": "日迹 服务自身 (TCP)", "type": "tcp", "notify": True,
             "target": f"127.0.0.1:{self.self_port or 8686}", "config": {"interval": 30}},
            {"name": "百度首页", "type": "http", "notify": True,
             "target": "https://www.baidu.com", "config": {"interval": 60}},
            {"name": "示例：一定会失败的监控", "type": "http", "notify": True,
             "target": "http://127.0.0.1:9/", "config": {"interval": 30, "timeout": 3, "retries": 2}},
        ]
        n = 0
        for s in samples:
            d = self._normalize(s)
            self.storage.add_monitor(
                d["name"], d["type"], d["target"], d["config"], notify=d["notify"])
            n += 1
        self.scheduler.refresh_soon()
        return 200, {"added": n}

    # ---------- 心跳 / 事件 ----------

    def heartbeats(self, match, query, body):
        mid = int(match.group(1))
        if not self.storage.get_monitor(mid):
            raise ApiError(404, "监控不存在")
        range_key = (query.get("range") or ["24h"])[0]
        span = RANGES.get(range_key, RANGES["24h"])
        rows = self.storage.get_heartbeats(mid, since=now_ms() - span)
        return 200, {"range": range_key, "points": self._downsample(rows, 300)}

    @staticmethod
    def _downsample(rows: list, buckets: int) -> list:
        """点数过多时按时间分桶：延迟取桶内均值（只统计成功探测），状态取最坏。"""
        if len(rows) <= buckets:
            return [{"t": r["time"], "l": r["latency"], "s": r["status"], "msg": r["msg"]} for r in rows]
        t0, t1 = rows[0]["time"], rows[-1]["time"]
        width = max(1.0, (t1 - t0) / buckets)
        acc = {}
        order = []
        for r in rows:
            idx = int((r["time"] - t0) / width)
            if idx not in acc:
                # 用首行状态起种：写死成 2（degraded）会让整桶都是 up 的区间显示成"缓慢"
                acc[idx] = {"t": t0 + idx * width, "sum": 0.0, "n": 0,
                            "worst": r["status"], "msg": r["msg"]}
                order.append(idx)
            a = acc[idx]
            if r["status"] != 0:
                a["sum"] += r["latency"]
                a["n"] += 1
            if _SEVERITY.get(r["status"], 2) < _SEVERITY.get(a["worst"], 2):
                a["worst"] = r["status"]
                a["msg"] = r["msg"]
        return [{"t": acc[i]["t"],
                 "l": round(acc[i]["sum"] / acc[i]["n"], 1) if acc[i]["n"] else 0,
                 "s": acc[i]["worst"], "msg": acc[i]["msg"]} for i in sorted(order)]

    def beats(self, match, query, body):
        mid = int(match.group(1))
        if not self.storage.get_monitor(mid):
            raise ApiError(404, "监控不存在")
        n = _clamp_int((query.get("limit") or [100])[0], 1, 200, 100)
        return 200, {"beats": self.storage.recent_beats(mid, n)}

    def incidents(self, match, query, body):
        limit = _clamp_int((query.get("limit") or [50])[0], 1, 200, 50)
        mid = query.get("monitor_id", [None])[0]
        return 200, {"incidents": self.storage.incidents(
            monitor_id=int(mid) if mid else None, limit=limit)}

    def notices(self, match, query, body):
        """顶栏「系统通知」面板：监控事件 + 日报周报 + 待办提醒/逾期。"""
        return 200, {
            "incidents": self.storage.incidents(limit=5),
            "reports": [{"kind": r["kind"], "period": r["period"],
                         "created_at": r["created_at"]}
                        for r in self.storage.list_reports(limit=3)],
            "todos": self.storage.todo_notice_items(limit=6),
        }

    def notices_timeline(self, match, query, body):
        limit = _clamp_int((query.get("limit") or [40])[0], 1, 100, 40)
        return 200, {"items": self.storage.notice_timeline(limit=limit)}

    def _range_bounds(self, query) -> tuple:
        import datetime as _dt
        rng = str((query.get("range") or ["week"])[0]).lower()
        today = _dt.date.today()
        if rng == "month":
            start = today.replace(day=1)
            end = _dt.date(start.year + (start.month == 12),
                           1 if start.month == 12 else start.month + 1, 1)
        elif rng == "day":
            start, end = today, today + _dt.timedelta(days=1)
        elif rng == "custom":
            try:
                start = _dt.date.fromisoformat(str((query.get("start") or [""])[0]))
                end = _dt.date.fromisoformat(str((query.get("end") or [""])[0])) + \
                    _dt.timedelta(days=1)
            except ValueError:
                raise ApiError(400, "start/end 需为 YYYY-MM-DD")
        else:  # week：本周一到今天
            start = today - _dt.timedelta(days=today.weekday())
            end = today + _dt.timedelta(days=1)
        s_ms = int(_dt.datetime.combine(start, _dt.time.min).timestamp() * 1000)
        e_ms = int(_dt.datetime.combine(end, _dt.time.min).timestamp() * 1000)
        s_day = start.strftime("%Y-%m-%d")
        e_day = (end - _dt.timedelta(days=1)).strftime("%Y-%m-%d")
        return rng, s_ms, e_ms, s_day, e_day

    def stats(self, match, query, body):
        """周/月回顾统计 + 按天序列，驱动首页回顾卡。"""
        rng, s_ms, e_ms, s_day, e_day = self._range_bounds(query)
        summary = self.storage.stats_summary(s_ms, e_ms)
        series = self.storage.stats_series(s_day, e_day)
        todos = self.storage.completed_todos_between(s_ms, e_ms, limit=20)
        return 200, {
            "range": rng,
            "start_day": s_day,
            "end_day": e_day,
            "summary": summary,
            "series": series,
            "completed_todos": [
                {"id": t["id"], "title": t["title"], "notes": t["notes"],
                 "tags": t["tags"], "completed_at": t["completed_at"]}
                for t in todos
            ],
        }

    def _export_text(self, fmt):
        """导出内容 -> (正文, 扩展名, content_type)。json 为完整数据，md 为人读摘要。"""
        f = str(fmt or "json").lower()
        if f == "md":
            return self.storage.export_markdown(), "md", "text/markdown; charset=utf-8"
        if f != "json":
            raise ApiError(400, "format 仅支持 json 或 md")
        return (json.dumps(self.storage.export_bundle(), ensure_ascii=False, indent=2),
                "json", "application/json; charset=utf-8")

    def export_data(self, match, query, body):
        """导出本机数据：json（完整）或 md（人可读摘要）。"""
        text, ext, ctype = self._export_text((query.get("format") or ["json"])[0])
        return 200, {"format": ext, "filename": f"daymark-export.{ext}",
                     "content": text, "content_type": ctype}

    def export_save(self, match, query, body):
        """把导出文件写进用户选定的文件夹（桌面端原生选目录后调用）。

        文件名由服务端生成（daymark-export-<日期>.<ext>），不接受客户端传入
        文件名，避免越权写任意路径。
        """
        text, ext, _ = self._export_text(body.get("format"))
        target = str(body.get("target_dir") or "").strip().strip('"')
        if not target or not os.path.isdir(target):
            raise ApiError(400, "目标文件夹不存在，请重新选择")
        path = os.path.join(target, f"daymark-export-{datetime.date.today().isoformat()}.{ext}")
        try:
            with open(path, "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
        except OSError as e:
            raise ApiError(500, f"写入失败：{e.strerror or e}") from e
        return 200, {"ok": True, "path": path,
                     "bytes": len(text.encode("utf-8"))}

    # ---------- 测试 ----------

    def test_check(self, match, query, body):
        data = self._normalize(body)
        result = self.scheduler.dry_check(data["type"], data["target"], data["config"])
        return 200, result.to_dict()

    # ---------- 设置 ----------

    def get_settings(self, match, query, body):
        from . import reports as reports_mod
        from . import devlog as devlog_mod
        notify = json.loads(json.dumps(self.notifier.settings()))  # 深拷贝
        mail = notify.get("email") or {}
        if mail.get("password"):
            mail["has_password"] = True
            mail["password"] = ""
        report = dict(reports_mod.report_settings(self.storage) or {})
        if "hotkey_enabled" not in report:
            report["hotkey_enabled"] = True
        report.setdefault("hotkey", "ctrl+alt+d")
        llm = dict(report.get("llm") or {})
        if llm.get("api_key"):
            llm["has_key"] = True
            llm["api_key"] = ""
        # 前端表单默认值（未存过设置的字段给稳定初值）
        llm.setdefault("temperature", 0.3)
        llm.setdefault("max_tokens", 4096)
        llm.setdefault("timeout_sec", 30)
        llm.setdefault("segmented", False)
        llm.setdefault("persona_role", "")
        llm.setdefault("persona_audience", "")
        llm.setdefault("persona_style", "")
        llm.setdefault("system_extra", "")
        llm.setdefault("examples", "")
        from . import autostart
        clip_cfg = self.storage.get_setting("clipboard", {}) or {}
        todo_cfg = self.storage.get_setting("todo", {}) or {}
        app_cfg = self.storage.get_setting("app", {}) or {}
        profile = dict(self.storage.get_setting("profile", {}) or {})
        profile["avatar_url"] = self._avatar_url(profile)
        return 200, {
            "notify": notify,
            "retention_days": self.storage.get_setting("retention_days", 30),
            "ui_password_set": bool(self.storage.get_setting("ui_password_hash")),
            "report": {**report, "llm": llm},
            "profile": profile,
            "autostart": {"enabled": autostart.is_enabled(),
                          "supported": autostart.supported()},
            "clipboard": {
                "enabled": bool(clip_cfg.get("enabled", True)),
                "hotkey_enabled": bool(clip_cfg.get("hotkey_enabled", True)),
                "hotkey": str(clip_cfg.get("hotkey") or "ctrl+alt+v"),
                "keep_days": int(clip_cfg.get("keep_days", 7) or 7),
            },
            "todo": {
                "hotkey_enabled": bool(todo_cfg.get("hotkey_enabled", True)),
                "hotkey": str(todo_cfg.get("hotkey") or "ctrl+alt+t"),
            },
            "devlog": {
                **devlog_mod.settings(self.storage),
                "default_prompt": devlog_mod.DEFAULT_PROMPT,
                "hard_rule": devlog_mod.HARD_RULE,
                "placeholders": list(devlog_mod.PLACEHOLDERS),
            },
            "sync": self._sync_settings_masked(),
            "app": {
                "hotkey_enabled": bool(app_cfg.get("hotkey_enabled", True)),
                "hotkey": str(app_cfg.get("hotkey") or "ctrl+alt+h"),
                "palette_hotkey_enabled": bool(app_cfg.get("palette_hotkey_enabled", True)),
                "palette_hotkey": str(app_cfg.get("palette_hotkey") or "ctrl+k"),
            },
            "images": {
                "output_dir": str((self.storage.get_setting("images", {}) or {}).get("output_dir") or ""),
            },
        }

    def save_settings(self, match, query, body):
        old = self.notifier.settings()
        new = dict(old)
        n = body.get("notify") or {}
        if "toast" in n:
            new["toast"] = bool(n["toast"])
        if "desktop_popup" in n:
            new["desktop_popup"] = bool(n["desktop_popup"])
        if "webhooks" in n and isinstance(n["webhooks"], list):
            webhooks = []
            for w in n["webhooks"][:10]:
                url = str(w.get("url") or "").strip()
                if not url:
                    continue
                if not url.lower().startswith(("http://", "https://")):
                    # 告警发信会直接 urlopen 这个地址：限死 http/https，
                    # 免得填成 file:// 之类把本机文件读出去
                    raise ApiError(400, f"Webhook 地址必须以 http:// 或 https:// 开头：{url[:60]}")
                webhooks.append({"type": w.get("type") or "generic", "url": url,
                                 "enabled": bool(w.get("enabled", True))})
            new["webhooks"] = webhooks
        if "email" in n and isinstance(n["email"], dict):
            mail = dict(old.get("email") or {})
            mail_in = n["email"]
            for k in ("enabled", "host", "port", "ssl", "user", "from", "to"):
                if k in mail_in:
                    mail[k] = mail_in[k]
            if "password" in mail_in:
                if mail_in["password"] is None:
                    mail.pop("password", None)
                elif str(mail_in["password"]):
                    mail["password"] = str(mail_in["password"])
            new["email"] = mail
        self.storage.set_setting("notify", new)

        if "retention_days" in body:
            self.storage.set_setting(
                "retention_days", _clamp_int(body["retention_days"], 1, 3650, 30))

        if "ui_password" in body:
            if body["ui_password"] is None:
                self.storage.set_setting("ui_password_hash", None)
                self.storage.set_setting("ui_salt", None)
                self.sessions.clear()
            elif str(body["ui_password"]):
                self._set_password(str(body["ui_password"]))

        self._save_report_settings(body.get("report"))
        self._save_clipboard_settings(body.get("clipboard"))
        self._save_todo_settings(body.get("todo"))
        self._save_devlog_settings(body.get("devlog"))
        self._save_app_settings(body.get("app"))
        self._save_sync_settings(body.get("sync"))
        if isinstance(body.get("images"), dict):
            img_cfg = self.storage.get_setting("images", {}) or {}
            if "output_dir" in body["images"]:
                img_cfg["output_dir"] = str(body["images"].get("output_dir") or "").strip()[:500]
            self.storage.set_setting("images", img_cfg)
        if "autostart" in body:
            from . import autostart
            if autostart.supported():
                autostart.set_enabled(bool(body["autostart"]))
        if isinstance(body.get("profile"), dict):
            profile = self.storage.get_setting("profile", {}) or {}
            name = str(body["profile"].get("name") or "").strip()[:30]
            profile["name"] = name
            self.storage.set_setting("profile", profile)
        self._reload_hotkey_listeners()
        return 200, {"ok": True}

    def _save_app_settings(self, a_in):
        """主面板 / 命令面板等应用级热键（存 settings.app）。"""
        if not isinstance(a_in, dict):
            return
        old = self.storage.get_setting("app", {}) or {}
        new = dict(old)
        if "hotkey_enabled" in a_in:
            new["hotkey_enabled"] = bool(a_in["hotkey_enabled"])
        if "hotkey" in a_in:
            from .hotkey import valid_combo
            combo = str(a_in["hotkey"] or "").strip().lower()
            if combo:
                if not valid_combo(combo):
                    raise ApiError(400, f"无效热键：{combo}")
                new["hotkey"] = combo
        if "palette_hotkey_enabled" in a_in:
            new["palette_hotkey_enabled"] = bool(a_in["palette_hotkey_enabled"])
        if "palette_hotkey" in a_in:
            from .hotkey import valid_combo
            combo = str(a_in["palette_hotkey"] or "").strip().lower()
            if combo:
                if not valid_combo(combo):
                    raise ApiError(400, f"无效热键：{combo}")
                # 与主面板热键冲突时拒绝
                main_combo = str(new.get("hotkey") or "ctrl+alt+h").strip().lower()
                if combo == main_combo:
                    raise ApiError(400, "命令面板热键不能与主面板热键相同")
                new["palette_hotkey"] = combo
        self.storage.set_setting("app", new)

    def _reload_hotkey_listeners(self):
        seen = set()
        for listener in list(self.hotkey_listeners or []) + [
            self.hotkey_listener, self.clipboard_hotkey_listener, self.todo_hotkey_listener
        ]:
            if not listener or id(listener) in seen:
                continue
            seen.add(id(listener))
            try:
                listener.reload()
            except Exception:
                traceback.print_exc()

    # ---------- 头像 ----------

    AVATAR_NAMES = ("avatar.png", "avatar.webp", "avatar.jpg", "avatar.jpeg")
    AVATAR_LARGE_SRC = 200 * 1024
    AVATAR_LARGE_PNG = 60 * 1024
    AVATAR_WEBP_Q = 82

    def _avatar_dir(self) -> str:
        base = os.path.dirname(os.path.abspath(self.storage.path))
        if base == ":memory:" or not base:
            base = os.path.join(os.path.expanduser("~"), ".daymark")
        path = os.path.join(base, "avatars")
        os.makedirs(path, exist_ok=True)
        return path

    def avatar_file_path(self, profile: dict = None) -> str:
        if profile is None:
            profile = self.storage.get_setting("profile", {}) or {}
        name = str(profile.get("avatar") or "avatar.png")
        if name not in self.AVATAR_NAMES:
            name = "avatar.png"
        return os.path.join(self._avatar_dir(), name)

    def _avatar_url(self, profile: dict) -> str:
        profile = profile or {}
        if not profile.get("avatar"):
            return ""
        rev = profile.get("avatar_rev") or 0
        return f"/api/profile/avatar.png?v={rev}"

    @classmethod
    def _process_avatar_bytes(cls, data: bytes) -> tuple:
        import io
        try:
            from PIL import Image
        except ImportError:
            return data, "png"
        try:
            im = Image.open(io.BytesIO(data))
            im = im.convert("RGBA")
            side = min(im.size)
            left = (im.width - side) // 2
            top = (im.height - side) // 2
            im = im.crop((left, top, left + side, top + side))
            im = im.resize((256, 256), Image.LANCZOS)
            png_buf = io.BytesIO()
            im.save(png_buf, format="PNG")
            png_data = png_buf.getvalue()
            need_webp = (
                len(data) > cls.AVATAR_LARGE_SRC
                or len(png_data) > cls.AVATAR_LARGE_PNG
            )
            if need_webp:
                try:
                    if im.mode == "RGBA":
                        flat = Image.new("RGB", im.size, (255, 255, 255))
                        flat.paste(im, mask=im.split()[-1])
                        save_im = flat
                    else:
                        save_im = im.convert("RGB")
                    webp_buf = io.BytesIO()
                    save_im.save(webp_buf, format="WEBP",
                                 quality=cls.AVATAR_WEBP_Q, method=6)
                    webp_data = webp_buf.getvalue()
                    if webp_data and len(webp_data) < len(png_data):
                        return webp_data, "webp"
                except Exception:
                    pass
            return png_data, "png"
        except Exception:
            return data, "png"

    def _decode_avatar_image(self, raw: str) -> tuple:
        import base64
        s = (raw or "").strip()
        if not s:
            raise ApiError(400, "请选择头像图片")
        if "," in s and s.lower().startswith("data:"):
            s = s.split(",", 1)[1]
        s = "".join(s.split())
        try:
            data = base64.b64decode(s, validate=False)
        except Exception:
            raise ApiError(400, "图片数据不是合法的 Base64")
        if len(data) < 8:
            raise ApiError(400, "图片数据无效")
        if len(data) > 20_000_000:
            raise ApiError(400, "图片过大，请选择 20MB 以内的图片")
        if data[:8] == b"\x89PNG\r\n\x1a\n":
            pass
        elif data[:3] == b"\xff\xd8\xff":
            pass
        elif data[:4] == b"RIFF" and data[8:12] == b"WEBP":
            pass
        elif data[:6] in (b"GIF87a", b"GIF89a"):
            pass
        else:
            raise ApiError(400, "仅支持 PNG / JPEG / WebP / GIF 头像")
        return self._process_avatar_bytes(data)

    def _clear_avatar_files(self):
        for name in self.AVATAR_NAMES:
            try:
                os.remove(os.path.join(self._avatar_dir(), name))
            except OSError:
                pass

    def images_process(self, match, query, body):
        """批量图片处理：缩放/转格式/压缩/去 EXIF/水印 → ZIP 或另存目录。"""
        from . import image_tools
        body = dict(body or {})
        if str(body.get("delivery") or "") == "folder":
            t = str(body.get("target_dir") or "").strip().strip('"')
            if not t:
                # 留空 → 默认 <data_dir>/images
                body["target_dir"] = self.images_default_output_dir()
            elif not os.path.isdir(t) and self._path_under_data_dir(t):
                # 数据目录下尚不存在的子目录（如 images/）自动创建
                try:
                    os.makedirs(t, exist_ok=True)
                except OSError:
                    pass
        try:
            return 200, image_tools.run(body)
        except image_tools.ImageToolsError as e:
            raise ApiError(e.status, e.message) from e

    def images_data_base_dir(self) -> str:
        path = getattr(self.storage, "path", "") or ""
        sp = str(path)
        if sp == ":memory:" or sp.endswith(os.sep + ":memory:") or sp.endswith("/:memory:"):
            return os.path.join(os.path.expanduser("~"), ".daymark")
        return os.path.dirname(os.path.abspath(path)) or os.path.join(
            os.path.expanduser("~"), ".daymark")

    def _path_under_data_dir(self, target: str) -> bool:
        base = os.path.abspath(self.images_data_base_dir())
        path = os.path.abspath(target)
        try:
            rel = os.path.relpath(path, base)
        except ValueError:
            return False
        return rel != "." and not rel.startswith("..") and not os.path.isabs(rel)

    def images_default_output_dir(self) -> str:
        """图片另存默认目录：<data_dir>/images（与 clipboard/notes 同级）。"""
        out = os.path.join(self.images_data_base_dir(), "images")
        os.makedirs(out, exist_ok=True)
        return out

    def upload_avatar(self, match, query, body):
        data, ext = self._decode_avatar_image(body.get("image") or body.get("data") or "")
        self._clear_avatar_files()
        filename = f"avatar.{ext}"
        path = os.path.join(self._avatar_dir(), filename)
        with open(path, "wb") as f:
            f.write(data)
        profile = self.storage.get_setting("profile", {}) or {}
        profile["avatar"] = filename
        profile["avatar_rev"] = now_ms()
        profile["avatar_bytes"] = len(data)
        self.storage.set_setting("profile", profile)
        profile["avatar_url"] = self._avatar_url(profile)
        return 200, {"ok": True, "format": ext, "bytes": len(data), "profile": profile}

    def delete_avatar(self, match, query, body):
        profile = self.storage.get_setting("profile", {}) or {}
        profile.pop("avatar", None)
        profile.pop("avatar_rev", None)
        profile.pop("avatar_bytes", None)
        self.storage.set_setting("profile", profile)
        self._clear_avatar_files()
        profile["avatar_url"] = ""
        return 200, {"ok": True, "profile": profile}

    def _save_report_settings(self, r_in):
        from . import reports as reports_mod
        if not isinstance(r_in, dict):
            return
        old = reports_mod.report_settings(self.storage)
        new = dict(old)
        for k in ("hotkey_enabled", "email_enabled"):
            if k in r_in:
                new[k] = bool(r_in[k])
        if "hotkey" in r_in:
            from .hotkey import valid_combo
            combo = str(r_in["hotkey"] or "").strip().lower()
            if not combo:
                combo = "ctrl+alt+d"
            if not valid_combo(combo):
                raise ApiError(400, "热键格式无效（组合键 / F1-F24 单键 / 双击修饰键如 double-ctrl）")
            new["hotkey"] = combo
        for k in ("daily_time", "weekly_time"):
            if k in r_in:
                v = str(r_in[k] or "").strip()
                if not re.fullmatch(r"\d{1,2}:\d{2}", v):
                    raise ApiError(400, f"{k} 格式应为 HH:MM")
                new[k] = v
        if "weekly_day" in r_in:
            new["weekly_day"] = _clamp_int(r_in["weekly_day"], 0, 6, 5)
        if "weekly_template" in r_in:
            if r_in["weekly_template"] is None:
                new["weekly_template"] = ""
            else:
                new["weekly_template"] = str(r_in["weekly_template"])[:8000]
        if "llm" in r_in and isinstance(r_in["llm"], dict):
            llm = dict(old.get("llm") or {})
            llm_in = r_in["llm"]
            for k in ("enabled", "base_url", "model"):
                if k in llm_in:
                    llm[k] = llm_in[k]
            # 画像 / 可调参数：空串表示清除该字段
            for k in ("persona_role", "persona_audience", "persona_style",
                      "system_extra", "examples"):
                if k in llm_in:
                    if llm_in[k] is None:
                        llm.pop(k, None)
                    else:
                        llm[k] = str(llm_in[k]).strip()[:8000]
            if "temperature" in llm_in and llm_in["temperature"] is not None:
                llm["temperature"] = _clamp(llm_in["temperature"], 0.0, 1.5, 0.3)
            if "max_tokens" in llm_in and llm_in["max_tokens"] is not None:
                llm["max_tokens"] = _clamp_int(llm_in["max_tokens"], 256, 16000, 4096)
            if "timeout_sec" in llm_in and llm_in["timeout_sec"] is not None:
                llm["timeout_sec"] = _clamp_int(llm_in["timeout_sec"], 5, 120, 30)
            if "segmented" in llm_in:
                llm["segmented"] = bool(llm_in["segmented"])
            if "provider" in llm_in:
                new_provider = str(llm_in["provider"] or "custom").strip()
                if new_provider not in reports_mod.LLM_PROVIDERS:
                    raise ApiError(400, "不支持的模型厂商")
                llm["provider"] = new_provider
            if "api_key" in llm_in:  # 空串/None = 保持不变或清除，同密码掩码约定
                if llm_in["api_key"] is None:
                    llm.pop("api_key", None)
                elif str(llm_in["api_key"]):
                    llm["api_key"] = str(llm_in["api_key"])
            new["llm"] = llm
        self.storage.set_setting("report", new)

    def _save_clipboard_settings(self, c_in):
        """剪贴板历史设置：开关 / 热键 / 保留天数。"""
        if not isinstance(c_in, dict):
            return
        old = self.storage.get_setting("clipboard", {}) or {}
        new = dict(old)
        for k in ("enabled", "hotkey_enabled"):
            if k in c_in:
                new[k] = bool(c_in[k])
        if "hotkey" in c_in:
            from .hotkey import valid_combo
            combo = str(c_in["hotkey"] or "").strip().lower()
            if not combo:
                combo = "ctrl+alt+v"
            if not valid_combo(combo):
                raise ApiError(400, "热键格式无效（组合键 / F1-F24 单键 / 双击修饰键如 double-ctrl）")
            new["hotkey"] = combo
        if "keep_days" in c_in:
            new["keep_days"] = _clamp_int(c_in["keep_days"], 1, 90, 7)
        self.storage.set_setting("clipboard", new)

    def _save_todo_settings(self, t_in):
        """待办设置：热键开关 / 组合。"""
        if not isinstance(t_in, dict):
            return
        old = self.storage.get_setting("todo", {}) or {}
        new = dict(old)
        if "hotkey_enabled" in t_in:
            new["hotkey_enabled"] = bool(t_in["hotkey_enabled"])
        if "hotkey" in t_in:
            from .hotkey import valid_combo
            combo = str(t_in["hotkey"] or "").strip().lower()
            if not combo:
                combo = "ctrl+alt+t"
            if not valid_combo(combo):
                raise ApiError(400, "热键格式无效（组合键 / F1-F24 单键 / 双击修饰键如 double-ctrl）")
            new["hotkey"] = combo
        self.storage.set_setting("todo", new)

    def _save_devlog_settings(self, d_in):
        """开发日志设置：提醒开关 / 提醒时刻（HH:mm:ss）/ 是否自动生成草稿。"""
        from . import devlog as devlog_mod
        patch = devlog_mod.normalize_settings(d_in)
        if not patch:
            return
        new = {**devlog_mod.settings(self.storage), **patch}
        self.storage.set_setting("devlog", new)

    # ---------- 通知测试 / 登录 ----------

    def notify_test(self, match, query, body):
        mon = {"id": 0, "name": "日迹 测试通知", "type": "http", "target": "-",
               "config": {}, "notify": True, "active": True}
        results = self.notifier.dispatch(mon, "test", "这是一条测试通知。收到它说明该渠道配置正确。", None)
        return 200, {"results": results}

    # ---------- 日报 / 周报 ----------

    @staticmethod
    def _day_of(query, body=None, key="day") -> str:
        v = (query.get(key) or [""])[0] if query else (body or {}).get(key)
        v = str(v or "").strip()
        if v and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
            raise ApiError(400, f"{key} 格式应为 YYYY-MM-DD")
        return v or datetime.date.today().strftime("%Y-%m-%d")

    def report_entries(self, match, query, body):
        import datetime as _dt
        q = (query.get("q") or [""])[0]
        day = (query.get("day") or [""])[0] or None
        start_day = (query.get("start_day") or [""])[0] or None
        end_day = (query.get("end_day") or [""])[0] or None
        source = (query.get("source") or [""])[0] or None
        project_id = (query.get("project_id") or [""])[0] or None
        author = (query.get("author") or [""])[0] or None
        for name, v in (("day", day), ("start_day", start_day), ("end_day", end_day)):
            if v and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
                raise ApiError(400, f"{name} 格式应为 YYYY-MM-DD")
        page = _clamp_int((query.get("page") or [1])[0], 1, 10000, 1)
        page_size = _clamp_int((query.get("page_size") or [20])[0], 1, 200, 20)
        filt = dict(day=day, start_day=start_day, end_day=end_day, source=source,
                    project_id=int(project_id) if project_id else None,
                    q=q or None, author=author)
        total = self.storage.count_report_entries(**filt)
        rows = self.storage.report_entries(
            order=(query.get("order") or ["desc"])[0],
            limit=page_size, offset=(page - 1) * page_size, **filt)
        return 200, {"entries": rows, "total": total, "page": page, "page_size": page_size,
                     "today": _dt.date.today().strftime("%Y-%m-%d")}

    def report_authors(self, match, query, body):
        """Git 上传人（作者）列表，供筛选下拉。

        可选 path：合并该本地仓库的提交作者（添加项目时首次同步前也能选到人）。
        """
        authors = self.storage.list_git_authors()
        path = (query.get("path") or [""])[0].strip().strip('"')
        if path:
            from .reports import list_repo_authors
            repo_authors = list_repo_authors(path)
            by_name = {a["author"]: dict(a) for a in authors}
            for ra in repo_authors:
                if ra["author"] in by_name:
                    by_name[ra["author"]]["from_repo"] = True
                else:
                    by_name[ra["author"]] = ra
            authors = sorted(
                by_name.values(),
                key=lambda x: (-int(x.get("n") or 0), x["author"]))
        return 200, {"authors": authors}

    def report_add_entry(self, match, query, body):
        content = str(body.get("content") or "").strip()
        if not content:
            raise ApiError(400, "内容不能为空")
        day = self._day_of(None, body)
        pid = body.get("project_id")
        if pid is not None:
            try:
                pid = int(pid)
            except (TypeError, ValueError):
                raise ApiError(400, "project_id 无效")
            if not self.storage.get_report_project(pid):
                raise ApiError(404, "项目不存在")
        eid = self.storage.add_report_entry(
            day=day, content=content[:2000], source="manual",
            project_id=pid,
            title=str(body.get("title") or "").strip()[:100],
            tags=",".join(t.strip() for t in (body.get("tags") or []) if str(t).strip())[:200])
        return 200, {"entry": self.storage.get_report_entry(eid)}

    def report_update_entry(self, match, query, body):
        eid = int(match.group(1))
        if not self.storage.get_report_entry(eid):
            raise ApiError(404, "条目不存在")
        fields = {}
        if "content" in body:
            content = str(body["content"] or "").strip()
            if not content:
                raise ApiError(400, "内容不能为空")
            fields["content"] = content[:2000]
        if "title" in body:
            fields["title"] = str(body["title"] or "").strip()[:100]
        if "tags" in body:
            fields["tags"] = ",".join(t.strip() for t in (body["tags"] or []) if str(t).strip())[:200]
        if "day" in body:
            day = str(body["day"] or "").strip()
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
                raise ApiError(400, "day 格式应为 YYYY-MM-DD")
            fields["day"] = day
        self.storage.update_report_entry(eid, **fields)
        return 200, {"entry": self.storage.get_report_entry(eid)}

    def report_del_entry(self, match, query, body):
        self.storage.delete_report_entry(int(match.group(1)))
        return 200, {"ok": True}

    def report_projects(self, match, query, body):
        projects = self.storage.list_report_projects()
        today = datetime.date.today().strftime("%Y-%m-%d")
        counts = {}
        for e in self.storage.report_entries(day=today):
            if e["source"] == "git" and e["project_id"]:
                counts[e["project_id"]] = counts.get(e["project_id"], 0) + 1
        return 200, {"projects": projects, "today_commits": counts}

    def report_add_project(self, match, query, body):
        path = str(body.get("path") or "").strip().strip('"')
        if not path:
            raise ApiError(400, "仓库路径不能为空")
        if not os.path.isdir(path):
            raise ApiError(400, f"目录不存在：{path}")
        if not os.path.exists(os.path.join(path, ".git")):
            raise ApiError(400, "该目录不是 git 仓库（未找到 .git）")
        name = str(body.get("name") or "").strip() or os.path.basename(path) or path
        from .storage import normalize_author_filter
        author_filter = normalize_author_filter(body.get("author_filter"))
        pid = self.storage.add_report_project(
            name, path, active=bool(body.get("active", True)),
            author_filter=author_filter)
        return 200, {"project": self.storage.get_report_project(pid)}

    def report_update_project(self, match, query, body):
        pid = int(match.group(1))
        if not self.storage.get_report_project(pid):
            raise ApiError(404, "项目不存在")
        fields = {}
        if "name" in body:
            fields["name"] = str(body["name"] or "").strip() or None
        if "path" in body:
            fields["path"] = str(body["path"] or "").strip().strip('"')
        if "active" in body:
            fields["active"] = bool(body["active"])
        if "author_filter" in body:
            from .storage import normalize_author_filter
            fields["author_filter"] = normalize_author_filter(body.get("author_filter"))
        if fields.get("name") is None and "name" in fields:
            fields.pop("name")
        self.storage.update_report_project(pid, **fields)
        return 200, {"project": self.storage.get_report_project(pid)}

    def report_del_project(self, match, query, body):
        pid = int(match.group(1))
        delete_entries = bool(body.get("delete_entries")) or             (query.get("delete_entries") or ["0"])[0] in ("1", "true")
        self.storage.delete_report_project(pid, delete_entries=delete_entries)
        return 200, {"ok": True, "deleted_entries": delete_entries}

    def report_sync_project(self, match, query, body):
        from . import reports as reports_mod
        pid = int(match.group(1))
        project = self.storage.get_report_project(pid)
        if not project:
            raise ApiError(404, "项目不存在")
        added, err = reports_mod.sync_project(self.storage, project)
        return 200, {"added": added, "error": err,
                     "project": self.storage.get_report_project(pid)}

    def report_list(self, match, query, body):
        kind = (query.get("kind") or [None])[0]
        if kind not in (None, "daily", "weekly"):
            raise ApiError(400, "kind 必须是 daily/weekly")
        limit = _clamp_int((query.get("limit") or [50])[0], 1, 200, 50)
        q = (query.get("q") or [""])[0].strip() or None
        rows = [{"kind": r["kind"], "period": r["period"], "created_at": r["created_at"],
                 "excerpt": (r["content_md"] or "")[:220]}
                for r in self.storage.list_reports(kind=kind, limit=limit, q=q)]
        return 200, {"reports": rows}

    def report_view(self, match, query, body):
        from . import reports as reports_mod
        kind = (query.get("kind") or ["daily"])[0]
        if kind not in ("daily", "weekly"):
            raise ApiError(400, "kind 必须是 daily/weekly")
        period = self._day_of(query, key="period")
        saved = self.storage.get_report(kind, period)
        if saved:
            return 200, {"kind": kind, "period": period, "md": saved["content_md"],
                         "exists": True, "source": "saved"}
        md = reports_mod.build_daily(self.storage, period) if kind == "daily" else \
            reports_mod.build_weekly(self.storage, datetime.date.fromisoformat(period))
        return 200, {"kind": kind, "period": period, "md": md,
                     "exists": False, "source": "template"}

    def report_generate(self, match, query, body):
        from . import reports as reports_mod
        kind = str(body.get("kind") or "daily")
        if kind not in ("daily", "weekly"):
            raise ApiError(400, "kind 必须是 daily/weekly")
        period = self._day_of(None, body, key="period")
        use_llm = body.get("use_llm", None)
        if use_llm is not None:
            use_llm = bool(use_llm)
        # preview：先出稿不落库，前端 Diff 确认后再 /api/report/save
        preview = bool(body.get("preview"))
        res = reports_mod.generate(self.storage, kind, period,
                                   save=not preview, use_llm=use_llm)
        return 200, {"kind": kind, "period": period, "preview": preview, **res}

    def report_refine(self, match, query, body):
        """对话式精修：基于当前报告正文 + 指令生成新稿（不自动覆盖存档）。"""
        from . import reports as reports_mod
        kind = str(body.get("kind") or "weekly")
        if kind not in ("daily", "weekly"):
            raise ApiError(400, "kind 必须是 daily/weekly")
        period = self._day_of(None, body, key="period")
        instruction = str(body.get("instruction") or "").strip()
        preset = str(body.get("preset") or "").strip()
        if not instruction and preset in reports_mod.REFINE_PRESETS:
            instruction = reports_mod.REFINE_PRESETS[preset]
        if not instruction:
            raise ApiError(400, "请填写精修要求")
        md = body.get("md")
        if not (md or "").strip():
            saved = self.storage.get_report(kind, period)
            if saved:
                md = saved["content_md"]
            else:
                md = (reports_mod.build_daily(self.storage, period)
                      if kind == "daily"
                      else reports_mod.build_weekly(
                          self.storage, datetime.date.fromisoformat(period)))
        history = body.get("history")
        if not isinstance(history, list):
            history = []
        cfg = dict(reports_mod.report_settings(self.storage).get("llm") or {})
        cfg["enabled"] = True
        result, err = reports_mod.llm_refine(str(md), instruction, cfg, history)
        if err and not result:
            return 200, {"ok": False, "error": err, "md": None}
        # 精修允许改章节（如「拆结构」），只拦空稿/严重跑短
        if result and len(result.strip()) < max(40, int(len(str(md).strip()) * 0.2)):
            return 200, {"ok": False, "error": "精修结果过短，可能跑偏，已丢弃",
                         "md": None}
        return 200, {"ok": True, "md": result, "source": "llm",
                     "kind": kind, "period": period}

    def report_save(self, match, query, body):
        """手动保存报告正文（精修稿应用到存档）。"""
        kind = str(body.get("kind") or "daily")
        if kind not in ("daily", "weekly"):
            raise ApiError(400, "kind 必须是 daily/weekly")
        period = self._day_of(None, body, key="period")
        md = str(body.get("md") or "").strip()
        if not md:
            raise ApiError(400, "报告内容不能为空")
        self.storage.save_report(kind, period, md)
        return 200, {"ok": True, "kind": kind, "period": period, "exists": True}

    def report_send(self, match, query, body):
        from . import reports as reports_mod
        kind = str(body.get("kind") or "daily")
        if kind not in ("daily", "weekly"):
            raise ApiError(400, "kind 必须是 daily/weekly")
        period = self._day_of(None, body, key="period")
        rep = self.storage.get_report(kind, period)
        if not rep:  # 未生成过就先生成再发
            reports_mod.generate(self.storage, kind, period)
            rep = self.storage.get_report(kind, period)
        title = "工作日报" if kind == "daily" else "工作周报"
        subject = f"【日迹 {title}】{period}"
        result = self.notifier.send_custom(
            subject, rep["content_md"],
            reports_mod.report_email_html(kind, rep["content_md"]))
        return 200, {"result": result}

    def llm_providers(self, match, query, body):
        from . import reports as reports_mod
        presets = [{"id": k, **v} for k, v in reports_mod.LLM_PROVIDERS.items()]
        return 200, {"providers": presets}

    def llm_test(self, match, query, body):
        """测试模型连通性：body 可带 base_url/model/api_key（留空用已保存配置）。"""
        from . import reports as reports_mod
        saved = reports_mod.report_settings(self.storage).get("llm") or {}
        cfg = {
            "enabled": True,
            "base_url": str(body.get("base_url") or "").strip() or saved.get("base_url", ""),
            "model": str(body.get("model") or "").strip() or saved.get("model", ""),
            "api_key": str(body.get("api_key") or "").strip() or saved.get("api_key", ""),
        }
        if not cfg["base_url"] or not cfg["model"]:
            raise ApiError(400, "请先填写接口地址与模型")
        if not cfg["api_key"]:
            raise ApiError(400, "请先填写 API Key")
        reply, err = reports_mod.llm_test(cfg)
        if err:
            return 200, {"ok": False, "error": err}
        return 200, {"ok": True, "reply": (reply or "").strip()[:200]}

    # ---------- 开发日志 ----------

    DEVLOG_MAX_CHARS = 200_000

    def devlog_get(self, match, query, body):
        import datetime as _dt
        day = self._day_of(query)
        return 200, {"day": day, "entry": self.storage.get_devlog(day),
                     "today": _dt.date.today().strftime("%Y-%m-%d")}

    def devlog_list(self, match, query, body):
        start_day = (query.get("start_day") or [""])[0] or None
        end_day = (query.get("end_day") or [""])[0] or None
        for name, v in (("start_day", start_day), ("end_day", end_day)):
            if v and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
                raise ApiError(400, f"{name} 格式应为 YYYY-MM-DD")
        page = _clamp_int((query.get("page") or [1])[0], 1, 10000, 1)
        page_size = _clamp_int((query.get("page_size") or [20])[0], 1, 200, 20)
        rows = self.storage.list_devlogs(
            start_day=start_day, end_day=end_day,
            q=(query.get("q") or [""])[0] or None,
            has_content=bool((query.get("has_content") or [""])[0] == "1"),
            limit=page_size, offset=(page - 1) * page_size)
        return 200, {"entries": rows, "page": page, "page_size": page_size}

    def devlog_month(self, match, query, body):
        month = (query.get("month") or [""])[0].strip()
        if not re.fullmatch(r"\d{4}-\d{2}", month):
            raise ApiError(400, "month 格式应为 YYYY-MM")
        return 200, {"month": month, "days": self.storage.devlog_month_days(month)}

    def devlog_save(self, match, query, body):
        from . import devlog as devlog_mod
        day = self._day_of(None, body)
        content = body.get("content")
        if content is not None:
            content = str(content)
            if len(content) > self.DEVLOG_MAX_CHARS:
                raise ApiError(400, "日志内容过长，请拆分或精简")
        title = body.get("title")
        if title is not None:
            title = str(title).strip()[:120] or devlog_mod.day_title(day)
        source = body.get("source")
        row = self.storage.save_devlog(
            day, title=title, content=content,
            source=source if source in ("manual", "auto") else None)
        return 200, {"entry": row}

    def devlog_auto(self, match, query, body):
        from . import devlog as devlog_mod
        day = self._day_of(None, body)
        exist = self.storage.get_devlog(day)
        if exist and (exist.get("content") or "").strip() and not body.get("overwrite"):
            raise ApiError(409, "这一天已有日志内容，确认后被自动总结覆盖")
        use_llm = body.get("use_llm")
        # preview：先出稿不落库，前端 Diff 确认后再 POST /api/devlog 保存
        preview = bool(body.get("preview"))
        res = devlog_mod.generate(self.storage, day,
                                  use_llm=None if use_llm is None else bool(use_llm),
                                  save=not preview)
        return 200, {"entry": self.storage.get_devlog(day),
                     "md": res["md"], "template_md": res["template_md"],
                     "source": res["source"], "preview": preview,
                     "title": res["title"], "llm_error": res["llm_error"]}

    def devlog_delete(self, match, query, body):
        if not self.storage.delete_devlog(int(match.group(1))):
            raise ApiError(404, "日志不存在")
        return 200, {"ok": True}

    # ---------- 首页聚合 / 全局搜索 ----------

    def home(self, match, query, body):
        import datetime as _dt
        today = _dt.date.today()
        yest = today - _dt.timedelta(days=1)
        t_s, y_s = today.strftime("%Y-%m-%d"), yest.strftime("%Y-%m-%d")

        manual_today = self.storage.count_report_entries(day=t_s, source="manual")
        git_today = self.storage.count_report_entries(day=t_s, source="git")
        git_yest = self.storage.count_report_entries(day=y_s, source="git")
        manual_yest = self.storage.count_report_entries(day=y_s, source="manual")

        monitors = self.storage.list_monitors()
        up = down = deg = paused = 0
        for m in monitors:
            st = self.scheduler.get_state(m["id"])["state"]
            if not m["active"] or st == "paused":
                paused += 1
            elif st == "down":
                down += 1
            elif st == "degraded":
                deg += 1
            else:
                up += 1

        recent = []
        for e in self.storage.report_entries(order="desc", limit=4):
            if e["source"] == "git":
                # title 字段存的是仓库名，content 才是提交信息
                recent.append({
                    "type": "git",
                    "title": (e["content"] or "Git 提交")[:80],
                    "sub": e.get("project_name") or e["title"] or "Git",
                    "time": e["created_at"],
                    "day": e["day"],
                })
            else:
                recent.append({
                    "type": "entry",
                    "title": e["title"] or e["content"],
                    "sub": "日报随手记",
                    "time": e["created_at"],
                    "day": e["day"],
                })
        for i in self.storage.incidents(limit=3):
            recent.append({
                "type": "incident",
                "title": f"网站监听 - {i.get('monitor_name') or i['monitor_id']}",
                "sub": (i.get("message") or "异常")[:40],
                "time": i["start_time"],
            })
        recent.sort(key=lambda r: r["time"], reverse=True)
        import datetime as _dt
        today = _dt.date.today()
        week_start = today - _dt.timedelta(days=today.weekday())
        w_s = int(_dt.datetime.combine(week_start, _dt.time.min).timestamp() * 1000)
        w_e = int(_dt.datetime.combine(today + _dt.timedelta(days=1),
                                       _dt.time.min).timestamp() * 1000)
        week_stats = self.storage.stats_summary(w_s, w_e)
        return 200, {
            "today": {"manual": manual_today, "git": git_today},
            "yesterday": {"manual": manual_yest, "git": git_yest},
            "monitors": {"up": up, "down": down, "degraded": deg, "paused": paused,
                         "total": len(monitors)},
            "recent": recent[:6],
            "week": {
                "entries": week_stats["entries"],
                "manual": week_stats["manual"],
                "git": week_stats["git"],
                "todos_done": week_stats["todos_done"],
                "incidents": week_stats["incidents"],
                "projects": week_stats["projects"],
                "start_day": week_stats["start_day"],
                "end_day": week_stats["end_day"],
            },
        }

    def search(self, match, query, body):
        q = str((query.get("q") or [""])[0]).strip()
        if not q:
            # 空查询也要回齐所有分组，前端按固定键渲染，少一个就会整块崩
            return 200, {"entries": [], "projects": [], "monitors": [], "ports": [],
                         "todos": [], "clips": [], "devlogs": [], "notes": [],
                         "reports": []}
        entries = self.storage.report_entries(q=q, order="desc", limit=6)
        projects = [p for p in self.storage.list_report_projects()
                    if q.lower() in p["name"].lower() or q.lower() in p["path"].lower()][:5]
        monitors = [m for m in self.storage.list_monitors()
                    if q.lower() in m["name"].lower() or q.lower() in m["target"].lower()][:5]
        ports = self._search_ports(q)
        todos = self.storage.search_todos(q, limit=6)
        clips = self.storage.clipboard_items(q=q, limit=5)
        devlogs = self.storage.list_devlogs(q=q, limit=4)
        notes = self.storage.search_notes(q, limit=5)
        reports = [
            {"kind": r["kind"], "period": r["period"], "created_at": r["created_at"],
             "excerpt": (r["content_md"] or "")[:220]}
            for r in self.storage.list_reports(q=q, limit=5)
        ]
        return 200, {"entries": entries, "projects": projects,
                     "monitors": monitors, "ports": ports,
                     "todos": todos, "clips": clips,
                     "devlogs": devlogs, "notes": notes, "reports": reports}

    @staticmethod
    def _search_ports(q: str) -> list:
        """本机 LISTEN 端口搜索（带缓存，避免每次击键跑 netstat）。"""
        try:
            from .ports import list_listening_ports
        except Exception:
            return []
        s = q.strip().lower()
        if not s:
            return []
        out = []
        try:
            for r in list_listening_ports(force=False):
                hay = " ".join(str(x) for x in (
                    r.get("port"), r.get("addr"), r.get("pid"),
                    r.get("process") or "", r.get("name") or "",
                )).lower()
                if s in hay:
                    out.append({**r, "kind": "port"})
                if len(out) >= 6:
                    break
        except Exception:
            return []
        return out

    def list_ports(self, match, query, body):
        force = str((query.get("force") or ["0"])[0]).lower() in ("1", "true", "yes")
        try:
            from .ports import list_listening_ports
            rows = list_listening_ports(force=force)
        except Exception as e:
            raise ApiError(500, f"扫描端口失败：{e}")
        return 200, {"ports": rows, "count": len(rows)}

    def kill_port(self, match, query, body):
        try:
            pid = int(body.get("pid") or 0)
        except (TypeError, ValueError):
            raise ApiError(400, "缺少有效 pid")
        if pid <= 0:
            raise ApiError(400, "pid 必须为正整数")
        try:
            from .ports import kill_listening_process
            result = kill_listening_process(pid)
        except ValueError as e:
            raise ApiError(400, str(e))
        except Exception as e:
            raise ApiError(500, f"关闭端口失败：{e}")
        return 200, result

    # ---------- 数据目录迁移 / 应用重启 ----------

    def get_data_dir(self, match, query, body):
        from .storage import read_data_dir_marker
        return 200, {
            "data_dir": os.path.dirname(self.storage.path),
            "custom": read_data_dir_marker() or "",
            "can_restart": self.restart_callback is not None,
        }

    def move_data_dir(self, match, query, body):
        """把当前数据完整迁移到新文件夹（在线备份，不中断监控）。"""
        from .storage import write_data_dir_marker
        target = str(body.get("target") or "").strip().strip('"')
        if not target:
            raise ApiError(400, "请选择新的数据文件夹")
        target = os.path.abspath(target)
        src_dir = os.path.dirname(self.storage.path)
        if target == src_dir:
            raise ApiError(400, "新目录与当前目录相同")
        if src_dir.startswith(target):
            raise ApiError(400, "新目录不能是当前数据目录的上级目录")
        try:
            os.makedirs(target, exist_ok=True)
        except OSError as e:
            raise ApiError(400, f"无法创建目标文件夹：{e}")

        dst_db = os.path.join(target, "vigil.db")
        if os.path.exists(dst_db):
            raise ApiError(400, "目标文件夹里已有 vigil.db，请换一个空文件夹")
        try:
            self.storage.backup_to(dst_db)
        except Exception as e:
            try:
                os.remove(dst_db)
            except OSError:
                pass
            raise ApiError(500, f"迁移失败：{e}")

        # 校验新库可读且数据完整
        try:
            check = sqlite3.connect(dst_db)
            n = check.execute("SELECT COUNT(*) FROM monitors").fetchone()[0]
            check.close()
        except Exception as e:
            raise ApiError(500, f"迁移校验失败：{e}")

        # 附件类子目录跟着搬：剪贴板图片 / 头像 / 笔记附件 / 周备份。
        # 老逻辑只迁 DB，剪贴板历史图片会失联；笔记附件落地后这坑更碰不得。
        import shutil
        copied = {}
        for sub in ("clipboard", "avatars", "notes", "backups"):
            src_sub = os.path.join(src_dir, sub)
            if not os.path.isdir(src_sub):
                continue
            try:
                shutil.copytree(src_sub, os.path.join(target, sub), dirs_exist_ok=True)
                copied[sub] = sum(len(files) for _, _, files in
                                  os.walk(os.path.join(target, sub)))
            except (OSError, shutil.Error) as e:
                raise ApiError(500, f"迁移 {sub}/ 文件失败：{e}")

        write_data_dir_marker(target)
        return 200, {"ok": True, "target": target, "monitors": n,
                     "copied": copied,
                     "old_dir": src_dir, "can_restart": self.restart_callback is not None}

    def restart_app(self, match, query, body):
        if not self.restart_callback:
            raise ApiError(400, "当前运行方式不支持自动重启，请手动重启服务")
        threading.Timer(0.6, self.restart_callback).start()
        return 200, {"ok": True}

    # ---------- 应用自更新 ----------

    def update_check(self, match, query, body):
        from . import updater
        custom_url = (query.get("url") or [""])[0] or None
        try:
            info = updater.check_update(custom_url)
        except Exception as e:
            self._update_target = {"url": "", "sha256": ""}
            return 200, {"ok": False, "error": f"检查更新失败：{e}",
                         "current": updater.current_version()}
        self._update_target = {"url": str(info.get("url") or ""),
                               "sha256": str(info.get("sha256") or "")}
        return 200, {"ok": True, **info}

    def update_download(self, match, query, body):
        """后台下载安装包，进度通过 /api/update/progress 轮询。

        地址与 sha256 一律以服务端刚检查过的清单为准：清单没给校验和就拒绝下载，
        客户端传来的 url 只用来做一致性校验，不接受另指地址。
        """
        import threading
        from . import updater
        url = str(self._update_target.get("url") or "").strip()
        sha = str(self._update_target.get("sha256") or "").strip()
        if not url or not sha:
            raise ApiError(400, "请先检查更新（更新清单里没有可用的下载地址或 sha256）")
        want_url = str(body.get("url") or "").strip()
        if want_url and want_url != url:
            raise ApiError(400, "下载地址与更新清单不一致，已拒绝")

        def _job():
            st = self._update_state
            try:
                st.update(status="downloading", percent=0, downloaded=0, total=0, error="")

                def on_progress(done, total_size):
                    st["downloaded"] = done
                    st["total"] = total_size
                    st["percent"] = int(done * 100 / total_size) if total_size else 0

                path = updater.download_installer(url, sha256=sha, progress_cb=on_progress)
                st.update(status="done", percent=100, path=path)
            except Exception as e:
                st.update(status="error", error=str(e), percent=0)

        threading.Thread(target=_job, daemon=True).start()
        return 200, {"ok": True}

    def update_progress(self, match, query, body):
        return 200, {**self._update_state}

    def update_install(self, match, query, body):
        """启动升级：本应用退出 → 升级脚本弹出安装向导 → 完成后自动重启。"""
        import sys
        st = self._update_state
        if st["status"] != "done" or not st["path"] or not os.path.isfile(st["path"]):
            raise ApiError(400, "安装包尚未下载完成")
        from . import updater
        # 打包环境 sys.argv[0] 即 Vigil.exe 的绝对路径；升级脚本等进程消失后弹向导
        app_exe = os.path.abspath(sys.argv[0]) if getattr(sys, "frozen", False) else None
        updater.launch_install(st["path"], app_exe=app_exe)
        st["status"] = "installing"

        def _shutdown():
            # 先走优雅退出（销毁窗口、收尾资源）；再兜底强制结束——即使优雅
            # 路径卡住，进程也一定消失，安装向导才能准时弹出
            cb = self.app_exit_callback
            if cb is None:
                os._exit(0)
            try:
                cb()
            except Exception:
                os._exit(0)
            threading.Timer(3.0, lambda: os._exit(0)).start()

        # 让响应先送达再退出
        threading.Timer(0.8, _shutdown).start()
        return 200, {"ok": True}

    # ---------- 剪贴板历史 ----------

    def _q1(self, query, key: str, default: str = "") -> str:
        return str((query.get(key) or [default])[0]) if query else default

    def clipboard_list(self, match, query, body):
        page = _clamp_int(self._q1(query, "page", "1"), 1, 10 ** 9, 1)
        page_size = _clamp_int(self._q1(query, "page_size", "50"), 1, 200, 50)
        kind = self._q1(query, "kind")
        q = self._q1(query, "q").strip()
        items = self.storage.clipboard_items(
            kind=kind or None, q=q or None,
            limit=page_size, offset=(page - 1) * page_size)
        total = self.storage.count_clipboard_items(kind=kind or None, q=q or None)
        return 200, {"items": items, "total": total, "page": page, "page_size": page_size}

    def clipboard_copy(self, match, query, body):
        """把历史条目写回系统剪贴板（图片为 PNG 转发，文件为路径引用）。"""
        item = self.storage.get_clipboard_item(int(match.group(1)))
        if not item:
            raise ApiError(404, "条目不存在或已被清理")
        from .clipboard import data_dir_of, write_to_clipboard
        if not write_to_clipboard(item, data_dir_of(self.storage)):
            raise ApiError(500, "写入剪贴板失败（剪贴板可能被其他程序占用）")
        # 写回时监听被抑制，不会自动刷新位置，这里显式把该条刷到最新
        return 200, {"ok": True, "created_at": self.storage.touch_clipboard_item(item["id"])}

    def clipboard_pin(self, match, query, body):
        cid = int(match.group(1))
        item = self.storage.get_clipboard_item(cid)
        if not item:
            raise ApiError(404, "条目不存在或已被清理")
        pinned = body.get("pinned")
        pinned = (not item["pinned"]) if pinned is None else bool(pinned)
        self.storage.set_clipboard_pinned(cid, pinned)
        return 200, {"ok": True, "pinned": pinned}

    def clipboard_delete(self, match, query, body):
        from .clipboard import remove_clipboard_file
        rel = self.storage.delete_clipboard_item(int(match.group(1)))
        if rel:
            remove_clipboard_file(self.storage, rel)
        return 200, {"ok": True}

    def clipboard_clear(self, match, query, body):
        from .clipboard import remove_clipboard_file
        keep_pinned = body.get("keep_pinned", True)
        files = self.storage.clear_clipboard_items(keep_pinned=bool(keep_pinned))
        for rel in files:
            remove_clipboard_file(self.storage, rel)
        return 200, {"ok": True, "cleared": len(files)}

    # ---------- 待办事项 ----------

    _TODO_REPEATS = ("", "daily", "weekly", "weekdays", "monthly")

    @staticmethod
    def _day_bounds() -> tuple:
        """今天 0 点与明天 0 点的毫秒时间戳（本地时区）。"""
        import datetime
        now = datetime.datetime.now()
        day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        day_end = day_start + datetime.timedelta(days=1)
        return int(day_start.timestamp() * 1000), int(day_end.timestamp() * 1000)

    def _todo_input(self, body: dict) -> dict:
        """创建/更新共用的字段规范化。"""
        out = {}
        if "title" in body:
            title = str(body.get("title") or "").strip()
            if not title:
                raise ApiError(400, "待办标题不能为空")
            out["title"] = title[:200]
        if "notes" in body:
            out["notes"] = str(body.get("notes") or "")[:2000]
        if "subtasks" in body:
            subs = body.get("subtasks")
            if not isinstance(subs, list):
                raise ApiError(400, "子任务格式错误")
            clean = []
            for s in subs[:50]:
                if not isinstance(s, dict):
                    continue
                st = str(s.get("title") or "").strip()
                if not st:
                    continue
                try:
                    sid = int(s.get("id") or 0)
                except (TypeError, ValueError):
                    raise ApiError(400, "子任务 id 无效")
                clean.append({"id": sid, "title": st[:200],
                              "done": bool(s.get("done"))})
            out["subtasks"] = json.dumps(clean, ensure_ascii=False)
        if "priority" in body:
            try:
                pri = int(body.get("priority"))
            except (TypeError, ValueError):
                raise ApiError(400, "优先级无效")
            if pri not in (0, 1, 2):
                raise ApiError(400, "优先级无效（0 低 / 1 中 / 2 高）")
            out["priority"] = pri
        if "tags" in body:
            tags = body.get("tags")
            if isinstance(tags, list):  # 允许传数组
                tags = ",".join(str(t).strip() for t in tags if str(t).strip())
            out["tags"] = str(tags or "")[:200]
        for key in ("due_at", "remind_at"):
            if key in body:
                v = body.get(key)
                if v in ("", None):
                    out[key] = None
                else:
                    try:
                        out[key] = int(v)
                    except (TypeError, ValueError):
                        raise ApiError(400, f"{key} 时间无效")
        if "repeat" in body:
            rp = str(body.get("repeat") or "")
            if rp not in self._TODO_REPEATS:
                raise ApiError(400, "重复规则无效")
            out["repeat"] = rp
        if "pinned" in body:
            out["pinned"] = bool(body.get("pinned"))
        return out

    def todo_list(self, match, query, body):
        page = _clamp_int(self._q1(query, "page", "1"), 1, 10 ** 9, 1)
        page_size = _clamp_int(self._q1(query, "page_size", "50"), 1, 200, 50)
        view = self._q1(query, "view", "all")
        if view not in ("all", "today", "upcoming", "done"):
            view = "all"
        q = self._q1(query, "q").strip()
        tag = self._q1(query, "tag").strip()
        pri = self._q1(query, "priority", "").strip()
        priority = _clamp_int(pri, 0, 2, -1) if pri != "" else None
        day_start, day_end = self._day_bounds()
        items = self.storage.todos(
            view=view, q=q or None, priority=priority, tag=tag or None,
            limit=page_size, offset=(page - 1) * page_size, day_end=day_end)
        total = self.storage.count_todos(
            view=view, q=q or None, priority=priority, tag=tag or None, day_end=day_end)
        return 200, {"items": items, "total": total, "page": page,
                     "page_size": page_size,
                     "counts": self.storage.todo_counts(day_start, day_end)}

    def todo_create(self, match, query, body):
        fields = self._todo_input(body)
        title = fields.pop("title", "")
        if not title:
            raise ApiError(400, "待办标题不能为空")
        tid = self.storage.add_todo(title, source="manual", **fields)
        return 200, {"item": self.storage.get_todo(tid)}

    def todo_update(self, match, query, body):
        tid = int(match.group(1))
        if not self.storage.get_todo(tid):
            raise ApiError(404, "待办不存在或已被删除")
        fields = self._todo_input(body)
        return 200, {"item": self.storage.update_todo(tid, **fields)}

    def todo_toggle(self, match, query, body):
        item = self.storage.toggle_todo(int(match.group(1)))
        if not item:
            raise ApiError(404, "待办不存在或已被删除")
        return 200, {"item": item}

    def todo_pin(self, match, query, body):
        tid = int(match.group(1))
        item = self.storage.get_todo(tid)
        if not item:
            raise ApiError(404, "待办不存在或已被删除")
        pinned = body.get("pinned")
        pinned = (not item["pinned"]) if pinned is None else bool(pinned)
        return 200, {"item": self.storage.set_todo_pinned(tid, pinned)}

    def todo_delete(self, match, query, body):
        if not self.storage.delete_todo(int(match.group(1))):
            raise ApiError(404, "待办不存在或已被删除")
        return 200, {"ok": True}

    def todo_clear_done(self, match, query, body):
        return 200, {"ok": True, "removed": self.storage.clear_done_todos()}

    # ---------- 笔记 ----------

    def _note_full(self, note):
        """笔记 + 附件（带本机文件 url；缺字节时前端按 download_state 出卡片）。"""
        if not note:
            return note
        out = dict(note)
        atts = []
        for a in self.storage.note_attachments(note["uid"]):
            a = dict(a)
            a["url"] = f"/api/notes/file/{a['sha256']}"
            atts.append(a)
        out["attachments"] = atts
        return out

    def note_list(self, match, query, body):
        view = self._q1(query, "view", "all")
        q = self._q1(query, "q").strip()
        tag = self._q1(query, "tag").strip()
        page = _clamp_int(self._q1(query, "page", "1"), 1, 10 ** 9, 1)
        page_size = _clamp_int(self._q1(query, "page_size", "50"), 1, 200, 50)
        rows = self.storage.notes(view=view, q=q or None, tag=tag or None,
                                  limit=page_size, offset=(page - 1) * page_size)
        file_counts = self.storage.note_file_counts()
        slim_keys = ("uid", "title", "tags", "pinned", "word_count", "device_id",
                     "rev", "rev_at", "created_at", "updated_at")
        # 列表只发摘要与计数，不发全量正文/附件明细（点击时详情接口按需加载），
        # 100 篇的 payload 从 ~300KB 降到 ~20KB
        items = []
        for n in rows:
            it = {k: n.get(k) for k in slim_keys}
            from . import notes as notes_mod
            it["excerpt"] = notes_mod.md_excerpt(n.get("body"), 160)
            it["file_count"] = file_counts.get(n["uid"], 0)
            items.append(it)
        return 200, {
            "items": items,
            "total": self.storage.count_notes(view=view, q=q or None, tag=tag or None),
            "tags": self.storage.note_tags(),
            "blob_states": self.storage.blob_state_counts(),
        }

    def note_create(self, match, query, body):
        note = self.storage.add_note(
            title=str(body.get("title") or ""),
            body=str(body.get("body") or ""),
            tags=body.get("tags") or "",
            day=str(body.get("day") or ""))
        return 200, {"note": self._note_full(note)}

    def note_get(self, match, query, body):
        note = self.storage.get_note(match.group(1))
        if not note or note["deleted"]:
            raise ApiError(404, "笔记不存在或已删除")
        return 200, {"note": self._note_full(note)}

    def note_update(self, match, query, body):
        uid = match.group(1)
        note = self.storage.update_note(
            uid,
            title=body.get("title") if "title" in body else None,
            body=body.get("body") if "body" in body else None,
            tags=body.get("tags") if "tags" in body else None,
            day=body.get("day") if "day" in body else None,
            pinned=body.get("pinned") if "pinned" in body else None)
        if note is None:
            raise ApiError(404, "笔记不存在")
        return 200, {"note": self._note_full(note)}

    def note_delete(self, match, query, body):
        note = self.storage.delete_note(match.group(1))
        if note is None:
            raise ApiError(404, "笔记不存在")
        return 200, {"ok": True, "note": note}

    def note_tags_list(self, match, query, body):
        return 200, {"tags": self.storage.note_tags()}

    def note_rev_list(self, match, query, body):
        return 200, {"items": self.storage.note_revisions(match.group(1), limit=20)}

    def note_rev_restore(self, match, query, body):
        uid, rid = match.group(1), int(match.group(2))
        rev = self.storage.get_note_revision(rid)
        if not rev or rev["note_uid"] != uid:
            raise ApiError(404, "版本不存在")
        note = self.storage.restore_note_revision(rid)
        if note is None:
            raise ApiError(404, "版本不存在")
        return 200, {"note": self._note_full(note)}

    def note_orphan_stats(self, match, query, body):
        from . import notes as notes_mod
        return 200, notes_mod.orphan_stats(self.storage)

    def note_orphan_purge(self, match, query, body):
        """清理本机未引用的附件字节（云端不动）；由设置页显式点一下才执行。"""
        from . import notes as notes_mod
        return 200, notes_mod.purge_orphans(self.storage)

    def note_att_update(self, match, query, body):
        att = self.storage.update_attachment(
            match.group(1),
            caption=body.get("caption") if "caption" in body else None,
            position=body.get("position") if "position" in body else None)
        if att is None:
            raise ApiError(404, "附件不存在")
        return 200, {"attachment": att}

    def note_att_delete(self, match, query, body):
        att = self.storage.delete_attachment(match.group(1))
        if att is None:
            raise ApiError(404, "附件不存在")
        return 200, {"ok": True, "attachment": att}

    def note_att_fetch(self, match, query, body):
        """手动拉取一个远端附件（视频/大图）：入队并立刻唤醒同步线程。"""
        from . import notes as notes_mod
        att = self.storage.get_attachment(match.group(1))
        if not att:
            raise ApiError(404, "附件不存在")
        blob = self.storage.get_blob(att["sha256"])
        if not blob:
            raise ApiError(404, "找不到附件记录")
        if not os.path.isfile(notes_mod.blob_abspath(self.storage, blob)):
            if not self.storage.request_blob_download(att["sha256"]):
                raise ApiError(400, "附件已在下载队列中")
        self._kick_sync()
        return 200, {"ok": True,
                     "blob": self.storage.get_blob(att["sha256"])}

    def note_file_save(self, query, tmp_path):
        """app.py 流式接收完附件字节后调用：tmp 归位入库并挂到笔记上。
        返回 (status, data)。query 取自 parse_qs（值是列表）。"""
        uid = str((query.get("note") or [""])[0]).strip()
        name = os.path.basename(str((query.get("name") or [""])[0]))[:255]
        note = self.storage.get_note(uid)
        if not note or note["deleted"]:
            raise ApiError(404, "笔记不存在，先保存笔记再上传附件")
        from . import notes as notes_mod
        blob, _created = notes_mod.ingest_tmp(self.storage, tmp_path, name)
        att = self.storage.attachment_by_sha(uid, blob["sha256"])
        if att is None:
            att = notes_mod.attach_to_note(self.storage, uid, blob, name)
        att = dict(att)
        att["url"] = f"/api/notes/file/{att['sha256']}"
        return 200, {"ok": True, "attachment": att,
                     "blob": {"sha256": blob["sha256"], "size": blob["size"],
                              "mime": blob["mime"], "ext": blob["ext"]}}

    def _kick_sync(self):
        """让调度器尽快跑一轮同步（附件点击拉取后不用等下一个周期）。"""
        try:
            if self.scheduler is not None and hasattr(self.scheduler, "kick_sync"):
                self.scheduler.kick_sync()
        except Exception:
            traceback.print_exc()

    # ---------- 云同步 ----------

    def _sync_settings_masked(self) -> dict:
        from . import sync as sync_mod
        from . import cloud as cloud_mod
        cfg = sync_mod.settings(self.storage)
        out = {k: cfg[k] for k in ("enabled", "provider", "region", "bucket",
                                   "prefix", "space_id", "image_pull_max_mb")}
        out["has_ak"] = bool(cfg.get("access_key_id"))
        out["has_sk"] = bool(cfg.get("access_key_secret"))
        out["access_key_id"] = ""
        out["access_key_secret"] = ""
        out["available"] = cloud_mod.sdk_available()
        return out

    def _save_sync_settings(self, s_in):
        from . import sync as sync_mod
        from . import cloud as cloud_mod
        if not isinstance(s_in, dict):
            return
        old = sync_mod.settings(self.storage)
        new = dict(old)
        if "enabled" in s_in:
            new["enabled"] = bool(s_in["enabled"])
        if "provider" in s_in and s_in["provider"] in cloud_mod.PROVIDERS:
            new["provider"] = s_in["provider"]
        if "region" in s_in:
            new["region"] = str(s_in["region"] or "").strip()[:64]
        if "bucket" in s_in:
            new["bucket"] = str(s_in["bucket"] or "").strip()[:128]
        if "prefix" in s_in:
            p = str(s_in["prefix"] or "").strip().strip("/")
            new["prefix"] = p if re.fullmatch(r"[\w\-/]{1,60}", p or "") else "daymark"
        if "space_id" in s_in:
            sp = str(s_in["space_id"] or "").strip().strip("/")
            if sp and not re.fullmatch(r"[\w\-]{1,40}", sp):
                raise ApiError(400, "空间 ID 只能包含字母、数字、- 和 _")
            new["space_id"] = sp or "default"
        if "image_pull_max_mb" in s_in:
            new["image_pull_max_mb"] = _clamp_int(s_in["image_pull_max_mb"], 0, 2048, 20)
        # AK/SK：缺键不动、None 清除、非空覆盖（与邮件授权码同一套约定）
        for k in ("access_key_id", "access_key_secret"):
            if k in s_in:
                v = s_in[k]
                if v is None:
                    new.pop(k, None)
                elif str(v).strip():
                    new[k] = str(v).strip()
        self.storage.set_setting("sync", new)

    def _sync_cfg_or_400(self):
        from . import sync as sync_mod
        cfg = sync_mod.settings(self.storage)
        ok, err = sync_mod.cfg_ready(cfg)
        if not ok:
            raise ApiError(400, err)
        return cfg

    def sync_status(self, match, query, body):
        from . import sync as sync_mod
        cfg = sync_mod.settings(self.storage)
        st = lambda k, d=None: self.storage.get_sync_state(k, d)
        try:
            conflicts = json.loads(st("conflict_notice", "") or "[]")
        except ValueError:
            conflicts = []
        return 200, {
            **self._sync_settings_masked(),
            "device_id": sync_mod.device_id(self.storage),
            "configured": sync_mod.cfg_ready(cfg)[0],
            "last_push_at": int(st("last_push_at") or 0),
            "last_pull_at": int(st("last_pull_at") or 0),
            "last_push_count": int(st("last_push_count") or 0),
            "last_pull_count": int(st("last_pull_count") or 0),
            "last_push_at_cloud": int(st("last_push_at_cloud") or 0),
            "last_error": st("last_error", ""),
            "conflicts": conflicts if isinstance(conflicts, list) else [],
            "progress": sync_mod.get_progress(),
            "blob_states": self.storage.blob_state_counts(),
            "dirty": sync_mod.is_dirty(self.storage),
        }

    def sync_push(self, match, query, body):
        cfg = self._sync_cfg_or_400()
        queued = self._submit_sync_job("push")
        if not queued:
            return 200, {"ok": True, "queued": False, "message": "已有同步任务在进行"}
        return 200, {"ok": True, "queued": True}

    def sync_pull(self, match, query, body):
        cfg = self._sync_cfg_or_400()
        queued = self._submit_sync_job("pull")
        if not queued:
            return 200, {"ok": True, "queued": False, "message": "已有同步任务在进行"}
        return 200, {"ok": True, "queued": True}

    def sync_progress(self, match, query, body):
        from . import sync as sync_mod
        return 200, sync_mod.get_progress()

    def sync_discover(self, match, query, body):
        """列出云端已有空间（新设备一键恢复的第一步）。凭证可临时传入。"""
        from . import sync as sync_mod
        from . import cloud
        cfg = sync_mod.settings(self.storage)
        if isinstance(body.get("access_key_id"), str) and body["access_key_id"].strip():
            cfg["access_key_id"] = body["access_key_id"].strip()
        if isinstance(body.get("access_key_secret"), str) and body["access_key_secret"].strip():
            cfg["access_key_secret"] = body["access_key_secret"].strip()
        for k in ("region", "bucket", "prefix"):
            if isinstance(body.get(k), str) and body[k].strip():
                cfg[k] = body[k].strip()
        ok, err = sync_mod.cfg_ready(cfg)
        if not ok:
            raise ApiError(400, err)
        try:
            client = cloud.build_client(cfg)
            spaces = sync_mod.discover_spaces(client, cfg)
        except cloud.CloudError as e:
            raise ApiError(400, str(e))
        except Exception as e:
            raise ApiError(500, f"连接云端失败：{e}")
        return 200, {"spaces": spaces}

    def sync_clean_cloud(self, match, query, body):
        """清空云端（危险）：删除本空间下全部对象。需输入确认词 daymark。
        只删云端，本机数据不动；误删保护由周备份兜底。"""
        from . import sync as sync_mod
        from . import cloud
        if str(body.get("confirm") or "").strip() != "daymark":
            raise ApiError(400, "请输入 daymark 确认清空云端")
        cfg = self._sync_cfg_or_400()
        try:
            client = cloud.build_client(cfg)
        except cloud.CloudError as e:
            raise ApiError(400, str(e))
        n = sync_mod.clean_cloud(client, cfg)
        return 200, {"ok": True, "deleted": n}

    def _submit_sync_job(self, kind: str) -> bool:
        """交给调度器的单飞同步线程。CLI 直跑模式没有调度器时同步执行。"""
        runner = getattr(self.scheduler, "submit_sync", None)
        if runner is not None:
            return runner(kind)
        from . import sync as sync_mod
        sync_mod.run_once(self.storage, kind)
        return True

    # ---------- 密码 ----------

    def _set_password(self, password: str):
        salt = secrets.token_hex(16)
        digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"),
                                     bytes.fromhex(salt), 200_000).hex()
        self.storage.set_setting("ui_password_hash", digest)
        self.storage.set_setting("ui_salt", salt)

    def verify_password(self, password: str) -> bool:
        digest = self.storage.get_setting("ui_password_hash")
        salt = self.storage.get_setting("ui_salt")
        if not digest or not salt:
            return False
        calc = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"),
                                   bytes.fromhex(salt), 200_000).hex()
        return secrets.compare_digest(calc, digest)

    def session_touch(self, token: str) -> bool:
        """校验会话并顺延有效期：常用的人永远不会被踢，长期不用的才需要重登。"""
        from .storage import now_ms
        seen = self.sessions.get(token)
        if seen is None or now_ms() - seen > SESSION_TTL_MS:
            self.sessions.pop(token, None)
            return False
        self.sessions[token] = now_ms()
        if len(self.sessions) > 50:      # 顺手清掉过期项，避免无限增长
            self.sessions = {k: v for k, v in self.sessions.items()
                             if now_ms() - v <= SESSION_TTL_MS}
        return True

    def login(self, match, query, body):
        password = str(body.get("password") or "")
        if not self.verify_password(password):
            raise ApiError(401, "密码错误")
        token = secrets.token_urlsafe(32)
        from .storage import now_ms
        self.sessions[token] = now_ms()
        return 200, {"token": token}
