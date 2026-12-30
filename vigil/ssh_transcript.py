"""SSH 终端辅助：OSC 7 / 提示符当前目录（cwd）跟踪、输出脱敏与会话日志落盘。"""
from __future__ import annotations

import logging
import os
import re
import threading
import time
from urllib.parse import unquote

log = logging.getLogger("vigil.ssh_transcript")

MAX_TRANSCRIPT_CHARS = 200_000

# 匹配 OSC 7：\x1b]7;file://host/path(\x07 | \x1b\\)
_RE_OSC7 = re.compile(rb"\x1b\]7;file://[^/\x07\x1b]*(/[^\x07\x1b]*)(?:\x07|\x1b\\)")
# ANSI CSI / OSC / 单字符控制序列（导出日志与提示符解析前清理）
_RE_ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[@-Z\\-_]")
# 常见 shell 提示符尾部的路径：
#   weida@host:~/frontend-gateway$
#   weida@host:/home$
#   root@host:~#
#   [user@host /var/log]$
_RE_PROMPT_PATH = re.compile(
    r"(?:(?:^|[\s\[:])(?:[^\s@:\[\]]+@[^\s:\[\]]+:)?|\[[^\]]+[\s:])"
    r"(~(?:/[^\s#$%>:\[\]]{0,240})?|/[^\s#$%>:\[\]]{0,240})"
    r"(?:\s*[\]#$%>])\s*$"
)


def _normalize_prompt_path(raw: str) -> str | None:
    p = str(raw or "").strip()
    if p == "~" or p == "~/":
        return "~"
    if p.startswith("~/"):
        return p.rstrip("/") or "~"
    if p.startswith("/") and not p.startswith("//"):
        return "/" if p == "/" else p.rstrip("/")
    return None


def extract_cwd_from_bytes(chunk: bytes) -> str | None:
    """从终端入站字节流中提取最新工作目录（优先 OSC 7，次选常见 prompt 路径，支持 ~ 与 ~/...）。"""
    if not chunk:
        return None
    osc_matches = _RE_OSC7.findall(chunk)
    if osc_matches:
        try:
            raw_path = osc_matches[-1].decode("utf-8", "replace")
            path = unquote(raw_path).strip()
            if path.startswith("/"):
                return path if len(path) == 1 else path.rstrip("/")
        except Exception as exc:
            log.debug("解析 OSC 7 路径失败：%s", exc)
    # 回退：只看最近 600 字节的纯文本尾行
    tail = chunk[-600:].decode("utf-8", "replace")
    clean = _RE_ANSI.sub("", tail).replace("\r", "\n")
    lines = [ln for ln in clean.splitlines() if ln.strip()]
    if not lines:
        return None
    last = lines[-1]
    m = _RE_PROMPT_PATH.search(last)
    if m:
        return _normalize_prompt_path(m.group(1))
    return None


def track_cwd_from_input(current_cwd: str, cmd_text: str) -> str | None:
    """当用户在输入栏或命令行执行简单 `cd <path>` 时做轻量 cwd 预测（支持 ~ / ~/... / 绝对 / 相对路径）。"""
    s = str(cmd_text or "").strip()
    if s == "cd":
        return "~"
    if not s.startswith("cd "):
        return None
    m = re.match(r"^cd\s+(['\"]?)([^;&|\r\n]+?)\1\s*$", s)
    if not m:
        return None
    target = m.group(2).strip()
    if not target or target == "-":
        return None
    if target == "~" or target == "~/":
        return "~"
    if target.startswith("~/"):
        norm = re.sub(r"/{2,}", "/", target)
        return norm.rstrip("/") or "~"
    if target.startswith("/"):
        norm = re.sub(r"/{2,}", "/", target)
        return "/" if norm == "/" else norm.rstrip("/")
    if current_cwd == "~" or current_cwd.startswith("~/"):
        base = "/" if current_cwd == "~" else "/" + current_cwd[2:]
        joined = os.path.normpath(base + "/" + target).replace("\\", "/")
        return "~" if joined == "/" else "~" + joined
    if current_cwd and current_cwd.startswith("/"):
        joined = os.path.normpath(current_cwd + "/" + target).replace("\\", "/")
        return joined if joined.startswith("/") else None
    return None


def sanitize_transcript(raw_bytes: bytes, max_chars: int = MAX_TRANSCRIPT_CHARS) -> str:
    """将终端原始缓冲转为干净的纯文本日志，并调用统一脱敏正则抹除密钥/密码。"""
    from .history_qa import redact_secrets

    text = (raw_bytes or b"").decode("utf-8", "replace")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = _RE_ANSI.sub("", text)
    # 去掉其余不可打印控制字符（保留 \n 和 \t）
    text = "".join(ch for ch in text if ch in ("\n", "\t") or ord(ch) >= 32)
    text = redact_secrets(text)
    if len(text) > max_chars:
        text = "…（已省略更早输出）…\n" + text[-max_chars:]
    return text.strip()


def _safe_filename(name: str) -> str:
    clean = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", str(name or "ssh")).strip(" ._")
    return (clean or "ssh")[:64]


class SessionTranscriptRecorder:
    """单会话自动日志落盘记录器（线程安全、脱敏写入）。"""

    def __init__(self, log_dir: str, label: str):
        os.makedirs(log_dir, exist_ok=True)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        self.path = os.path.join(log_dir, f"{_safe_filename(label)}-{stamp}.log")
        self._lock = threading.Lock()
        self._bytes = 0
        self._fh = open(self.path, "a", encoding="utf-8", newline="\n")
        self._fh.write(f"# 日迹 SSH 会话记录 · {label} · {time.strftime('%Y-%m-%d %H:%M:%S')}\n\n")
        self._fh.flush()

    def write(self, raw_bytes: bytes) -> None:
        if not raw_bytes:
            return
        clean = sanitize_transcript(raw_bytes, max_chars=64_000)
        if not clean:
            return
        with self._lock:
            if self._fh is None:
                return
            try:
                self._fh.write(clean + "\n")
                self._fh.flush()
                self._bytes += len(clean.encode("utf-8"))
            except OSError as exc:
                log.warning("写入 SSH 会话日志失败（%s）：%s", self.path, exc)

    def info(self) -> dict:
        return {"recording": self._fh is not None, "path": self.path, "bytes": self._bytes}

    def close(self) -> dict:
        with self._lock:
            fh = self._fh
            self._fh = None
        if fh is not None:
            try:
                fh.write(f"\n# 结束 · {time.strftime('%Y-%m-%d %H:%M:%S')}\n")
                fh.close()
            except OSError as exc:
                log.warning("关闭 SSH 会话日志失败（%s）：%s", self.path, exc)
        return {"recording": False, "path": self.path, "bytes": self._bytes}
