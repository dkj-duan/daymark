"""SSH AI 「安全协作操控模式」引擎。

设计原则（生产环境安全优先）：
1. 默认零信任：任何无法严格证明为「只读」的命令都归类为 write 或 danger，必须人工确认；
2. 高危操作（rm/mkfs/reboot/防火墙/停关键服务/改 /etc/ssh、/etc/sudoers 等）
   永不自动放行，也不可加入「本会话允许同类」，每次必须显式确认；
3. 命令链分段审计：按 ; && || | 换行拆分逐段校验，出现命令替换 $() / 反引号 /
   重定向 > / 危险参数（find -exec/-delete、sed -i、awk 写文件等）立即升级风险；
4. 所有发往模型的终端输出、诊断快照与远端文件内容一律先去 ANSI 再做敏感信息脱敏；
5. 远端文件写入前先拉取现状生成 Unified Diff 供确认，落盘前自动创建 .daymark-bak-*
   时间戳备份，并携带 expect_mtime 乐观锁防并发覆盖；
6. 严格步数上限（12 轮 / 16 次工具调用）、命令超时与交互式密码提示检测，
   用户随时可一键停止并接管终端。
"""
from __future__ import annotations

import datetime as _dt
import difflib
import json
import logging
import re
import shlex
import threading
import time
import uuid
from typing import Any

from . import ssh_tools

log = logging.getLogger("vigil.ssh_ai_agent")

MAX_AGENT_TURNS = 20
MAX_AGENT_CALLS = 16
MAX_OUTPUT_CHARS = 10_000
MAX_DIFF_CHARS = 12_000
APPROVAL_TIMEOUT_SEC = 600.0
DEFAULT_CMD_TIMEOUT = 15
MAX_CMD_TIMEOUT = 60

# 安全按键映射（send_keys 工具白名单）
SAFE_KEYS: dict[str, tuple[str, str, str]] = {
    # key_id: (bytes_str, label, risk)
    "ctrl_c": ("\x03", "Ctrl+C（中断当前命令）", "readonly"),
    "q": ("q", "q（退出分页/查看器）", "readonly"),
    "enter": ("\n", "Enter（回车）", "write"),
    "space": (" ", "Space（空格）", "write"),
    "escape": ("\x1b", "Esc", "write"),
    "ctrl_d": ("\x04", "Ctrl+D（EOF/可能退出会话）", "danger"),
    "ctrl_z": ("\x1a", "Ctrl+Z（挂起进程）", "write"),
}

_RE_ANSI = re.compile(
    r"\x1b(?:\][^\x07\x1b]*(?:\x07|\x1b\\)|\[[0-?]*[ -/]*[@-~]|[@-Z\\-_])"
)

# 敏感信息脱敏规则（发往模型前强制替换）
_REDACT_RULES: tuple[tuple[re.Pattern, str], ...] = (
    (re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----.*?-----END [A-Z0-9 ]*PRIVATE KEY-----", re.S),
     "[已脱敏:私钥内容]"),
    (re.compile(r"(?i)(authorization\s*:\s*bearer\s+)[^\s\"']+"), r"\1[已脱敏]"),
    (re.compile(r"(?i)(?<![A-Za-z0-9_.-])([A-Za-z0-9_.-]*(?:api[_-]?key|access[_-]?key|secret[_-]?key|auth[_-]?token|"
                r"password|passwd|pwd|pass|secret|token)\s*[:=]\s*)"
                r"([\"']?)([^\s\"'#,;]{3,})(\2)"),
     r"\1\2[已脱敏]\4"),
    (re.compile(r"\b(AKIA[0-9A-Z]{16})\b"), "[已脱敏:AWS_KEY]"),
    (re.compile(r"\b(sk-[A-Za-z0-9_-]{16,})\b"), "[已脱敏:API_KEY]"),
    (re.compile(r"\b(gh[pousr]_[A-Za-z0-9]{20,})\b"), "[已脱敏:GH_TOKEN]"),
    (re.compile(r"(?i)(mysql|postgres(?:ql)?|redis|mongodb)://([^:\s/]+):([^@\s/]+)@"),
     r"\1://\2:[已脱敏]@"),
)

# 交互式等待/密码提示检测
_RE_INTERACTIVE = re.compile(
    r"(?im)(?:\[sudo\]\s*password\s*for|enter\s+passphrase|"
    r"^\s*password\s*:\s*$|\(y/n\)|\[y/n\]|\[Y/n\]|\[y/N\]|"
    r"are you sure you want to continue connecting|"
    r"press enter to continue|do you want to continue)",
)

# 额外的生产环境高危命令规则（叠加在 ssh_tools.scan_dangerous_command 之上）
_EXTRA_DANGER_RULES: tuple[tuple[str, str], ...] = (
    (r"(?:^|[;&|\s])rm\s+", "删除文件或目录（rm）"),
    (r"(?:^|[;&|\s])(?:unlink|shred|wipefs|sfdisk|fdisk|parted)\b", "删除或磁盘分区操作"),
    (r"(?:^|[;&|\s])truncate\s+", "截断清空文件（truncate）"),
    (r"(?:^|[;&|\s])(?:kill|pkill|killall)\b", "终止进程（kill/pkill/killall）"),
    (r"(?:^|[;&|\s])systemctl\s+(?:stop|disable|mask|poweroff|halt|reboot)\b",
     "停止/禁用系统服务或关机重启"),
    (r"(?:^|[;&|\s])docker\s+(?:rm|rmi|stop|kill|system\s+prune|volume\s+rm|compose\s+down)\b",
     "停止或删除 Docker 容器/镜像/卷"),
    (r"(?:^|[;&|\s])kubectl\s+(?:delete|drain|cordon|scale)\b", "Kubernetes 破坏性/扩缩容操作"),
    (r"(?:^|[;&|\s])(?:userdel|usermod|groupdel|passwd|chpasswd|visudo)\b", "修改系统用户或权限"),
    (r"(?:^|[;&|\s])crontab\s+-r\b", "清空定时任务（crontab -r）"),
    (r"(?:^|[;&|\s])(?:iptables|ip6tables|nft|ufw|firewall-cmd)\b", "防火墙规则变更"),
    (r"(?:^|[;&|\s])chmod\s+(?:-R\s+)?(?:777|a\+rwx)\b", "大范围放开文件权限（chmod 777）"),
    (r"(?:^|[;&|\s])chown\s+-R\b", "递归修改文件属主（chown -R）"),
    (r"(?:^|[;&|\s])(?:curl|wget)\b[^;\n]*\|\s*(?:sudo\s+)?(?:sh|bash|zsh|python3?)\b",
     "下载远程脚本直接执行"),
    (r"(?i)\b(?:drop\s+(?:table|database|schema)|truncate\s+table|delete\s+from)\b",
     "数据库删除/清空语句"),
    (r">\s*/etc/|>>\s*/etc/", "重定向写入 /etc 系统配置目录"),
)

# 严格只读命令白名单（单个命令段的程序名）。
# 光看程序名判不了只读的不进这张表，由 _param_reason 按参数逐个判：
# hostname / date / env / sort / tree / uniq / sar；ifconfig、dmesg 则一律按变更处理。
_READONLY_CMDS = frozenset({
    "ls", "ll", "la", "dir", "pwd", "whoami", "id", "groups",
    "uname", "uptime", "cal", "which", "whereis", "type", "stat",
    "file", "readlink", "realpath", "du", "df", "free", "nproc", "lscpu",
    "lsblk", "lsmod", "lsof", "printenv", "ps", "pgrep", "ss",
    "netstat", "dig", "nslookup", "host", "cat", "head", "tail",
    "wc", "grep", "egrep", "fgrep", "zgrep", "zcat", "cut",
    "tr", "jq", "echo", "printf", "basename", "dirname", "md5sum",
    "sha256sum", "sha1sum", "diff", "cmp", "last", "who", "w",
    "ulimit", "vmstat", "iostat", "mpstat",
    "test", "[", "true", "false",
})
# 需要按参数再筛一遍的程序名（_param_reason 返回空才算只读）
_PARAM_CHECKED_CMDS = frozenset({"env", "hostname", "date", "sort", "tree", "uniq", "sar"})

# 子命令级只读白名单
_READONLY_SUBCMDS: dict[str, frozenset[str]] = {
    "systemctl": frozenset({
        "status", "is-active", "is-enabled", "is-failed", "list-units",
        "list-unit-files", "list-timers", "list-sockets", "show", "cat",
    }),
    "journalctl": None,  # 单独按参数禁写
    "ip": frozenset({"addr", "a", "route", "r", "link", "l", "neigh", "n", "-br", "-s"}),
    "docker": frozenset({"ps", "images", "inspect", "logs", "stats", "info", "version", "top", "network", "volume", "port"}),
    "kubectl": frozenset({"get", "describe", "logs", "top", "version", "cluster-info"}),
    "git": frozenset({"status", "log", "diff", "show", "branch", "tag", "rev-parse", "remote"}),
    "nginx": frozenset({"-t", "-T", "-v", "-V"}),
    "apachectl": frozenset({"-t", "-S", "-M", "-v", "-V"}),
    "sshd": frozenset({"-t", "-T"}),
    "crontab": frozenset({"-l"}),
    "apt": frozenset({"list", "show", "search"}),
    "apt-cache": frozenset({"policy", "show", "search", "depends"}),
    "yum": frozenset({"list", "info", "search"}),
    "dnf": frozenset({"list", "info", "search"}),
    "rpm": frozenset({"-qa", "-qi", "-ql", "-qf", "-q"}),
    "dpkg": frozenset({"-l", "-s", "-L", "-S"}),
    "pip": frozenset({"list", "show", "freeze"}),
    "pip3": frozenset({"list", "show", "freeze"}),
    "node": frozenset({"-v", "--version"}),
    "python": frozenset({"-V", "--version"}),
    "python3": frozenset({"-V", "--version"}),
    "go": frozenset({"version"}),
    "java": frozenset({"-version"}),
    "mysql": frozenset({"--version"}),
    "redis-cli": frozenset({"ping", "info"}),
    "ufw": frozenset({"status"}),
    "firewall-cmd": frozenset({"--state", "--list-all", "--list-ports", "--list-services"}),
    "top": frozenset({"-bn1", "-b"}),
    "ping": frozenset({"-c"}),
    "find": None,  # 单独禁 -exec/-delete/-ok/-fprint
    "sed": None,   # 单独禁 -i
}

_SENSITIVE_PATH_RE = re.compile(
    r"(?i)(?:^|/)(?:\.env(?:\.[^/]*)?|id_(?:rsa|dsa|ecdsa|ed25519)(?:\.pub)?"
    # 密钥文件的备份副本同样是密钥：id_rsa.bak / id_ed25519.old 不能靠加后缀绕过
    r"(?:[.\-_~](?:bak|old|orig|original|backup|copy|tmp|save|swp|rej|txt|key))*|"
    r"shadow|gshadow|sudoers(?:\.d(?:/|$))?|credentials|authorized_keys|"
    r"\.aws/|\.ssh/|\.gnupg/|[^/]*\.(?:pem|key|p12|pfx|keystore|jks))$"
)
_CRITICAL_WRITE_PREFIXES = (
    "/etc/passwd", "/etc/shadow", "/etc/gshadow", "/etc/sudoers",
    "/etc/ssh/", "/etc/fstab", "/etc/hosts", "/boot/", "/root/.ssh/",
    "/usr/bin/", "/usr/sbin/", "/bin/", "/sbin/",
)

_RE_SHELL_SUBST = re.compile(r"\$\(|`")
# 清掉 2>/dev/null、2>&1 之后只要还剩一个 > 就是重定向，含 1>、2>、>> 这类带 fd
# 前缀的写法（早先的 (?<![0-9])> 恰好把 `ls 2>/tmp/y` 漏成只读）；<( 是进程替换，
# 括号里的命令照样会跑
_RE_SHELL_REDIR = re.compile(r">|<\(")
# sed 的 e（执行命令）与 w / W（写文件）：出现在表达式开头、; { } 换行之后，
# 或者作为 s/// 的标志位
_SED_WRITE_CMD_RE = re.compile(
    r"(?:^|[;{}\n])\s*(?:/[^/\n]*/|/[^/\n]*/,/[^/\n]*/|\$|\d+(?:,\d*)?)?\s*[!]?\s*[ewW](?![A-Za-z])")
_SED_S_FLAG_RE = re.compile(
    r"s([^\w\s\n])(?:\\.|(?!\1).)*\1(?:\\.|(?!\1).)*\1[A-Za-z]*[ew]")
# ip 的变更动作：`ip link set eth0 down` 的子命令 link 本身在只读名单里，得看后面的动词
_IP_MUTATING = frozenset({"add", "del", "delete", "set", "flush", "replace",
                          "change", "append", "chaddr"})
_GIT_MUTATING_SUBS = frozenset({"branch", "tag", "remote"})
_GIT_MUTATING_FLAGS = {
    "branch": {"-d", "-D", "--delete", "-m", "-M", "--move", "-b", "-B", "-c", "-C",
               "--create", "--copy", "-u", "--set-upstream", "--unset-upstream",
               "--edit-description"},
    "tag": {"-d", "-D", "--delete", "-a", "--annotate", "-s", "--sign", "-f", "--force",
            "-u", "--local-user", "-m", "--message", "-F", "--file"},
}
_GIT_REMOTE_MUTATING = frozenset({"add", "remove", "rm", "rename", "set-url",
                                  "set-head", "prune", "update"})


def strip_ansi(text: str) -> str:
    return _RE_ANSI.sub("", str(text or ""))


def redact_secrets(text: str) -> str:
    """对终端输出 / 快照 / 远端文件做敏感信息遮罩，避免私钥或密码发给模型。"""
    out = str(text or "")
    for pat, repl in _REDACT_RULES:
        out = pat.sub(repl, out)
    return out


def detect_interactive_prompt(text: str) -> bool:
    tail = "\n".join(strip_ansi(text).splitlines()[-6:])
    return bool(_RE_INTERACTIVE.search(tail))


def _split_segments(command: str) -> list[str]:
    """按 ; && || | 换行拆分 shell 命令段（保留引号内容）。"""
    segs: list[str] = []
    cur: list[str] = []
    quote = ""
    i = 0
    s = str(command or "")
    n = len(s)
    while i < n:
        ch = s[i]
        if quote:
            cur.append(ch)
            if ch == quote and (quote == "'" or (i > 0 and s[i - 1] != "\\")):
                quote = ""
            i += 1
            continue
        if ch in ("'", '"'):
            quote = ch
            cur.append(ch)
            i += 1
            continue
        if ch in (";", "\n", "\r"):
            seg = "".join(cur).strip()
            if seg:
                segs.append(seg)
            cur = []
            i += 1
            continue
        if ch == "|":
            seg = "".join(cur).strip()
            if seg:
                segs.append(seg)
            cur = []
            i += 2 if i + 1 < n and s[i + 1] == "|" else 1
            continue
        if ch == "&":
            # && 是逻辑与；>& <& &> 是重定向记号；其余单个 & 是「后台执行」，和 ;
            # 一样是命令分隔符——不拆的话 `true & nc -e ...` 整段被当成 true 的参数放行
            nxt = s[i + 1] if i + 1 < n else ""
            prv = s[i - 1] if i > 0 else ""
            if nxt in (">", "<") or prv in (">", "<"):
                cur.append(ch)
                i += 1
                continue
            seg = "".join(cur).strip()
            if seg:
                segs.append(seg)
            cur = []
            i += 2 if nxt == "&" else 1
            continue
        cur.append(ch)
        i += 1
    last = "".join(cur).strip()
    if last:
        segs.append(last)
    return segs


def _git_param_reason(rest: list[str]) -> str:
    """git 只读子命令里藏着写操作的写法：branch/tag 带名字就是新建、-D 是删，
    remote 的 add/remove/set-url 改配置，log/diff/show 的 --output 写文件。"""
    sub, args = rest[0], rest[1:]
    if sub in ("branch", "tag"):
        if any(not a.startswith("-") for a in args):
            return f"git {sub} 带名称参数会新建{'分支' if sub == 'branch' else '标签'}"
        if any(a.split("=", 1)[0] in _GIT_MUTATING_FLAGS[sub] for a in args):
            return f"git {sub} 含删除 / 改名 / 签名参数"
    elif sub == "remote":
        if args and args[0] in _GIT_REMOTE_MUTATING:
            return f"git remote {args[0]} 会改写仓库配置"
    elif any(a.startswith("--output") for a in args):
        return "git 的 --output 会写文件"
    return ""


def _param_reason(prog: str, rest: list[str]) -> str:
    """光看程序名判不了只读的命令：按参数再筛一遍，非空返回值表示「有写操作嫌疑」。
    ip / git 的子命令已经由调用方校验过，这里只看子命令后面的参数。"""
    if prog == "git":
        return _git_param_reason(rest) if rest else ""
    if prog == "ip":
        if any(t in _IP_MUTATING for t in rest[1:]):
            return "ip 含变更动作（add/del/set/flush…）"
        return ""
    if prog == "env":
        i = 0
        while i < len(rest) and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", rest[i]):
            i += 1
        if i < len(rest):
            return "env 会执行后面的命令（env bash x.sh）"
    elif prog == "hostname":
        if any(not t.startswith("-") or t in ("-F", "--file", "-b", "--boot") for t in rest):
            return "hostname 带名称或 -F 会改主机名"
    elif prog == "date":
        if any(t in ("-s", "--set") or t.startswith("--set=") for t in rest):
            return "date -s 会改系统时间"
    elif prog in ("sort", "tree", "sar"):
        if any(t.startswith(("-o", "--output")) for t in rest):
            return f"{prog} 的 -o 会写文件"
    elif prog == "uniq":
        if sum(1 for t in rest if not t.startswith("-")) > 1:
            return "uniq 的第二个文件参数是输出文件"
    return ""


def _is_segment_readonly(seg: str) -> tuple[bool, str]:
    """严格判定单个命令段是否绝对只读。拿不准一律返回 False。"""
    raw = seg.strip()
    if not raw:
        return True, ""
    if raw.startswith("#"):
        return True, ""
    # 剥离纯粹丢弃报错的 2>/dev/null / 2>&1 再检查重定向
    cleaned = re.sub(r"\b2>\s*/dev/null\b|\b2>&1\b", "", raw).strip()
    if _RE_SHELL_REDIR.search(cleaned):
        return False, "包含输出重定向"
    if _RE_SHELL_SUBST.search(cleaned):
        return False, "包含命令替换"
    try:
        tokens = shlex.split(cleaned, posix=True)
    except ValueError:
        return False, "命令引号无法解析，按变更处理"
    if not tokens:
        return True, ""

    # 跳过前导环境变量赋值（如 LANG=C）
    idx = 0
    while idx < len(tokens) and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", tokens[idx]):
        idx += 1
    if idx >= len(tokens):
        return False, "环境变量赋值"

    prog = tokens[idx].rsplit("/", 1)[-1]
    rest = tokens[idx + 1:]

    if prog in ("sudo", "su", "doas"):
        return False, "涉及提权（sudo/su）"
    if prog == "find":
        if any(t.startswith(("-exec", "-ok", "-delete", "-fprint", "-fls")) for t in rest):
            return False, "find 包含执行或删除参数"
        return True, ""
    if prog == "sed":
        if any(t == "-i" or t.startswith("-i") or t.startswith("--in-place")
               or t.startswith("-f") or t.startswith("--file") for t in rest):
            return False, "sed 的 -i / -f 会原地改文件或从文件读脚本"
        for t in rest:
            if t.startswith("-e"):
                t = t[2:]
            elif t.startswith("--expression="):
                t = t.split("=", 1)[1]
            elif t.startswith("-"):
                continue
            if _SED_WRITE_CMD_RE.search(t) or _SED_S_FLAG_RE.search(t):
                return False, "sed 脚本含 e（执行命令）或 w（写文件）"
        return True, ""
    if prog in _PARAM_CHECKED_CMDS:
        reason = _param_reason(prog, rest)
        return (False, reason) if reason else (True, "")
    if prog == "journalctl":
        bad_flags = {"--rotate", "--vacuum-time", "--vacuum-size", "--vacuum-files", "--flush", "--sync"}
        if any(t.split("=", 1)[0] in bad_flags for t in rest):
            return False, "journalctl 包含日志清理/轮转参数"
        return True, ""
    if prog == "docker":
        if not rest:
            return False, "docker 命令不完整"
        sub = rest[0]
        if sub in ("network", "volume"):
            return (len(rest) >= 2 and rest[1] in ("ls", "inspect")), "docker 变更操作"
        if sub == "compose":
            if len(rest) >= 2 and rest[1] == "logs" and any(t in ("-f", "--follow") for t in rest):
                return False, "docker compose logs -f 会持续阻塞"
            return (len(rest) >= 2 and rest[1] in ("ps", "logs", "config", "images")), "docker compose 变更操作"
        if sub == "logs" and any(t in ("-f", "--follow") for t in rest):
            return False, "docker logs -f 会持续阻塞"
        return (sub in _READONLY_SUBCMDS["docker"]), f"docker {sub} 属于变更操作"
    if prog == "service":
        return (len(rest) >= 2 and rest[1] == "status"), "service 非只读操作"
    if prog == "top":
        return ("-b" in rest or "-bn1" in rest or ("-n" in rest and "-b" in rest)), "交互式 top 需加 -b -n1"
    if prog == "ping":
        return ("-c" in rest), "ping 必须带 -c 次数限制"
    if prog == "redis-cli":
        return (len(rest) >= 1 and rest[0].lower() in ("ping", "info")), "redis-cli 非只读命令"
    if prog == "tail":
        if any(t in ("-f", "-F", "--follow") or t.startswith("--follow=") for t in rest):
            return False, "tail -f 会持续阻塞输出"
        return True, ""
    if prog in _READONLY_SUBCMDS:
        allowed = _READONLY_SUBCMDS[prog]
        if allowed is not None:
            if not rest or rest[0] not in allowed:
                return False, f"{prog} 子命令不属于只读白名单"
            extra = _param_reason(prog, rest)
            if extra:
                return False, extra
            # 防止 docker logs -f / kubectl logs -f 阻塞
            if prog == "kubectl" and rest[0] == "logs" and any(t in ("-f", "--follow") for t in rest):
                return False, "kubectl logs -f 会持续阻塞"
            if prog == "docker" and rest[0] == "logs" and any(t in ("-f", "--follow") for t in rest):
                return False, "docker logs -f 会持续阻塞"
        return True, ""
    if prog in _READONLY_CMDS:
        return True, ""
    return False, f"命令「{prog}」不在只读白名单内"


def classify_command(command: str) -> dict:
    """严格风险分级：readonly / write / danger。"""
    text = str(command or "").strip()
    if not text:
        return {"risk": "danger", "reasons": ["命令为空"]}

    reasons: list[str] = []
    # 1. 复用现有危险命令扫描
    scan = ssh_tools.scan_dangerous_command(text)
    if scan.get("danger"):
        return {"risk": "danger", "reasons": list(scan.get("reasons") or ["命中高危命令规则"])}
    if scan.get("warned"):
        reasons.extend(scan.get("reasons") or [])

    # 2. 叠加生产环境高危规则
    for pat, why in _EXTRA_DANGER_RULES:
        if re.search(pat, text):
            reasons.append(f"【高危】{why}")
    if any(r.startswith("【高危】") for r in reasons):
        return {"risk": "danger", "reasons": list(dict.fromkeys(reasons))}

    # 3. 逐段检查只读白名单
    segments = _split_segments(text)
    if not segments:
        return {"risk": "danger", "reasons": ["空命令"]}
    for seg in segments:
        ok, why = _is_segment_readonly(seg)
        if not ok:
            if why:
                reasons.append(why)
            # 若涉及敏感文件读取，升级为 danger（防明文凭据外泄）
            if _SENSITIVE_PATH_RE.search(seg):
                reasons.append("【高危】涉及敏感凭据或密钥文件路径")
                return {"risk": "danger", "reasons": list(dict.fromkeys(reasons))}
            return {"risk": "write", "reasons": list(dict.fromkeys(reasons)) or ["涉及状态变更"]}

    # 即便是 cat/grep，读取敏感密钥路径也要强制人工确认
    if _SENSITIVE_PATH_RE.search(text):
        return {"risk": "danger", "reasons": ["【高危】读取敏感凭据或密钥文件需要确认"]}
    return {"risk": "readonly", "reasons": []}


def classify_remote_path(path: str, op: str = "read") -> dict:
    p = str(path or "").replace("\\", "/").strip()
    if not p.startswith("/") or "\x00" in p:
        return {"risk": "danger", "reasons": ["非法远端绝对路径"]}
    reasons: list[str] = []
    if op == "write":
        if any(p == pref.rstrip("/") or p.startswith(pref) for pref in _CRITICAL_WRITE_PREFIXES):
            return {"risk": "danger", "reasons": [f"【高危】写入系统关键路径：{p}"]}
        if _SENSITIVE_PATH_RE.search(p):
            return {"risk": "danger", "reasons": [f"【高危】修改敏感凭据文件：{p}"]}
        return {"risk": "write", "reasons": ["修改远端文件（将先备份 .daymark-bak-*）"]}
    if _SENSITIVE_PATH_RE.search(p):
        return {"risk": "danger", "reasons": ["【高危】读取敏感凭据/密钥文件（输出会自动脱敏）"]}
    return {"risk": "readonly", "reasons": []}


def build_unified_diff(path: str, old_text: str, new_text: str) -> tuple[str, dict]:
    old_lines = old_text.splitlines(keepends=True)
    new_lines = new_text.splitlines(keepends=True)
    diff_lines = list(difflib.unified_diff(
        old_lines, new_lines,
        fromfile=f"a{path}", tofile=f"b{path}", n=3,
    ))
    added = sum(1 for ln in diff_lines if ln.startswith("+") and not ln.startswith("+++"))
    removed = sum(1 for ln in diff_lines if ln.startswith("-") and not ln.startswith("---"))
    diff_text = "".join(diff_lines)
    if len(diff_text) > MAX_DIFF_CHARS:
        diff_text = diff_text[:MAX_DIFF_CHARS] + f"\n…（差异过长，已截断，总长 {len(diff_text)} 字符）"
    return diff_text, {"added": added, "removed": removed}


# ==================== 工具定义（OpenAI Function Calling） ====================

SSH_AGENT_TOOLS: list[dict] = [
    {"type": "function", "function": {
        "name": "read_terminal",
        "description": "读取当前 SSH 终端窗口最近的屏幕输出（已去色并脱敏）。",
        "parameters": {"type": "object", "properties": {
            "kb": {"type": "integer", "description": "读取尾部多少 KB，默认 8，最大 32"}}}}},
    {"type": "function", "function": {
        "name": "diag_snapshot",
        "description": "采集整机只读体检快照（系统/负载/内存/磁盘/失败服务/错误日志/监听端口/Top 进程）。",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "run_command",
        "description": (
            "在当前 SSH 主机执行一条 Shell 命令并返回输出与退出码。"
            "只读排查命令会自动执行；变更或高危命令会暂停等待用户审批。"
            "请尽量使用简洁、带输出行数限制（如 head/tail -n 50）的非交互命令。"
        ),
        "parameters": {"type": "object", "properties": {
            "command": {"type": "string", "description": "要执行的完整 Shell 命令"},
            "reason": {"type": "string", "description": "一句简洁中文，说明为什么要执行这条命令"},
            "timeout_sec": {"type": "integer", "description": "超时秒数，默认 15，最大 60"},
            "target": {"type": "string", "enum": ["exec", "terminal"],
                       "description": "exec=独立通道（推荐，带退出码不污染终端）；terminal=直接在当前交互终端中执行"}},
            "required": ["command"]}}},
    {"type": "function", "function": {
        "name": "send_keys",
        "description": "向当前交互终端发送控制按键（例如用 ctrl_c 中断卡住的命令，或 q 退出 less）。",
        "parameters": {"type": "object", "properties": {
            "key": {"type": "string", "enum": list(SAFE_KEYS)},
            "reason": {"type": "string", "description": "说明按键目的"}},
            "required": ["key"]}}},
    {"type": "function", "function": {
        "name": "read_remote_file",
        "description": "通过 SFTP 安全读取远端 UTF-8 文本文件（支持指定行范围，自动脱敏）。",
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string", "description": "远端绝对路径，如 /etc/nginx/nginx.conf"},
            "start_line": {"type": "integer", "description": "起始行（1 起），留空从第 1 行读"},
            "end_line": {"type": "integer", "description": "结束行（含），留空最多读 250 行"}},
            "required": ["path"]}}},
    {"type": "function", "function": {
        "name": "write_remote_file",
        "description": (
            "通过 SFTP 原子写入远端 UTF-8 文本文件。"
            "必须先用 read_remote_file 查看原文件。系统会自动展示 Diff 给用户审批、"
            "创建 .daymark-bak-* 备份并校验 mtime 防止覆盖他人修改。"
        ),
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string", "description": "远端绝对路径"},
            "content": {"type": "string", "description": "写入后的完整文件内容"},
            "reason": {"type": "string", "description": "说明本次修改目的与影响"}},
            "required": ["path", "content"]}}},
]


def _parse_args(raw: str) -> dict:
    text = str(raw or "").strip()
    if not text:
        return {}
    try:
        val = json.loads(text)
    except ValueError:
        try:
            val, _ = json.JSONDecoder().raw_decode(text)
        except ValueError:
            return {}
    return val if isinstance(val, dict) else {}


def _echo_term(session, text: str) -> None:
    """把 AI 协作命令/输出实时回显到用户本地 SSH 终端窗口（不向远端 PTY 注入输入）。"""
    if not text or not hasattr(session, "append"):
        return
    try:
        normalized = str(text).replace("\r\n", "\n").replace("\n", "\r\n")
        session.append(normalized.encode("utf-8", "replace"))
    except Exception:
        log.debug("回显 AI 命令到终端窗口失败", exc_info=True)


def _exec_out_of_band(session, command: str, timeout: int,
                      *, on_chunk=None) -> tuple[str, int | None, bool]:
    """在独立 exec_command 通道执行命令，支持增量输出回调 on_chunk(text_delta)。
    返回 (脱敏清洗输出, 退出码, 是否超时)。"""
    chan = None
    try:
        stdin, stdout, stderr = session.client.exec_command(command, timeout=timeout)
        try:
            stdin.close()
        except Exception as _exc:
            log.debug("忽略非致命异常（%s）", _exc)
        chan = stdout.channel
        deadline = time.time() + timeout
        out_chunks: list[bytes] = []
        err_chunks: list[bytes] = []
        timed_out = False
        while True:
            got = False
            while chan.recv_ready():
                chunk = chan.recv(8192)
                out_chunks.append(chunk)
                got = True
                if on_chunk and chunk:
                    on_chunk(chunk.decode("utf-8", "replace"))
            while chan.recv_stderr_ready():
                chunk = chan.recv_stderr(8192)
                err_chunks.append(chunk)
                got = True
                if on_chunk and chunk:
                    on_chunk(chunk.decode("utf-8", "replace"))
            if chan.exit_status_ready() and not chan.recv_ready() and not chan.recv_stderr_ready():
                break
            if time.time() >= deadline:
                timed_out = True
                break
            if sum(len(c) for c in out_chunks) + sum(len(c) for c in err_chunks) > MAX_OUTPUT_CHARS * 4:
                break
            if not got:
                time.sleep(0.08)
        exit_code = chan.recv_exit_status() if chan.exit_status_ready() else None
        raw_out = b"".join(out_chunks).decode("utf-8", "replace")
        raw_err = b"".join(err_chunks).decode("utf-8", "replace")
        combined = raw_out
        if raw_err.strip():
            combined = (combined.rstrip() + ("\n" if combined.strip() else "") + "[stderr]\n" + raw_err.strip())
        combined = redact_secrets(strip_ansi(combined)).strip()
        if len(combined) > MAX_OUTPUT_CHARS:
            combined = combined[:MAX_OUTPUT_CHARS] + f"\n…（输出过长，已截断至 {MAX_OUTPUT_CHARS} 字符）"
        return combined, exit_code, timed_out
    finally:
        if chan is not None:
            try:
                chan.close()
            except Exception as _exc:
                log.debug("忽略非致命异常（%s）", _exc)


def _wait_approval(job: dict, payload: dict) -> str:
    """挂起等待前端确认，返回 once / session_write / deny / stop。"""
    ev = threading.Event()
    aid = uuid.uuid4().hex[:10]
    with job["lock"]:
        if job.get("stop_requested"):
            return "stop"
        job["approval_event"] = ev
        job["approval_decision"] = ""
        job["pending_approval"] = {**payload, "id": aid}
        job["status_label"] = "等待你的确认…"
        job["touch"] = time.time()

    decision = ""
    deadline = time.time() + APPROVAL_TIMEOUT_SEC
    while time.time() < deadline:
        if ev.wait(0.25):
            break
        with job["lock"]:
            if job.get("stop_requested"):
                decision = "stop"
                break
    else:
        decision = "deny"

    with job["lock"]:
        if decision != "stop":
            decision = str(job.get("approval_decision") or decision or "deny")
        if job.get("stop_requested"):
            decision = "stop"
        job["pending_approval"] = None
        job["approval_event"] = None
        job["approval_decision"] = ""
        job["status_label"] = "正在继续执行…"
        job["touch"] = time.time()
    return decision


def run_collab_agent(
    *,
    job: dict,
    manager,
    session_id: str,
    session_grants: set[str],
    messages: list[dict],
    cfg: dict,
    scene: dict,
    reports_mod,
    echo_to_terminal: bool = True,
) -> None:
    """在后台线程中运行 SSH AI「安全协作操控模式」主循环。"""
    from .settings_contract import int_limit

    temperature = scene.get("temperature")
    temp_val = temperature if temperature is not None and temperature >= 0 else 0.3
    max_tokens = scene.get("max_tokens")
    max_turns = max(1, min(50, int_limit(scene, "agent_turns", MAX_AGENT_TURNS)))
    calls_used = 0

    def _stopped() -> bool:
        with job["lock"]:
            return bool(job.get("stop_requested"))

    def _set_status(label: str) -> None:
        with job["lock"]:
            job["status_label"] = label
            job["touch"] = time.time()

    def _push_action(action: dict) -> int:
        with job["lock"]:
            actions = job.setdefault("actions", [])
            actions.append(action)
            job["touch"] = time.time()
            return len(actions) - 1

    def _patch_action(idx: int, **patch) -> None:
        with job["lock"]:
            actions = job.get("actions") or []
            if 0 <= idx < len(actions):
                actions[idx].update(patch)
            job["touch"] = time.time()

    try:
        for turn in range(max_turns):
            if _stopped():
                with job["lock"]:
                    job["text"] = (job.get("text") or "").rstrip() + "\n\n> 已停止协作操作，终端已交还给你。"
                    job["status_label"] = "已停止"
                    job["done"] = True
                return
            _set_status(f"正在思考（第 {turn + 1} 步）…")

            def _on_content(text: str) -> None:
                with job["lock"]:
                    job["text"] = text
                    job["touch"] = time.time()

            def _on_reasoning(text: str) -> None:
                with job["lock"]:
                    job["reasoning"] = text
                    job["touch"] = time.time()

            msg, err = reports_mod.llm_tool_turn(
                messages, cfg, tools=SSH_AGENT_TOOLS,
                temperature=temp_val, max_tokens=max_tokens,
                on_content=_on_content, on_reasoning=_on_reasoning,
                checkpoint=lambda: not _stopped(),
            )
            if _stopped():
                with job["lock"]:
                    job["text"] = (job.get("text") or "").rstrip() + "\n\n> 已停止协作操作，终端已交还给你。"
                    job["status_label"] = "已停止"
                    job["done"] = True
                return
            if err:
                with job["lock"]:
                    if not job.get("text"):
                        job["error"] = err
                    job["done"] = True
                    job["status_label"] = "出错"
                return

            calls = (msg or {}).get("tool_calls") or []
            content = str((msg or {}).get("content") or "")
            if content:
                with job["lock"]:
                    job["text"] = content
                    job["touch"] = time.time()
            if not calls:
                with job["lock"]:
                    job["status_label"] = "已完成"
                    job["done"] = True
                return

            messages.append(msg)
            for call in calls[:4]:
                if _stopped():
                    break
                if calls_used >= MAX_AGENT_CALLS:
                    messages.append({
                        "role": "tool", "tool_call_id": call.get("id"),
                        "content": f"已达到单轮最大工具调用次数（{MAX_AGENT_CALLS} 次），请基于已有结果直接总结并给出下一步建议。",
                    })
                    continue

                fn = call.get("function") or {}
                t_name = str(fn.get("name") or "")
                t_args = _parse_args(fn.get("arguments") or "")
                calls_used += 1
                tool_result = _handle_tool_call(
                    t_name=t_name, t_args=t_args,
                    job=job, manager=manager, session_id=session_id,
                    session_grants=session_grants,
                    push_action=_push_action, patch_action=_patch_action,
                    set_status=_set_status,
                    echo_to_terminal=echo_to_terminal,
                )
                messages.append({
                    "role": "tool",
                    "tool_call_id": call.get("id"),
                    "content": tool_result,
                })

            if calls_used >= MAX_AGENT_CALLS:
                messages.append({
                    "role": "system",
                    "content": "本轮工具调用次数已用完，请立即基于已知事实输出清晰结论，不再调用工具。",
                })

        with job["lock"]:
            if not job.get("text"):
                job["text"] = "已达到本轮最大协作步数（12 步），请查看上方操作记录后继续提问。"
            job["status_label"] = "达到步数上限"
            job["done"] = True
    except Exception as exc:
        log.exception("SSH AI 协作模式异常")
        with job["lock"]:
            job["error"] = f"协作模式异常：{exc}"
            job["status_label"] = "出错"
            job["done"] = True


def _handle_tool_call(
    *, t_name: str, t_args: dict, job: dict, manager, session_id: str,
    session_grants: set[str], push_action, patch_action, set_status,
    echo_to_terminal: bool = True,
) -> str:
    try:
        session = manager.get(session_id)
    except Exception as exc:
        return f"错误：当前 SSH 会话不可用（{exc}）"

    started = time.time()

    if t_name == "read_terminal":
        kb = max(2, min(32, int(t_args.get("kb") or 8)))
        idx = push_action({"tool": t_name, "risk": "readonly", "status": "running",
                           "target": f"最近 {kb}KB 终端输出", "reason": "读取当前终端上下文", "output": "", "ms": 0})
        set_status("正在读取终端输出…")
        with session.cond:
            raw = bytes(session.buffer[-1024 * kb:]).decode("utf-8", "replace")
        out = redact_secrets(strip_ansi(raw))[-MAX_OUTPUT_CHARS:]
        patch_action(idx, status="ok", output=out[:2000], ms=int((time.time() - started) * 1000))
        return out or "（终端当前无输出）"

    if t_name == "diag_snapshot":
        idx = push_action({"tool": t_name, "risk": "readonly", "status": "running",
                           "target": "整机只读体检快照", "reason": "采集系统状态", "output": "", "ms": 0})
        set_status("正在采集整机体检快照…")
        try:
            snap = redact_secrets(strip_ansi(manager.diag_snapshot(session_id)))[:MAX_OUTPUT_CHARS]
            patch_action(idx, status="ok", output=snap[:2000], ms=int((time.time() - started) * 1000))
            return snap
        except Exception as exc:
            patch_action(idx, status="error", output=str(exc), ms=int((time.time() - started) * 1000))
            return f"体检快照采集失败：{exc}"

    if t_name == "send_keys":
        key_id = str(t_args.get("key") or "")
        if key_id not in SAFE_KEYS:
            return f"错误：不支持的按键 {key_id}"
        seq, label, risk = SAFE_KEYS[key_id]
        reason = str(t_args.get("reason") or "").strip()[:160]
        if risk != "readonly":
            decision = _wait_approval(job, {
                "tool": t_name, "risk": risk, "title": "请求向终端发送按键",
                "target": label, "reasons": [reason] if reason else [],
                "diff": "", "stats": None, "backup_note": "",
                "can_allow_session": False,
            })
            if decision != "once":
                push_action({"tool": t_name, "risk": risk, "status": "denied",
                             "target": label, "reason": reason, "output": "用户已拒绝", "ms": 0})
                return "用户拒绝发送该按键。"
        idx = push_action({"tool": t_name, "risk": risk, "status": "running",
                           "target": label, "reason": reason, "output": "", "ms": 0})
        session.send(seq)
        time.sleep(0.4)
        with session.cond:
            tail = redact_secrets(strip_ansi(bytes(session.buffer[-2048:]).decode("utf-8", "replace")))
        patch_action(idx, status="ok", output=tail[-1000:], ms=int((time.time() - started) * 1000))
        return f"已发送 {label}。终端最新输出：\n{tail[-1500:]}"

    if t_name == "run_command":
        cmd = str(t_args.get("command") or "").strip()
        if not cmd:
            return "错误：command 不能为空"
        reason = str(t_args.get("reason") or "").strip()[:200]
        timeout_sec = max(3, min(MAX_CMD_TIMEOUT, int(t_args.get("timeout_sec") or DEFAULT_CMD_TIMEOUT)))
        target = str(t_args.get("target") or "exec")
        if target not in ("exec", "terminal"):
            target = "exec"

        cls = classify_command(cmd)
        risk = cls["risk"]
        # 严格闸门：danger 永不自动通过；write 需要一次授权或本会话授权
        need_approval = (
            risk == "danger"
            or (risk == "write" and "write_cmd" not in session_grants)
        )
        if need_approval:
            decision = _wait_approval(job, {
                "tool": t_name,
                "risk": risk,
                "title": "高危命令确认" if risk == "danger" else "变更命令确认",
                "target": cmd,
                "reasons": list(cls.get("reasons") or []) + ([f"目的：{reason}"] if reason else []),
                "diff": "",
                "stats": None,
                "backup_note": "请仔细核对命令影响与回退方案后再放行。" if risk == "danger" else "",
                "can_allow_session": risk == "write",
            })
            if decision == "stop":
                return "用户已停止协作模式。"
            if decision == "deny":
                push_action({"tool": t_name, "risk": risk, "status": "denied",
                             "target": cmd, "reason": reason, "output": "用户拒绝执行", "ms": 0})
                return "用户拒绝执行该命令，请换用更安全的方式或直接说明下一步建议。"
            if decision == "session_write" and risk == "write":
                session_grants.add("write_cmd")

        idx = push_action({"tool": t_name, "risk": risk, "status": "running",
                           "target": cmd, "reason": reason, "output": "",
                           "echoed": bool(echo_to_terminal), "ms": 0})
        set_status("正在执行只读命令…" if risk == "readonly" else "正在执行已确认命令…")
        risk_meta = {
            "readonly": ("\x1b[36m", "只读"),
            "write": ("\x1b[33m", "变更"),
            "danger": ("\x1b[31m", "高危"),
        }
        r_color, r_label = risk_meta.get(risk, ("\x1b[36m", risk))
        try:
            if target == "terminal":
                res = session.run_and_capture(cmd, timeout=float(timeout_sec))
                out = redact_secrets(strip_ansi(str(res.get("output") or "")))[:MAX_OUTPUT_CHARS]
                timed_out = bool(res.get("timed_out"))
                exit_code = None
            else:
                if echo_to_terminal:
                    _echo_term(session, f"\n{r_color}╭─ [AI 协作 · {r_label}] $ {cmd}\x1b[0m\n")
                live_buf: list[str] = []
                last_flush = [0.0]

                def _on_chunk(delta: str) -> None:
                    safe_delta = redact_secrets(delta)
                    if echo_to_terminal:
                        _echo_term(session, safe_delta)
                    live_buf.append(redact_secrets(strip_ansi(delta)))
                    now_t = time.time()
                    if now_t - last_flush[0] >= 0.15:
                        last_flush[0] = now_t
                        partial = "".join(live_buf)[-3000:]
                        patch_action(idx, output=partial)

                out, exit_code, timed_out = _exec_out_of_band(
                    session, cmd, timeout_sec, on_chunk=_on_chunk)
                if echo_to_terminal:
                    elapsed_ms = int((time.time() - started) * 1000)
                    if timed_out:
                        _echo_term(session, f"\n\x1b[33m╰─ [AI 协作] 执行超时（{elapsed_ms}ms）\x1b[0m\n")
                    elif exit_code in (None, 0):
                        _echo_term(session, f"\n\x1b[32m╰─ [AI 协作] 完成 · rc={exit_code if exit_code is not None else 0} · {elapsed_ms}ms\x1b[0m\n")
                    else:
                        _echo_term(session, f"\n\x1b[31m╰─ [AI 协作] 退出异常 · rc={exit_code} · {elapsed_ms}ms\x1b[0m\n")
            interactive = detect_interactive_prompt(out)
            status = "timeout" if timed_out else ("ok" if exit_code in (None, 0) else "error")
            patch_action(idx, status=status, exit_code=exit_code,
                         output=out[:4000], ms=int((time.time() - started) * 1000))
            parts = []
            if exit_code is not None:
                parts.append(f"退出码：{exit_code}")
            if timed_out:
                parts.append("⚠ 命令执行超时，请考虑检查进程或提醒用户接管")
            if interactive:
                parts.append("⚠ 检测到交互式提示/密码输入，已停止等待，请交由用户在终端中亲自输入")
            parts.append(out or "（无输出）")
            return "\n".join(parts)
        except Exception as exc:
            patch_action(idx, status="error", output=str(exc), ms=int((time.time() - started) * 1000))
            return f"命令执行失败：{exc}"

    if t_name == "read_remote_file":
        path = str(t_args.get("path") or "").replace("\\", "/").strip()
        cls = classify_remote_path(path, "read")
        risk = cls["risk"]
        if risk == "danger":
            decision = _wait_approval(job, {
                "tool": t_name, "risk": "danger", "title": "敏感文件读取确认",
                "target": path, "reasons": cls["reasons"],
                "diff": "", "stats": None, "backup_note": "敏感内容会先脱敏再发给模型。",
                "can_allow_session": False,
            })
            if decision != "once":
                push_action({"tool": t_name, "risk": risk, "status": "denied",
                             "target": path, "reason": "敏感文件读取", "output": "用户拒绝", "ms": 0})
                return "用户拒绝读取该敏感文件。"
        idx = push_action({"tool": t_name, "risk": risk, "status": "running",
                           "target": path, "reason": "读取远端文件", "output": "", "ms": 0})
        set_status(f"正在读取 {path}…")
        try:
            data = manager.sftp_read_file(session_id, path)
            lines = str(data.get("content") or "").splitlines()
            start_ln = max(1, int(t_args.get("start_line") or 1))
            end_ln = int(t_args.get("end_line") or (start_ln + 249))
            end_ln = max(start_ln, min(len(lines), end_ln, start_ln + 399))
            sliced = "\n".join(f"{i}: {lines[i - 1]}" for i in range(start_ln, end_ln + 1))
            out = redact_secrets(sliced)[:MAX_OUTPUT_CHARS]
            patch_action(idx, status="ok", output=out[:2000], ms=int((time.time() - started) * 1000))
            return f"文件 {path}（共 {len(lines)} 行，当前 {start_ln}-{end_ln} 行）：\n{out}"
        except Exception as exc:
            patch_action(idx, status="error", output=str(exc), ms=int((time.time() - started) * 1000))
            return f"读取文件失败：{exc}"

    if t_name == "write_remote_file":
        path = str(t_args.get("path") or "").replace("\\", "/").strip()
        new_content = str(t_args.get("content") or "")
        reason = str(t_args.get("reason") or "").strip()[:200]
        cls = classify_remote_path(path, "write")
        risk = cls["risk"]

        old_content = ""
        expect_mtime = None
        exists = False
        try:
            cur = manager.sftp_read_file(session_id, path)
            old_content = str(cur.get("content") or "")
            expect_mtime = cur.get("mtime")
            exists = True
        except Exception as exc:
            if "不存在" not in str(exc):
                return f"无法读取原文件以生成 Diff：{exc}"

        diff_text, stats = build_unified_diff(path, old_content, new_content)
        ts = _dt.datetime.now().strftime("%Y%m%d%H%M%S")
        backup_path = f"{path}.daymark-bak-{ts}" if exists else ""

        # 远端文件写入永远弹出审批（附真实 Unified Diff，不提供免审批量放行）
        decision = _wait_approval(job, {
            "tool": t_name,
            "risk": risk,
            "title": "高危系统文件修改确认" if risk == "danger" else "远端文件写入确认",
            "target": path,
            "reasons": list(cls["reasons"]) + ([f"说明：{reason}"] if reason else []),
            "diff": diff_text,
            "stats": stats,
            "backup_note": f"写入前自动备份至：{backup_path}" if backup_path else "新文件，无需备份",
            "can_allow_session": False,
        })
        if decision != "once":
            push_action({"tool": t_name, "risk": risk, "status": "denied",
                         "target": path, "reason": reason, "output": "用户拒绝修改", "ms": 0})
            return "用户拒绝写入该文件，请说明替代方案。"

        idx = push_action({"tool": t_name, "risk": risk, "status": "running",
                           "target": path, "reason": reason, "output": "", "ms": 0,
                           "backup_path": backup_path})
        set_status(f"正在备份并写入 {path}…")
        try:
            if exists and backup_path:
                manager.sftp_write_file(session_id, backup_path, old_content, force=True)
            res = manager.sftp_write_file(
                session_id, path, new_content,
                expect_mtime=expect_mtime if exists else None,
            )
            msg = (f"已原子写入 {path}（{res.get('size')} 字节，+{stats['added']}/-{stats['removed']}）"
                   + (f"，备份：{backup_path}" if backup_path else ""))
            if echo_to_terminal:
                _echo_term(session, f"\n\x1b[32m● [AI 协作 · 文件更新] {msg}\x1b[0m\n")
            patch_action(idx, status="ok", output=msg, ms=int((time.time() - started) * 1000))
            return msg
        except Exception as exc:
            patch_action(idx, status="error", output=str(exc), ms=int((time.time() - started) * 1000))
            return f"写入失败：{exc}"

    return f"未知工具：{t_name}"
