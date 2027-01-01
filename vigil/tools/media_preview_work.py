"""Share a running preview calculation with simultaneous callers of the same key."""
from concurrent.futures import Future
import threading

_LOCK = threading.Lock()
_PENDING = {}


def shared_preview(key, calculate):
    with _LOCK:
        pending = _PENDING.get(key)
        if pending is None:
            pending = _PENDING[key] = Future()
            owner = True
        else:
            owner = False
    if not owner:
        return pending.result()
    try:
        result = calculate()
        pending.set_result(result)
        return result
    except BaseException as exc:
        pending.set_exception(exc)
        raise
    finally:
        with _LOCK:
            del _PENDING[key]
