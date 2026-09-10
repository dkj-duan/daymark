"""REST API：所有 /api/* 请求的处理逻辑，JSON 进 JSON 出。

handle(method, path, query, body) -> (status:int, data:dict)
参数不合法抛 ApiError，由 HTTP 层转成错误响应。
"""
import hashlib
import json
import re
import secrets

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


class Api:
    def __init__(self, storage, scheduler, notifier, self_port: int = 0):
        self.storage = storage
        self.scheduler = scheduler
        self.notifier = notifier
        self.self_port = self_port
        self.sessions = set()  # 简单内存会话（重启需重新登录，本工具可接受）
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
            ("POST", re.compile(r"^/api/test$"), self.test_check),
            ("GET", re.compile(r"^/api/settings$"), self.get_settings),
            ("POST", re.compile(r"^/api/settings$"), self.save_settings),
            ("POST", re.compile(r"^/api/notify/test$"), self.notify_test),
            ("POST", re.compile(r"^/api/login$"), self.login),
        ]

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
            {"name": "Vigil 服务自身 (TCP)", "type": "tcp", "notify": True,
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
                acc[idx] = {"t": t0 + idx * width, "sum": 0.0, "n": 0, "worst": 2, "msg": r["msg"]}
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

    # ---------- 测试 ----------

    def test_check(self, match, query, body):
        data = self._normalize(body)
        result = self.scheduler.dry_check(data["type"], data["target"], data["config"])
        return 200, result.to_dict()

    # ---------- 设置 ----------

    def get_settings(self, match, query, body):
        notify = json.loads(json.dumps(self.notifier.settings()))  # 深拷贝
        mail = notify.get("email") or {}
        if mail.get("password"):
            mail["has_password"] = True
            mail["password"] = ""
        return 200, {
            "notify": notify,
            "retention_days": self.storage.get_setting("retention_days", 30),
            "ui_password_set": bool(self.storage.get_setting("ui_password_hash")),
        }

    def save_settings(self, match, query, body):
        old = self.notifier.settings()
        new = dict(old)
        n = body.get("notify") or {}
        if "toast" in n:
            new["toast"] = bool(n["toast"])
        if "webhooks" in n and isinstance(n["webhooks"], list):
            webhooks = []
            for w in n["webhooks"][:10]:
                url = str(w.get("url") or "").strip()
                if not url:
                    continue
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
        return 200, {"ok": True}

    # ---------- 通知测试 / 登录 ----------

    def notify_test(self, match, query, body):
        mon = {"id": 0, "name": "Vigil 测试通知", "type": "http", "target": "-",
               "config": {}, "notify": True, "active": True}
        results = self.notifier.dispatch(mon, "test", "这是一条测试通知。收到它说明该渠道配置正确。", None)
        return 200, {"results": results}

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

    def login(self, match, query, body):
        password = str(body.get("password") or "")
        if not self.verify_password(password):
            raise ApiError(401, "密码错误")
        token = secrets.token_urlsafe(32)
        self.sessions.add(token)
        return 200, {"token": token}
