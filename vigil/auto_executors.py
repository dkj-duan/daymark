"""自动化引擎节点执行器（取数 / Shell / 脚本 / HTTP / 文件保存 / 通知 / 写业务库 / 投递）。

从 vigil/auto_engine.py 拆分出的独立执行层，不反向依赖编译期与调度循环。
对外公开与测试兼容仍由 vigil.auto_engine 门面统一再导出。
"""
from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from datetime import datetime
from shutil import which
from urllib.parse import urlencode

from . import auto_graph, auto_sql, auto_tools
from .paths import repo_root

log = logging.getLogger("vigil.auto_engine")

_ROOT = repo_root()
NODE_OUTPUT_MAX = 60_000
GIT_TIMEOUT_S = 15
GIT_MAX_COMMITS = 300
FILE_MAX_BYTES = 2_000_000
DELIVER_TIMEOUT_S = 30
_CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0
_SINCE_UNITS = {"h": "hours", "d": "days", "w": "weeks", "m": "months"}
_RE_SINCE = re.compile(r"^(\d+)\s*([hdwm])$", re.IGNORECASE)


def _join_inputs(inputs: list) -> str:
    return "\n\n".join(t for t in (str(x or "") for x in inputs) if t.strip())


# ==================== 取数节点 ====================


def _guard_dirs(storage) -> tuple:
    """自动化文件边界要拦的数据目录集合（消费方是 auto_graph.path_reject_reason）。

    运行期真源 = **库文件所在目录**：桌面（默认 %APPDATA%/vigil 或标记文件指定的
    自定义目录）、服务端（--data-dir / <仓库根>/data）三种启动方式的 vigil.db
    都在它下面，与 api/files 的数据目录闸、GET /api/app/data-dir 同一口径。
    另补两处残留：`move_data_dir` 是「复制 + 打标记、重启后才切换」——重启前
    新目录里已有整份备份，重启后旧目录里的旧副本还在，两边都算数据目录。
    内存库不落盘，跳过库目录（否则 abspath(':memory:') 会把运行目录误当数据目录）。
    """
    dirs = []
    db_path = str(getattr(storage, "path", "") or "")
    if db_path and not db_path.endswith(":memory:"):
        dirs.append(os.path.dirname(os.path.abspath(db_path)))
    # 标记/默认目录的解析复用 storage 的唯一实现（APPDATA/~ 的取法只在那边写一次）
    from .storage import data_dir_marker, read_data_dir_marker
    custom = read_data_dir_marker()
    if custom:
        dirs.append(custom)
    dirs.append(os.path.dirname(data_dir_marker()))
    return tuple(dict.fromkeys(dirs))


def _resolve_path(raw) -> str:
    """把用户/模型给的路径规范成绝对路径；相对路径按仓库根解析。"""
    text = str(raw or "").strip().strip('"').strip("'")
    if not text:
        return ""
    text = os.path.expanduser(text)
    if not os.path.isabs(text):
        text = os.path.join(_ROOT, text)
    return os.path.abspath(text)


def _since_to_git(raw) -> str:
    """7d / 2w / 12h / 3m → git 认识的「N days ago」；其它原样交给 git。"""
    text = str(raw or "").strip()
    if not text:
        return ""
    match = _RE_SINCE.match(text)
    if match:
        return f"{int(match.group(1))} {_SINCE_UNITS[match.group(2).lower()]} ago"
    return text


def _format_rows(result: dict) -> str:
    """只读查询结果 → 紧凑表格文本（喂给下游提示词）。

    0 行直接给「（查询无结果）」标记串——下游 AI 拿到明确的无数据信号，
    skip_empty 也靠这个标记判定「整次跳过」。
    """
    columns = [str(c) for c in (result.get("columns") or [])]
    rows = result.get("rows") or []
    if not rows:
        return "（查询无结果）"
    lines = [" | ".join(columns), " | ".join("-" * 6 for _ in columns)]
    for row in rows:
        lines.append(" | ".join(str(row.get(c, "")) for c in columns))
    text = "\n".join(lines)
    if result.get("truncated"):
        text += f"\n…（结果超过 {len(rows)} 行，已截断）"
    return text


def _read_text_file(path: str, limit: int) -> str:
    if not os.path.isfile(path):
        raise RuntimeError(f"文件不存在：{path}")
    size = os.path.getsize(path)
    if size > FILE_MAX_BYTES:
        raise RuntimeError(
            f"文件太大（{size // 1024} KB），请换一个更小的文件或先用别的方式裁剪")
    with open(path, "r", encoding="utf-8", errors="replace") as handle:
        return handle.read(limit + 1)[:limit]


def _read_git_log(path: str, since, author, limit: int) -> str:
    if not os.path.isdir(path):
        raise RuntimeError(f"目录不存在：{path}")
    args = ["git", "-C", path, "log", f"--max-count={GIT_MAX_COMMITS}",
            "--date=short", "--pretty=format:%h\x1f%ad\x1f%an\x1f%s"]
    since_arg = _since_to_git(since)
    if since_arg:
        args.append(f"--since={since_arg}")
    if str(author or "").strip():
        args.append(f"--author={author}")
    try:
        proc = subprocess.run(args, capture_output=True, timeout=GIT_TIMEOUT_S,
                              check=False, creationflags=_CREATE_NO_WINDOW)
    except FileNotFoundError:
        raise RuntimeError("找不到 git 命令，请确认已安装并加入 PATH") from None
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"读取提交记录超时（超过 {GIT_TIMEOUT_S} 秒）") from None
    if proc.returncode != 0:
        detail = proc.stderr.decode("utf-8", "replace").strip()[:200]
        raise RuntimeError(f"git 读取失败：{detail or f'退出码 {proc.returncode}'}")
    text = proc.stdout.decode("utf-8", "replace").strip()
    if not text:
        return "（该时间范围内没有提交记录）"
    lines = []
    for line in text.splitlines():
        parts = line.split("\x1f")
        if len(parts) == 4:
            sha, day, who, subject = parts
            lines.append(f"{day} {sha} {who}: {subject}")
        else:
            lines.append(line)
    return "\n".join(lines)[:limit]


def _exec_local_fetch(node: dict, storage, inputs: list) -> str:
    params = node.get("params") or {}
    source = str(params.get("source") or "git")
    limit = int(params.get("max_chars") or 8000)

    if source == "todos":
        return auto_tools.format_todos(storage, view="open", limit=80, max_chars=limit)
    if source == "inbox":
        return auto_tools.format_inbox(storage, status="pending", limit=50, max_chars=limit)
    if source == "monitors":
        return auto_tools.format_monitors(storage, limit=50, inc_limit=12, max_chars=limit)
    if source == "memory":
        return auto_tools.format_screen_memory(storage, day_offset=int(params.get("day_offset") or 0),
                                               limit=20, max_chars=limit)
    if source == "trending":
        return auto_tools.format_trending(storage, limit=25, max_chars=limit)

    if source == "sqlite":
        sql = str(params.get("sql") or "").strip()
        if not sql:
            raise RuntimeError("没有填写 SQL 查询")
        try:
            result = auto_sql.query(storage.path, sql)
        except auto_sql.SqlRejected as exc:
            raise RuntimeError(f"查询被拒绝：{exc}") from None
        return _format_rows(result)[:limit]

    path = _resolve_path(params.get("path"))
    if not path:
        raise RuntimeError("没有填写路径")
    reason = auto_graph.path_reject_reason(path, _guard_dirs(storage))
    if reason:
        raise RuntimeError(f"出于安全考虑，不读取{reason}：{path}")

    if source == "file":
        return _read_text_file(path, limit)
    if source == "git":
        return _read_git_log(path, params.get("since"), params.get("author"), limit)
    raise RuntimeError(f"未知的数据来源：{source}")


def _decode_cmd_output(data) -> str:
    """Windows 控制台默认 GBK（chcp 936），纯 utf-8 解中文输出会整段乱码。"""
    raw = data or b""
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("gbk", "replace")


def _resolve_cwd(raw, storage=None) -> str:
    """工作目录统一校验：相对路径按仓库根解析 + 凭据/数据目录拒用 + 必须存在。

    storage 可缺省（调试直调）：缺省时只按标记/默认数据目录兜底拦。
    """
    cwd = _resolve_path(raw) or _ROOT
    reason = auto_graph.path_reject_reason(cwd, _guard_dirs(storage))
    if reason:
        raise RuntimeError(f"出于安全考虑，不用{reason}作工作目录：{cwd}")
    if not os.path.isdir(cwd):
        raise RuntimeError(f"工作目录不存在：{cwd}")
    return cwd


def _proc_text(proc, *, limit: int, label: str = "命令") -> str:
    """子进程出口统一收口：解码 → 退出码判错 → 输出兜底 → 截断。"""
    stdout = _decode_cmd_output(proc.stdout)
    stderr = _decode_cmd_output(proc.stderr)
    log.info("%s结束 退出码=%s stdout=%d字 stderr=%d字",
             label, proc.returncode, len(stdout), len(stderr))
    if proc.returncode != 0:
        detail = (stderr or stdout).strip()[-500:] or "（无输出）"
        raise RuntimeError(f"{label}退出码 {proc.returncode}：{detail}")
    text = stdout.strip() or stderr.strip()   # 有的工具把结果写 stderr
    if not text:
        return f"（{label}执行成功，无输出）"
    return text[:limit]


def _stdin_payload(inputs) -> str:
    """上游节点的产出 → 本节点的标准输入（用户写 `$in = [Console]::In.ReadToEnd()`
    这类命令就是要接上游数据）；没有上游返回空串，调用方给 stdin=DEVNULL 立即 EOF。"""
    return _join_inputs(inputs or [])


def _kill_process_tree(proc) -> None:
    """强制终止子进程及其派生进程树（Windows 下 cmd /c 会派生孙进程并占用管道）。"""
    if proc is None:
        return
    if os.name == "nt":
        try:
            subprocess.run(
                ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                capture_output=True, timeout=6,
                creationflags=_CREATE_NO_WINDOW,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            log.debug("taskkill 进程树 %s 忽略：%s", proc.pid, exc)
    try:
        proc.kill()
    except OSError as exc:
        log.debug("终止子进程 %s 忽略：%s", proc.pid, exc)
    try:
        proc.wait(timeout=2.0)
    except (OSError, subprocess.SubprocessError) as exc:
        log.debug("等待子进程 %s 回收忽略：%s", proc.pid, exc)


def _run_popen_interruptible(cmd, *, shell: bool, cwd: str, timeout: float,
                             payload: str, env: dict | None = None,
                             should_stop=None, label: str = "命令"):
    """支持 should_stop 即时中止的子进程执行器；返回 (returncode, stdout_bytes, stderr_bytes)。

    stdin 写入与 stdout/stderr 排空全部在独立后台线程并发进行：
    Windows 匿名管道缓冲区仅 4KB，若在主线程同步 write(stdin) 而子进程不读 stdin
    却往 stdout 写超过 4KB，父子进程会形成典型管道死锁且永远到不了超时检查。
    """
    proc = subprocess.Popen(
        cmd, shell=shell, cwd=cwd, env=env,
        stdin=subprocess.PIPE if payload else subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        creationflags=_CREATE_NO_WINDOW,
    )
    out_chunks: list[bytes] = []
    err_chunks: list[bytes] = []
    import threading as _th

    def _drain(stream, bucket):
        try:
            data = stream.read()
            if data:
                bucket.append(data)
        except OSError as exc:
            log.debug("读取子进程管道结束：%s", exc)

    def _feed(stream, data_bytes: bytes):
        try:
            stream.write(data_bytes)
        except OSError as exc:
            log.debug("写入子进程 stdin 结束（子进程可能未读 stdin）：%s", exc)
        finally:
            try:
                stream.close()
            except OSError as exc:
                log.debug("关闭子进程 stdin 忽略：%s", exc)

    t_out = _th.Thread(target=_drain, args=(proc.stdout, out_chunks), daemon=True)
    t_err = _th.Thread(target=_drain, args=(proc.stderr, err_chunks), daemon=True)
    t_out.start()
    t_err.start()
    t_in = None
    if payload and proc.stdin is not None:
        t_in = _th.Thread(target=_feed, args=(proc.stdin, payload.encode("utf-8")), daemon=True)
        t_in.start()

    deadline = time.monotonic() + timeout
    try:
        while proc.poll() is None:
            if should_stop and should_stop():
                _kill_process_tree(proc)
                raise RuntimeError("任务已被手动停止")
            if time.monotonic() >= deadline:
                _kill_process_tree(proc)
                raise RuntimeError(f"{label}超过 {timeout:g} 秒未完成，已终止")
            time.sleep(0.08)
    finally:
        if proc.poll() is None:
            _kill_process_tree(proc)
        if proc.stdin is not None:
            try:
                proc.stdin.close()
            except OSError as exc:
                log.debug("收尾关闭子进程 stdin 忽略：%s", exc)
        t_out.join(timeout=1.5)
        t_err.join(timeout=1.5)
        if t_in is not None:
            t_in.join(timeout=0.5)
        for s in (proc.stdout, proc.stderr):
            if s is not None:
                try:
                    s.close()
                except OSError as exc:
                    log.debug("关闭子进程管道失败：%s", exc)
    return proc.returncode, b"".join(out_chunks), b"".join(err_chunks)


def _exec_shell(node: dict, inputs: list | None = None, storage=None,
                should_stop=None) -> str:
    """执行一条本地命令。上游产出经 **stdin** 喂入（没有上游 = DEVNULL 立即 EOF，
    绝不继承控制台 stdin 干等——真实卡死：`[Console]::In.ReadToEnd()` 等到天荒地老）。
    危险判定在落图（normalize）已过一道，这里是执行边界兜底。"""
    params = node.get("params") or {}
    command = str(params.get("command") or "").strip()
    if not command:
        raise RuntimeError("没有填写命令")
    reason = auto_graph.command_reject_reason(command)
    if reason:
        raise RuntimeError(f"出于安全考虑，拒绝执行：{reason}")
    cwd = _resolve_cwd(params.get("cwd"), storage)
    timeout = max(1, min(int(params.get("timeout_sec") or 30), 300))
    limit = int(params.get("max_chars") or 8000)
    payload = _stdin_payload(inputs)
    # Windows：先 chcp 65001 再跑命令。上游产出是以 UTF-8 写进 stdin 的，
    # 而 PowerShell 5.1 的 [Console]::In 默认按 OEM 代码页（中文机 936/GBK）
    # 解码——不切代码页就会把「开发日志」读成「寮€鍙戞棩蹇?（真实报错）。
    effective = f"chcp 65001>nul & {command}" if os.name == "nt" else command
    log.info("命令开始 timeout=%ss stdin=%d字 cwd=%s cmd=%s",
             timeout, len(payload), cwd, command.replace("\n", " ")[:240])
    started = time.time()
    if should_stop is None:
        try:
            proc = subprocess.run(
                effective, shell=True, cwd=cwd, timeout=timeout,
                input=payload.encode("utf-8") if payload else None,
                stdin=None if payload else subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                creationflags=_CREATE_NO_WINDOW,
            )
        except subprocess.TimeoutExpired:
            raise RuntimeError(f"命令超过 {timeout} 秒未完成，已终止") from None
        except OSError as exc:
            raise RuntimeError(f"命令无法执行：{exc}") from None
        log.info("命令返回 耗时=%dms 退出码=%s",
                 int((time.time() - started) * 1000), proc.returncode)
        return _proc_text(proc, limit=limit)
    try:
        rc, out_b, err_b = _run_popen_interruptible(
            effective, shell=True, cwd=cwd, timeout=timeout,
            payload=payload, should_stop=should_stop, label="命令")
    except OSError as exc:
        raise RuntimeError(f"命令无法执行：{exc}") from None
    log.info("命令返回 耗时=%dms 退出码=%s",
             int((time.time() - started) * 1000), rc)
    fake = subprocess.CompletedProcess(effective, rc, out_b, err_b)
    return _proc_text(fake, limit=limit)


def _exec_ssh(node: dict, storage, inputs: list | None = None,
              outputs: dict | None = None, should_stop=None,
              secret_bag: set[str] | None = None) -> str:
    """在已保存的 SSH 主机上执行只读/受控命令（自动支持 ProxyJump 跳板机与密码库凭据）。"""
    from . import ssh_config, ssh_tools
    from .history_qa import redact_secrets
    from .ssh_ai_agent import strip_ansi

    params = node.get("params") or {}
    raw_hid = str(params.get("host_id") or "").strip()
    if not raw_hid:
        raise RuntimeError("未选择目标 SSH 主机")
    try:
        hid = int(raw_hid)
    except ValueError:
        raise RuntimeError(f"无效的 SSH 主机 ID：{raw_hid}") from None
    profile = storage.get_ssh_host(hid)
    if not profile:
        raise RuntimeError(f"SSH 主机不存在（id={hid}），可能已被删除")
    if not ssh_tools.paramiko_available():
        raise RuntimeError("SSH 远端命令需要安装 paramiko 组件")

    upstream_text = _join_inputs(inputs or [])
    command = auto_tools.render_templates(
        str(params.get("command") or "").strip(),
        outputs=outputs, upstream=upstream_text,
        storage=storage, secret_bag=secret_bag,
    )
    if not command:
        raise RuntimeError("没有填写远端命令")
    reason = auto_graph.command_reject_reason(command)
    if reason:
        raise RuntimeError(f"出于安全考虑，拒绝执行远端命令：{reason}")

    resolved_pw = profile["password"]
    vid = str(profile.get("vault_item_id") or "").strip()
    if vid and profile.get("auth_type") == "password":
        from . import passwords as pw_mod
        try:
            entry = pw_mod.get_entry(storage, vid)
        except pw_mod.PasswordError as exc:
            if exc.code == "locked":
                raise RuntimeError("目标 SSH 主机引用了密码库凭据，请先解锁「密码管理」") from exc
            raise RuntimeError(f"读取 SSH 关联密码库失败：{exc.message}") from exc
        resolved_pw = str(entry.get("password") or "")
        if secret_bag is not None and resolved_pw:
            secret_bag.add(resolved_pw)

    try:
        jump_chain = ssh_config.resolve_jump_chain(storage, profile)
    except ValueError as exc:
        raise RuntimeError(str(exc)) from exc

    timeout = max(2, min(int(params.get("timeout_sec") or 20), 180))
    limit = int(params.get("max_chars") or 8000)
    jump_clients: list = []
    client = None
    started = time.time()
    try:
        client = ssh_tools.SshSessionManager._dial_client(
            host=profile["host"], port=int(profile["port"] or 22),
            username=profile["username"], auth_type=profile["auth_type"],
            password=resolved_pw, key_path=profile["key_path"],
            key_passphrase=profile["key_passphrase"], timeout=min(15, timeout),
            jump_chain=jump_chain or None, jump_clients_out=jump_clients,
            # 自动化无人值守：有记录的指纹必须在认证前比对
            stored_host_key=str(profile.get("host_key") or ""),
        )
        stdin, stdout, stderr = client.exec_command(command, timeout=timeout)
        try:
            stdin.close()
        except Exception as exc:  # noqa: BLE001
            log.debug("关闭远端 stdin 忽略：%s", exc)
        chan = stdout.channel
        chan.settimeout(0.25)
        out_buf = bytearray()
        err_buf = bytearray()
        deadline = time.monotonic() + timeout
        while True:
            if should_stop and should_stop():
                try:
                    chan.close()
                except Exception as exc:  # noqa: BLE001
                    log.debug("中止 SSH 通道关闭忽略：%s", exc)
                raise RuntimeError("任务已被手动停止")
            if chan.recv_ready():
                out_buf.extend(chan.recv(8192))
            if chan.recv_stderr_ready():
                err_buf.extend(chan.recv_stderr(4096))
            if chan.exit_status_ready() and not chan.recv_ready() and not chan.recv_stderr_ready():
                break
            if time.monotonic() >= deadline:
                try:
                    chan.close()
                except Exception as exc:  # noqa: BLE001
                    log.debug("超时关闭 SSH 通道忽略：%s", exc)
                raise RuntimeError(f"SSH 远端命令超过 {timeout} 秒未完成，已终止")
            time.sleep(0.08)
        rc = chan.recv_exit_status()
        out_text = redact_secrets(strip_ansi(out_buf.decode("utf-8", "replace"))).strip()
        err_text = redact_secrets(strip_ansi(err_buf.decode("utf-8", "replace"))).strip()
        log.info("SSH 远端命令结束 host=%s 耗时=%dms 退出码=%s",
                 profile.get("name") or profile["host"], int((time.time() - started) * 1000), rc)
        if rc != 0:
            detail = (err_text or out_text)[-500:] or "（无输出）"
            raise RuntimeError(f"远端命令退出码 {rc}：{detail}")
        text = out_text or err_text
        return text[:limit] if text else "（远端命令执行成功，无输出）"
    except ssh_tools.SshError as exc:
        raise RuntimeError(exc.message) from None
    finally:
        if client is not None:
            try:
                client.close()
            except Exception as exc:  # noqa: BLE001
                log.debug("关闭 SSH 执行客户端失败：%s", exc)
        for jc in reversed(jump_clients):
            try:
                jc.close()
            except Exception as exc:  # noqa: BLE001
                log.debug("关闭 SSH 跳板客户端失败：%s", exc)


def _python_executable() -> str:
    """脚本节点的 Python 解释器解析。

    开发机：sys.executable 就是 python.exe，直接用。
    打包版（PyInstaller）：sys.executable 是应用自身（Vigil.exe）——
    拿它跑 .py 等于再开一个桌面端，会被单例锁拒绝（真实事故 2026-10-15：
    脚本节点全部报「桌面端已在运行」）。所以打包版按序找真实解释器：
    安装目录内捆绑的 python.exe → 系统 PATH 上的 python.exe；
    都没有返回空串，由调用方给出可执行的中文提示。
    """
    if not getattr(sys, "frozen", False):
        return sys.executable
    exe_dir = os.path.dirname(sys.executable)
    meipass = getattr(sys, "_MEIPASS", "")
    candidates = [
        os.path.join(exe_dir, "python", "python.exe"),
        os.path.join(exe_dir, "runtime", "python.exe"),
        os.path.join(meipass, "python.exe") if meipass else "",
    ]
    for path in candidates:
        if path and os.path.isfile(path):
            return path
    from . import auto_engine
    _which = getattr(auto_engine, "which", which)
    for name in ("python.exe", "python3.exe"):
        found = _which(name)
        if found:
            return found
    return ""


def _exec_script(node: dict, inputs: list | None = None, storage=None,
                 should_stop=None) -> str:
    """执行一段脚本（Python 随应用自带 / JavaScript 走 Node）。

    上游产出经 **stdin** 喂入（没有上游 = DEVNULL 立即 EOF，脚本里
    `sys.stdin.read()` 拿到空串而不是死等）。危险检查对**脚本全文**生效，
    与 shell_run 同一张规则表、同样两道门（落图 normalize + 执行边界）。
    """
    params = node.get("params") or {}
    language = str(params.get("language") or "python")
    script = str(params.get("script") or "").strip()
    if not script:
        raise RuntimeError("没有填写脚本")
    reason = auto_graph.command_reject_reason(script)
    if reason:
        raise RuntimeError(f"出于安全考虑，拒绝执行：{reason}")
    cwd = _resolve_cwd(params.get("cwd"), storage)
    timeout = max(1, min(int(params.get("timeout_sec") or 30), 300))
    limit = int(params.get("max_chars") or 8000)

    if language == "javascript":
        argv0, suffix = "node", ".js"
    else:
        argv0, suffix = _python_executable(), ".py"
        if not argv0:
            raise RuntimeError(
                "找不到可用的 Python 解释器：打包版应用未捆绑 Python，"
                "本机也未安装。请安装 Python 3 并加入 PATH 后重试，"
                "或把该节点改用 JavaScript / 命令实现")
    payload = _stdin_payload(inputs)
    log.info("脚本开始 lang=%s timeout=%ss stdin=%d字 cwd=%s 开头=%s",
             language, timeout, len(payload), cwd,
             script.replace("\n", " ")[:200])
    script_path = ""
    try:
        # 写临时文件再跑：绕开 Windows 命令行长度/引号问题，脚本里随便换行
        with tempfile.NamedTemporaryFile(
                "w", suffix=suffix, encoding="utf-8", delete=False) as handle:
            handle.write(script)
            script_path = handle.name
        # PYTHONNOUSERSITE：内嵌/系统解释器一律忽略用户站点目录——
        # 开发机的 %APPDATA% 用户站点若混进来，脚本环境就不跨机器可复现
        env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1",
               "PYTHONNOUSERSITE": "1"}
        started = time.time()
        if should_stop is None:
            try:
                proc = subprocess.run(
                    [argv0, script_path], cwd=cwd, timeout=timeout, env=env,
                    input=payload.encode("utf-8") if payload else None,
                    stdin=None if payload else subprocess.DEVNULL,
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                    creationflags=_CREATE_NO_WINDOW,
                )
            except FileNotFoundError:
                if language == "javascript":
                    raise RuntimeError(
                        "找不到 node 命令，请安装 Node.js 并加入 PATH，"
                        "或改用 Python 脚本") from None
                raise RuntimeError(f"找不到脚本解释器：{argv0}") from None
            except subprocess.TimeoutExpired:
                raise RuntimeError(f"脚本超过 {timeout} 秒未完成，已终止") from None
            except OSError as exc:
                raise RuntimeError(f"脚本无法执行：{exc}") from None
            log.info("脚本返回 耗时=%dms 退出码=%s",
                     int((time.time() - started) * 1000), proc.returncode)
            return _proc_text(proc, limit=limit, label="脚本")
        try:
            rc, out_b, err_b = _run_popen_interruptible(
                [argv0, script_path], shell=False, cwd=cwd, timeout=timeout,
                payload=payload, env=env, should_stop=should_stop, label="脚本")
        except FileNotFoundError:
            if language == "javascript":
                raise RuntimeError(
                    "找不到 node 命令，请安装 Node.js 并加入 PATH，"
                    "或改用 Python 脚本") from None
            raise RuntimeError(f"找不到脚本解释器：{argv0}") from None
        except OSError as exc:
            raise RuntimeError(f"脚本无法执行：{exc}") from None
        log.info("脚本返回 耗时=%dms 退出码=%s",
                 int((time.time() - started) * 1000), rc)
        fake = subprocess.CompletedProcess([argv0, script_path], rc, out_b, err_b)
        return _proc_text(fake, limit=limit, label="脚本")
    finally:
        if script_path:
            try:
                os.unlink(script_path)
            except OSError:
                log.debug("临时脚本清理失败：%s", script_path)


# ==================== 本机动作节点（HTTP / 文件 / 通知） ====================


def _exec_http(node: dict, inputs: list | None = None,
               outputs: dict | None = None, storage=None,
               secret_bag: set[str] | None = None) -> str:
    """HTTP 请求节点：响应正文（带状态码前缀）即节点产出。

    仅 http(s)；非 2xx 按失败处理（错误里带状态码与响应开头，自愈靠它改参数）。
    url / params / body / headers 支持变量模板与 {{vault.*}} 密码库引用（自动脱敏）。
    """
    params = node.get("params") or {}
    upstream_text = _join_inputs(inputs or [])
    method = str(params.get("method") or "GET").upper()
    if method not in ("GET", "POST", "PUT", "DELETE"):
        method = "GET"
    url = auto_tools.render_templates(str(params.get("url") or "").strip(),
                                      outputs=outputs, upstream=upstream_text,
                                      storage=storage, secret_bag=secret_bag)
    if not url:
        raise RuntimeError("没有填写请求地址")
    if not url.lower().startswith(("http://", "https://")):
        raise RuntimeError("仅支持 http(s) 地址")
    headers = {}
    for line in str(params.get("headers") or "").splitlines():
        if ":" not in line:
            continue
        name, _, value = line.partition(":")
        name = name.strip()
        if name:
            headers[name] = auto_tools.render_templates(
                value.strip(), outputs=outputs, upstream=upstream_text,
                storage=storage, secret_bag=secret_bag,
            )
    # URL 参数：每行 key=value → 查询串（自动转义），追加到地址后面
    query = []
    params_raw = auto_tools.render_templates(str(params.get("params") or ""),
                                             outputs=outputs, upstream=upstream_text,
                                             storage=storage, secret_bag=secret_bag)
    for line in params_raw.splitlines():
        line = line.strip()
        if not line or "=" not in line:
            continue
        name, _, value = line.partition("=")
        if name.strip():
            query.append((name.strip(), value.strip()))
    if query:
        url = f"{url}{'&' if '?' in url else '?'}{urlencode(query)}"
    # 请求体编码：json（校验格式 + 自动 Content-Type）/ form（每行 key=value）/
    # text（原样）。请求头里已写 Content-Type 时以用户写的为准。
    body_type = str(params.get("body_type") or "json").strip()
    body = (auto_tools.render_templates(str(params.get("body") or ""),
                                        outputs=outputs, upstream=upstream_text,
                                        storage=storage, secret_bag=secret_bag)
            if method != "GET" else None)
    if body is not None and body.strip():
        if body_type == "json":
            try:
                json.loads(body)
            except json.JSONDecodeError as exc:
                raise RuntimeError(f"请求体不是合法 JSON：{exc}") from None
            if not any(h.lower() == "content-type" for h in headers):
                headers["Content-Type"] = "application/json; charset=utf-8"
        elif body_type == "form":
            pairs = []
            for line in body.splitlines():
                line = line.strip()
                if not line or "=" not in line:
                    continue
                name, _, value = line.partition("=")
                if name.strip():
                    pairs.append((name.strip(), value.strip()))
            body = urlencode(pairs)
            if not any(h.lower() == "content-type" for h in headers):
                headers["Content-Type"] = "application/x-www-form-urlencoded"
    timeout = max(1, min(int(params.get("timeout_sec") or 15), 60))
    limit = int(params.get("max_chars") or 8000)
    req = urllib.request.Request(
        url, data=body.encode("utf-8") if body else None, method=method,
        headers=headers)
    log.info("HTTP 开始 %s %s（超时 %ss）", method, url[:120], timeout)
    started = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            code = getattr(resp, "status", 200)
            raw = resp.read(2_000_000)
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read(300).decode("utf-8", "replace").strip()
        except Exception as e:  # noqa: BLE001 - 读错误正文失败不影响报错
            log.debug("读 HTTP 错误正文失败（只报状态码）：%s", e)
        raise RuntimeError(f"HTTP {exc.code}：{detail[:200] or '请求被拒绝'}") from None
    except Exception as exc:  # noqa: BLE001 - 网络类异常统一成可读错误
        raise RuntimeError(f"请求失败：{exc}") from None
    text = raw.decode("utf-8", "replace").strip()
    log.info("HTTP 返回 %s 耗时=%dms 正文=%d字",
             code, int((time.time() - started) * 1000), len(text))
    if not text:
        return f"（HTTP {code}，空响应）"
    return f"HTTP {code}\n{text[:limit]}"


def _exec_save_file(node: dict, inputs: list, storage=None,
                    outputs: dict | None = None) -> str:
    """写文件节点：上游产出（或自定义内容）落成 UTF-8 文本文件。

    编码由节点保证（encoding='utf-8'），不用每次让模型在脚本里写对。
    """
    params = node.get("params") or {}
    upstream_text = _join_inputs(inputs)
    mode = str(params.get("content_mode") or "upstream")
    content = (auto_tools.render_templates(str(params.get("content") or ""),
                                           outputs=outputs, upstream=upstream_text)
               if mode == "fixed" else upstream_text)
    if not content.strip():
        raise RuntimeError("没有要写入的内容（上游为空或未填自定义内容）")
    raw_path = auto_tools.render_templates(str(params.get("path") or ""),
                                           outputs=outputs, upstream=upstream_text)
    path = _resolve_path(raw_path)
    if not path:
        raise RuntimeError("没有填写文件路径")
    reason = auto_graph.path_reject_reason(path, _guard_dirs(storage))
    if reason:
        raise RuntimeError(f"出于安全考虑，不写入{reason}：{path}")
    append = str(params.get("write_mode") or "overwrite") == "append"
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "a" if append else "w", encoding="utf-8") as handle:
        handle.write(content)
    log.info("写文件 %s（%d 字，%s）", path, len(content),
             "追加" if append else "覆盖")
    return f"已{'追加到' if append else '写入'} {path}（{len(content)} 字）"


def _exec_notify(node: dict, inputs: list, notifier,
                 outputs: dict | None = None) -> str:
    """通知节点：流程中途发一条通知，走「设置 → 通知渠道」的现有管线。

    notifier 由调度器/API 传入；调试（单步执行）不传——只留痕，不真的打扰人。
    """
    params = node.get("params") or {}
    upstream_text = _join_inputs(inputs)
    title = auto_tools.render_templates(
        str(params.get("title") or "").strip() or node.get("title") or "自动化任务",
        outputs=outputs, upstream=upstream_text)
    mode = str(params.get("content_mode") or "upstream_digest")
    if mode == "fixed":
        text = auto_tools.render_templates(str(params.get("content") or "").strip(),
                                           outputs=outputs, upstream=upstream_text)
    else:
        text = " ".join(upstream_text.split())[:int(params.get("digest_len") or 120)]
    if not text:
        raise RuntimeError("没有可发送的通知内容")
    if notifier is None:
        log.info("通知节点未接入渠道（调试/测试），仅留痕：%s", text[:80])
        return f"（通知已留痕，未接入渠道）{text[:120]}"
    try:
        notifier.send_state({"name": title, "id": None}, "auto", text[:500])
    except Exception as exc:  # noqa: BLE001 - 发送失败要可见，不能静默
        raise RuntimeError(f"通知发送失败：{exc}") from None
    return f"已发送通知：{text[:120]}"




def _exec_create_todo(node: dict, inputs: list, storage,
                      outputs: dict | None = None) -> str:
    import datetime as _dt
    params = node.get("params") or {}
    text = _join_inputs(inputs).strip()
    first_line = next((ln.strip() for ln in text.splitlines() if ln.strip()), "")
    raw_title = auto_tools.render_templates(
        str(params.get("title") or first_line or "自动化待办"),
        outputs=outputs, upstream=text)
    title = raw_title.strip()[:120]
    due_days = max(0, int(params.get("due_days") or 0))
    due_at = (_dt.date.today() + _dt.timedelta(days=due_days)).isoformat() if due_days > 0 else _dt.date.today().isoformat()
    todo_id = storage.add_todo(title, notes=text[:20000], due_at=due_at, source="auto")
    return f"已创建待办 #{todo_id}：{title}（截止 {due_at}）"


def _exec_append_note(node: dict, inputs: list, storage,
                      outputs: dict | None = None) -> str:
    import datetime as _dt
    params = node.get("params") or {}
    text = _join_inputs(inputs).strip()
    if not text:
        raise RuntimeError("没有可写入笔记的上游内容")
    raw_title = auto_tools.render_templates(
        str(params.get("title") or f"自动化 · {_dt.date.today().isoformat()}"),
        outputs=outputs, upstream=text)
    title = raw_title.strip()[:120]
    mode = str(params.get("mode") or "create")
    if mode == "append":
        hits = storage.search_notes(title, limit=5) or []
        match_note = next((n for n in hits if str(n.get("title") or "").strip() == title), None)
        if match_note and hasattr(storage, "update_note"):
            merged = (match_note.get("body") or "").rstrip() + f"\n\n---\n\n{text}"
            storage.update_note(match_note["uid"], title=title, body=merged)
            return f"已追加到笔记：{title}（{match_note['uid']}）"
    note = storage.add_note(title=title, body=text)
    return f"已新建笔记：{title}（{note['uid']}）"


def _exec_write_inbox(node: dict, inputs: list, storage,
                      outputs: dict | None = None) -> str:
    from . import inbox as _inbox
    params = node.get("params") or {}
    text = _join_inputs(inputs).strip()
    title = auto_tools.render_templates(
        str(params.get("title") or ""), outputs=outputs, upstream=text).strip()[:100]
    if not title and not text:
        raise RuntimeError("没有可存入收件箱的内容")
    item = _inbox.capture_external(storage, "quick", title, text or title, source_ref="auto")
    return f"已存入收件箱：{item.get('title')}（{item.get('id')}）"




# ==================== 投递（保留能力，界面默认不暴露） ====================


def deliver(task: dict, report_md: str) -> tuple:
    """按任务的投递配置回传产物。返回 (是否成功, 说明)。

    未配置投递接口不算失败——产物始终本地留档，用户在执行记录里能看到。
    """
    conf = task.get("deliver") or {}
    if str(conf.get("type") or "") != "http":
        return False, "未配置投递接口，结果已本地留档"
    url = str(conf.get("url") or "").strip()
    if not url:
        return False, "投递地址为空，结果已本地留档"
    method = str(conf.get("method") or "POST").upper()
    payload = json.dumps({
        "task": task.get("name") or "",
        "goal": task.get("goal") or "",
        "report_md": report_md,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
    }, ensure_ascii=False).encode("utf-8")
    headers = {"Content-Type": "application/json; charset=utf-8"}
    for key, value in (conf.get("headers") or {}).items():
        if str(value or "").strip():
            headers[str(key)] = str(value)
    req = urllib.request.Request(url, data=payload, method=method, headers=headers)
    log.info("投递开始 %s %s（%d字产物）", method, url, len(report_md or ""))
    try:
        with urllib.request.urlopen(req, timeout=DELIVER_TIMEOUT_S) as resp:
            code = getattr(resp, "status", 200)
            body = resp.read(500).decode("utf-8", "replace")
        log.info("投递成功 HTTP %s", code)
        return 200 <= int(code) < 300, f"HTTP {code} {body[:200]}".strip()
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read(300).decode("utf-8", "replace")
        except Exception as e:  # noqa: BLE001 - 读错误正文失败不影响报错
            log.debug("读 HTTP 错误正文失败（只报状态码）：%s", e)
        log.warning("投递失败 HTTP %s", exc.code)
        return False, f"HTTP {exc.code} {detail}".strip()
    except Exception as exc:  # noqa: BLE001 - 网络类异常统一成一句可读说明
        log.warning("投递失败：%s", exc)
        return False, f"投递失败：{exc}"


