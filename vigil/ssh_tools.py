"""SSH 会话管理：paramiko 连接 / 终端通道 / SFTP。

设计：
- 会话注册表 {sid: session}，sid 为随机 token（持有即权限，同局域网传文件模式）。
- 终端：invoke_shell(TERM=xterm-256color) 后起读线程，把通道输出追加进
  会话缓冲（bytearray + Condition），API 层 long-poll「自 since 起的新字节」；
  输入走 channel.send 原样透传——Tab 补全/Ctrl+R 等由远端 shell 天然完成。
- 主机密钥 TOFU：首次连接记录指纹；之后连不上/指纹变化都明确报错。
- 保活：Transport set_keepalive(30)。
- 凭据只在服务端使用，任何日志不落密码/口令。
"""
from __future__ import annotations

import base64
from concurrent.futures import ThreadPoolExecutor
import hashlib
import os
import queue
import re
import secrets
import shutil
import socket
import logging
import threading
import time
import uuid
from contextlib import ExitStack, contextmanager

from .ssh_transfer import download_file, staged_remote

log = logging.getLogger("vigil.ssh")

READ_WAIT_SEC = 8            # output long-poll 最长阻塞
BUFFER_MAX = 4 * 1024 * 1024  # 每会话输出缓冲上限（超出丢最旧的）
KEEPALIVE_SEC = 30

# 拖放暂存：WebView2 的 drop 事件不暴露本机路径（File.path 恒 undefined），
# 前端只能按 webkitGetAsEntry 的相对结构把字节流上来，落到这里换回真实路径。
SSH_STAGE_MAX_FILE = 2 * 1024 ** 3   # 单文件暂存上限（与启动器导入同口径）
SSH_TRANSFER_MAX_FILES = 5000        # 上传/下载的批量文件数上限

# 远端文本文件在线编辑：读/写共用的单文件上限，以及系统编辑器监视线程参数。
SSH_EDIT_MAX_BYTES = 2 * 1024 * 1024   # 内置编辑器 / 系统编辑器都只接 2MB 内文本
SSH_EDIT_WATCH_TTL = 2 * 3600          # 监视超过 2 小时自动收摊（删除本地副本）
SSH_EDIT_WATCH_POLL = 1.0              # 轮询本地文件签名的间隔（秒）
# 交互操作（列目录/读文件）优先时，先让上传暂停这么久把 TCP 发送缓冲排空，
# 小请求才不用排在一整窗数据后面；每次列目录只让路一次，对总吞吐影响很小。
PRIORITY_IO_DRAIN_SEC = 0.08
SFTP_PROGRESS_INTERVAL_SEC = 0.2  # 前端每 700ms 轮询一次，回调限到每秒 5 次
SFTP_UPLOAD_WORKERS = 3  # 有限并发：隐藏小文件逐个等待网络往返的延迟


def _transfer_file_snapshot(items, results, current="", current_bytes=0,
                            current_total=0, errors=None,
                            pending_status="queued"):
    """构造传输卡片需要的逐文件状态快照。"""
    result_by_name = {
        str(result.get("rel") or result.get("remote_rel") or ""): result
        for result in results
    }
    error_by_name = {}
    for message in errors or []:
        name, separator, detail = str(message).partition(": ")
        if separator:
            error_by_name[name] = detail
    files = []
    for item in items:
        if item.get("is_dir"):
            continue
        name = str(item.get("rel") or item.get("remote_rel") or "")
        result = result_by_name.get(name)
        error = (result or {}).get("error") or error_by_name.get(name)
        is_current = name == current
        status = ("error" if error or (result and result.get("ok") is False)
                  else "skipped" if result and result.get("skipped")
                  else "done" if result else "running" if is_current
                  else pending_status)
        files.append({
            "name": name,
            "size": int(item.get("size") or 0),
            "status": status,
            "bytes_done": (int(item.get("size") or 0) if result
                           else int(current_bytes or 0) if is_current else 0),
            "bytes_total": (int(current_total or 0) if is_current
                            else int(item.get("size") or 0)),
            "error": error,
        })
    return files

from .ssh_edit_watch import (  # noqa: E402, F401
    _EDIT_WATCHER,
    _EDIT_WATCHES,
    _EDIT_WATCH_LOCK,
)


def ssh_stage_root(data_dir: str) -> str:
    """拖放暂存根目录：<数据目录>/tmp/ssh-drop。

    上传 job 收尾后由 cleanup_stage_paths 整批删除；中间失败由前端
    DELETE /api/ssh/sftp/stage 兜底清理，避免碎文件堆在数据目录里。
    """
    return os.path.join(os.path.abspath(data_dir), "tmp", "ssh-drop")


def safe_stage_rel(raw: str) -> str:
    """前端给的相对路径 → 暂存目录内的安全相对路径。

    逐段过滤：`..`/`.` 丢弃、盘符与保留字符换成下划线、单段 ≤120 字、
    最多 32 层。结果永远落在暂存根内部，不可能借 `../` 逃逸。
    """
    parts: list[str] = []
    for seg in str(raw or "").replace("\\", "/").split("/"):
        seg = seg.rstrip(" .")
        if not seg or seg in (".", ".."):
            continue
        seg = re.sub(r'[<>:"|?*\x00-\x1f]', "_", seg)[:120]
        if seg:
            parts.append(seg)
        if len(parts) >= 32:
            break
    return "/".join(parts)[:240].rstrip("/ .")


def cleanup_stage_paths(data_dir: str, paths: list) -> int:
    """删掉这批上传路径对应的拖放暂存树，返回删除的目录数。

    只认 `<数据目录>/tmp/ssh-drop/<root>` 之下的路径（commonpath 判定，
    不做字符串前缀比较），用户真实文件一律不碰。
    """
    root = ssh_stage_root(data_dir)
    root_key = os.path.normcase(root)
    removed = 0
    seen: set[str] = set()
    for p in paths or []:
        try:
            full = os.path.abspath(str(p))
            if os.path.normcase(os.path.commonpath([full, root])) != root_key:
                continue
            rel = os.path.relpath(full, root)
            top = rel.split(os.sep)[0]
            if not top or top in (".", "..") or top in seen:
                continue
            seen.add(top)
            target = os.path.join(root, top)
            if os.path.isdir(target):
                shutil.rmtree(target)
                removed += 1
        except (ValueError, OSError) as e:
            log.warning("清理拖放暂存失败（%s）：%s", p, e)
    return removed



class SshError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def paramiko_available() -> bool:
    # 应用运行中 pip 新装的组件：FileFinder 目录缓存可能过期，先失效再 import
    import importlib
    importlib.invalidate_caches()
    try:
        import paramiko  # noqa: F401
        return True
    except ImportError:
        return False


def harden_paramiko_send() -> None:
    """放宽 paramiko 的发送死刑：默认 socket 超时 0.1s × 连续 10 次零进展
    （≈1 秒）就抛 EOFError 杀死传输线程——家用宽带晚高峰 1~15 秒的双向
    卡顿会随机杀掉会话，终端表现为「冻住」。替换为 30 秒零进展才判死，
    socket.timeout 本身无限重试（与 paramiko 原逻辑一致，只是更有耐心）。
    必须在 import paramiko 后、建连前调用一次。"""
    import errno
    import time as _time
    from paramiko.ssh_exception import ProxyCommandFailure
    from paramiko.packet import Packetizer

    if getattr(Packetizer.write_all, "_vigil_hardened", False):
        return

    def write_all(self, out):
        # 注意：双下划线属性在类外必须显式写 _Packetizer__ 前缀（名字改写）
        self._Packetizer__keepalive_last = _time.time()
        zero_iters = 0
        while len(out) > 0:
            retry_write = False
            try:
                n = self._Packetizer__socket.send(out)
            except socket.timeout:
                retry_write = True
            except socket.error as e:
                if e.errno == errno.EAGAIN:
                    retry_write = True
                else:
                    n = -1
            except ProxyCommandFailure:
                raise
            except Exception:
                n = -1
            if retry_write:
                n = 0
                if self._Packetizer__closed:
                    n = -1
            # 原:paramiko 以 10 次零进展(≈1s)为死刑线;放宽到 300 次(≈30s)，
            # 其间靠 TCP 自身重传恢复。真断了会在 read 方向先收到 EOF/RST。
            if n == 0 and zero_iters > 300:
                n = -1
            elif n > 0:
                zero_iters = 0
            else:
                zero_iters += 1
            if n < 0:
                raise EOFError()
            if n == len(out):
                break
            out = out[n:]

    write_all._vigil_hardened = True
    Packetizer.write_all = write_all


def _require_paramiko():
    try:
        import paramiko
        return paramiko
    except ImportError as e:
        raise SshError(
            400, "SSH 终端需要 paramiko 组件：点「一键安装」"
                 "或 pip install paramiko") from e


def _pipe_pair(a, b) -> None:
    """两个 channel 双向拷贝；任一侧 EOF/异常即关两侧。"""

    def one_way(src, dst):
        try:
            while True:
                data = src.recv(32768)
                if not data:
                    break
                dst.sendall(data)
        except Exception as e:  # noqa: BLE001 - 断开由 EOF 体现
            log.debug("隧道转发结束（EOF/断开）：%s", e)
        for c in (src, dst):
            try:
                c.close()
            except Exception as e:  # noqa: BLE001
                log.debug("关闭隧道 socket 失败（收尾兜底）：%s", e)

    threading.Thread(target=one_way, args=(a, b), daemon=True).start()
    threading.Thread(target=one_way, args=(b, a), daemon=True).start()


def fingerprint_of_key(key) -> str:
    """主机公钥指纹（sha256 base64，OpenSSH 同款格式）。"""
    digest = hashlib.sha256(key.asbytes()).digest()
    return "SHA256:" + base64.b64encode(digest).decode("ascii").rstrip("=")


def _load_pkey(paramiko, key_path: str, passphrase: str):
    """按常见算法依次尝试加载私钥。"""
    errors = []
    for cls in (paramiko.Ed25519Key, paramiko.RSAKey, paramiko.ECDSAKey):
        try:
            return cls.from_private_key_file(key_path, password=passphrase or None)
        except paramiko.PasswordRequiredException as e:
            raise SshError(400, "私钥有口令保护，请填写密钥口令") from e
        except paramiko.SSHException as e:
            errors.append(str(e))
    raise SshError(400, f"私钥加载失败（{key_path}）：{'; '.join(errors[:2])}")


class SshSession:
    """一条已连接的交互式 shell 会话。"""

    def __init__(self, client, channel, label: str):
        self.id = secrets.token_urlsafe(12)
        self.client = client
        self.channel = channel
        self.label = label
        self.host_key = ""   # 归属主机分组键（api_ssh.ssh_connect 连接后写入）
        self.forwards = {}
        self.bytes_in = 0          # 远端 → 本地累计（终端输出 + SFTP 下载）
        self.bytes_out = 0         # 本地 → 远端累计（终端输入 + SFTP 上传）
        self.latency = []          # [{"t": ms, "ms": float|None}]，环形上限 60
        self.last_probe = 0.0
        self._probe_target = None  # (host, port) —— connect 后由管理器写入
        self.created_at = time.time()
        self.info_cache = None
        self.info_cache_at = 0.0
        self.buffer = bytearray()
        self._trimmed = 0   # 累计从缓冲头部丢弃的字节数（偏移是绝对字节序号）
        self.lock = threading.Lock()
        self.cond = threading.Condition(self.lock)
        self.closed = False
        self._released = False
        # 交互操作（列目录/读文件）进行中：上传线程让路（见
        # SshSessionManager._priority_io 与 sftp_upload 的 _cb）。
        # 上传与列目录共用同一条 SSH/TCP，大块数据会把这个小请求排在
        # 一整窗发送缓冲后面——上传中打开目录要等几秒就是这么来的。
        self.io_priority = threading.Event()
        self.io_priority_count = 0
        self.io_priority_lock = threading.Lock()
        # 专用浏览连接（懒建）：列目录/读文件单独一条 TCP，不和上传抢
        # 同一条连接的发送缓冲。建不起来就回落主连接（见 _browse_client）
        self.browse_client = None
        self.browse_lock = threading.Lock()
        self.browse_retry_at = 0.0
        self.host_fp = ""      # 主连接握手时记录，浏览连接复验用
        self._browse_dial = None   # 用同一套凭据重连的闭包（只在内存）
        self.cwd = ""          # 最新跟踪的远端工作目录（OSC 7 / 提示符 / cd）
        self.env_tag = ""      # 环境标签（prod / staging / test / dev）
        self.jump_host_id = 0  # 跳板机 ID（0 = 直连）
        self.ephemeral = False
        self.channel_mode = "dual"  # dual(L1) / mux(L2 单连接复用) / shell(L3 仅终端)
        self.caps = {"sftp": None, "exec": None}
        self.source_format = ""
        self.transcript_recorder = None
        self._jump_clients = []

    def append(self, data: bytes) -> None:
        from .ssh_transcript import extract_cwd_from_bytes
        with self.cond:
            self.buffer.extend(data)
            self.bytes_in += len(data)
            # 用缓冲尾部解析，避免提示符被拆成多个 PTY 数据块时漏匹配
            detected_cwd = extract_cwd_from_bytes(bytes(self.buffer[-600:]))
            if detected_cwd:
                self.cwd = detected_cwd
            if len(self.buffer) > BUFFER_MAX:
                drop = len(self.buffer) - BUFFER_MAX
                del self.buffer[:drop]
                self._trimmed += drop
            recorder = self.transcript_recorder
            self.cond.notify_all()
        if recorder is not None:
            recorder.write(data)
        # 广播到 manager 级活动条件：多路复用长轮询（read_multi）靠它
        # 一次性等所有会话，浏览器只需一条连接
        act = getattr(self, "_activity", None)
        if act is not None:
            with act:
                act.notify_all()

    def read_since(self, since: int, wait: float = READ_WAIT_SEC) -> dict:
        """返回自绝对偏移 since 起的新输出；无新数据时阻塞等待至多 wait 秒。

        偏移必须是「历史总字节数」口径：缓冲截断只丢头部、不动这个计数，
        否则追赶到位后 len(buffer) 恰好追平 since，新输出永远不满足
        唤醒条件——表现为终端卡死、打字无回显。"""
        deadline = time.time() + max(0.5, wait)
        with self.cond:
            while self._trimmed + len(self.buffer) <= since and not self.closed \
                    and time.time() < deadline:
                self.cond.wait(0.5)
            start = max(0, since - self._trimmed)
            data = bytes(self.buffer[start:])
            return {"index": self._trimmed + len(self.buffer), "data": data,
                    "closed": self.closed or self.channel.closed}

    def send(self, data: str) -> None:
        if self.closed or self.channel.closed:
            raise SshError(410, "连接已断开")
        encoded = data.encode("utf-8", "replace")
        try:
            self.channel.sendall(encoded)
        except (EOFError, OSError) as e:
            # 写死（EOFError = paramiko 判定对端失联/发送 1s 零进展）。
            # 必须立刻收尸：僵尸会话的表现是终端冻住且永不报错，用户
            # 只能干等。标记 closed + 从注册表移除，前端轮询随即收到
            # gone → 标签收起，可一键重连。
            manager = getattr(self, "_manager_ref", None)
            if manager is not None:
                manager.close(self.id)
            else:
                self.close()
            raise SshError(410, "连接已断开") from e
        with self.lock:
            self.bytes_out += len(encoded)
            if "\r" in data or "\n" in data:
                from .ssh_transcript import track_cwd_from_input
                next_cwd = track_cwd_from_input(self.cwd, data.strip())
                if next_cwd:
                    self.cwd = next_cwd

    def resize(self, cols: int, rows: int) -> None:
        try:
            self.channel.resize_pty(width=max(20, cols), height=max(10, rows))
        except Exception as e:   # noqa: BLE001 - 少数服务器不支持 resize，忽略
            log.debug("终端 resize 不被服务器支持（忽略）：%s", e)

    def close(self) -> None:
        with self.cond:
            if self._released:
                return
            self._released = self.closed = True
            self.cond.notify_all()
        for fid in list(self.forwards):
            self.stop_forward(fid)
        try:
            self.channel.close()
        except Exception as e:   # noqa: BLE001
            log.debug("关闭终端 channel 失败（收尾兜底）：%s", e)
        with self.browse_lock:
            browse = self.browse_client
            self.browse_client = None
            self._browse_dial = None   # 别让闭包里的凭据跟着会话对象一直活着
        if browse is not None:
            try:
                browse.close()
            except Exception as e:   # noqa: BLE001
                log.debug("关闭浏览连接失败（收尾兜底）：%s", e)
        recorder = getattr(self, "transcript_recorder", None)
        self.transcript_recorder = None
        if recorder is not None:
            try:
                recorder.close()
            except Exception as e:   # noqa: BLE001
                log.debug("关闭会话日志失败（收尾兜底）：%s", e)
        try:
            self.client.close()
        except Exception as e:   # noqa: BLE001
            log.debug("关闭 SSH client 失败（收尾兜底）：%s", e)
        for jc in reversed(getattr(self, "_jump_clients", None) or []):
            try:
                jc.close()
            except Exception as e:   # noqa: BLE001
                log.debug("关闭跳板机连接失败（收尾兜底）：%s", e)
        self._jump_clients = []

    # ---------- 端口转发（本地 -L 隧道 + 内网穿透 -R 隧道） ----------

    def start_forward(self, fid: int, listen_port: int,
                      remote_host: str, remote_port: int,
                      direction: str = "L", public: bool = False) -> dict:
        """端口转发。direction：
        - "L" 本地转发：本机 127.0.0.1:listen_port 开真实监听，连接经
          direct-tcpip 通道转到远端 remote_host:remote_port。
        - "R" 内网穿透：经 SSH 让服务器 listen_port 开监听，外部/服务器上
          的访问经隧道转回本机 remote_host:remote_port 的服务（frp 的 SSH 版）。
          public=True 时请求绑定 0.0.0.0（公网可直接访问，需服务器
          sshd 开 GatewayPorts clientspecified；否则 sshd 静默降级为仅本机）。

        注意：-L 的本地监听必须自己 bind；-R 的远端监听由 sshd 负责，
        paramiko 的 request_port_forward 正是为此而生（此前 -L 误用它）。"""
        fid = int(fid)
        if fid in self.forwards:
            raise SshError(400, "该转发已在运行")
        if not 1 <= int(listen_port) <= 65535:
            raise SshError(400, "端口范围 1-65535")
        if not remote_host or not 1 <= int(remote_port) <= 65535:
            raise SshError(400, "目标地址与端口必填，端口范围 1-65535")
        transport = self.client.get_transport()
        if transport is None or not transport.is_active():
            raise SshError(410, "连接已断开，无法建立转发")

        if str(direction).upper() == "R":
            return self._start_reverse(
                fid, int(listen_port), str(remote_host), int(remote_port),
                bind_public=bool(public))
        return self._start_local(
            fid, int(listen_port), str(remote_host), int(remote_port))

    def _start_local(self, fid: int, listen_port: int,
                     remote_host: str, remote_port: int) -> dict:
        transport = self.client.get_transport()
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            srv.bind(("127.0.0.1", listen_port))
            srv.listen(16)
        except OSError as e:
            srv.close()
            hint = "（端口已被占用）" if e.errno == 10048 else ""
            raise SshError(400, f"本地端口 {listen_port} 监听失败{hint}：{e}") from e

        info = {"listen_port": listen_port, "error": "",
                "direction": "L", "sock": srv, "clients": []}

        def accept_loop():
            while True:
                try:
                    client, addr = srv.accept()
                except OSError:
                    break                      # 监听套接字已关（stop 或会话关闭）
                try:
                    chan = transport.open_channel(
                        "direct-tcpip",
                        (str(remote_host), int(remote_port)),
                        (str(addr[0]), int(addr[1])))
                except Exception as e:  # noqa: BLE001 - 远端拒绝/通道开失败
                    info["error"] = f"打开远端通道失败：{e}"
                    try:
                        client.close()
                    except OSError:
                        pass
                    continue
                info["clients"].append((client, chan))
                _pipe_pair(client, chan)

        threading.Thread(target=accept_loop, name=f"sshfwd-{fid}",
                         daemon=True).start()
        self.forwards[fid] = info
        return {"listen_port": info["listen_port"], "error": info["error"]}

    def _start_reverse(self, fid: int, listen_port: int,
                       remote_host: str, remote_port: int,
                       bind_public: bool) -> dict:
        """内网穿透（-R）：请求服务器监听 listen_port，访问者连服务器端口
        时 sshd 送来 forwarded-tcpip 通道，转回本机 remote_host:remote_port。
        若服务器 sshd 的 GatewayPorts 关闭，监听会静默降级为仅服务器本机
        可访问——此处无从探测，由前端提示用户自查。"""
        transport = self.client.get_transport()
        bind = "0.0.0.0" if bind_public else "127.0.0.1"
        info = {"listen_port": listen_port, "error": "",
                "direction": "R", "bind": bind, "clients": []}

        def handler(chan, origin, server):
            # 服务器侧有访问者连进来 → 连本机目标服务 → 双向泵
            try:
                local = socket.create_connection(
                    (str(remote_host), int(remote_port)), timeout=5)
            except Exception as e:  # noqa: BLE001 - 本地服务不在线
                info["error"] = f"本地服务 {remote_host}:{remote_port} 连不上：{e}"
                try:
                    chan.close()
                except Exception as e:  # noqa: BLE001
                    log.debug("关闭转发 channel 失败（收尾兜底）：%s", e)
                return
            info["clients"].append((chan, local))
            _pipe_pair(chan, local)

        try:
            transport.request_port_forward(bind, listen_port, handler)
        except Exception as e:  # noqa: BLE001 - 服务器拒绝/参数错误
            raise SshError(400, f"服务器开监听失败（{listen_port}）：{e}") from e
        self.forwards[fid] = info
        if bind_public:
            # sshd 对 GatewayPorts=off 的 0.0.0.0 请求会「成功但静默降级成
            # 127.0.0.1」，协议层毫无信号——登服务器核实实际绑定，别让人以为公网通了
            info.update(self.probe_public_forward(listen_port))
        return {"listen_port": info["listen_port"], "error": info["error"],
                "public_bind": info.get("public_bind", ""),
                "warning": info.get("warning", "")}

    def stop_forward(self, fid: int) -> bool:
        info = self.forwards.pop(int(fid), None)
        if not info:
            return False
        if info.get("direction") == "R":
            # -R：撤销服务器上的监听
            transport = self.client.get_transport()
            if transport is not None:
                try:
                    transport.cancel_port_forward(
                        info.get("bind", "127.0.0.1"), int(info["listen_port"]))
                except Exception as e:  # noqa: BLE001 - 连接已死也照样收尾
                    log.debug("取消端口转发失败（连接可能已死）：%s", e)
        else:
            try:
                info["sock"].close()           # 关监听，accept_loop 随之退出
            except (OSError, KeyError):
                pass
        for client, chan in info.get("clients", []):   # 掐断存量隧道
            for c in (client, chan):
                try:
                    c.close()
                except Exception as e:  # noqa: BLE001
                    log.debug("关闭存量隧道连接失败（收尾兜底）：%s", e)
        return True

    # ---- 内网穿透公网可用性探测（GatewayPorts 静默降级的唯一可靠判据是实际绑定） ----

    _PUBLIC_FIX = (
        "在服务器执行 echo 'GatewayPorts clientspecified' >> /etc/ssh/sshd_config "
        "&& systemctl reload sshd，然后重连 SSH 会话再启动转发"
        "（已建立的会话不会读新配置，必须重连）")

    @staticmethod
    def _parse_public_bind(out: str, listen_port: int) -> str:
        """解析 ss / netstat 输出里 listen_port 的实际绑定：
        "0.0.0.0"=通配地址（公网可访问）；"127.0.0.1"=被 sshd 静默降级成仅服务器
        本机（公网访问不到）；"unknown"=没查到（工具缺失 / 端口没列出）。"""
        wild = {"0.0.0.0", "*", "::"}
        loop = {"127.0.0.1", "::1", "localhost"}
        suffix = f":{int(listen_port)}"
        addrs = set()
        for line in (out or "").splitlines():
            for tok in line.split():
                if tok.endswith(suffix):
                    addrs.add(tok[:-len(suffix)].strip("[]"))
        if addrs & wild:
            return "0.0.0.0"
        if addrs and addrs <= loop:
            return "127.0.0.1"
        return "unknown"

    def probe_public_forward(self, listen_port: int, timeout: float = 6) -> dict:
        """启动公网穿透后登服务器核实端口实际绑定 + 读 sshd 的 GatewayPorts。
        返回 {"public_bind", "warning"}；探测是锦上添花，失败只降级为
        unknown，绝不挡转发建立。"""
        try:
            _, stdout, _ = self.client.exec_command(
                "ss -lnt 2>/dev/null; netstat -lnt 2>/dev/null; "
                "echo __GP__; sshd -T 2>/dev/null | grep -i '^gatewayports'",
                timeout=timeout)
            out = stdout.read().decode("utf-8", "replace")
        except Exception:  # noqa: BLE001 - 探测失败不影响转发本身
            return {"public_bind": "unknown", "warning": ""}
        port_part, _, gp_part = out.partition("__GP__")
        bind = self._parse_public_bind(port_part, listen_port)
        gp = ""
        for line in gp_part.splitlines():
            parts = line.split()
            if parts and parts[0].lower() == "gatewayports":
                gp = parts[1].lower() if len(parts) > 1 else ""
        warning = ""
        if bind == "127.0.0.1" or (bind == "unknown" and gp == "no"):
            warning = (
                f"公网穿透没生效：端口 {listen_port} 只绑在服务器本机"
                f"（127.0.0.1），外面访问不到——服务器 sshd 的 GatewayPorts 未开放"
                f"（当前值：{gp or '未知'}）。修复：{self._PUBLIC_FIX}。")
        return {"public_bind": bind, "warning": warning}

    def list_forwards(self) -> dict:
        return {str(fid): {"listen_port": v["listen_port"],
                           "direction": v.get("direction", "L"),
                           "error": v["error"],
                           "public_bind": v.get("public_bind", ""),
                           "warning": v.get("warning", "")}
                for fid, v in self.forwards.items()}

    def run_and_capture(self, command: str, timeout: float = 12.0,
                        quiet: float = 0.8) -> dict:
        """把命令发进终端（用户看得见它跑），截取它产生的输出：直到输出
        静默 quiet 秒（提示符回来）或 timeout 到点。返回 {"output", "timed_out"}。
        AI 分析闭环的下半段（命令卡「发送并分析」用）；游标用与
        read_since 同一套 _trimmed 语义，缓冲被裁也不丢。"""
        mark = self._trimmed + len(self.buffer)
        self.send(str(command) + "\n")
        deadline = time.time() + timeout
        last_len = len(self.buffer)
        last_change = time.time()
        timed_out = False
        while True:
            time.sleep(0.15)
            cur = len(self.buffer)
            if cur != last_len:
                last_len = cur
                last_change = time.time()
            elif time.time() - last_change >= quiet:
                break
            if time.time() >= deadline:
                timed_out = True
                break
        start = max(0, mark - self._trimmed)
        out = bytes(self.buffer[start:]).decode("utf-8", "replace")
        return {"output": out, "timed_out": timed_out}

    # ---------- 连接统计 ----------

    def probe_latency(self, force: bool = False) -> None:
        """惰性探测：距上次 ≥15s（或 force）才真正 TCP 探测，结果入环形缓冲。"""
        now = time.time()
        if self.latency:
            self.last_probe = self.latency[-1]["t"] / 1000.0
        if not force and now - self.last_probe < 15:
            return
        self.last_probe = now
        self._probe_once()

    def _probe_once(self) -> None:
        ms = None
        target = self._probe_target
        if target:
            import socket
            t0 = time.perf_counter()
            try:
                with socket.create_connection(target, timeout=3):
                    ms = round((time.perf_counter() - t0) * 1000, 1)
            except OSError:
                ms = None            # 不可达记 null 断点，不弹错
        self.latency.append({"t": int(time.time() * 1000), "ms": ms})
        if len(self.latency) > 60:
            del self.latency[:-60]


# ---------- 危险命令护栏（零 LLM 确定性扫描，发送到终端前必过） ----------
# (正则, 级别, 说明)：danger=毁数据/锁死机器（红色强确认），warn=需留意（黄色提醒）
# 边界一律用 lookahead 钉死：`rm -f /tmp/a.log`、`mount x /mnt` 这类日常命令不许误报
_DANGER_RULES: list[tuple] = [
    (r"\brm\s+(?:-[a-zA-Z]*[rRf][a-zA-Z]*\s+)*(?:--\S+\s+)*"
     r"(?:/\*|/\.\.?(?=\s|$|[|;&])|\.\.?(?=\s|$|[|;&])|~(?=\s|$|[|;&])"
     r"|\$HOME(?=\s|$|[|;&])"
     r"|(?:/etc|/usr|/var|/boot|/bin|/sbin|/lib)(?=/|\s|$|[|;&])"
     r"|/(?=\s|$|[|;&]))",
     "danger", "删除系统关键路径（rm 指向 /、/etc、/usr 等）"),
    (r"\bmkfs(?:\.\w+)?\b", "danger", "格式化文件系统（mkfs）"),
    (r"\bdd\b[^|;&]*\bof=/dev/(?:sd|vd|hd|xvd|nvme)\w*",
     "danger", "dd 直写块设备，可能毁盘"),
    (r":\(\)\s*\{\s*:\s*\|\s*:\s*&\s*\}\s*;\s*:", "danger", "fork 炸弹"),
    (r"\bkill\s+-9\s+-1\b", "danger", "杀掉系统所有进程"),
    (r">\s*/dev/(?:sd|vd|hd|xvd|nvme)\w*", "danger", "重定向直写块设备"),
    (r"\bchmod\s+(?:-R\s+)?777\s+/(?=\s|$|[|;&])", "danger", "给根目录开 777 权限"),
    (r"\bchown\s+-R\s+\S+\s+/(?=\s|$|[|;&])", "danger", "递归改根目录属主"),
    (r"\bsystemctl\s+(?:stop|disable|mask)\s+(?:ssh|sshd)\b",
     "danger", "停 SSH 服务可能把自己锁在外面"),
    (r"\b(?:curl|wget)\b[^|;&]*\|\s*(?:sudo\s+)?(?:ba|z)?sh\b",
     "warn", "下载脚本直接管道执行，建议先看内容再跑"),
    (r"\b(?:reboot|shutdown|halt|poweroff|init\s+0)\b", "warn", "重启/关机"),
    (r"\biptables\s+(?:-F|-X)\b|\bufw\s+disable\b"
     r"|\bsystemctl\s+stop\s+(?:firewalld|nftables)\b",
     "warn", "清空/关闭防火墙"),
    (r"\bmount\s+(?:-o\s+\S+\s+)*\S+\s+/(?=\s|$|[|;&])", "warn", "挂载到根目录"),
]


def scan_dangerous_command(command: str) -> dict:
    """危险命令护栏：零 LLM 正则扫描（发往终端的完整命令都该过一遍）。
    返回 {"warned", "danger", "reasons"}。只提示不拦截执行——终端是用户的，
    护栏的职责是「按下前让你多看一眼」，不是越权说不。"""
    text = str(command or "")
    reasons: list[str] = []
    danger = False
    for pat, level, why in _DANGER_RULES:
        if re.search(pat, text):
            danger = danger or level == "danger"
            reasons.append(("【危险】" if level == "danger" else "【留意】") + why)
    return {"warned": bool(reasons), "danger": danger, "reasons": reasons}


# ---------- AI 诊断快照：一组只读命令，一次体检看清整台机器 ----------
DIAG_SNAPSHOT_CMDS = (
    ("系统", "uname -a; cat /etc/os-release 2>/dev/null | head -3"),
    ("运行时长与负载", "uptime"),
    ("内存", "free -m"),
    ("磁盘", "df -h"),
    ("失败的服务", "systemctl --failed --no-pager 2>/dev/null | head -15"),
    ("最近错误日志",
     "journalctl -p err -n 15 --no-pager 2>/dev/null || dmesg 2>/dev/null | tail -15"),
    ("监听端口",
     "ss -lntp 2>/dev/null | head -25 || netstat -lntp 2>/dev/null | head -25"),
    ("内存占用 Top", "ps aux --sort=-%mem 2>/dev/null | head -12"),
)


class SshSessionManager:
    """会话注册表：连接 / 输入输出 / SFTP / 关闭。挂在 Api 实例上。"""

    # 专用浏览连接建不起来时的退避（秒）：服务器限会话数/2FA 拒绝只留一条记录，
    # 别每列一次目录就重连一次
    BROWSE_RETRY_SEC = 60.0

    def __init__(self):
        self.sessions: dict[str, SshSession] = {}
        self.lock = threading.Lock()
        # 任意会话有新输出时广播（append 时 notify）：多路复用长轮询的唤醒源
        self.activity = threading.Condition()

    # ---- 连接 ----

    @staticmethod
    def _dial_single(paramiko, host: str, port: int, username: str,
                     auth_type: str, password: str, key_path: str,
                     key_passphrase: str, timeout: float = 12,
                     sock=None, label_prefix: str = "",
                     legacy_algos: bool = False):
        client = paramiko.SSHClient()
        client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        connect_kwargs = dict(
            hostname=host, port=int(port), username=username,
            password=password or None if auth_type == "password" else None,
            pkey=(_load_pkey(paramiko, key_path, key_passphrase)
                  if auth_type == "key" else None),
            sock=sock,
            look_for_keys=False, allow_agent=False,
            timeout=timeout, banner_timeout=timeout,
            auth_timeout=timeout,
        )
        if legacy_algos:
            connect_kwargs["disabled_algorithms"] = {}
        try:
            try:
                client.connect(**connect_kwargs)
            except TypeError:
                connect_kwargs.pop("disabled_algorithms", None)
                client.connect(**connect_kwargs)
        except paramiko.AuthenticationException as e:
            client.close()
            raise SshError(403, f"{label_prefix}认证失败：用户名、密码或私钥不正确") from e
        except paramiko.SSHException as e:
            client.close()
            raise SshError(502, f"{label_prefix}SSH 连接失败：{e}") from e
        except OSError as e:
            client.close()
            raise SshError(502, f"{label_prefix}无法连接 {host}:{port}（{e}）") from e
        return client

    @staticmethod
    def _dial_client(host: str, port: int, username: str, auth_type: str,
                     password: str, key_path: str, key_passphrase: str,
                     timeout: float = 12, jump_chain: list[dict] | None = None,
                     jump_clients_out: list | None = None,
                     legacy_algos: bool = False):
        """建立一条已认证的 SSHClient（支持可选 ProxyJump 跳板机链）。

        jump_chain 按由外到内排序：[outer_bastion, ..., inner_bastion]。
        如果传入 jump_clients_out，成功后会把跳板机客户端追加进去供会话关闭时统一回收；
        未传入时挂载到 client._vigil_jump_clients，close() 时不会静默泄漏。
        """
        paramiko = _require_paramiko()
        jumps: list = []
        sock = None
        try:
            for hop in (jump_chain or []):
                hname = hop.get("name") or f"{hop.get('username')}@{hop.get('host')}"
                jc = SshSessionManager._dial_single(
                    paramiko,
                    host=str(hop["host"]), port=int(hop.get("port") or 22),
                    username=str(hop.get("username") or "root"),
                    auth_type=str(hop.get("auth_type") or "password"),
                    password=str(hop.get("password") or ""),
                    key_path=str(hop.get("key_path") or ""),
                    key_passphrase=str(hop.get("key_passphrase") or ""),
                    timeout=timeout, sock=sock,
                    label_prefix=f"跳板机「{hname}」",
                    legacy_algos=legacy_algos,
                )
                jumps.append(jc)
                tr = jc.get_transport()
                if tr is None:
                    raise SshError(502, f"跳板机「{hname}」传输通道建立失败")
                tr.set_keepalive(KEEPALIVE_SEC)
                try:
                    sock = tr.open_channel(
                        "direct-tcpip", (str(host), int(port)), ("127.0.0.1", 0), timeout=timeout
                    ) if len(jumps) == len(jump_chain) else tr.open_channel(
                        "direct-tcpip",
                        (str(jump_chain[len(jumps)]["host"]), int(jump_chain[len(jumps)].get("port") or 22)),
                        ("127.0.0.1", 0), timeout=timeout,
                    )
                except Exception as exc:
                    raise SshError(502, f"经跳板机「{hname}」打通隧道失败：{exc}") from exc
            client = SshSessionManager._dial_single(
                paramiko, host=host, port=int(port), username=username,
                auth_type=auth_type, password=password, key_path=key_path,
                key_passphrase=key_passphrase, timeout=timeout, sock=sock,
            )
            if jumps:
                if jump_clients_out is not None:
                    jump_clients_out.extend(jumps)
                else:
                    orig_close = client.close

                    def _close_with_jumps():
                        try:
                            orig_close()
                        finally:
                            for _jc in reversed(jumps):
                                try:
                                    _jc.close()
                                except Exception as _exc:
                                    log.debug("关闭跳板机连接失败：%s", _exc)

                    client.close = _close_with_jumps
            return client
        except Exception:
            for _jc in reversed(jumps):
                try:
                    _jc.close()
                except Exception as _exc:
                    log.debug("清理失败跳板机连接失败：%s", _exc)
            raise

    def connect(self, host: str, port: int, username: str, auth_type: str,
                password: str = "", key_path: str = "",
                key_passphrase: str = "", label: str = "",
                stored_host_key: str = "", cols: int = 100, rows: int = 30,
                on_host_key=None, jump_chain: list[dict] | None = None,
                env_tag: str = "", jump_host_id: int = 0,
                ephemeral: bool = False, mux_only: bool = False,
                skip_tofu_fail: bool = False, legacy_algos: bool = False,
                source_format: str = "") -> dict:
        """建立 SSH 会话（支持 ProxyJump 跳板链与 L1/L2/L3 堡垒机复用）。"""
        paramiko = _require_paramiko()
        harden_paramiko_send()
        if not host or not username:
            raise SshError(400, "主机与用户名不能为空")
        jump_clients: list = []
        client = self._dial_client(host, port, username, auth_type,
                                   password, key_path, key_passphrase,
                                   jump_chain=jump_chain,
                                   jump_clients_out=jump_clients,
                                   legacy_algos=legacy_algos)

        # 从握手到终端成功创建前，任何一步失败都不能留下后台连接。
        with ExitStack() as cleanup:
            cleanup.callback(client.close)
            for jc in reversed(jump_clients):
                cleanup.callback(jc.close)
            transport = client.get_transport()
            fp = fingerprint_of_key(transport.get_remote_server_key())
            if stored_host_key and stored_host_key != fp:
                if skip_tofu_fail or ephemeral:
                    log.info("临时/堡垒机会话跳过主机指纹不一致拦截（%s:%s）", host, port)
                else:
                    raise SshError(
                        400, f"主机密钥与首次连接时不一致（可能存在中间人风险）。\n"
                             f"已记录：{stored_host_key}\n本次：{fp}\n"
                             f"确认服务器重装过的话，在主机管理里删除该主机后重新添加。")
            if on_host_key and not ephemeral:
                on_host_key(fp)
            transport.set_keepalive(KEEPALIVE_SEC)
            try:
                channel = client.invoke_shell(term="xterm-256color",
                                              width=max(20, cols), height=max(10, rows))
            except (paramiko.SSHException, OSError, EOFError) as exc:
                raise SshError(502, f"终端初始化失败：{exc}") from exc
            session = SshSession(client, channel, label or f"{username}@{host}")
            session._jump_clients = jump_clients
            session.env_tag = str(env_tag or "")
            session.jump_host_id = int(jump_host_id or 0)
            session.ephemeral = bool(ephemeral)
            session.channel_mode = "mux" if mux_only else "dual"
            session.source_format = str(source_format or "")
            cleanup.pop_all()
        session.host_fp = fp
        if mux_only:
            # L2 单连接复用：禁止二次拨号，避免消耗一次性堡垒机令牌
            session._browse_dial = None
        else:
            # L1 双连接：专用浏览连接用同一套凭据重连（闭包只在内存，不落任何日志/接口）
            session._browse_dial = lambda: self._dial_client(
                host, int(port), username, auth_type,
                password, key_path, key_passphrase, timeout=6,
                jump_chain=jump_chain, legacy_algos=legacy_algos)
        session._probe_target = (host, int(port))
        session._activity = self.activity
        session._manager_ref = self   # send() 写死时收尸用
        with self.lock:
            self.sessions[session.id] = session

        # 读线程：通道 → 缓冲。15s 静默超时：recv 空转不致命（会话本来
        # 就可能长时间无输出），但传输线程已死（is_active=False）时必须
        # 醒来收尸——否则 TCP 僵死后会话永远「假活」，终端冻住无提示
        def _reader():
            import logging as _log
            _logger = _log.getLogger("vigil.ssh_reader")
            try:
                channel.settimeout(15)
                while True:
                    try:
                        data = channel.recv(65536)
                    except socket.timeout:
                        _logger.info("[%s] 15s 无入站数据（keepalive 探活）",
                                     session.id[:6])
                        # 注意 self 是 Manager；会话关闭标记在 session 上
                        if session.closed or not client.get_transport() \
                                or not client.get_transport().is_active():
                            _logger.warning("[%s] 传输已死，读线程收尸",
                                            session.id[:6])
                            break
                        continue
                    if not data:
                        _logger.warning("[%s] 通道 EOF（服务端关闭）",
                                        session.id[:6])
                        break
                    session.append(data)
            except Exception as e:   # noqa: BLE001 - 断开由 closed 标记
                _logger.warning("[%s] 读线程异常退出: %r", session.id[:6], e)
            session.append("\r\n\x1b[90m[连接已断开]\x1b[0m\r\n".encode("utf-8"))
            # 即使页面没有轮询，远端 EOF 也必须释放浏览连接、转发和缓冲。
            self.close(session.id)

        try:
            threading.Thread(target=_reader, name=f"ssh-{session.id[:6]}",
                             daemon=True).start()
        except RuntimeError as exc:
            self.close(session.id)
            raise SshError(500, f"终端监听启动失败：{exc}") from exc
        return {"id": session.id, "fingerprint": fp,
                "label": session.label,
                "ephemeral": session.ephemeral,
                "channel_mode": session.channel_mode,
                "caps": dict(session.caps),
                "source_format": session.source_format}

    def list_sessions(self) -> list[dict]:
        with self.lock:
            items = list(self.sessions.values())
        return [{"id": s.id, "label": s.label, "closed": s.closed,
                 "created_at": s.created_at,
                 "host_key": getattr(s, "host_key", ""),
                 "cwd": getattr(s, "cwd", ""),
                 "env_tag": getattr(s, "env_tag", ""),
                 "jump_host_id": int(getattr(s, "jump_host_id", 0) or 0),
                 "ephemeral": bool(getattr(s, "ephemeral", False)),
                 "channel_mode": getattr(s, "channel_mode", "dual"),
                 "caps": dict(getattr(s, "caps", None) or {"sftp": None, "exec": None}),
                 "source_format": getattr(s, "source_format", ""),
                 "recording": bool(getattr(s, "transcript_recorder", None))} for s in items]

    def get_transcript(self, sid: str, max_chars: int = 200_000) -> dict:
        from .ssh_transcript import sanitize_transcript
        session = self.get(sid)
        with session.cond:
            raw = bytes(session.buffer)
        text = sanitize_transcript(raw, max_chars=max_chars)
        rec = getattr(session, "transcript_recorder", None)
        return {
            "text": text,
            "cwd": getattr(session, "cwd", ""),
            "label": session.label,
            "recording": rec.info() if rec else {"recording": False, "path": "", "bytes": 0},
        }

    def start_transcript(self, sid: str, log_dir: str) -> dict:
        from .ssh_transcript import SessionTranscriptRecorder
        session = self.get(sid)
        with session.cond:
            if session.transcript_recorder is not None:
                return session.transcript_recorder.info()
            rec = SessionTranscriptRecorder(log_dir, session.label)
            session.transcript_recorder = rec
            existing = bytes(session.buffer)
        if existing:
            rec.write(existing)
        return rec.info()

    def stop_transcript(self, sid: str) -> dict:
        session = self.get(sid)
        with session.cond:
            rec = session.transcript_recorder
            session.transcript_recorder = None
        if rec is None:
            return {"recording": False, "path": "", "bytes": 0}
        return rec.close()

    def sftp_transfer_between(self, src_sid: str, src_path: str,
                              dst_sid: str, dst_dir: str) -> dict:
        """在两个活跃 SSH 会话之间流式中转单个文件（不污染本地下载目录）。"""
        import posixpath
        import stat as _stat

        if src_sid == dst_sid:
            raise SshError(400, "源主机和目标主机不能是同一个会话")
        src = self.get(src_sid)
        dst = self.get(dst_sid)
        src_p = str(src_path or "").strip()
        dst_d = str(dst_dir or "").strip() or "/"
        if not src_p:
            raise SshError(400, "请指定要中转的源文件路径")
        base_name = posixpath.basename(src_p.rstrip("/"))
        if not base_name:
            raise SshError(400, "无效的源文件路径")
        dst_p = posixpath.join(dst_d, base_name)
        max_bytes = 256 * 1024 * 1024
        with self._browse_channel(src) as (ssftp, _), self._browse_channel(dst) as (dsftp, _):
            try:
                st = ssftp.stat(src_p)
            except OSError as exc:
                raise SshError(404, f"源文件不可读：{exc}") from exc
            if _stat.S_ISDIR(st.st_mode or 0):
                raise SshError(400, "跨机直传暂仅支持单个文件（文件夹请先打包或下载后再传）")
            total = int(st.st_size or 0)
            if total > max_bytes:
                raise SshError(400, "跨机直传单文件上限 256MB，更大文件请先下载到本地")
            copied = 0
            # L2 单连接复用时调温和分块（32KB），防止塞满共享 TCP 缓冲拖慢终端按键
            is_mux = (
                getattr(src, "channel_mode", "dual") == "mux"
                or getattr(dst, "channel_mode", "dual") == "mux"
            )
            chunk_size = 32768 if is_mux else 262144
            try:
                with ssftp.open(src_p, "rb") as rf, dsftp.open(dst_p, "wb") as wf:
                    while True:
                        chunk = rf.read(chunk_size)
                        if not chunk:
                            break
                        wf.write(chunk)
                        copied += len(chunk)
            except OSError as exc:
                raise SshError(502, f"跨机传输失败：{exc}") from exc
        return {"ok": True, "src_path": src_p, "dst_path": dst_p, "size": copied}

    def get(self, sid: str) -> SshSession:
        session = self.sessions.get(str(sid or ""))
        if not session:
            raise SshError(404, "会话不存在或已关闭")
        return session

    def read_multi(self, wants: dict[str, int],
                   wait: float = READ_WAIT_SEC) -> dict:
        """一次等待多个会话的新输出（多路复用长轮询）。

        浏览器对同一 host 只有 6 条 HTTP/1.1 连接，每会话各挂一条长轮询
        （在途率≈100%）在 5 台以上时会把连接池吃光——按键 POST 全部排队，
        表现为「连多台服务器后打字卡顿」。这里所有会话合并到一条连接：
        任意会话有新输出经 activity 广播唤醒，只返回有变化的会话。
        返回 {sid: {"index","data","closed"} 或 {"gone": True}}。"""
        deadline = time.time() + max(0.5, wait)
        out: dict = {}
        # 保持本轮在途读取的引用，EOF 注销时仍能交付末尾输出。
        pending = {sid: self.sessions.get(sid) for sid in wants}
        while True:
            for sid, since in list(wants.items()):
                if sid in out:
                    continue
                session = pending[sid]
                if session is None:
                    out[sid] = {"gone": True}
                    continue
                with session.cond:
                    end = session._trimmed + len(session.buffer)
                    if end > since or session.closed or session.channel.closed:
                        start = max(0, since - session._trimmed)
                        out[sid] = {"index": end,
                                    "data": bytes(session.buffer[start:]),
                                    "closed": session.closed
                                              or session.channel.closed}
            if out or time.time() >= deadline:
                return out
            with self.activity:
                remaining = deadline - time.time()
                if remaining > 0:
                    # 0.25s 钳位兜漏通知竞态（notify 发生在扫描与 wait 之间）：
                    # 全屏程序（vim）按键回画的下限延迟由它决定
                    self.activity.wait(min(remaining, 0.25))

    def close(self, sid: str) -> None:
        with self.lock:
            session = self.sessions.pop(str(sid or ""), None)
        if session:
            session.close()
            _stop_session_watches(session.id)

    def close_all(self) -> None:
        with self.lock:
            sessions = list(self.sessions.values())
            self.sessions.clear()
        for s in sessions:
            s.close()
            _stop_session_watches(s.id)

    # ---- 服务器信息 ----

    def diag_snapshot(self, sid: str, force: bool = False) -> str:
        """AI 诊断快照：跑一组只读命令采集整机状态拼成文本，给 AI 当上下文
        （「帮我看看这台机器」一次问透）。缓存 60s；某段失败留空不让整体报废。"""
        session = self.get(sid)
        now = time.time()
        if not force and getattr(session, "diag_cache", None) \
                and now - getattr(session, "diag_cache_at", 0) < 60:
            return session.diag_cache
        cmd = "; ".join(
            f"echo '## {name}'; {c} 2>/dev/null" for name, c in DIAG_SNAPSHOT_CMDS)
        try:
            _, stdout, _ = session.client.exec_command(cmd, timeout=20)
            out = stdout.read().decode("utf-8", "replace")
        except Exception as e:  # noqa: BLE001 - 快照失败不挡问答
            out = f"（诊断快照采集失败：{e}）"
        session.diag_cache = out
        session.diag_cache_at = now
        return out

    def server_info(self, sid: str, force: bool = False) -> dict:
        """exec 采集服务器概要（一次往返）：系统/内核/运行时长/核心/内存/磁盘
        + 负载/CPU 占比/交换/网卡累计流量（可视化面板用），缓存 60s。"""
        session = self.get(sid)
        now = time.time()
        if not force and session.info_cache and now - session.info_cache_at < 60:
            return session.info_cache
        caps = getattr(session, "caps", None) or {}
        if caps.get("exec") is False:
            raise SshError(403, "受堡垒机策略限制：当前会话未开放 exec 通道，无法自动采集系统信息")
        try:
            _, stdout, _ = session.client.exec_command(
                "hostname; "
                "grep PRETTY_NAME /etc/os-release 2>/dev/null | cut -d\\\" -f2; "
                "uname -r; uptime -p 2>/dev/null | sed 's/^up //'; nproc; "
                "free -m 2>/dev/null | awk 'NR==2{print $3\"/\"$2}'; "
                "df -h / 2>/dev/null | awk 'NR==2{print $3\"/\"$2, $5}'; "
                "cut -d' ' -f1-3 /proc/loadavg 2>/dev/null; "
                "vmstat 1 2 2>/dev/null | tail -1 | awk '{print 100-$15}'; "
                "free -m 2>/dev/null | awk 'NR==3{print $3\"/\"$2}'; "
                "awk 'NR>1 && $1!~/lo:/ {gsub(\":\",\"\",$1); "
                "rx+=$2; tx+=$10} END {print rx+0, tx+0}' /proc/net/dev 2>/dev/null",
                timeout=10)
            out = stdout.read().decode('utf-8', 'replace')
            self._record_cap(session, "exec", True)
        except Exception as exc:  # noqa: BLE001
            if getattr(session, "channel_mode", "dual") in ("mux", "shell") or getattr(session, "ephemeral", False):
                self._record_cap(session, "exec", False)
                raise SshError(
                    403,
                    "受堡垒机策略限制：当前会话未开放 exec 通道，无法自动采集系统信息",
                ) from exc
            raise SshError(502, f"采集服务器信息失败：{exc}") from exc
        lines = [l.strip() for l in out.splitlines() if l.strip()]
        g = lambda i: lines[i] if len(lines) > i else ''
        info = {
            'hostname': g(0), 'os': g(1), 'kernel': g(2), 'uptime': g(3),
            'cores': g(4), 'mem': g(5), 'disk': g(6),
            # 可视化面板扩展（缺工具时为空串，前端按 — 处理）
            'load': g(7), 'cpu': g(8), 'swap': g(9),
        }
        # 网卡累计流量 + 相对上次采集的速率（B/s）
        # awk 大数会打成科学计数法（7.91356e+10），int() 会炸，先 float 再取整
        net = g(10).split()
        try:
            rx, tx = ((int(float(net[0])), int(float(net[1])))
                      if len(net) == 2 else (None, None))
        except ValueError:
            rx, tx = (None, None)
        prev = getattr(session, "net_prev", None)
        if rx is not None:
            if prev and now - prev[2] > 0.5:
                info['net_rx_s'] = max(0, int((rx - prev[0]) / (now - prev[2])))
                info['net_tx_s'] = max(0, int((tx - prev[1]) / (now - prev[2])))
            session.net_prev = (rx, tx, now)
            info['net_rx'], info['net_tx'] = rx, tx
        session.info_cache = info
        session.info_cache_at = now
        return info

    # ---- SFTP ----

    @staticmethod
    def _record_cap(session: SshSession, name: str, ok: bool) -> None:
        caps = getattr(session, "caps", None)
        if not isinstance(caps, dict):
            caps = {"sftp": None, "exec": None}
            session.caps = caps
        caps[name] = bool(ok)
        if caps.get("sftp") is False and caps.get("exec") is False:
            session.channel_mode = "shell"

    @staticmethod
    def _sftp(session: SshSession):
        caps = getattr(session, "caps", None) or {}
        if caps.get("sftp") is False:
            raise SshError(403, "受堡垒机策略限制：当前会话未开放 SFTP 子系统，仅可使用交互终端")
        try:
            sftp = session.client.open_sftp()
            SshSessionManager._record_cap(session, "sftp", True)
            return sftp
        except Exception as e:   # noqa: BLE001
            if getattr(session, "channel_mode", "dual") in ("mux", "shell") or getattr(session, "ephemeral", False):
                SshSessionManager._record_cap(session, "sftp", False)
                raise SshError(
                    403,
                    "受堡垒机策略限制：当前会话未开放 SFTP 子系统，仅可使用交互终端",
                ) from e
            raise SshError(502, f"SFTP 通道打开失败：{e}") from e

    @contextmanager
    def _priority_io(self, session: SshSession,
                     drain: float = PRIORITY_IO_DRAIN_SEC):
        """交互操作优先：让本会话的上传线程暂停片刻。

        只在回落主连接时用（专用浏览连接走独立 TCP，不需要让路）。
        上传和列目录共用一条 TCP 时，channel-open / listdir 这些小包会
        排在发送缓冲里的大块数据后面，表现就是「上传中打开文件目录很慢」。
        暂停一拍让缓冲排空，小请求就能及时往返。多个交互操作并发时用
        计数保证最后一个结束才解除暂停。"""
        with session.io_priority_lock:
            session.io_priority_count += 1
            if session.io_priority_count == 1:
                session.io_priority.set()
        try:
            if drain:
                time.sleep(drain)
            yield
        finally:
            with session.io_priority_lock:
                session.io_priority_count = max(
                    0, session.io_priority_count - 1)
                if session.io_priority_count == 0:
                    session.io_priority.clear()

    def _browse_client(self, session: SshSession):
        """取专用浏览连接（懒建）。L2/L3 复用模式或建不起来时返回 None，回落主连接。"""
        if getattr(session, "channel_mode", "dual") in ("mux", "shell"):
            return None
        dial = getattr(session, "_browse_dial", None)
        if dial is None or session.closed:
            return None
        with session.browse_lock:
            if session.closed:
                return None
            client = session.browse_client
            if client is not None:
                tr = client.get_transport()
                if tr is not None and tr.is_active():
                    return client
                try:
                    client.close()
                except Exception as e:   # noqa: BLE001
                    log.debug("关闭失效浏览连接失败：%s", e)
                session.browse_client = None
            if time.time() < session.browse_retry_at:
                return None
            try:
                with ExitStack() as cleanup:
                    client = dial()
                    cleanup.callback(client.close)
                    fp = fingerprint_of_key(client.get_transport().get_remote_server_key())
                    if session.host_fp and fp != session.host_fp:
                        raise SshError(400, "浏览器连接的主机密钥与会话不一致")
                    client.get_transport().set_keepalive(KEEPALIVE_SEC)
                    session.browse_client = client
                    cleanup.pop_all()
                session.browse_retry_at = 0.0
                log.info("[%s] 专用浏览连接已建立", session.id[:6])
                return client
            except Exception as e:   # noqa: BLE001 - 必须回落主连接
                session.browse_retry_at = time.time() + self.BROWSE_RETRY_SEC
                log.warning(
                    "[%s] 专用浏览连接建立失败，%.0fs 内回落主连接：%s",
                    session.id[:6], self.BROWSE_RETRY_SEC, e)
                return None

    @contextmanager
    def _browse_channel(self, session: SshSession):
        """浏览类操作的 SFTP 通道：优先专用浏览连接，失败回落主连接。

        专用连接走独立 TCP，开通道 + 列目录都不在传输那条连接上；
        回落主连接时整段操作（开通道到收尾）都在交互优先门闩内，
        上传暂停让路。退出时自动关闭 SFTP 通道。
        """
        client = self._browse_client(session)
        if client is not None:
            try:
                sftp = client.open_sftp()
            except Exception as e:   # noqa: BLE001 - 连接半死：下一次重建
                log.warning("浏览连接开 SFTP 失败，本次回落主连接：%s", e)
                with session.browse_lock:
                    try:
                        client.close()
                    except Exception as ce:   # noqa: BLE001
                        log.debug("关闭半死的浏览连接失败：%s", ce)
                    if session.browse_client is client:
                        session.browse_client = None
            else:
                try:
                    yield sftp, True
                finally:
                    try:
                        sftp.close()
                    except Exception as ce:   # noqa: BLE001
                        log.debug("关闭浏览 SFTP 通道失败：%s", ce)
                return
        with self._priority_io(session):
            sftp = self._sftp(session)
            try:
                yield sftp, False
            finally:
                try:
                    sftp.close()
                except Exception as ce:   # noqa: BLE001
                    log.debug("关闭回落 SFTP 通道失败：%s", ce)

    def sftp_read_head(self, sid: str, remote_path: str,
                       limit: int = 8192) -> str:
        """读远端文件开头一小段给 AI 当上下文：只读、限长（默认 8KB）、
        二进制被替换字符占位，失败给中文可执行提示。"""
        session = self.get(sid)
        try:
            with self._browse_channel(session) as (sftp, _dedicated):
                with sftp.open(str(remote_path), "rb") as f:
                    data = f.read(max(256, int(limit)))
        except Exception as e:  # noqa: BLE001 - 路径错/无权限
            raise SshError(400, f"读取文件失败（{remote_path}）：{e}") from e
        return data.decode("utf-8", "replace")

    def sftp_list(self, sid: str, path: str) -> dict:
        session = self.get(sid)
        with self._browse_channel(session) as (sftp, _dedicated):
            try:
                path = path or "."
                if path == "~" or path.startswith("~/"):
                    try:
                        home = sftp.normalize(".")
                        rest = path[2:].lstrip("/") if path.startswith("~/") else ""
                        path = f"{home.rstrip('/')}/{rest}" if rest else home
                    except (IOError, AttributeError) as error:
                        log.warning("SFTP 展开 ~ 目录失败：%s", error)
                if not path.startswith("/") or any(part in (".", "..") for part in path.split("/")):
                    try:
                        path = sftp.normalize(path)
                    except (IOError, AttributeError) as error:
                        log.warning("SFTP 路径规范化失败，按原地址读取目录：%s", error)
                entries = []
                for entry in sftp.listdir_attr(path):
                    if entry.filename in (".", ".."):
                        continue
                    import stat as stat_mod
                    is_dir = stat_mod.S_ISDIR(entry.st_mode or 0)
                    entries.append({
                        "name": entry.filename, "is_dir": is_dir,
                        "size": 0 if is_dir else (entry.st_size or 0),
                        "mtime": int(entry.st_mtime or 0),
                        # 权限位（如 0o644），供权限对话框初值；仅取低 12 位
                        "mode": int(entry.st_mode or 0) & 0o7777})
                entries.sort(key=lambda x: (-x["is_dir"], x["name"].lower()))
                return {"path": path, "entries": entries}
            except IOError as e:
                raise SshError(404, f"路径不存在或无权限：{path}") from e

    def sftp_download(self, sid: str, remote_path: str,
                      local_dir: str) -> dict:
        """远端文件 → 本地下载目录（数据目录/ssh-files）。"""
        import stat as stat_mod
        session = self.get(sid)
        sftp = self._sftp(session)
        try:
            st = sftp.stat(remote_path)
            if stat_mod.S_ISDIR(st.st_mode or 0):
                raise SshError(400, "不能下载目录（请选择文件）")
            os.makedirs(local_dir, exist_ok=True)
            local_path = os.path.join(
                local_dir, os.path.basename(remote_path.rstrip("/")) or "file")
            local_path = self._local_unique(local_path, set())
            size = download_file(sftp, {"remote": remote_path, "size": st.st_size},
                                 local_path, None, None)
            session.bytes_in += size
            return {"name": os.path.basename(local_path), "path": local_path, "size": size}
        except IOError as e:
            raise SshError(404, f"远端文件不存在或无权限：{remote_path}") from e
        finally:
            sftp.close()

    # ---- 后台下载（文件 + 目录，进度回调） ----

    @staticmethod
    def _local_unique(path: str, taken: set) -> str:
        """本地目标去重：同名已存在（或本批已占用）就 -2/-3… 不覆盖用户已有文件。"""
        if not os.path.exists(path) and path not in taken:
            return path
        stem, ext = os.path.splitext(path)
        i = 2
        while True:
            cand = f"{stem}-{i}{ext}"
            if not os.path.exists(cand) and cand not in taken:
                return cand
            i += 1
            if i > 9999:
                return f"{stem}-{int(time.time())}{ext}"

    def _walk_remote(self, sftp, remote_dir: str, rel_dir: str,
                     out: list, limit: int, should_stop=None) -> None:
        """递归收集远端目录下的文件（rel 保留顶层结构）。"""
        import stat as stat_mod
        try:
            attrs = sftp.listdir_attr(remote_dir)
        except IOError as e:
            raise SshError(404, f"目录不可读：{remote_dir}（{e}）") from e
        for a in attrs:
            if should_stop and should_stop():
                raise SshError(499, "下载已取消")
            if len(out) >= limit:
                raise SshError(413, f"下载超过 {limit} 项，请分批选择")
            name = a.filename
            if name in (".", ".."):
                continue
            rpath = f"{remote_dir.rstrip('/')}/{name}"
            rel = f"{rel_dir}/{name}"
            if stat_mod.S_ISDIR(a.st_mode or 0):
                before = len(out)
                self._walk_remote(sftp, rpath, rel, out, limit, should_stop)
                if len(out) == before:
                    # 空目录也要建出来：记一条 0 字节的占位项
                    out.append({"remote": rpath, "rel": rel, "size": 0,
                                "is_dir": True})
            else:
                out.append({"remote": rpath, "rel": rel,
                            "size": int(a.st_size or 0), "is_dir": False})

    def collect_download_items(self, sid: str, remote_paths: list,
                               local_dir: str, *, should_stop=None) -> list[dict]:
        """把远端路径展开成待下载文件项（目录递归）。

        单次上限 5000 个文件，防误下整棵树；顶层同名自动 -2 去重。"""
        import stat as stat_mod
        session = self.get(sid)
        sftp = self._sftp(session)
        limit = SSH_TRANSFER_MAX_FILES
        items: list[dict] = []
        taken: set = set()
        try:
            for raw in remote_paths or []:
                if should_stop and should_stop():
                    raise SshError(499, "下载已取消")
                if len(items) >= limit:
                    raise SshError(413, f"下载超过 {limit} 项，请分批选择")
                path = str(raw or "").replace("\\", "/").rstrip("/")
                if not path:
                    continue
                try:
                    st = sftp.stat(path)
                except IOError as e:
                    raise SshError(404, f"远端路径不存在或无权限：{path}") from e
                base = os.path.basename(path) or "download"
                top = self._local_unique(os.path.join(local_dir, base), taken)
                taken.add(top)
                top_rel = os.path.basename(top)
                if stat_mod.S_ISDIR(st.st_mode or 0):
                    self._walk_remote(sftp, path, top_rel, items, limit, should_stop)
                    # 目录本身作为占位项（用于「下载完打开目录」）
                    items.append({"remote": path, "rel": top_rel, "size": 0,
                                  "is_dir": True, "root": True})
                else:
                    items.append({"remote": path, "rel": top_rel,
                                  "size": int(st.st_size or 0), "is_dir": False,
                                  "root": True})
            return items
        finally:
            sftp.close()

    def sftp_download_batch(self, sid: str, remote_paths: list, local_dir: str,
                            *, on_update=None, should_stop=None, items=None) -> dict:
        """批量下载（文件 + 目录递归）。on_update(job_partial) 由 API 层写进
        job 注册表；should_stop 中止后续文件（抛 499 结束）。"""
        session = self.get(sid)
        os.makedirs(local_dir, exist_ok=True)
        sftp = self._sftp(session)
        done = failed = 0
        done_bytes = 0
        errors: list[str] = []
        results: list[dict] = []
        cancelled = False
        try:
            if items is None:
                items = self.collect_download_items(sid, remote_paths, local_dir)
            file_items = [item for item in items if not item.get("is_dir")]
            total_bytes = sum(it["size"] for it in items if not it.get("is_dir"))

            def _emit(current="", cur_sent=0, cur_total=0, file_update=None):
                if on_update is None:
                    return
                on_update({
                    "files_total": len(file_items),
                    "files_done": done,
                    "files_failed": failed,
                    "bytes_total": total_bytes,
                    "bytes_done": done_bytes,
                    "current": current,
                    "current_bytes": cur_sent,
                    "current_total": cur_total,
                    "file_update": file_update,
                })

            _emit()
            for it in items:
                if should_stop is not None and should_stop():
                    cancelled = True
                    break
                rel = str(it["rel"]).replace("\\", "/")
                local_path = os.path.join(local_dir, *rel.split("/"))
                if it.get("is_dir"):
                    os.makedirs(local_path, exist_ok=True)
                    continue
                os.makedirs(os.path.dirname(local_path) or local_dir, exist_ok=True)
                _emit(rel, 0, it["size"], {
                    "name": rel, "status": "running", "bytes_done": 0,
                    "bytes_total": it["size"],
                })
                last_progress_at = 0.0

                def _cb(sent, total, _name=rel):
                    if should_stop is not None and should_stop():
                        raise SshError(499, "下载已取消")
                    nonlocal last_progress_at
                    now = time.monotonic()
                    if now - last_progress_at < SFTP_PROGRESS_INTERVAL_SEC:
                        return
                    last_progress_at = now
                    _emit(_name, sent, total, {
                        "name": _name, "status": "running",
                        "bytes_done": sent, "bytes_total": total,
                    })

                try:
                    size = download_file(sftp, it, local_path,
                                         _cb if on_update or should_stop else None, should_stop)
                    if size is None:
                        cancelled = True
                        break
                    done += 1
                    done_bytes += size
                    session.bytes_in += size
                    results.append({"rel": rel, "path": local_path, "size": size})
                    _emit(file_update={
                        "name": rel, "status": "done", "bytes_done": size,
                        "bytes_total": size,
                    })
                except SshError:
                    raise
                except Exception as e:      # noqa: BLE001 - 单个文件失败不影响其余
                    failed += 1
                    errors.append(f"{rel}: {e}")
                    _emit(file_update={
                        "name": rel, "status": "error", "bytes_done": 0,
                        "bytes_total": it["size"], "error": str(e),
                    })
            return {
                "files_total": len(file_items), "files_done": done,
                "files_failed": failed, "bytes_total": total_bytes,
                "bytes_done": done_bytes, "cancelled": cancelled,
                "results": results, "errors": errors, "local_dir": local_dir,
                "files": _transfer_file_snapshot(
                    items, results, errors=errors,
                    pending_status="cancelled" if cancelled else "queued"),
            }
        finally:
            sftp.close()

    @staticmethod
    def _sftp_safe_name(name: str, kind: str = "名称") -> str:
        """新建/删除用的单段名字：禁空、禁路径分隔与相对路径穿越。"""
        n = str(name or "").strip()
        if not n:
            raise SshError(400, f"{kind}不能为空")
        if n in (".", ".."):
            raise SshError(400, f"{kind}不能是 . 或 ..")
        if "/" in n or "\\" in n or "\x00" in n:
            raise SshError(400, f"{kind}不能包含路径分隔符")
        if len(n) > 255:
            raise SshError(400, f"{kind}过长（最多 255 字符）")
        return n

    @staticmethod
    def _sftp_join(dir_path: str, name: str) -> str:
        base = str(dir_path or ".").replace("\\", "/").rstrip("/")
        return f"{base}/{name}"

    def sftp_mkdir(self, sid: str, parent: str, name: str) -> dict:
        """在 parent 下创建单级目录。"""
        name = self._sftp_safe_name(name, "文件夹名")
        session = self.get(sid)
        with self._browse_channel(session) as (sftp, _dedicated):
            try:
                path = self._sftp_join(parent, name)
                if self._sftp_exists(sftp, path):
                    raise SshError(409, f"已存在同名项：{name}")
                sftp.mkdir(path)
                return {"path": path, "name": name}
            except SshError:
                raise
            except IOError as e:
                raise SshError(400, f"创建文件夹失败：{e}") from e

    def sftp_touch(self, sid: str, parent: str, name: str) -> dict:
        """在 parent 下创建空文件（已存在则报 409，避免误覆盖）。"""
        name = self._sftp_safe_name(name, "文件名")
        session = self.get(sid)
        with self._browse_channel(session) as (sftp, _dedicated):
            try:
                path = self._sftp_join(parent, name)
                if self._sftp_exists(sftp, path):
                    raise SshError(409, f"已存在同名项：{name}")
                with sftp.open(path, "w"):
                    pass
                return {"path": path, "name": name}
            except SshError:
                raise
            except IOError as e:
                raise SshError(400, f"创建文件失败：{e}") from e

    def sftp_delete(self, sid: str, remote_path: str) -> dict:
        """删除远端文件或目录（目录递归）。不提供「部分成功」——
        先预检再删，删到一半失败会把已删内容报在 error 里。"""
        import stat as stat_mod
        session = self.get(sid)
        path = str(remote_path or "").replace("\\", "/").rstrip("/")
        if not path or path in ("/", "."):
            raise SshError(400, "不能删除根目录或当前目录占位")
        # 已知系统目录整棵拒绝（即使有权限也不该从 SFTP 面板一键删）
        parts = [p for p in path.split("/") if p]
        if not parts:
            raise SshError(400, "路径无效")
        top = parts[0].lower()
        if top in ("etc", "usr", "bin", "sbin", "lib", "lib64", "boot",
                   "proc", "sys", "dev", "run", "var", "root") and len(parts) <= 2:
            raise SshError(400, f"拒绝删除系统目录：/{ '/'.join(parts) }")

        with self._browse_channel(session) as (sftp, _dedicated):
            try:
                try:
                    st = sftp.stat(path)
                except IOError as e:
                    raise SshError(404, f"路径不存在或无权限：{path}") from e
                is_dir = bool(stat_mod.S_ISDIR(st.st_mode or 0))
                removed = 0
                if is_dir:
                    removed = self._sftp_rmtree(sftp, path)
                else:
                    sftp.remove(path)
                    removed = 1
                return {"path": path, "is_dir": is_dir, "removed": removed}
            except SshError:
                raise

    def _sftp_rmtree(self, sftp, path: str) -> int:
        """递归删除远端目录，返回删除的条目数（含子项）。"""
        import stat as stat_mod
        count = 0
        try:
            entries = sftp.listdir_attr(path)
        except IOError as e:
            raise SshError(404, f"无法列出目录：{path}（{e}）") from e
        for entry in entries:
            if entry.filename in (".", ".."):
                continue
            child = f"{path.rstrip('/')}/{entry.filename}"
            if stat_mod.S_ISDIR(entry.st_mode or 0):
                count += self._sftp_rmtree(sftp, child)
            else:
                try:
                    sftp.remove(child)
                    count += 1
                except IOError as e:
                    raise SshError(
                        400,
                        f"删除失败（已删 {count} 项后中断）"
                        f"{child}：{e}") from e
        try:
            sftp.rmdir(path)
            count += 1
        except IOError as e:
            raise SshError(
                400,
                f"删除目录失败（已删 {count} 项后中断）{path}：{e}") from e
        return count

    def sftp_rename(self, sid: str, remote_path: str, new_name: str) -> dict:
        """重命名（同目录改名）。新名禁止路径分隔符与空名。"""
        name = self._sftp_safe_name(new_name, "新名称")
        session = self.get(sid)
        old = str(remote_path or "").replace("\\", "/").rstrip("/")
        if not old or old in ("/", "."):
            raise SshError(400, "路径无效")
        parent = os.path.dirname(old) or "."
        # dirname 对 "/a/b" 给 "/a"，对 "a/b" 给 "a"；裸文件名给 ""
        if not parent:
            parent = "."
        new_path = (parent.rstrip("/") + "/" + name) if parent != "/" else f"/{name}"
        with self._browse_channel(session) as (sftp, _dedicated):
            try:
                if not self._sftp_exists(sftp, old):
                    raise SshError(404, f"源不存在：{old}")
                if old != new_path and self._sftp_exists(sftp, new_path):
                    raise SshError(409, f"已存在同名项：{name}")
                sftp.posix_rename(old, new_path) if hasattr(
                    sftp, "posix_rename") else sftp.rename(old, new_path)
                return {"path": new_path, "name": name, "old_path": old}
            except SshError:
                raise
            except IOError as e:
                raise SshError(400, f"重命名失败：{e}") from e

    @staticmethod
    def _mode_int(mode) -> int:
        """接受 755 / 0o755 / 493 等形式，收敛为 0..0o7777。"""
        if isinstance(mode, str):
            s = mode.strip().lower()
            if s.startswith("0o"):
                s = s[2:]
            try:
                v = int(s, 8) if all(c in "01234567" for c in s) and s else int(s)
            except ValueError as e:
                raise SshError(400, f"权限值无效：{mode}") from e
        else:
            v = int(mode)
        if not 0 <= v <= 0o7777:
            raise SshError(400, f"权限超出范围：{mode}")
        return v

    def sftp_chmod(self, sid: str, remote_path: str, mode,
                   *, recursive: bool = False,
                   apply_to: str = "all") -> dict:
        """修改权限。recursive=True 时按 apply_to 递归：
        all=文件+目录 / files=仅文件 / dirs=仅目录（含自身）。"""
        import stat as stat_mod
        mode_i = self._mode_int(mode)
        path = str(remote_path or "").replace("\\", "/").rstrip("/")
        if not path or path in ("/", "."):
            raise SshError(400, "路径无效")
        apply_to = str(apply_to or "all").lower()
        if apply_to not in ("all", "files", "dirs"):
            raise SshError(400, "apply_to 必须是 all / files / dirs")

        session = self.get(sid)
        changed = 0

        def _chmod_one(p: str, is_dir: bool) -> None:
            nonlocal changed
            want = apply_to == "all" or (
                apply_to == "files" and not is_dir) or (
                apply_to == "dirs" and is_dir)
            if not want:
                return
            sftp.chmod(p, mode_i)
            changed += 1

        def _walk(p: str) -> None:
            try:
                st = sftp.stat(p)
            except IOError as e:
                raise SshError(404, f"路径不存在或无权限：{p}（{e}）") from e
            is_dir = bool(stat_mod.S_ISDIR(st.st_mode or 0))
            _chmod_one(p, is_dir)
            if not recursive or not is_dir:
                return
            for entry in sftp.listdir_attr(p):
                if entry.filename in (".", ".."):
                    continue
                child = f"{p.rstrip('/')}/{entry.filename}"
                _walk(child)

        with self._browse_channel(session) as (sftp, _dedicated):
            _walk(path)
            return {"path": path, "mode": mode_i, "changed": changed,
                    "recursive": bool(recursive), "apply_to": apply_to}

    def sftp_upload(self, sid: str, local_path: str, remote_dir: str,
                    *, mode: str = "overwrite",
                    remote_rel: str = "",
                    on_progress=None, should_stop=None,
                    upload_context: dict | None = None) -> dict:
        """上传单个本地文件到 remote_dir[/remote_rel]。

        mode：overwrite 覆盖 / skip 已存在则跳过 / rename 冲突时改名 -1/-2…
        on_progress(sent, total)：paramiko put 回调（大文件进度）。
        should_stop() -> bool：True 时中止（抛 SshError 499）。
        remote_rel：相对远端子路径（目录上传时保留结构），空则用文件名。
        """
        session = self.get(sid)
        full = os.path.abspath(os.path.expanduser(str(local_path or "")))
        if not os.path.isfile(full):
            raise SshError(404, "本地文件不存在")
        size = os.path.getsize(full)
        upload_context = upload_context or {}
        sftp_client = upload_context.get("sftp")
        owns_sftp = sftp_client is None
        sftp = sftp_client or self._sftp(session)
        created_dirs = upload_context.get("created_dirs")
        try:
            if not remote_dir:
                _, stdout, _ = session.client.exec_command("pwd")
                remote_dir = stdout.read().decode("utf-8", "replace").strip()
            base = (remote_rel or "").strip().lstrip("/") or os.path.basename(full)
            # Windows 路径分隔符统一成 /（远端是 POSIX）
            base = base.replace("\\", "/")
            remote_path = remote_dir.rstrip("/") + "/" + base
            self._sftp_mkdirs(
                sftp, os.path.dirname(remote_path) or remote_dir,
                created_dirs=created_dirs)

            try:
                previous = sftp.stat(remote_path)
            except OSError:
                # 不确定是否存在时只允许标准 rename（不会覆盖已有目标）。
                previous = None
            exists = previous is not None
            if exists and mode == "skip":
                return {"remote_path": remote_path, "size": size,
                        "skipped": True}
            if exists and mode == "rename":
                remote_path = self._sftp_unique_path(sftp, remote_path)

            def _cb(sent, total):
                if should_stop is not None and should_stop():
                    raise SshError(499, "上传已取消")
                # 列目录/读文件等交互操作优先：暂停下一块，等它往返完成，
                # 否则小请求要排在一整窗上传数据后面（上传中打开目录很慢）
                while session.io_priority.is_set():
                    if should_stop is not None and should_stop():
                        raise SshError(499, "上传已取消")
                    time.sleep(0.01)
                if on_progress is not None:
                    on_progress(sent, total or size)

            with staged_remote(sftp, remote_path,
                               previous=previous if mode == "overwrite" else None) as staged:
                sftp.put(full, staged, callback=_cb, confirm=True)
                if should_stop and should_stop():
                    raise SshError(499, "上传已取消")
            with session.lock:
                session.bytes_out += size
            return {"remote_path": remote_path, "size": size,
                    "skipped": False}
        except SshError:
            raise
        except (OSError, EOFError) as e:
            raise SshError(400, f"上传失败（{e}）") from e
        finally:
            if owns_sftp:
                sftp.close()

    @staticmethod
    def _sftp_exists(sftp, path: str) -> bool:
        try:
            sftp.stat(path)
            return True
        except (IOError, OSError):
            return False

    @staticmethod
    def _sftp_mkdirs(sftp, path: str, created_dirs=None) -> None:
        """递归创建远端目录（已存在则忽略）。path 可为文件的父目录。"""
        norm = str(path or "").replace("\\", "/").rstrip("/")
        if not norm or norm in (".", "/"):
            return
        is_abs = norm.startswith("/")
        parts = [p for p in norm.split("/") if p and p != "."]
        cur = "/" if is_abs else ""
        for part in parts:
            if cur == "/":
                cur = "/" + part
            elif cur:
                cur = f"{cur}/{part}"
            else:
                cur = part
            if created_dirs is not None and cur in created_dirs:
                continue
            try:
                sftp.mkdir(cur)
            except (IOError, OSError):
                pass  # 已存在或无权限建中间层——后续 put 会给出真实错误
            if created_dirs is not None:
                created_dirs.add(cur)

    @staticmethod
    def _sftp_unique_path(sftp, path: str) -> str:
        stem, ext = os.path.splitext(path)
        i = 1
        while True:
            cand = f"{stem}-{i}{ext}"
            if not SshSessionManager._sftp_exists(sftp, cand):
                return cand
            i += 1
            if i > 9999:
                return f"{stem}-{int(time.time())}{ext}"

    def collect_upload_items(self, paths: list, remote_dir: str) -> list[dict]:
        """把本地路径列表展开成待传文件项。

        - 普通文件 → {local, remote_rel=文件名}
        - 目录 → 递归收集，remote_rel = 目录名/相对路径（保留一层结构）
        单次上限 5000 个文件，防误选整个盘。
        """
        items: list[dict] = []
        limit = SSH_TRANSFER_MAX_FILES
        for raw in paths or []:
            if len(items) >= limit:
                raise SshError(413, f"上传超过 {limit} 项，请分批选择")
            full = os.path.abspath(os.path.expanduser(str(raw or "")))
            if not os.path.exists(full):
                continue
            if os.path.isfile(full):
                items.append({"local": full,
                              "remote_rel": os.path.basename(full),
                              "size": os.path.getsize(full)})
                continue
            if not os.path.isdir(full):
                continue
            root_name = os.path.basename(full.rstrip("\\/")) or "folder"
            for dirpath, dirnames, filenames in os.walk(full):
                # 跳过常见垃圾目录
                dirnames[:] = [d for d in dirnames
                               if d not in (".git", "__pycache__", "node_modules")]
                for fn in filenames:
                    if len(items) >= limit:
                        raise SshError(413, f"上传超过 {limit} 项，请分批选择")
                    fp = os.path.join(dirpath, fn)
                    if not os.path.isfile(fp):
                        continue
                    rel = os.path.relpath(fp, full).replace("\\", "/")
                    items.append({
                        "local": fp,
                        "remote_rel": f"{root_name}/{rel}",
                        "size": os.path.getsize(fp)})
        return items

    @staticmethod
    def _sftp_batch_emit(ctx, current="", current_bytes=0,
                        current_total=0, file_update=None):
        if ctx["on_update"] is None:
            return
        state = ctx["state"]
        with ctx["lock"]:
            bytes_sent = state["sent_bytes"] + sum(state["active_bytes"].values())
            counters = (state["done"], state["failed"], state["skipped"])
        ctx["on_update"]({
            "files_total": len(ctx["items"]), "files_done": counters[0],
            "files_failed": counters[1], "files_skipped": counters[2],
            "bytes_total": ctx["total_bytes"], "bytes_sent": bytes_sent,
            "current": current, "current_bytes": current_bytes,
            "current_total": current_total, "file_update": file_update,
        })

    def _sftp_upload_one_batch_item(self, ctx, sftp, created_dirs,
                                    index, item):
        state, lock = ctx["state"], ctx["lock"]
        rel = item["remote_rel"]
        name = os.path.basename(item["local"])
        with lock:
            state["active_bytes"][index] = 0
        self._sftp_batch_emit(ctx, current=rel, current_total=item["size"],
                              file_update={"name": rel, "status": "running",
                                           "bytes_done": 0,
                                           "bytes_total": item["size"]})
        last_progress_at = 0.0

        def _progress(sent, total):
            nonlocal last_progress_at
            with lock:
                state["active_bytes"][index] = sent
            now = time.monotonic()
            if now - last_progress_at < SFTP_PROGRESS_INTERVAL_SEC:
                return
            last_progress_at = now
            current_total = total or item["size"]
            self._sftp_batch_emit(
                ctx, current=rel, current_bytes=sent,
                current_total=current_total,
                file_update={"name": rel, "status": "running",
                             "bytes_done": sent, "bytes_total": current_total})

        result = {"name": name, "rel": rel, "size": item["size"]}
        try:
            uploaded = self.sftp_upload(
                ctx["sid"], item["local"], ctx["remote_dir"],
                mode=ctx["mode"], remote_rel=rel, on_progress=_progress,
                should_stop=ctx["should_stop"], upload_context={
                    "sftp": sftp, "created_dirs": created_dirs,
                })
            result.update(ok=True, skipped=bool(uploaded.get("skipped")),
                          remote_path=uploaded.get("remote_path", ""))
        except SshError as e:
            if e.status == 499:
                with lock:
                    state["active_bytes"].pop(index, None)
                self._sftp_batch_emit(ctx, file_update={
                    "name": rel, "status": "cancelled", "bytes_done": 0,
                    "bytes_total": item["size"]})
                return False
            result.update(ok=False, error=e.message)
            log.warning("SFTP 批量上传单文件失败：%s: %s", name, e.message)
        except Exception as e:  # noqa: BLE001 - 单文件失败记录后继续其他文件
            result.update(ok=False, error=str(e))
            log.warning("SFTP 批量上传单文件失败：%s: %s", name, e)

        with lock:
            state["active_bytes"].pop(index, None)
            state["results"][index] = result
            if result.get("ok") is False:
                state["failed"] += 1
                state["errors"].append(f"{name}: {result['error']}")
            elif result.get("skipped"):
                state["skipped"] += 1
            else:
                state["done"] += 1
                state["sent_bytes"] += item["size"]
        status = ("error" if result.get("ok") is False else
                  "skipped" if result.get("skipped") else "done")
        self._sftp_batch_emit(ctx, file_update={
            "name": rel, "status": status,
            "bytes_done": item["size"] if status != "error" else 0,
            "bytes_total": item["size"], "error": result.get("error"),
        })
        return True

    def _sftp_upload_batch_worker(self, ctx, sftp):
        created_dirs = set()
        while ctx["should_stop"] is None or not ctx["should_stop"]():
            try:
                index, item = ctx["work_queue"].get_nowait()
            except queue.Empty:
                return
            if not self._sftp_upload_one_batch_item(
                    ctx, sftp, created_dirs, index, item):
                return

    def sftp_upload_batch(self, sid: str, paths: list, remote_dir: str,
                          *, mode: str = "overwrite",
                          on_update=None, should_stop=None, items=None) -> dict:
        """批量上传；有限并发重叠小文件等待，on_update 写入 job 注册表。"""
        if items is None:
            items = self.collect_upload_items(paths, remote_dir)
        total_bytes = sum(item["size"] for item in items)
        state = {"done": 0, "failed": 0, "skipped": 0, "sent_bytes": 0,
                 "active_bytes": {}, "results": [None] * len(items), "errors": []}
        ctx = {"sid": sid, "remote_dir": remote_dir, "mode": mode,
               "should_stop": should_stop, "on_update": on_update,
               "items": items, "total_bytes": total_bytes, "state": state,
               "lock": threading.Lock(), "work_queue": queue.Queue()}
        self._sftp_batch_emit(ctx)
        if not items:
            return {"files_total": 0, "files_done": 0, "files_failed": 0,
                    "files_skipped": 0, "bytes_total": 0, "bytes_sent": 0,
                    "cancelled": False, "errors": [], "results": [], "files": []}

        destinations = [item["remote_rel"] for item in items]
        unique_destinations = len(set(destinations)) == len(destinations)
        worker_count = min(SFTP_UPLOAD_WORKERS, len(items)) if unique_destinations else 1
        if not unique_destinations:
            log.info("SFTP 上传发现重复远端路径，使用串行模式避免覆盖竞态")
        channels = [self._sftp(self.get(sid))]
        for _ in range(1, worker_count):
            try:
                channels.append(self._sftp(self.get(sid)))
            except SshError as e:
                log.warning("额外 SFTP 通道不可用，降为 %s 路上传：%s",
                            len(channels), e.message)
                break
        for index, item in enumerate(items):
            ctx["work_queue"].put((index, item))
        try:
            with ThreadPoolExecutor(max_workers=len(channels),
                                    thread_name_prefix="ssh-sftp-upload") as pool:
                futures = [pool.submit(self._sftp_upload_batch_worker, ctx, channel)
                           for channel in channels]
                for future in futures:
                    future.result()
        finally:
            for channel in channels:
                try:
                    channel.close()
                except Exception as e:  # noqa: BLE001 - 收尾失败不覆盖传输汇总
                    log.debug("关闭批量上传 SFTP 通道失败：%s", e)

        cancelled = bool(should_stop is not None and should_stop())
        results = [result for result in state["results"] if result is not None]
        return {
            "files_total": len(items), "files_done": state["done"],
            "files_failed": state["failed"], "files_skipped": state["skipped"],
            "bytes_total": total_bytes, "bytes_sent": state["sent_bytes"],
            "cancelled": cancelled, "errors": state["errors"],
            "results": results,
            "files": _transfer_file_snapshot(
                items, results,
                pending_status="cancelled" if cancelled else "queued"),
        }

    # ---------- 远端文本文件在线编辑（内置编辑器 / 系统编辑器自动回传） ----------

    def sftp_read_file(self, sid: str, remote_path: str,
                       limit: int = SSH_EDIT_MAX_BYTES) -> dict:
        """读远端文本文件给编辑器（UTF-8、大小上限 2MB）。

        二进制（含 NUL）与非 UTF-8 文件明确拒绝——直接替换字符解码再存回去
        会把用户文件写坏，宁可不给编辑、让他走「下载到电脑」。
        """
        session = self.get(sid)
        path = str(remote_path or "").replace("\\", "/").strip()
        if not path:
            raise SshError(400, "remote_path 不能为空")
        with self._browse_channel(session) as (sftp, _dedicated):
            try:
                st = sftp.stat(path)
            except (IOError, OSError) as e:
                raise SshError(404, f"路径不存在或无权限：{path}") from e
            mode = int(getattr(st, "st_mode", 0) or 0)
            if mode and (mode & 0o170000) == 0o040000:
                raise SshError(400, "这是目录，不能编辑")
            size = int(getattr(st, "st_size", 0) or 0)
            if size > limit:
                raise SshError(
                    413, f"文件 {size // 1024}KB 超过在线编辑上限 "
                         f"{limit // 1024 // 1024}MB，请下载到电脑编辑")
            with sftp.open(path, "rb") as f:
                data = f.read(limit + 1)
            if len(data) > limit:
                raise SshError(413, "文件超过在线编辑上限，请下载到电脑编辑")
            if b"\x00" in data:
                raise SshError(415, "这是二进制文件，不能在线编辑；请下载到电脑")
            try:
                text = data.decode("utf-8")
            except UnicodeDecodeError as e:
                raise SshError(
                    415, "文件不是 UTF-8 文本（可能是 GBK 编码），请下载后用本地编辑器处理") from e
            return {"path": path, "content": text, "size": size,
                    "mtime": int(getattr(st, "st_mtime", 0) or 0),
                    "mode": mode & 0o7777}

    def sftp_write_file(self, sid: str, remote_path: str, content: str,
                        *, expect_mtime=None, force: bool = False) -> dict:
        """把编辑器内容写回远端：临时文件 + posix-rename 原子替换，保留权限。

        expect_mtime 是打开时读到的远端 mtime；与现状不一致且未 force 时
        抛 409，让前端提示「远端已被改动」——编辑器里点保存不该静默盖掉
        别人（或另一个终端）刚改的内容。
        """
        session = self.get(sid)
        path = str(remote_path or "").replace("\\", "/").strip()
        if not path:
            raise SshError(400, "remote_path 不能为空")
        data = str(content).encode("utf-8")
        if len(data) > SSH_EDIT_MAX_BYTES:
            raise SshError(413, "内容超过 2MB 在线编辑上限，请下载到电脑编辑")
        with self._browse_channel(session) as (sftp, _dedicated):
            try:
                st = None
                try:
                    st = sftp.stat(path)
                except (IOError, OSError):
                    st = None
                if expect_mtime is not None and not force:
                    if st is None:
                        raise SshError(409, "远端原文件已删除或无法读取，请确认后再保存")
                    cur = int(getattr(st, "st_mtime", 0) or 0)
                    if cur != int(expect_mtime):
                        raise SshError(
                            409, "远端文件已被修改，请重新打开确认后再保存（或强制覆盖）")
                with staged_remote(sftp, path, previous=st, default_mode=0o644) as staged:
                    with sftp.open(staged, "wb") as stream:
                        stream.write(data)
                    if sftp.stat(staged).st_size != len(data):
                        raise IOError("远端临时文件大小不符")
                new_st = sftp.stat(path)
                return {"path": path, "size": len(data),
                        "mtime": int(getattr(new_st, "st_mtime", 0) or 0)}
            except SshError:
                raise
            except (IOError, OSError) as e:
                raise SshError(400, f"写回失败（{e}）") from e

    def open_sftp_edit(self, sid: str, remote_path: str, data_dir: str) -> dict:
        """下载远端文件到本地临时副本，用系统默认程序打开并监听保存回传。

        WebView2 里没有可靠的本地编辑器宿主，交给用户惯用的 VSCode/记事本；
        保存（含 VS Code 的原子替换）由后台线程按文件签名变化检测，稳定一拍
        再回传，避免把写了一半的内容传上去。
        """
        info = self.sftp_read_file(sid, remote_path)
        local_dir = os.path.join(os.path.abspath(data_dir), "tmp", "ssh-edit")
        os.makedirs(local_dir, exist_ok=True)
        local = os.path.join(
            local_dir, f"{secrets.token_hex(6)}-{_edit_local_name(info['path'])}")
        with open(local, "w", encoding="utf-8", newline="") as f:
            f.write(info["content"])
        st = os.stat(local)
        watch = {
            "id": uuid.uuid4().hex,
            "sid": sid,
            "remote_path": info["path"],
            "local_path": local,
            "expect_mtime": info["mtime"],
            "local_sig": [int(st.st_mtime_ns), int(st.st_size)],
            "digest": hashlib.sha256(info["content"].encode("utf-8")).digest(),
            "verify_at": 0.0,
            "pending_sig": None,
            "rev": 0,
            "saved_at": 0.0,
            "error": "",
            "status": "watching",
            "created": time.time(),
            "manager": self,
        }
        with _EDIT_WATCH_LOCK:
            _prune_edit_watches()
            _EDIT_WATCHES[watch["id"]] = watch
        _ensure_edit_watcher()
        try:
            if not hasattr(os, "startfile"):
                raise OSError("当前系统不支持用默认程序打开文件")
            os.startfile(local)  # noqa: S606 - Windows 桌面端
        except OSError as e:
            with _EDIT_WATCH_LOCK:
                _EDIT_WATCHES.pop(watch["id"], None)
            try:
                os.remove(local)
            except OSError:
                pass
            raise SshError(500, f"无法用系统默认程序打开：{e}") from e
        return {"watch_id": watch["id"], "local_path": local,
                "remote_path": info["path"]}

    def sftp_edit_watches(self, sid: str = "") -> list:
        """当前进程里的编辑监视列表（前端轮询拿保存/错误事件）。"""
        with _EDIT_WATCH_LOCK:
            _prune_edit_watches()
            items = [dict(w) for w in _EDIT_WATCHES.values()
                     if not sid or w["sid"] == sid]
        out = []
        for w in items:
            out.append({
                "watch_id": w["id"], "remote_path": w["remote_path"],
                "status": w["status"], "rev": w["rev"],
                "saved_at": w["saved_at"], "error": w["error"],
            })
        return out

    def probe_all(self) -> None:
        with self.lock:
            sessions = list(self.sessions.values())
        for s in sessions:
            if not s.closed:
                s.probe_latency()


from .ssh_edit_watch import (  # noqa: E402, F401
    _drop_edit_watch,
    _edit_local_name,
    _edit_watch_loop,
    _ensure_edit_watcher,
    _pending_edit_signature,
    _prune_edit_watches,
    _stop_session_watches,
)
