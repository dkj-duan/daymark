"""统一日志装配：stderr + 数据目录下的轮转文件。

桌面端是 PyInstaller windowed 模式，stderr 无处可看，而全仓库有几十处
`except Exception`——没有文件日志的话，故障现场直接蒸发。所以这里保证：
只要进程能起来，日志就落在 <data_dir>/logs/vigil.log。
"""
import logging
import os
import re
import sys
from logging.handlers import RotatingFileHandler

_FMT = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
_DATEFMT = "%Y-%m-%d %H:%M:%S"
MAX_BYTES = 5 * 1024 * 1024
BACKUP_COUNT = 3
MARKER = "_vigil_file_handler"

# 设置体、通知配置等会被整体打进日志的地方可能带密钥，落盘前统一打码
_SECRET_RE = re.compile(
    r'(?i)(["\']?(?:api_key|apikey|password|passwd|secret|token|access_key|授权码)'
    r'["\']?\s*[:=]\s*)(["\'])(.*?)(\2)')


def redact(text) -> str:
    """把 key: value 形式的敏感值替换成 ***，保留键名便于排查。"""
    s = str(text)

    def _mask(m):
        return m.group(1) + m.group(2) + ("***" if m.group(3) else "") + m.group(4)

    try:
        return _SECRET_RE.sub(_mask, s)
    except Exception:
        return s


class _RedactFilter(logging.Filter):
    def filter(self, record):
        try:
            record.msg = redact(record.getMessage())
            record.args = ()
        except Exception:
            pass
        return True


def log_file_path(data_dir: str) -> str:
    return os.path.join(data_dir, "logs", "vigil.log")


def setup(data_dir: str, level=logging.INFO):
    """接管 root logger，返回日志文件路径；文件不可写时返回 None（不抛）。"""
    root = logging.getLogger()
    root.setLevel(level)
    for h in list(root.handlers):
        root.removeHandler(h)   # 覆盖 basicConfig，避免重复输出

    fmt = logging.Formatter(_FMT, datefmt=_DATEFMT)
    console = logging.StreamHandler(sys.stderr)
    console.setFormatter(fmt)
    console.addFilter(_RedactFilter())
    root.addHandler(console)

    path = log_file_path(data_dir)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        fh = RotatingFileHandler(path, maxBytes=MAX_BYTES, backupCount=BACKUP_COUNT,
                                 encoding="utf-8")
        fh.setFormatter(fmt)
        fh.addFilter(_RedactFilter())
        setattr(fh, MARKER, True)
        root.addHandler(fh)
    except (OSError, ValueError) as e:
        # 日志盘不可写不能拖垮启动：stderr 仍然可用，降级一次即可
        logging.getLogger("vigil.logging").warning(
            "文件日志不可用（%s: %s），仅输出到 stderr", type(e).__name__, e)
        return None
    return path
