"""SSH 端口转发（-L 本地转发 + -R 内网穿透）Mixin，供 SshSession 混入。"""
from __future__ import annotations

import logging
import socket
import threading

log = logging.getLogger("vigil.ssh")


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


class SshForwardMixin:
    """端口转发（本地 -L 隧道 + 内网穿透 -R 隧道）与公网绑定探测。"""

    _PUBLIC_FIX = (
        "在服务器执行 echo 'GatewayPorts clientspecified' >> /etc/ssh/sshd_config "
        "&& systemctl reload sshd，然后重连 SSH 会话再启动转发"
        "（已建立的会话不会读新配置，必须重连）")

    def start_forward(self, fid: int, listen_port: int,
                      remote_host: str, remote_port: int,
                      direction: str = "L", public: bool = False) -> dict:
        from .ssh_tools import SshError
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
        from .ssh_tools import SshError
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
                    break
                try:
                    chan = transport.open_channel(
                        "direct-tcpip",
                        (str(remote_host), int(remote_port)),
                        (str(addr[0]), int(addr[1])))
                except Exception as e:  # noqa: BLE001
                    info["error"] = f"打开远端通道失败：{e}"
                    try:
                        client.close()
                    except OSError as ce:
                        log.debug("关闭本地转发客户端失败：%s", ce)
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
        from .ssh_tools import SshError
        transport = self.client.get_transport()
        bind = "0.0.0.0" if bind_public else "127.0.0.1"
        info = {"listen_port": listen_port, "error": "",
                "direction": "R", "bind": bind, "clients": []}

        def handler(chan, origin, server):
            try:
                local = socket.create_connection(
                    (str(remote_host), int(remote_port)), timeout=5)
            except Exception as e:  # noqa: BLE001
                info["error"] = f"本地服务 {remote_host}:{remote_port} 连不上：{e}"
                try:
                    chan.close()
                except Exception as ce:  # noqa: BLE001
                    log.debug("关闭转发 channel 失败（收尾兜底）：%s", ce)
                return
            info["clients"].append((chan, local))
            _pipe_pair(chan, local)

        try:
            transport.request_port_forward(bind, listen_port, handler)
        except Exception as e:  # noqa: BLE001
            raise SshError(400, f"服务器开监听失败（{listen_port}）：{e}") from e
        self.forwards[fid] = info
        if bind_public:
            info.update(self.probe_public_forward(listen_port))
        return {"listen_port": info["listen_port"], "error": info["error"],
                "public_bind": info.get("public_bind", ""),
                "warning": info.get("warning", "")}

    def stop_forward(self, fid: int) -> bool:
        info = self.forwards.pop(int(fid), None)
        if not info:
            return False
        if info.get("direction") == "R":
            transport = self.client.get_transport()
            if transport is not None:
                try:
                    transport.cancel_port_forward(
                        info.get("bind", "127.0.0.1"), int(info["listen_port"]))
                except Exception as e:  # noqa: BLE001
                    log.debug("取消端口转发失败（连接可能已死）：%s", e)
        else:
            try:
                info["sock"].close()
            except (OSError, KeyError) as e:
                log.debug("关闭本地转发监听 socket 忽略：%s", e)
        for client, chan in info.get("clients", []):
            for c in (client, chan):
                try:
                    c.close()
                except Exception as e:  # noqa: BLE001
                    log.debug("关闭存量隧道连接失败（收尾兜底）：%s", e)
        return True

    @staticmethod
    def _parse_public_bind(out: str, listen_port: int) -> str:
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
        try:
            _, stdout, _ = self.client.exec_command(
                "ss -lnt 2>/dev/null; netstat -lnt 2>/dev/null; "
                "echo __GP__; sshd -T 2>/dev/null | grep -i '^gatewayports'",
                timeout=timeout)
            out = stdout.read().decode("utf-8", "replace")
        except Exception as exc:  # noqa: BLE001
            log.debug("公网穿透探测失败（降级为 unknown）：%s", exc)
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
