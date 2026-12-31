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

# 设置体、通知配置、同步模块日志都可能带密钥，落盘前统一打码。
# 旧版只认 "key": "value" 的引号形态，access_key_secret=LTAI... 这类无引号
# 形态完全漏掉——这里重写成三种形态都覆盖：
#   1) key: value / key=value（值带不带引号都行，JSON、日志行、OSS 签名头通吃）
#   2) URL 签名参数 ?Signature=...&OSSAccessKeyId=...&SecurityToken=...
_SECRET_KEYS = r'(?:api_?key|access_key_id|access_key_secret|secret_?key|' \
               r'security_?token|signature|authorization|credential|password|' \
               r'passwd|授权码|secret|token|space_id)'
_SECRET_RE = re.compile(
    r'(?i)(' + _SECRET_KEYS + r'["\']?\s*[:=]\s*)'
    r'("([^"]*)"|\'([^\']*)\'|[^\s,;}&\]\']+)')
_URL_SECRET_RE = re.compile(
    r'(?i)([?&](?:signature|x-oss-signature[^&=]*|ossaccesskeyid|securitytoken|'
    r'signaturemethod|signatureversion|credential|expires|token)=)[^&\s]+')


def redact(text) -> str:
    """把 key: value 形式与 URL 签名参数里的敏感值替换成 ***，保留键名便于排查。"""
    s = str(text)

    def _mask_kv(m):
        prefix, raw = m.group(1), m.group(2)
        if raw[:1] in "\"'" and raw[-1:] == raw[:1]:
            return f"{prefix}{raw[0]}***{raw[0]}"
        return f"{prefix}***"

    try:
        s = _URL_SECRET_RE.sub(r"\1***", s)
        return _SECRET_RE.sub(_mask_kv, s)
    except Exception:
        return "日志脱敏失败，原始内容已隐藏"


class _RedactFilter(logging.Filter):
    def filter(self, record):
        try:
            record.msg = redact(record.getMessage())
            record.args = ()
        except Exception:
            # 过滤器内再次发日志会递归，直接替换当前记录，避免未脱敏内容落盘。
            record.msg = "日志格式化失败，原始内容已隐藏"
            record.args = ()
            record.exc_info = record.exc_text = record.stack_info = None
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
