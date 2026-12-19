"""监控 / 概览 / 统计 / 导出 / 探测。

方法定义在 Mixin 上，由 vigil.api.Api 继合，对外仍是 Api 实例方法。
"""
from __future__ import annotations

import datetime
import json
import os

from .common import (
    ApiError,
    MONITOR_TYPES,
    HTTP_METHODS,
    RANGES,
    SEVERITY as _SEVERITY,
    _clamp,
    _clamp_int,
)
from ..checker import normalize_domain, parse_headers
from ..monitor_rules import (
    http_target, overall_state, split_host_port, validate_assertion, validate_expected, validate_host,
)
from ..storage import now_ms


class MonitorApiMixin:

    def _normalize(self, payload: dict) -> dict:
        mtype = payload.get("type")
        if mtype not in MONITOR_TYPES:
            raise ApiError(400, f"监控类型必须是 {'/'.join(MONITOR_TYPES)}")
        target = str(payload.get("target") or "").strip()
        if not target:
            raise ApiError(400, "监控目标不能为空")
        try:
            if mtype == "http":
                if "://" not in target:
                    target = "http://" + target
                http_target(target)
            elif mtype == "tcp":
                split_host_port(target)
            elif mtype == "ping":
                validate_host(target)
        except ValueError as e:
            raise ApiError(400, str(e)) from e
        if mtype == "domain":
            domain = normalize_domain(target)
            if not domain:
                raise ApiError(400, "域名格式应为 example.com（不要带 http:// 或路径）")
            target = domain

        cfg_in = payload.get("config") or {}
        if not isinstance(cfg_in, dict):
            raise ApiError(400, "监控配置格式不正确")
        # 域名走 WHOIS：慢查询且注册局会限流，默认 6 小时一次，最短也不许 5 秒一次
        if mtype == "domain":
            interval = _clamp_int(cfg_in.get("interval", 21600), 300, 86400, 21600)
        else:
            interval = _clamp_int(cfg_in.get("interval", 60), 5, 86400, 60)
        cfg = {
            "interval": interval,
            "retries": _clamp_int(cfg_in.get("retries", 2), 1, 10, 2),
            "timeout": _clamp(cfg_in.get("timeout", 10), 1, 300, 10),
        }
        if mtype in ("http", "tcp", "ping"):
            cfg["degraded_ms"] = _clamp(cfg_in.get("degraded_ms", 1500), 0, 600000, 1500)
            retry = _clamp_int(cfg_in.get("retry_interval"), 0, interval, 0)
            cfg["retry_interval"] = max(5, retry) if retry else 0
        if mtype == "tcp":
            cfg["tls"] = bool(cfg_in.get("tls", False))
        if mtype in ("http", "domain") or cfg.get("tls"):
            # 证书 / 域名到期提前多少天开始提醒
            cfg["warn_days"] = _clamp_int(cfg_in.get("warn_days", 30), 1, 365, 30)
        if mtype == "http":
            method = str(cfg_in.get("method") or "GET").upper()
            if method not in HTTP_METHODS:
                raise ApiError(400, f"请求方法必须是 {'/'.join(HTTP_METHODS)}")
            expected_value = cfg_in.get("json_expected", "")
            if not isinstance(expected_value, str):
                expected_value = json.dumps(expected_value, ensure_ascii=False)
            cfg.update(
                method=method,
                expected=str(cfg_in.get("expected") or "200-299").strip() or "200-299",
                keyword=str(cfg_in.get("keyword") or "").strip(),
                invert_keyword=bool(cfg_in.get("invert_keyword", False)),
                follow_redirects=bool(cfg_in.get("follow_redirects", True)),
                ignore_tls=bool(cfg_in.get("ignore_tls", False)),
                headers=parse_headers(cfg_in.get("headers")),
                body=str(cfg_in.get("body") or ""),
                renew_cmd=str(cfg_in.get("renew_cmd") or "").strip()[:600],
                json_path=str(cfg_in.get("json_path") or "").strip(),
                json_expected=expected_value.strip(),
            )
            cfg["json_check"] = bool(cfg_in.get("json_check") or cfg["json_path"])
            if method == "HEAD" and (cfg["json_check"] or cfg["keyword"]):
                raise ApiError(400, "HEAD 不返回响应体，无法检查 JSON 或关键词")
            try:
                validate_expected(cfg["expected"])
                validate_assertion(cfg["json_path"], cfg["json_expected"])
            except ValueError as e:
                raise ApiError(400, str(e)) from e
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
        if not self.storage.get_monitor(mid):
            raise ApiError(404, "监控不存在")
        started = self.scheduler.force_check(mid)
        return 200, {"started": started}

    def renew_cert(self, match, query, body):
        """执行该监控配置的续期命令，把命令输出原样回执给界面。

        命令由用户自己在监控配置里填写，以当前用户身份在本机执行——等同于
        用户自己开个终端敲一遍；服务端不生成也不改写命令内容。
        """
        mid = int(match.group(1))
        if not self.storage.get_monitor(mid):
            raise ApiError(404, "监控不存在")
        result = self.scheduler.run_renew(mid)
        if result.get("error"):
            raise ApiError(400, result["error"])
        return 200, result

    # ---------- 仪表盘 ----------

    def overview(self, match, query, body):
        t = now_ms()
        with self.storage.transaction():
            monitors = self.storage.list_monitors()
            expiry = self.storage.expiry_map(t)
        up24 = self.storage.uptime_map(t - 86_400_000)
        up7 = self.storage.uptime_map(t - 7 * 86_400_000)
        up30 = self.storage.uptime_map(t - 30 * 86_400_000)
        sparks = self.storage.recent_beats_all(30)
        out = []
        down_count = degraded_count = active_count = 0
        for m in monitors:
            st = self.scheduler.get_state(m["id"])
            beats = sparks.get(m["id"]) or []
            if m["active"]:
                active_count += 1
                if st["state"] == "down":
                    down_count += 1
                elif st["state"] == "degraded":
                    degraded_count += 1
            observed = expiry.get(m["id"])
            info = {}
            track_expiry = m["type"] in ("http", "domain") or m["config"].get("tls")
            if observed and track_expiry and not m["config"].get("ignore_tls"):
                interval = _clamp(m["config"].get("interval"), 5, 86400, 60)
                timeout = _clamp(m["config"].get("timeout"), 1, 300, 10)
                observed["stale"] = (not m["active"] or not beats or st.get("delayed", False)
                                     or observed["observed_at"] < beats[-1]["time"]
                                     or t - observed["observed_at"] > 1000 * (2 * interval + timeout))
                info["domain" if m["type"] == "domain" else "cert"] = observed
            out.append({
                **m,
                "state": st["state"],
                "fails": st.get("fails", 0),
                "checking": st.get("checking", False),
                "delayed": st.get("delayed", False),
                "next_check": st.get("next_check"),
                "tls_error_host": st.get("tls_error_host"),
                "latency": st["latency"],
                "last_check": st["last_check"],
                "message": st["message"],
                "uptime": {"24h": up24.get(m["id"]), "7d": up7.get(m["id"]), "30d": up30.get(m["id"])},
                "spark": [{"t": b["time"], "s": b["status"], "l": b["latency"]} for b in beats],
                **info,
            })
        overall = overall_state({m["state"] for m in out if m["active"]}) if out else "up"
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
