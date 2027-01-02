"""HTTP routes for persistent GitHub discovery radars."""
from .common import ApiError
from .. import trending_radar

_TEXT_FIELDS = {"name": ("雷达名称", 100), "goal": ("寻宝目标", 2000), "language": ("语言", 80)}
_INT_FIELDS = {
    "min_stars": ("最低 Star 数", 0, 1_000_000_000),
    "max_stale_months": ("最近活跃月数", 0, 1200),
    "run_weekday": ("运行星期", 1, 7),
}
_SWITCHES = {"enabled": "定时启用", "notify_inbox": "收件箱通知", "notify_desktop": "桌面通知"}
_OPTIONS = {
    "mode": ("推荐模式", ("balanced", "rising", "active", "alternative")),
    "schedule": ("寻宝频率", ("daily", "weekly", "manual")),
}


def _object(body) -> dict:
    if not isinstance(body, dict):
        raise ApiError(400, "请求内容必须是 JSON 对象")
    return body


def _switch(value, label: str) -> bool:
    if type(value) not in (bool, int) or value not in (0, 1):
        raise ApiError(400, f"{label}必须为布尔值")
    return bool(value)


def _int(value, label: str, minimum: int, maximum: int) -> int:
    if isinstance(value, str) and value.isascii() and value.isdecimal() and len(value) <= 19:
        value = int(value)
    if type(value) is not int or not minimum <= value <= maximum:
        raise ApiError(400, f"{label}须为 {minimum} 到 {maximum} 之间的整数")
    return value


def _id(value, label="雷达 ID") -> int:
    return _int(value, label, 1, (1 << 63) - 1)


def _task_fields(body, *, create=False) -> dict:
    _object(body)
    fields = {}
    for key, (label, limit) in _TEXT_FIELDS.items():
        required = key != "language"
        if key in body or (create and required):
            value = body.get(key)
            if not isinstance(value, str) or (required and not value.strip()):
                raise ApiError(400, f"请填写{label}")
            if len(value.strip()) > limit:
                raise ApiError(400, f"{label}最多 {limit} 字")
            fields[key] = value.strip()
    for key, (label, minimum, maximum) in _INT_FIELDS.items():
        if key in body:
            fields[key] = _int(body[key], label, minimum, maximum)
    for key, (label, options) in _OPTIONS.items():
        if key in body:
            if body[key] not in options:
                raise ApiError(400, f"{label}无效")
            fields[key] = body[key]
    for key, label in _SWITCHES.items():
        if key in body:
            fields[key] = _switch(body[key], label)
    if "run_time" in body:
        value = body["run_time"]
        if not isinstance(value, str) or not trending_radar.RUN_TIME_RE.fullmatch(value):
            raise ApiError(400, "运行时间须为 HH:MM")
        fields["run_time"] = value
    if "exclude_keywords" in body:
        words = body["exclude_keywords"]
        if (not isinstance(words, list) or len(words) > 50
                or any(not isinstance(word, str) or len(word.strip()) > 100 for word in words)):
            raise ApiError(400, "最多填写 50 个排除词，每个最多 100 字")
        fields["exclude_keywords"] = list(dict.fromkeys(word.strip() for word in words if word.strip()))
    return fields


class RadarApiMixin:
    def radar_tasks_list(self, match, query, body):
        return 200, {"tasks": self.storage.radar_task_list()}

    def radar_task_create(self, match, query, body):
        task = self.storage.radar_task_create(_task_fields(body, create=True))
        return 201, {"task": task}

    def radar_task_update(self, match, query, body):
        task = self.storage.radar_task_update(_id(match.group(1)), _task_fields(body))
        if task is None:
            raise ApiError(404, "寻宝雷达不存在")
        return 200, {"task": task}

    def radar_task_delete(self, match, query, body):
        if not self.storage.radar_task_delete(_id(match.group(1))):
            raise ApiError(404, "寻宝雷达不存在")
        return 200, {"ok": True}

    def radar_task_run(self, match, query, body):
        result = trending_radar.run_radar_task(
            self.storage, _id(match.group(1)), notifier=self.notifier,
        )
        if result.get("code") == "missing":
            raise ApiError(404, result["error"])
        if result.get("code") == "busy":
            raise ApiError(409, result["error"])
        return 200, result

    def radar_hits_list(self, match, query, body):
        task = query.get("task_id", [""])[0]
        before = query.get("before_id", [""])[0]
        limit = _int(query.get("limit", ["100"])[0], "结果数", 1, 500)
        include = query.get("include_dismissed", ["0"])[0]
        if include not in ("0", "1"):
            raise ApiError(400, "include_dismissed 须为 0 或 1")
        hits = self.storage.radar_hits_list(
            _id(task) if task else None, include == "1", limit + 1,
            before_id=_id(before, "项目 ID") if before else None,
        )
        next_cursor = hits[limit - 1]["id"] if len(hits) > limit else None
        return 200, {"hits": hits[:limit], "next_before_id": next_cursor}

    def radar_hit_state(self, match, query, body):
        _object(body)
        labels = {"seen": "已读状态", "dismissed": "忽略状态"}
        patch = {key: _switch(body[key], label) for key, label in labels.items() if key in body}
        if not patch:
            raise ApiError(400, "请指定已读或忽略状态")
        hit = self.storage.radar_hit_mark(_id(match.group(1), "项目 ID"), **patch)
        if hit is None:
            raise ApiError(404, "寻宝记录不存在")
        return 200, {"hit": hit}

    def radar_hits_mark_read(self, match, query, body):
        task = _object(body).get("task_id")
        count = self.storage.radar_hits_mark_all_seen(_id(task) if task is not None else None)
        return 200, {"updated": count}
