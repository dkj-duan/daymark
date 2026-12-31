"""SSH 终端辅助：OSC 7 / 提示符当前目录（cwd）跟踪、输出脱敏与会话日志落盘。"""
from __future__ import annotations

import logging
import os
import posixpath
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
# 常见 shell 提示符结尾（包含 CentOS/RHEL 的 `(base) [root@VM-12-9-centos log]#` 等仅显示目录名的提示符）
_RE_ANY_PROMPT = re.compile(r"(?:^|[\s\]\)])[\]#$%>]\s*$")
# 提示符后紧跟回显的 cd 命令，如 `(base) [root@VM-12-9-centos ~]# cd /home/log/`
_RE_ECHOED_CD = re.compile(r"[\]#$%>]\s+(cd(?:\s+[^;&|\r\n]+)?)\s*(?:(?:&&|;).*)?$")
_RE_CD_ERR = re.compile(
    r"(?:No such file or directory|Not a directory|Permission denied|"
    r"can't cd|没有那个文件或目录|不是目录|权限不够|找不到路径)",
    re.IGNORECASE,
)


_RE_CSI_TOKEN = re.compile(r"\x1b\[([0-9;?]*)([@-~])")
_RE_OSC_TOKEN = re.compile(r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")
_RE_ESC_TOKEN = re.compile(r"\x1b[@-Z\\-_]")


def _replay_terminal_line(raw: str) -> str:
    """按单行 VT100/xterm 语义重放控制序列，精确还原 bash/readline 退格、Tab 响铃(\\x07)、
    光标左移(\\x1b[D)与行内清除(\\x1b[K / \\x1b[P)后的真实可见文本。"""
    buf: list[str] = []
    col = 0
    i = 0
    n = len(raw)
    while i < n:
        ch = raw[i]
        if ch == "\x1b":
            m = _RE_CSI_TOKEN.match(raw, i)
            if m:
                params_str, cmd = m.group(1), m.group(2)
                p0 = 0
                if params_str and not params_str.startswith("?"):
                    first = params_str.split(";", 1)[0]
                    if first.isdigit():
                        p0 = int(first)
                if cmd == "D":          # 光标左移
                    col = max(0, col - (p0 or 1))
                elif cmd == "C":        # 光标右移
                    col = min(len(buf), col + (p0 or 1))
                elif cmd == "G":        # 移到第 N 列（1-indexed）
                    col = max(0, min(len(buf), (p0 or 1) - 1))
                elif cmd == "K":        # 行内擦除
                    if p0 == 0:
                        del buf[col:]
                    elif p0 == 1:
                        for idx in range(min(col, len(buf))):
                            buf[idx] = " "
                    elif p0 == 2:
                        buf.clear()
                        col = 0
                elif cmd == "P":        # 删除光标处 N 个字符
                    del buf[col:col + (p0 or 1)]
                elif cmd == "@":        # 在光标处插入 N 个空格
                    cnt = min(64, p0 or 1)
                    buf[col:col] = [" "] * cnt
                i = m.end()
                continue
            m = _RE_OSC_TOKEN.match(raw, i)
            if m:
                i = m.end()
                continue
            m = _RE_ESC_TOKEN.match(raw, i)
            if m:
                i = m.end()
                continue
            i += 1
            continue
        if ch == "\r":
            col = 0
            i += 1
            continue
        if ch == "\x08":                # BS：光标左移 1 格（后续字符覆盖）
            col = max(0, col - 1)
            i += 1
            continue
        if ch == "\x7f":                # DEL
            if col > 0:
                col -= 1
                if col < len(buf):
                    del buf[col]
            i += 1
            continue
        if ch == "\t":
            ch = " "
        elif ord(ch) < 32:              # 丢弃 BEL (\x07) 等不可打印控制字符
            i += 1
            continue
        if col < len(buf):
            buf[col] = ch
        else:
            buf.append(ch)
        col += 1
        i += 1
    return "".join(buf)


def _normalize_prompt_path(raw: str) -> str | None:
    p = str(raw or "").strip()
    if p == "~" or p == "~/":
        return "~"
    if p.startswith("~/"):
        return p.rstrip("/") or "~"
    if p.startswith("/") and not p.startswith("//"):
        return "/" if p == "/" else p.rstrip("/")
    return None


def extract_cwd_stateful(chunk: bytes, current_cwd: str = "", prev_cwd: str = "",
                         total_len: int = 0, last_cd_pos: int = -1) -> tuple[str | None, int]:
    """从终端入站字节流中提取最新工作目录，返回 `(new_cwd, new_last_cd_pos)`。

    三级策略（兼顾 Ubuntu 全路径提示符与 CentOS/RHEL 短目录名提示符）：
    1. OSC 7（`\\x1b]7;file://...`）；
    2. 尾行提示符含 `~` / `~/...` / `/abs/path`；
    3. 尾行为任意 shell 提示符且紧邻上一行是无报错的回显 `cd <dir>` 命令（按绝对字节位去重，防相对 `cd ..` 重复计算）。
    """
    if not chunk:
        return None, last_cd_pos
    osc_matches = _RE_OSC7.findall(chunk)
    if osc_matches:
        try:
            raw_path = osc_matches[-1].decode("utf-8", "replace")
            path = unquote(raw_path).strip()
            if path.startswith("/"):
                return (path if len(path) == 1 else path.rstrip("/")), last_cd_pos
        except Exception as exc:
            log.debug("解析 OSC 7 路径失败：%s", exc)
    tail_bytes = chunk[-900:]
    base_offset = max(0, (total_len or len(chunk)) - len(tail_bytes))
    tail = tail_bytes.decode("utf-8", "replace")
    # 保留原始 ANSI 序列交给单行 VT100 重放器，避免提前剥离 \x1b[D / \x1b[K / \x1b[P 导致退格错位
    raw_lines = tail.split("\n")
    lines: list[tuple[int, str]] = []
    pos = base_offset
    for raw in raw_lines:
        norm = _replay_terminal_line(raw).strip()
        end_pos = pos + len(raw.encode("utf-8", "replace")) + 1
        if norm:
            lines.append((end_pos, norm))
        pos = end_pos
    if not lines:
        return None, last_cd_pos

    last_pos, last_line = lines[-1]
    m = _RE_PROMPT_PATH.search(last_line)
    if m:
        return _normalize_prompt_path(m.group(1)), last_pos

    # CentOS / RHEL / Alpine 等提示符只显示目录 basename（如 `(base) [root@VM-12-9-centos log]#`）：
    # 当最新一行是新提示符、且上一行是刚回显完的 `cd <target>` 命令（中间无报错行）时，推算真实目录。
    if len(lines) >= 2 and _RE_ANY_PROMPT.search(last_line):
        cd_pos, prev_line = lines[-2]
        if cd_pos > last_cd_pos and not _RE_CD_ERR.search(prev_line):
            cm = _RE_ECHOED_CD.search(prev_line)
            if cm:
                base = current_cwd
                # 若上一行提示符自身带 `~` 或 `/...`，优先用来当起点（解决首次登录立即相对 cd）
                pm_prev = _RE_PROMPT_PATH.search(prev_line[:cm.start() + 1])
                if pm_prev and not base:
                    base = _normalize_prompt_path(pm_prev.group(1)) or base
                next_cwd = track_cwd_from_input(base or "~", cm.group(1), prev_cwd=prev_cwd)
                if next_cwd:
                    return next_cwd, cd_pos
    return None, last_cd_pos


def extract_cwd_from_bytes(chunk: bytes) -> str | None:
    """无状态兼容入口：返回当前可识别的目录（支持 OSC 7 / 提示符路径 / 回显 cd）。"""
    cwd, _ = extract_cwd_stateful(chunk)
    return cwd


def track_cwd_from_input(current_cwd: str, cmd_text: str, prev_cwd: str = "") -> str | None:
    """解析 `cd <path>` 命令并推算目标目录（支持 ~ / ~/... / 绝对 / 相对 / `cd -`）。"""
    s = str(cmd_text or "").strip()
    if s == "cd":
        return "~"
    if not s.startswith("cd "):
        return None
    m = re.match(r"^cd\s+(?:--\s+)?(['\"]?)([^;&|\r\n]+?)\1\s*$", s)
    if not m:
        return None
    target = m.group(2).strip()
    if not target:
        return None
    if target == "-":
        return prev_cwd or None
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
        raw = re.sub(r"/{2,}", "/", f"{base}/{target}")
        joined = posixpath.normpath(raw)
        if joined.startswith("//"):
            joined = "/" + joined.lstrip("/")
        return "~" if joined == "/" else "~" + joined
    if current_cwd and current_cwd.startswith("/"):
        raw = re.sub(r"/{2,}", "/", f"{current_cwd}/{target}")
        joined = posixpath.normpath(raw)
        if joined.startswith("//"):
            joined = "/" + joined.lstrip("/")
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
