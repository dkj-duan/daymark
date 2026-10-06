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
import collections
import hashlib
import os
import secrets
import threading
import time

READ_WAIT_SEC = 8            # output long-poll 最长阻塞
BUFFER_MAX = 4 * 1024 * 1024  # 每会话输出缓冲上限（超出丢最旧的）
KEEPALIVE_SEC = 30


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
        except Exception:  # noqa: BLE001 - 断开由 EOF 体现
            pass
        for c in (src, dst):
            try:
                c.close()
            except Exception:  # noqa: BLE001
                pass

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
        self.lock = threading.Lock()
        self.cond = threading.Condition(self.lock)
        self.closed = False

    def append(self, data: bytes) -> None:
        with self.cond:
            self.buffer.extend(data)
            self.bytes_in += len(data)
            if len(self.buffer) > BUFFER_MAX:
                del self.buffer[:len(self.buffer) - BUFFER_MAX]
            self.cond.notify_all()

    def read_since(self, since: int, wait: float = READ_WAIT_SEC) -> dict:
        """返回自 since 偏移的新输出；无新数据时阻塞等待至多 wait 秒。"""
        deadline = time.time() + max(0.5, wait)
        with self.cond:
            while len(self.buffer) <= since and not self.closed \
                    and time.time() < deadline:
                self.cond.wait(0.5)
            data = bytes(self.buffer[since:])
            return {"index": len(self.buffer), "data": data,
                    "closed": self.closed or self.channel.closed}

    def send(self, data: str) -> None:
        if self.channel.closed:
            raise SshError(410, "连接已断开")
        encoded = data.encode("utf-8", "replace")
        self.channel.sendall(encoded)
        self.bytes_out += len(encoded)

    def resize(self, cols: int, rows: int) -> None:
        try:
            self.channel.resize_pty(width=max(20, cols), height=max(10, rows))
        except Exception:   # noqa: BLE001 - 少数服务器不支持 resize，忽略
            pass

    def close(self) -> None:
        for fid in list(self.forwards):
            self.stop_forward(fid)
        with self.cond:
            self.closed = True
            self.cond.notify_all()
        try:
            self.channel.close()
        except Exception:   # noqa: BLE001
            pass
        try:
            self.client.close()
        except Exception:   # noqa: BLE001
            pass

    # ---------- 端口转发（本地回环隧道） ----------

    def start_forward(self, fid: int, listen_port: int,
                      remote_host: str, remote_port: int) -> dict:
        """在 127.0.0.1:listen_port 上开隧道，转发到 remote_host:remote_port。"""
        fid = int(fid)
        if fid in self.forwards:
            raise SshError(400, "该转发已在运行")
        if not 1 <= int(listen_port) <= 65535:
            raise SshError(400, "本地端口范围 1-65535")
        if not remote_host or not 1 <= int(remote_port) <= 65535:
            raise SshError(400, "远端地址与端口必填，端口范围 1-65535")
        transport = self.client.get_transport()
        if transport is None or not transport.is_active():
            raise SshError(410, "连接已断开，无法建立转发")
        info = {"listen_port": int(listen_port), "error": ""}

        def handler(chan, origin, server):
            try:
                remote = transport.open_channel(
                    "direct-tcpip",
                    (str(remote_host), int(remote_port)),
                    (str(origin[0]), int(origin[1])))
            except Exception as e:  # noqa: BLE001 - 远端拒绝
                info["error"] = f"打开远端通道失败：{e}"
                chan.close()
                return
            _pipe_pair(chan, remote)

        try:
            transport.request_port_forward(
                "127.0.0.1", int(listen_port), handler)
        except Exception as e:  # noqa: BLE001 - 端口占用等
            raise SshError(400, f"本地端口 {listen_port} 监听失败：{e}") from e

        def stop():
            try:
                transport.cancel_port_forward("127.0.0.1", int(listen_port))
            except Exception:  # noqa: BLE001
                pass

        info["stop"] = stop
        self.forwards[fid] = info
        return {"listen_port": info["listen_port"], "error": info["error"]}

    def stop_forward(self, fid: int) -> bool:
        info = self.forwards.pop(int(fid), None)
        if not info:
            return False
        info["stop"]()
        return True

    def list_forwards(self) -> dict:
        return {str(fid): {"listen_port": v["listen_port"],
                           "error": v["error"]}
                for fid, v in self.forwards.items()}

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


class SshSessionManager:
    """会话注册表：连接 / 输入输出 / SFTP / 关闭。挂在 Api 实例上。"""

    def __init__(self):
        self.sessions: dict[str, SshSession] = {}
        self.lock = threading.Lock()

    # ---- 连接 ----

    def connect(self, host: str, port: int, username: str, auth_type: str,
                password: str = "", key_path: str = "",
                key_passphrase: str = "", label: str = "",
                stored_host_key: str = "", cols: int = 100, rows: int = 30,
                on_host_key=None) -> dict:
        """建立 SSH 会话。on_host_key(fingerprint) 在 TOFU 首次记录时被调用。"""
        paramiko = _require_paramiko()
        if not host or not username:
            raise SshError(400, "主机与用户名不能为空")
        client = paramiko.SSHClient()
        # 主机密钥信任不走 paramiko 的 known_hosts（Reject 会让首连必失败），
        # 由我们自己的指纹表做 TOFU：AutoAdd 接受后立刻比对 ssh_hosts.host_key
        client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        try:
            client.connect(
                hostname=host, port=int(port), username=username,
                password=password or None if auth_type == "password" else None,
                pkey=(_load_pkey(paramiko, key_path, key_passphrase)
                      if auth_type == "key" else None),
                look_for_keys=False, allow_agent=False,
                timeout=12, banner_timeout=12, auth_timeout=12)
        except paramiko.AuthenticationException as e:
            client.close()
            raise SshError(401, "认证失败：用户名、密码或私钥不正确") from e
        except paramiko.SSHException as e:
            client.close()
            raise SshError(502, f"SSH 连接失败：{e}") from e
        except OSError as e:
            client.close()
            raise SshError(502, f"无法连接 {host}:{port}（{e}）") from e

        # 主机密钥 TOFU：首次记录指纹，之后不一致明确报错
        host_key = client.get_transport().get_remote_server_key()
        fp = fingerprint_of_key(host_key)
        if stored_host_key and stored_host_key != fp:
            client.close()
            raise SshError(
                400, f"主机密钥与首次连接时不一致（可能存在中间人风险）。\n"
                     f"已记录：{stored_host_key}\n本次：{fp}\n"
                     f"确认服务器重装过的话，在主机管理里删除该主机后重新添加。")
        if on_host_key:
            on_host_key(fp)

        client.get_transport().set_keepalive(KEEPALIVE_SEC)
        channel = client.invoke_shell(term="xterm-256color",
                                      width=max(20, cols),
                                      height=max(10, rows))
        session = SshSession(client, channel, label or f"{username}@{host}")
        session._probe_target = (host, int(port))
        with self.lock:
            self.sessions[session.id] = session

        # 读线程：通道 → 缓冲
        def _reader():
            try:
                while True:
                    data = channel.recv(65536)
                    if not data:
                        break
                    session.append(data)
            except Exception:   # noqa: BLE001 - 断开由 closed 标记
                pass
            session.append("\r\n\x1b[90m[连接已断开]\x1b[0m\r\n".encode("utf-8"))
            with session.cond:
                session.closed = True
                session.cond.notify_all()

        threading.Thread(target=_reader, name=f"ssh-{session.id[:6]}",
                         daemon=True).start()
        return {"id": session.id, "fingerprint": fp,
                "label": session.label}

    def list_sessions(self) -> list[dict]:
        with self.lock:
            items = list(self.sessions.values())
        return [{"id": s.id, "label": s.label, "closed": s.closed,
                 "created_at": s.created_at,
                 "host_key": getattr(s, "host_key", "")} for s in items]

    def get(self, sid: str) -> SshSession:
        session = self.sessions.get(str(sid or ""))
        if not session:
            raise SshError(404, "会话不存在或已关闭")
        return session

    def close(self, sid: str) -> None:
        session = self.sessions.pop(str(sid or ""), None)
        if session:
            session.close()

    def close_all(self) -> None:
        with self.lock:
            sessions = list(self.sessions.values())
            self.sessions.clear()
        for s in sessions:
            s.close()

    # ---- 服务器信息 ----

    def server_info(self, sid: str, force: bool = False) -> dict:
        """exec 采集服务器概要（系统/内核/运行时长/核心/内存/磁盘），缓存 60s。"""
        session = self.get(sid)
        now = time.time()
        if not force and session.info_cache and now - session.info_cache_at < 60:
            return session.info_cache
        _, stdout, _ = session.client.exec_command(
            "hostname; "
            "grep PRETTY_NAME /etc/os-release 2>/dev/null | cut -d\\\" -f2; "
            "uname -r; uptime -p 2>/dev/null | sed 's/^up //'; nproc; "
            "free -m 2>/dev/null | awk 'NR==2{print $3\"/\"$2}'; "
            "df -h / 2>/dev/null | awk 'NR==2{print $3\"/\"$2, $5}'",
            timeout=8)
        out = stdout.read().decode('utf-8', 'replace')
        lines = [l.strip() for l in out.splitlines() if l.strip()]
        g = lambda i: lines[i] if len(lines) > i else ''
        info = {
            'hostname': g(0), 'os': g(1), 'kernel': g(2), 'uptime': g(3),
            'cores': g(4), 'mem': g(5), 'disk': g(6),
        }
        session.info_cache = info
        session.info_cache_at = now
        return info

    # ---- SFTP ----

    @staticmethod
    def _sftp(session: SshSession):
        try:
            return session.client.open_sftp()
        except Exception as e:   # noqa: BLE001
            raise SshError(502, f"SFTP 通道打开失败：{e}") from e

    def sftp_list(self, sid: str, path: str) -> dict:
        session = self.get(sid)
        sftp = self._sftp(session)
        try:
            if not path:
                path = "."
            entries = []
            for entry in sftp.listdir_attr(path):
                if entry.filename in (".", ".."):
                    continue
                import stat as stat_mod
                is_dir = stat_mod.S_ISDIR(entry.st_mode or 0)
                entries.append({
                    "name": entry.filename, "is_dir": is_dir,
                    "size": 0 if is_dir else (entry.st_size or 0),
                    "mtime": int(entry.st_mtime or 0)})
            entries.sort(key=lambda x: (-x["is_dir"], x["name"].lower()))
            return {"path": path, "entries": entries}
        except IOError as e:
            raise SshError(404, f"路径不存在或无权限：{path}") from e
        finally:
            sftp.close()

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
            i = 2
            while os.path.exists(local_path):
                stem, ext = os.path.splitext(local_path)
                local_path = f"{stem}-{i}{ext}"
                i += 1
            sftp.get(remote_path, local_path)
            session.bytes_in += os.path.getsize(local_path)
            return {"name": os.path.basename(local_path),
                    "path": local_path, "size": os.path.getsize(local_path)}
        except IOError as e:
            raise SshError(404, f"远端文件不存在或无权限：{remote_path}") from e
        finally:
            sftp.close()

    def sftp_upload(self, sid: str, local_path: str, remote_dir: str) -> dict:
        session = self.get(sid)
        full = os.path.abspath(os.path.expanduser(str(local_path or "")))
        if not os.path.isfile(full):
            raise SshError(404, "本地文件不存在")
        sftp = self._sftp(session)
        try:
            if not remote_dir:
                _, stdout, _ = session.client.exec_command("pwd")
                remote_dir = stdout.read().decode("utf-8", "replace").strip()
            remote_path = remote_dir.rstrip("/") + "/" + \
                os.path.basename(full)
            sftp.put(full, remote_path)
            session.bytes_out += os.path.getsize(full)
            return {"remote_path": remote_path,
                    "size": os.path.getsize(full)}
        except IOError as e:
            raise SshError(400, f"上传失败（远端路径不存在或无权限）：{e}") from e
        finally:
            sftp.close()

    def probe_all(self) -> None:
        with self.lock:
            sessions = list(self.sessions.values())
        for s in sessions:
            if not s.closed:
                s.probe_latency()
