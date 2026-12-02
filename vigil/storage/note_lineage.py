"""Bounded note ancestry shared by the SQLite and snapshot merge paths."""

import json
import logging

from .util import to_int

_LIMIT = 32
log = logging.getLogger("vigil.sync")


def read_ancestry(value) -> list:
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            log.warning("笔记快照的版本历史无法解析，按旧版快照处理")
            return []
    if not isinstance(value, list):
        return []
    return [
        [stamp[0], stamp[1]] for stamp in value[-_LIMIT:]
        if isinstance(stamp, (list, tuple)) and len(stamp) == 2
        and type(stamp[0]) is int and stamp[0] > 0
        and isinstance(stamp[1], str) and 0 < len(stamp[1]) <= 255
    ]


def encode_ancestry(value, *, parent=None) -> str:
    history = read_ancestry(value)
    if parent is not None and parent["device_id"] and to_int(parent["rev_at"]) > 0:
        history.append([to_int(parent["rev_at"]), parent["device_id"]])
    return json.dumps(history[-_LIMIT:], ensure_ascii=False, separators=(",", ":"))
