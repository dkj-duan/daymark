"""仅运行固定的 Git 检查脚本。仓库内容只通过 Git 对象读取，不检出工作区。"""
from __future__ import annotations

import logging
import re
import shlex
import subprocess
import threading
import time

from .. import ssh_ops, ssh_tools
from ..ssh_ai_agent import redact_secrets, strip_ansi
from ..ssh_config import resolve_jump_chain

log = logging.getLogger("vigil.repo_eval")
OUTPUT_LIMIT = 16 * 1024
DOCKER_IMAGE = "alpine/git"
_WINDOW_FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)

# 位置参数由调用方传入。浅克隆提交和目录对象；README 只检查存在性和对象大小。
# 禁用本地 Git 配置、交互认证、非 HTTPS 协议和 checkout 过滤器。
_INSPECT = """
export GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null GIT_TERMINAL_PROMPT=0
export GIT_ALLOW_PROTOCOL=https
printf '%s\\n' 'git clone --depth=1 --no-checkout --filter=blob:none'
git clone --depth=1 --no-checkout --filter=blob:none -- "$1" repo
git -C repo rev-parse --verify HEAD
printf '%s\\n' 'git ls-tree HEAD (build/deploy manifests)'
git -C repo ls-tree HEAD -- Dockerfile docker-compose.yml compose.yml package.json pyproject.toml go.mod Cargo.toml
for file in README.md README.rst README.txt README readme.md; do
    if git -C repo cat-file -e "HEAD:$file" 2>/dev/null; then
        printf '%s\\n' "git cat-file -s HEAD:$file"
        git -C repo cat-file -s "HEAD:$file"
        exit 0
    fi
done
printf '%s\\n' 'No recognized root README; smoke check limited to commit and manifest entries.'
"""


def bounded_output(value: bytes | str) -> str:
    raw = value if isinstance(value, bytes) else value.encode("utf-8")
    cleaned = strip_ansi(raw[:OUTPUT_LIMIT].decode("utf-8", "ignore"))
    cleaned = re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", "", cleaned.replace("\r", "\n"))
    return redact_secrets(cleaned).strip().encode("utf-8")[:OUTPUT_LIMIT].decode("utf-8", "ignore")


def _capture(args: list[str], timeout: int, cancelled: threading.Event) -> dict:
    with subprocess.Popen(
        args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        creationflags=_WINDOW_FLAGS,
    ) as process:
        output = bytearray()

        def drain():
            try:
                while chunk := process.stdout.read1(4096):
                    remaining = OUTPUT_LIMIT - len(output)
                    output.extend(chunk[:remaining])
            except OSError:
                log.debug("读取 Docker 输出失败", exc_info=True)

        reader = threading.Thread(target=drain, daemon=True)
        reader.start()
        deadline = time.monotonic() + timeout
        timed_out = False
        try:
            while process.poll() is None:
                remaining = deadline - time.monotonic()
                if remaining <= 0 or cancelled.wait(min(remaining, 0.1)):
                    timed_out = not cancelled.is_set()
                    break
        finally:
            if process.poll() is None:
                process.kill()
            process.wait()
            reader.join(timeout=1)
        return {
            "output": bounded_output(bytes(output)),
            "exit_code": process.returncode,
            "timed_out": timed_out,
        }


def docker_available(cancelled: threading.Event | None = None) -> bool:
    event = cancelled if cancelled is not None else threading.Event()
    try:
        version = _capture(["docker", "--version"], 3, event)
        if event.is_set() or version["exit_code"] != 0:
            return False
        daemon = _capture(["docker", "info", "--format", "{{.ServerVersion}}"], 3, event)
        return daemon["exit_code"] == 0
    except OSError:
        log.debug("Docker CLI 不可用", exc_info=True)
        return False


def run_docker(repo: str, run_id: str, timeout: int, cancelled: threading.Event) -> dict:
    name = f"daymark-eval-{run_id}"
    url = f"https://github.com/{repo}.git"
    command = [
        "docker", "run", "--rm", "--name", name, "--memory=1g", "--memory-swap=1g",
        "--cpus=1", "--pids-limit=128", "--read-only", "--cap-drop=ALL",
        "--security-opt=no-new-privileges", "--user=65534:65534", "--log-driver=none",
        "--tmpfs", "/work:rw,nosuid,nodev,noexec,size=256m,mode=1777",
        "-w", "/work", "-e", "HOME=/work", "--entrypoint", "/bin/sh", DOCKER_IMAGE,
        "-c", 'exec timeout -k 3 "$1" sh -eu -c "$2" sh "$3"', "sh",
        str(timeout), _INSPECT, url,
    ]
    result = {}
    try:
        result = _capture(command, timeout, cancelled)
        return result
    finally:
        # 杀掉本地 docker CLI 不会停止 daemon 内的容器。
        if not result or result["timed_out"] or cancelled.is_set():
            try:
                cleanup = _capture(["docker", "rm", "-f", name], 5, threading.Event())
                if cleanup["exit_code"] != 0 and "No such container" not in cleanup["output"]:
                    log.warning("无法确认 Docker 评测容器已清理：%s", name)
                    if result:
                        result["cleanup_warning"] = "未能确认 Docker 容器已清理。"
            except OSError:
                log.warning("Docker 评测容器清理失败：%s", name, exc_info=True)
                if result:
                    result["cleanup_warning"] = "未能确认 Docker 容器已清理。"


def _remote_command(repo: str, run_id: str, seconds: int) -> str:
    work_dir = shlex.quote(f"/tmp/daymark-eval-{run_id}")
    url = shlex.quote(f"https://github.com/{repo}.git")
    return (
        "set -eu; umask 077; "
        "command -v timeout >/dev/null; "
        f"work={work_dir}; mkdir -- \"$work\"; "
        "trap 'rm -rf -- \"$work\"' EXIT; trap 'exit 143' HUP INT TERM; "
        'cd -- "$work"; export HOME="$work"; '
        # 在已选测试机上限制单文件和虚拟内存，GNU timeout 终止整个命令组。
        "ulimit -f 131072; ulimit -v 1048576; "
        f"timeout -k 3 {seconds}s sh -eu -c {shlex.quote(_INSPECT)} sh {url}"
    )


def run_ssh(storage, host_id: str, repo: str, run_id: str, cancelled: threading.Event) -> dict:
    host = storage.get_ssh_host(int(host_id))
    if not host:
        raise ValueError("SSH 测试机已删除")
    jumps = resolve_jump_chain(storage, host)
    if host["auth_type"] == "password" and host.get("vault_item_id"):
        from .. import passwords
        credential = passwords.get_entry(storage, host["vault_item_id"])
        host["password"] = str(credential.get("password") or "")
        host["username"] = host["username"] or str(credential.get("username") or "")
    if cancelled.is_set():
        return {}
    client = ssh_tools.SshSessionManager._dial_client(
        host=host["host"], port=host["port"], username=host["username"], auth_type=host["auth_type"],
        password=host["password"], key_path=host["key_path"], key_passphrase=host["key_passphrase"],
        timeout=8, jump_chain=jumps, stored_host_key=host["host_key"],
    )
    # 同时覆盖远端迟迟不确认 exec 请求的情况，远端仍有自己的超时回收。
    deadline = threading.Timer(55, client.close)
    deadline.daemon = True
    deadline.start()
    try:
        if cancelled.is_set():
            return {}
        if not host["host_key"]:
            fingerprint = ssh_tools.fingerprint_of_key(client.get_transport().get_remote_server_key())
            storage.update_ssh_host(int(host_id), {"host_key": fingerprint})
        result = ssh_ops._exec_client(
            client, _remote_command(repo, run_id, 45), timeout=50, max_chars=OUTPUT_LIMIT,
            cancel_event=cancelled,
        )
        result["output"] = bounded_output(result["output"])
        return result
    finally:
        deadline.cancel()
        client.close()
