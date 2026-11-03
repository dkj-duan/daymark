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
import hashlib
import os
import re
import secrets
import socket
import logging
import threading
import time

log = logging.getLogger("vigil.ssh")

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

    def append(self, data: bytes) -> None:
        with self.cond:
            self.buffer.extend(data)
            self.bytes_in += len(data)
            if len(self.buffer) > BUFFER_MAX:
                drop = len(self.buffer) - BUFFER_MAX
                del self.buffer[:drop]
                self._trimmed += drop
            self.cond.notify_all()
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
            self.close()
            try:
                self._manager_ref.sessions.pop(self.id, None)
            except AttributeError:
                pass
            raise SshError(410, "连接已断开") from e
        self.bytes_out += len(encoded)

    def resize(self, cols: int, rows: int) -> None:
        try:
            self.channel.resize_pty(width=max(20, cols), height=max(10, rows))
        except Exception as e:   # noqa: BLE001 - 少数服务器不支持 resize，忽略
            log.debug("终端 resize 不被服务器支持（忽略）：%s", e)

    def close(self) -> None:
        for fid in list(self.forwards):
            self.stop_forward(fid)
        with self.cond:
            self.closed = True
            self.cond.notify_all()
        try:
            self.channel.close()
        except Exception as e:   # noqa: BLE001
            log.debug("关闭终端 channel 失败（收尾兜底）：%s", e)
        try:
            self.client.close()
        except Exception as e:   # noqa: BLE001
            log.debug("关闭 SSH client 失败（收尾兜底）：%s", e)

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

    def __init__(self):
        self.sessions: dict[str, SshSession] = {}
        self.lock = threading.Lock()
        # 任意会话有新输出时广播（append 时 notify）：多路复用长轮询的唤醒源
        self.activity = threading.Condition()

    # ---- 连接 ----

    def connect(self, host: str, port: int, username: str, auth_type: str,
                password: str = "", key_path: str = "",
                key_passphrase: str = "", label: str = "",
                stored_host_key: str = "", cols: int = 100, rows: int = 30,
                on_host_key=None) -> dict:
        """建立 SSH 会话。on_host_key(fingerprint) 在 TOFU 首次记录时被调用。"""
        paramiko = _require_paramiko()
        harden_paramiko_send()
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
            # 403 而非 401：401 被前端当作「应用会话过期」弹登录页，
            # 远端凭据错误是业务错误，必须与会话门的状态码区分开
            raise SshError(403, "认证失败：用户名、密码或私钥不正确") from e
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
            channel.settimeout(15)
            try:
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
        while True:
            for sid, since in list(wants.items()):
                if sid in out:
                    continue
                session = self.sessions.get(sid)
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
    def _sftp(session: SshSession):
        try:
            return session.client.open_sftp()
        except Exception as e:   # noqa: BLE001
            raise SshError(502, f"SFTP 通道打开失败：{e}") from e

    def sftp_read_head(self, sid: str, remote_path: str,
                       limit: int = 8192) -> str:
        """读远端文件开头一小段给 AI 当上下文：只读、限长（默认 8KB）、
        二进制被替换字符占位，失败给中文可执行提示。"""
        session = self.get(sid)
        try:
            sftp = self._sftp(session)
            with sftp.open(str(remote_path), "rb") as f:
                data = f.read(max(256, int(limit)))
            sftp.close()
        except Exception as e:  # noqa: BLE001 - 路径错/无权限
            raise SshError(400, f"读取文件失败（{remote_path}）：{e}") from e
        return data.decode("utf-8", "replace")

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
                    "mtime": int(entry.st_mtime or 0),
                    # 权限位（如 0o644），供权限对话框初值；仅取低 12 位
                    "mode": int(entry.st_mode or 0) & 0o7777})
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
                     out: list, limit: int) -> None:
        """递归收集远端目录下的文件（rel 保留顶层结构）。"""
        import stat as stat_mod
        try:
            attrs = sftp.listdir_attr(remote_dir)
        except IOError as e:
            raise SshError(404, f"目录不可读：{remote_dir}（{e}）") from e
        for a in attrs:
            if len(out) >= limit:
                return
            name = a.filename
            if name in (".", ".."):
                continue
            rpath = f"{remote_dir.rstrip('/')}/{name}"
            rel = f"{rel_dir}/{name}"
            if stat_mod.S_ISDIR(a.st_mode or 0):
                before = len(out)
                self._walk_remote(sftp, rpath, rel, out, limit)
                if len(out) == before:
                    # 空目录也要建出来：记一条 0 字节的占位项
                    out.append({"remote": rpath, "rel": rel, "size": 0,
                                "is_dir": True})
            else:
                out.append({"remote": rpath, "rel": rel,
                            "size": int(a.st_size or 0), "is_dir": False})

    def collect_download_items(self, sid: str, remote_paths: list,
                               local_dir: str) -> list[dict]:
        """把远端路径展开成待下载文件项（目录递归）。

        单次上限 5000 个文件，防误下整棵树；顶层同名自动 -2 去重。"""
        import stat as stat_mod
        session = self.get(sid)
        sftp = self._sftp(session)
        limit = 5000
        items: list[dict] = []
        taken: set = set()
        try:
            for raw in remote_paths or []:
                if len(items) >= limit:
                    break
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
                    self._walk_remote(sftp, path, top_rel, items, limit)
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
                            *, on_update=None, should_stop=None) -> dict:
        """批量下载（文件 + 目录递归）。on_update(job_partial) 由 API 层写进
        job 注册表；should_stop 中止后续文件（抛 499 结束）。"""
        session = self.get(sid)
        os.makedirs(local_dir, exist_ok=True)
        sftp = self._sftp(session)
        items: list[dict] = []
        done = failed = 0
        done_bytes = 0
        errors: list[str] = []
        results: list[dict] = []
        cancelled = False
        try:
            items = self.collect_download_items(sid, remote_paths, local_dir)
            total_bytes = sum(it["size"] for it in items if not it.get("is_dir"))

            def _emit(current="", cur_sent=0, cur_total=0):
                if on_update is None:
                    return
                on_update({
                    "files_total": len(items),
                    "files_done": done,
                    "files_failed": failed,
                    "bytes_total": total_bytes,
                    "bytes_done": done_bytes,
                    "current": current,
                    "current_bytes": cur_sent,
                    "current_total": cur_total,
                    "results": list(results),
                    "errors": list(errors),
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

                def _cb(sent, total, _name=rel):
                    if should_stop is not None and should_stop():
                        raise SshError(499, "下载已取消")
                    _emit(_name, sent, total)

                try:
                    sftp.get(it["remote"], local_path,
                             callback=_cb if on_update is not None
                             or should_stop is not None else None)
                    size = os.path.getsize(local_path) if os.path.exists(local_path) \
                        else it["size"]
                    done += 1
                    done_bytes += size
                    session.bytes_in += size
                    results.append({"rel": rel, "path": local_path, "size": size})
                    _emit()
                except SshError:
                    raise
                except Exception as e:      # noqa: BLE001 - 单个文件失败不影响其余
                    failed += 1
                    errors.append(f"{rel}: {e}")
                    _emit()
            return {
                "files_total": len(items), "files_done": done,
                "files_failed": failed, "bytes_total": total_bytes,
                "bytes_done": done_bytes, "cancelled": cancelled,
                "results": results, "errors": errors, "local_dir": local_dir,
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
        base = str(dir_path or "").replace("\\", "/").rstrip("/")
        if not base:
            base = "."
        return f"{base}/{name}"

    def sftp_mkdir(self, sid: str, parent: str, name: str) -> dict:
        """在 parent 下创建单级目录。"""
        name = self._sftp_safe_name(name, "文件夹名")
        session = self.get(sid)
        sftp = self._sftp(session)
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
        finally:
            sftp.close()

    def sftp_touch(self, sid: str, parent: str, name: str) -> dict:
        """在 parent 下创建空文件（已存在则报 409，避免误覆盖）。"""
        name = self._sftp_safe_name(name, "文件名")
        session = self.get(sid)
        sftp = self._sftp(session)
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
        finally:
            sftp.close()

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

        sftp = self._sftp(session)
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
        finally:
            sftp.close()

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
        sftp = self._sftp(session)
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
        finally:
            sftp.close()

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
        sftp = self._sftp(session)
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

        try:
            _walk(path)
            return {"path": path, "mode": mode_i, "changed": changed,
                    "recursive": bool(recursive), "apply_to": apply_to}
        finally:
            sftp.close()

    def sftp_upload(self, sid: str, local_path: str, remote_dir: str,
                    *, mode: str = "overwrite",
                    remote_rel: str = "",
                    on_progress=None, should_stop=None) -> dict:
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
        sftp = self._sftp(session)
        try:
            if not remote_dir:
                _, stdout, _ = session.client.exec_command("pwd")
                remote_dir = stdout.read().decode("utf-8", "replace").strip()
            base = (remote_rel or "").strip().lstrip("/") or os.path.basename(full)
            # Windows 路径分隔符统一成 /（远端是 POSIX）
            base = base.replace("\\", "/")
            remote_path = remote_dir.rstrip("/") + "/" + base
            self._sftp_mkdirs(sftp, os.path.dirname(remote_path) or remote_dir)

            exists = self._sftp_exists(sftp, remote_path)
            if exists and mode == "skip":
                return {"remote_path": remote_path, "size": size,
                        "skipped": True}
            if exists and mode == "rename":
                remote_path = self._sftp_unique_path(sftp, remote_path)

            def _cb(sent, total):
                if should_stop is not None and should_stop():
                    raise SshError(499, "上传已取消")
                if on_progress is not None:
                    on_progress(sent, total or size)

            sftp.put(full, remote_path, callback=_cb if (
                on_progress is not None or should_stop is not None) else None)
            session.bytes_out += size
            return {"remote_path": remote_path, "size": size,
                    "skipped": False}
        except SshError:
            raise
        except IOError as e:
            raise SshError(400, f"上传失败（远端路径不存在或无权限）：{e}") from e
        finally:
            sftp.close()

    @staticmethod
    def _sftp_exists(sftp, path: str) -> bool:
        try:
            sftp.stat(path)
            return True
        except (IOError, OSError):
            return False

    @staticmethod
    def _sftp_mkdirs(sftp, path: str) -> None:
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
            try:
                sftp.mkdir(cur)
            except (IOError, OSError):
                pass  # 已存在或无权限建中间层——后续 put 会给出真实错误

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
        limit = 5000
        for raw in paths or []:
            if len(items) >= limit:
                break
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
                        break
                    fp = os.path.join(dirpath, fn)
                    if not os.path.isfile(fp):
                        continue
                    rel = os.path.relpath(fp, full).replace("\\", "/")
                    items.append({
                        "local": fp,
                        "remote_rel": f"{root_name}/{rel}",
                        "size": os.path.getsize(fp)})
        return items

    def sftp_upload_batch(self, sid: str, paths: list, remote_dir: str,
                          *, mode: str = "overwrite",
                          on_update=None, should_stop=None) -> dict:
        """批量上传（目录展开 + 逐个 put）。on_update(job_partial) 由 API 层
        写进 job 注册表；should_stop 中止后续文件。返回汇总 dict。"""
        items = self.collect_upload_items(paths, remote_dir)
        total_bytes = sum(it["size"] for it in items)
        done = failed = skipped = 0
        sent_bytes = 0
        errors: list[str] = []
        results: list[dict] = []

        def _emit(current="", cur_sent=0, cur_total=0):
            if on_update is None:
                return
            on_update({
                "files_total": len(items),
                "files_done": done,
                "files_failed": failed,
                "files_skipped": skipped,
                "bytes_total": total_bytes,
                "bytes_sent": sent_bytes + cur_sent,
                "current": current,
                "current_bytes": cur_sent,
                "current_total": cur_total,
                "results": results[-30:],
                "errors": errors[-10:],
            })

        _emit()
        for idx, it in enumerate(items):
            if should_stop is not None and should_stop():
                break
            name = os.path.basename(it["local"])
            _emit(current=it["remote_rel"], cur_total=it["size"])

            def _prog(sent, total, _base=sent_bytes, _it=it):
                if on_update is None:
                    return
                on_update({
                    "files_total": len(items),
                    "files_done": done,
                    "files_failed": failed,
                    "files_skipped": skipped,
                    "bytes_total": total_bytes,
                    "bytes_sent": _base + sent,
                    "current": _it["remote_rel"],
                    "current_bytes": sent,
                    "current_total": total or _it["size"],
                    "results": results[-30:],
                    "errors": errors[-10:],
                })

            try:
                r = self.sftp_upload(
                    sid, it["local"], remote_dir, mode=mode,
                    remote_rel=it["remote_rel"],
                    on_progress=_prog, should_stop=should_stop)
                if r.get("skipped"):
                    skipped += 1
                else:
                    done += 1
                    sent_bytes += it["size"]
                results.append({"name": name, "ok": True,
                                "skipped": bool(r.get("skipped")),
                                "remote_path": r.get("remote_path", ""),
                                "size": it["size"]})
            except SshError as e:
                if e.status == 499:  # 取消：不计入失败，直接收尾
                    break
                failed += 1
                msg = f"{name}: {e.message}"
                errors.append(msg)
                results.append({"name": name, "ok": False,
                                "error": e.message, "size": it["size"]})
            except Exception as e:  # noqa: BLE001 - 单文件失败不拖垮整批
                failed += 1
                msg = f"{name}: {e}"
                errors.append(msg)
                log.warning("SFTP 批量上传单文件失败：%s", msg)
                results.append({"name": name, "ok": False,
                                "error": str(e), "size": it["size"]})
            _emit(current="")

        cancelled = bool(should_stop is not None and should_stop())
        return {
            "files_total": len(items),
            "files_done": done,
            "files_failed": failed,
            "files_skipped": skipped,
            "bytes_total": total_bytes,
            "bytes_sent": sent_bytes,
            "cancelled": cancelled,
            "errors": errors,
            "results": results,
        }

    def probe_all(self) -> None:
        with self.lock:
            sessions = list(self.sessions.values())
        for s in sessions:
            if not s.closed:
                s.probe_latency()
