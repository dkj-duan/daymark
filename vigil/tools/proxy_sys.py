"""抓包系统辅助：Windows 系统代理原子接管/自愈、CA 根证书管理、客户端进程反查。

设计底线：
1. 任何系统代理接管前，必把「原始干净快照」持久化到 <data_dir>/proxy/sysproxy_backup.json；
   即使进程崩溃断电，下次启动也能通过 recover_orphaned_sysproxy() 还原，绝不把用户弄断网。
2. 进程反查直接走 Win32 iphlpapi.dll::GetExtendedTcpTable + QueryFullProcessImageNameW，
   微秒级完成、不启动 netstat/tasklist 子进程，高频请求下零卡顿。
3. 所有 Windows API / mitmproxy 依赖均按需导入，非 Windows 或缺包时优雅降级。
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import json
import logging
import os
import socket
import subprocess
import sys
import threading
import time

log = logging.getLogger("vigil.proxy.sys")

_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Internet Settings"
_DEFAULT_BYPASS = (
    "localhost;127.*;10.*;172.16.*;172.17.*;172.18.*;172.19.*;172.20.*;"
    "172.21.*;172.22.*;172.23.*;172.24.*;172.25.*;172.26.*;172.27.*;"
    "172.28.*;172.29.*;172.30.*;172.31.*;192.168.*;*.local;<local>"
)
_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0


def proxy_data_dir(data_dir: str) -> str:
    d = os.path.join(os.path.abspath(data_dir), "proxy")
    os.makedirs(d, exist_ok=True)
    return d


def cert_dir(data_dir: str) -> str:
    d = os.path.join(proxy_data_dir(data_dir), "certs")
    os.makedirs(d, exist_ok=True)
    return d


def _backup_file(data_dir: str) -> str:
    return os.path.join(proxy_data_dir(data_dir), "sysproxy_backup.json")


# ---------- 局域网 IP 探测与端口辅助 ----------

def _is_tun_or_link_local(ip: str) -> bool:
    """判断是否为 Clash/sing-box 虚拟 TUN 地址（198.18.0.0/15）或链路本地地址（169.254.0.0/16）。"""
    parts = (ip or "").split(".")
    if len(parts) != 4:
        return True
    try:
        a, b = int(parts[0]), int(parts[1])
    except ValueError:
        return True
    if a == 127 or a == 0:
        return True
    if a == 198 and b in (18, 19):   # RFC 2544，Clash/Mihomo/sing-box TUN 默认网段
        return True
    if a == 169 and b == 254:        # APIPA 无效链路本地地址
        return True
    return False


def _lan_ip_priority(ip: str) -> tuple[int, str]:
    """真实局域网地址优先：192.168.x.x / 非 .1 的 10.x / 172.16-31.x 排前面，WSL/Hyper-V 虚拟网桥（*.1）靠后。"""
    parts = ip.split(".")
    last = parts[3] if len(parts) == 4 else ""
    is_bridge_gw = last == "1"
    if ip.startswith("192.168."):
        return (1 if is_bridge_gw else 0, ip)
    if ip.startswith("10."):
        return (2 if is_bridge_gw else 0, ip)
    if ip.startswith("172."):
        return (3 if is_bridge_gw else 1, ip)
    return (4, ip)


def detect_clash_tun() -> bool:
    """检测本机是否存在 198.18.0.0/15 虚拟 TUN 网卡（Clash / Mihomo / sing-box TUN 模式）。"""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect(("223.5.5.5", 80))
            ip = s.getsockname()[0]
            if ip.startswith(("198.18.", "198.19.")):
                return True
        finally:
            s.close()
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if ip.startswith(("198.18.", "198.19.")):
                return True
    except OSError:
        pass
    return False


def lan_ipv4_list() -> list[str]:
    """返回本机可用的真实局域网 IPv4 列表（自动剔除 Clash TUN 198.18.x.x 与链路本地地址）。"""
    raw_found: list[str] = []
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect(("223.5.5.5", 80))
            ip = s.getsockname()[0]
            if ip and not _is_tun_or_link_local(ip):
                raw_found.append(ip)
        finally:
            s.close()
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if ip and not _is_tun_or_link_local(ip) and ip not in raw_found:
                raw_found.append(ip)
    except OSError:
        pass
    return sorted(raw_found, key=_lan_ip_priority)


def find_free_port(preferred: int = 8888, exclude: int = 0) -> int:
    """优先检测常用抓包端口，返回第一个空闲可用端口。"""
    candidates = [int(preferred or 8888), 8889, 8890, 9000, 9090, 9999, 18888]
    for p in candidates:
        if not 1 <= p <= 65535 or (exclude and p == exclude):
            continue
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            s.bind(("127.0.0.1", p))
            return p
        except OSError:
            pass
        finally:
            s.close()
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])
    finally:
        s.close()


# ---------- Windows 系统代理读写与安全恢复 ----------

def _notify_wininet() -> None:
    if sys.platform != "win32":
        return
    try:
        wininet = ctypes.windll.wininet
        # INTERNET_OPTION_SETTINGS_CHANGED = 39, INTERNET_OPTION_REFRESH = 37
        wininet.InternetSetOptionW(None, 39, None, 0)
        wininet.InternetSetOptionW(None, 37, None, 0)
    except Exception:
        log.warning("通知 WinINet 刷新系统代理失败", exc_info=True)


def _reg_read_val(key, name: str):
    import winreg
    try:
        val, _ = winreg.QueryValueEx(key, name)
        return val
    except FileNotFoundError:
        return None


def read_sysproxy() -> dict:
    """读取当前 Windows 系统代理设置。"""
    if sys.platform != "win32":
        return {
            "supported": False,
            "enabled": False,
            "server": "",
            "override": "",
            "pac": "",
        }
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _REG_PATH, 0, winreg.KEY_READ) as key:
            enabled = bool(_reg_read_val(key, "ProxyEnable") or 0)
            server = str(_reg_read_val(key, "ProxyServer") or "")
            override = str(_reg_read_val(key, "ProxyOverride") or "")
            pac = str(_reg_read_val(key, "AutoConfigURL") or "")
            return {
                "supported": True,
                "enabled": enabled,
                "server": server,
                "override": override,
                "pac": pac,
            }
    except OSError as e:
        log.warning("读取 Windows 系统代理失败：%s", e)
        return {
            "supported": False,
            "enabled": False,
            "server": "",
            "override": "",
            "pac": "",
        }


def parse_upstream_from_sysproxy(snapshot: dict, own_port: int = 0) -> str:
    """从系统代理快照中提取可串接的上游代理 URL（如 Clash 127.0.0.1:7890）。

    若当前系统代理指向自己（127.0.0.1:own_port），返回空串，避免回环。
    """
    if not snapshot or not snapshot.get("enabled"):
        return ""
    raw = str(snapshot.get("server") or "").strip()
    if not raw:
        return ""
    # Windows ProxyServer 可能是 "127.0.0.1:7890" 或 "http=127.0.0.1:7890;https=127.0.0.1:7890"
    chosen = raw
    if "=" in raw:
        parts = {}
        for item in raw.split(";"):
            if "=" in item:
                k, v = item.split("=", 1)
                parts[k.strip().lower()] = v.strip()
        chosen = parts.get("https") or parts.get("http") or next(iter(parts.values()), "")
    chosen = chosen.strip()
    if not chosen:
        return ""
    if "://" not in chosen:
        chosen = f"http://{chosen}"
    if own_port and chosen.lower() in (
        f"http://127.0.0.1:{own_port}",
        f"http://localhost:{own_port}",
        f"https://127.0.0.1:{own_port}",
        f"https://localhost:{own_port}",
    ):
        return ""
    return chosen


def _write_sysproxy_raw(enabled: bool, server: str, override: str, pac: str) -> None:
    if sys.platform != "win32":
        return
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _REG_PATH, 0, winreg.KEY_SET_VALUE) as key:
        winreg.SetValueEx(key, "ProxyEnable", 0, winreg.REG_DWORD, 1 if enabled else 0)
        if server:
            winreg.SetValueEx(key, "ProxyServer", 0, winreg.REG_SZ, server)
        else:
            try:
                winreg.DeleteValue(key, "ProxyServer")
            except FileNotFoundError:
                pass
        if override:
            winreg.SetValueEx(key, "ProxyOverride", 0, winreg.REG_SZ, override)
        if pac:
            winreg.SetValueEx(key, "AutoConfigURL", 0, winreg.REG_SZ, pac)
        else:
            try:
                winreg.DeleteValue(key, "AutoConfigURL")
            except FileNotFoundError:
                pass
    _notify_wininet()


_LOOPBACK_BYPASS = "localhost;127.*"
_LAN_BYPASS_TOKENS = {
    "10.*",
    *(f"172.{i}.*" for i in range(16, 32)),
    "192.168.*",
    "*.local",
    "<local>",
}


def _is_lan_bypass_token(token: str) -> bool:
    t = (token or "").strip().lower()
    if t in _LAN_BYPASS_TOKENS:
        return True
    if t in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"):
        return True
    return False


def _merge_bypass(existing: str, extra_bypass: str = "", capture_lan: bool = False) -> str:
    items: list[str] = []
    base = _LOOPBACK_BYPASS if capture_lan else _DEFAULT_BYPASS
    for chunk in (base, existing or "", extra_bypass or ""):
        for part in chunk.replace(",", ";").split(";"):
            p = part.strip()
            if not p:
                continue
            if capture_lan and _is_lan_bypass_token(p):
                continue
            if p not in items:
                items.append(p)
    return ";".join(items)


def enable_sysproxy(data_dir: str, port: int, extra_bypass: str = "",
                    capture_lan: bool = False) -> dict:
    """原子接管 Windows 系统代理：先备份原始快照再写入。"""
    if sys.platform != "win32":
        return {"ok": False, "error": "仅 Windows 支持一键接管系统代理"}
    bp = _backup_file(data_dir)
    target_server = f"127.0.0.1:{int(port)}"
    cur = read_sysproxy()
    # 仅在没有已有备份时写入备份，避免反复开关把自己的地址覆写进原始备份
    if not os.path.isfile(bp):
        backup = {
            "enabled": bool(cur.get("enabled")),
            "server": str(cur.get("server") or ""),
            "override": str(cur.get("override") or ""),
            "pac": str(cur.get("pac") or ""),
            "vigil_server": target_server,
            "saved_at": int(time.time() * 1000),
        }
        tmp = bp + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(backup, f, ensure_ascii=False, indent=2)
        os.replace(tmp, bp)
    else:
        try:
            with open(bp, "r", encoding="utf-8") as f:
                backup = json.load(f)
            backup["vigil_server"] = target_server
            tmp = bp + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(backup, f, ensure_ascii=False, indent=2)
            os.replace(tmp, bp)
        except Exception:
            log.warning("更新系统代理备份记录失败", exc_info=True)
            backup = cur

    override = _merge_bypass(str(backup.get("override") or ""), extra_bypass, capture_lan=capture_lan)
    _write_sysproxy_raw(True, target_server, override, "")
    log.info("系统代理已接管 → %s（capture_lan=%s）", target_server, bool(capture_lan))
    return {
        "ok": True,
        "server": target_server,
        "previous_upstream": parse_upstream_from_sysproxy(backup, own_port=port),
    }


def disable_sysproxy(data_dir: str) -> dict:
    """还原系统代理到接管前状态，并清理备份文件。"""
    if sys.platform != "win32":
        return {"ok": True, "restored": False}
    bp = _backup_file(data_dir)
    if not os.path.isfile(bp):
        return {"ok": True, "restored": False}
    try:
        with open(bp, "r", encoding="utf-8") as f:
            backup = json.load(f)
    except Exception:
        log.warning("读取系统代理备份失败，直接关闭系统代理兜底", exc_info=True)
        _write_sysproxy_raw(False, "", _DEFAULT_BYPASS, "")
        try:
            os.remove(bp)
        except OSError:
            pass
        return {"ok": True, "restored": True}

    _write_sysproxy_raw(
        bool(backup.get("enabled")),
        str(backup.get("server") or ""),
        str(backup.get("override") or ""),
        str(backup.get("pac") or ""),
    )
    try:
        os.remove(bp)
    except OSError:
        pass
    log.info("系统代理已还原（enabled=%s server=%s）",
             bool(backup.get("enabled")), backup.get("server") or "无")
    return {"ok": True, "restored": True}


def recover_orphaned_sysproxy(data_dir: str) -> bool:
    """应用启动时自愈：如果上次意外退出留下了系统代理备份且当前代理仍指向日迹，立刻还原。"""
    if sys.platform != "win32":
        return False
    bp = _backup_file(data_dir)
    if not os.path.isfile(bp):
        return False
    try:
        with open(bp, "r", encoding="utf-8") as f:
            backup = json.load(f)
        cur = read_sysproxy()
        vigil_srv = str(backup.get("vigil_server") or "").strip().lower()
        cur_srv = str(cur.get("server") or "").strip().lower()
        if cur.get("enabled") and vigil_srv and cur_srv == vigil_srv:
            log.warning("检测到上次异常退出残留的系统代理 %s，正在自动还原", cur_srv)
            disable_sysproxy(data_dir)
            return True
        # 用户已自行修改过代理，不再强行覆盖，直接删掉旧备份
        os.remove(bp)
    except Exception:
        log.warning("自愈系统代理备份检查失败", exc_info=True)
    return False


def is_sysproxy_pointing_to(port: int) -> bool:
    cur = read_sysproxy()
    if not cur.get("enabled"):
        return False
    srv = str(cur.get("server") or "").strip().lower()
    return srv in (f"127.0.0.1:{int(port)}", f"localhost:{int(port)}")


# ---------- CA 根证书生成 / 检测 / 一键信任 ----------

def ensure_ca_cert(data_dir: str) -> dict:
    """确保 mitmproxy CA 根证书已生成在 <data_dir>/proxy/certs，并返回元数据。"""
    cdir = cert_dir(data_dir)
    pem_path = os.path.join(cdir, "mitmproxy-ca-cert.pem")
    cer_path = os.path.join(cdir, "mitmproxy-ca-cert.cer")
    if not os.path.isfile(pem_path):
        try:
            from mitmproxy.certs import CertStore
            CertStore.from_store(cdir, "mitmproxy", 2048)
        except ImportError:
            return {
                "exists": False,
                "trusted": False,
                "pem_path": pem_path,
                "cer_path": cer_path,
                "error": "未安装 mitmproxy",
            }
        except Exception as e:
            log.warning("生成 mitmproxy CA 证书失败：%s", e, exc_info=True)
            return {
                "exists": False,
                "trusted": False,
                "pem_path": pem_path,
                "cer_path": cer_path,
                "error": str(e),
            }
    info = read_cert_info(pem_path)
    info["pem_path"] = pem_path
    info["cer_path"] = cer_path if os.path.isfile(cer_path) else pem_path
    info["trusted"] = is_cert_trusted_windows(info.get("sha1") or "")
    return info


def read_cert_info(pem_path: str) -> dict:
    if not os.path.isfile(pem_path):
        return {"exists": False, "sha1": "", "sha256": "", "subject": "", "not_after": ""}
    try:
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes
        with open(pem_path, "rb") as f:
            cert = x509.load_pem_x509_certificate(f.read())
        sha1 = cert.fingerprint(hashes.SHA1()).hex().upper()
        sha256 = cert.fingerprint(hashes.SHA256()).hex().upper()
        subject = cert.subject.rfc4514_string()
        not_after = getattr(cert, "not_valid_after_utc", None) or cert.not_valid_after
        return {
            "exists": True,
            "sha1": sha1,
            "sha256": sha256,
            "subject": subject,
            "not_after": not_after.strftime("%Y-%m-%d") if not_after else "",
        }
    except Exception as e:
        log.warning("解析 CA 证书失败：%s", e)
        return {"exists": True, "sha1": "", "sha256": "", "subject": "mitmproxy", "not_after": ""}


def _run_certutil(args: list[str], timeout: float = 15.0) -> tuple[int, str]:
    try:
        proc = subprocess.run(
            ["certutil", *args],
            capture_output=True,
            timeout=timeout,
            creationflags=_NO_WINDOW,
        )
        raw = (proc.stdout or b"") + b"\n" + (proc.stderr or b"")
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            text = raw.decode("gbk", "replace")
        return int(proc.returncode or 0), text.strip()
    except (OSError, subprocess.TimeoutExpired) as e:
        return -1, str(e)


def is_cert_trusted_windows(sha1_hex: str) -> bool:
    if sys.platform != "win32" or not sha1_hex:
        return False
    code, text = _run_certutil(["-user", "-verifystore", "Root", sha1_hex.lower()], timeout=8.0)
    if code == 0 and sha1_hex.lower() in text.replace(" ", "").lower():
        return True
    # 也检查 LocalMachine Root（用户可能以管理员身份装过）
    code2, text2 = _run_certutil(["-verifystore", "Root", sha1_hex.lower()], timeout=8.0)
    return code2 == 0 and sha1_hex.lower() in text2.replace(" ", "").lower()


def install_cert_windows(data_dir: str) -> dict:
    """将 CA 证书安装到当前用户受信任根证书颁发机构（会弹出 Windows 安全确认框）。"""
    if sys.platform != "win32":
        return {"ok": False, "error": "一键安装仅支持 Windows，请手动导出证书导入系统信任库"}
    info = ensure_ca_cert(data_dir)
    if not info.get("exists"):
        return {"ok": False, "error": info.get("error") or "CA 证书尚未生成"}
    target = info.get("cer_path") or info.get("pem_path")
    # 不带 _NO_WINDOW 无所谓，certutil 的确认框是原生 Win32 GUI Dialog；保留 _NO_WINDOW 避免闪黑框
    code, text = _run_certutil(["-user", "-addstore", "Root", target], timeout=60.0)
    trusted = is_cert_trusted_windows(info.get("sha1") or "")
    if code == 0 or trusted:
        return {"ok": True, "trusted": trusted, "message": "CA 根证书已安装并受信任"}
    return {"ok": False, "trusted": trusted, "error": text or "证书安装被取消或失败"}


def uninstall_cert_windows(data_dir: str) -> dict:
    if sys.platform != "win32":
        return {"ok": False, "error": "仅支持 Windows"}
    info = ensure_ca_cert(data_dir)
    sha1 = info.get("sha1") or ""
    if not sha1:
        return {"ok": False, "error": "未找到 CA 证书指纹"}
    code, text = _run_certutil(["-user", "-delstore", "Root", sha1.lower()], timeout=15.0)
    trusted = is_cert_trusted_windows(sha1)
    if code == 0 and not trusted:
        return {"ok": True, "trusted": False, "message": "已从当前用户受信任根证书中移除"}
    return {"ok": False, "trusted": trusted, "error": text or "移除失败（若安装在系统级根库需管理员权限）"}


# ---------- Win32 客户端进程微秒级反查 ----------

class _MIB_TCPROW_OWNER_PID(ctypes.Structure):
    _fields_ = [
        ("dwState", wt.DWORD),
        ("dwLocalAddr", wt.DWORD),
        ("dwLocalPort", wt.DWORD),
        ("dwRemoteAddr", wt.DWORD),
        ("dwRemotePort", wt.DWORD),
        ("dwOwningPid", wt.DWORD),
    ]


class _MIB_TCP6ROW_OWNER_PID(ctypes.Structure):
    _fields_ = [
        ("ucLocalAddr", ctypes.c_ubyte * 16),
        ("dwLocalScopeId", wt.DWORD),
        ("dwLocalPort", wt.DWORD),
        ("ucRemoteAddr", ctypes.c_ubyte * 16),
        ("dwRemoteScopeId", wt.DWORD),
        ("dwRemotePort", wt.DWORD),
        ("dwState", wt.DWORD),
        ("dwOwningPid", wt.DWORD),
    ]


class ProcessResolver:
    """通过 Win32 GetExtendedTcpTable 根据客户端回环源端口反查发起请求的进程。"""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._pid_cache: dict[int, tuple[float, str, str]] = {}
        self._port_cache: dict[tuple[str, int], tuple[float, dict]] = {}

    @staticmethod
    def _ntohs(val: int) -> int:
        return socket.ntohs(val & 0xFFFF)

    def _query_pid_name(self, pid: int) -> tuple[str, str]:
        if pid <= 0:
            return "", ""
        now = time.monotonic()
        with self._lock:
            cached = self._pid_cache.get(pid)
            if cached and now - cached[0] < 15.0:
                return cached[1], cached[2]
        name, full_path = "", ""
        if sys.platform == "win32":
            try:
                kernel32 = ctypes.windll.kernel32
                # PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
                h = kernel32.OpenProcess(0x1000, False, int(pid))
                if h:
                    try:
                        buf = ctypes.create_unicode_buffer(1024)
                        size = wt.DWORD(len(buf))
                        if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
                            full_path = buf.value
                            name = os.path.basename(full_path)
                    finally:
                        kernel32.CloseHandle(h)
            except Exception as _exc:
                log.debug("忽略非致命异常（%s）", _exc)
        if not name:
            name = f"PID {pid}"
        with self._lock:
            self._pid_cache[pid] = (now, name, full_path)
            if len(self._pid_cache) > 512:
                # 清理过期缓存
                cutoff = now - 30.0
                self._pid_cache = {k: v for k, v in self._pid_cache.items() if v[0] >= cutoff}
        return name, full_path

    def _find_pid_ipv4(self, src_port: int, proxy_port: int) -> int:
        iphlpapi = ctypes.windll.iphlpapi
        size = wt.DWORD(0)
        # AF_INET = 2, TCP_TABLE_OWNER_PID_ALL = 5
        iphlpapi.GetExtendedTcpTable(None, ctypes.byref(size), False, 2, 5, 0)
        if not size.value:
            return 0
        buf = (ctypes.c_ubyte * (size.value + 4096))()
        size.value = len(buf)
        ret = iphlpapi.GetExtendedTcpTable(buf, ctypes.byref(size), False, 2, 5, 0)
        if ret != 0:
            return 0
        count = ctypes.cast(buf, ctypes.POINTER(wt.DWORD)).contents.value
        row_size = ctypes.sizeof(_MIB_TCPROW_OWNER_PID)
        base = ctypes.addressof(buf) + ctypes.sizeof(wt.DWORD)
        for i in range(count):
            row = _MIB_TCPROW_OWNER_PID.from_address(base + i * row_size)
            if self._ntohs(row.dwLocalPort) == src_port:
                if not proxy_port or self._ntohs(row.dwRemotePort) == proxy_port:
                    return int(row.dwOwningPid)
        return 0

    def _find_pid_ipv6(self, src_port: int, proxy_port: int) -> int:
        iphlpapi = ctypes.windll.iphlpapi
        size = wt.DWORD(0)
        # AF_INET6 = 23, TCP_TABLE_OWNER_PID_ALL = 5
        iphlpapi.GetExtendedTcpTable(None, ctypes.byref(size), False, 23, 5, 0)
        if not size.value:
            return 0
        buf = (ctypes.c_ubyte * (size.value + 4096))()
        size.value = len(buf)
        ret = iphlpapi.GetExtendedTcpTable(buf, ctypes.byref(size), False, 23, 5, 0)
        if ret != 0:
            return 0
        count = ctypes.cast(buf, ctypes.POINTER(wt.DWORD)).contents.value
        row_size = ctypes.sizeof(_MIB_TCP6ROW_OWNER_PID)
        base = ctypes.addressof(buf) + ctypes.sizeof(wt.DWORD)
        for i in range(count):
            row = _MIB_TCP6ROW_OWNER_PID.from_address(base + i * row_size)
            if self._ntohs(row.dwLocalPort) == src_port:
                if not proxy_port or self._ntohs(row.dwRemotePort) == proxy_port:
                    return int(row.dwOwningPid)
        return 0

    def resolve(self, peer_ip: str, peer_port: int, proxy_port: int = 0) -> dict:
        """返回 {'pid': int, 'name': str, 'path': str, 'remote': bool}。"""
        ip = str(peer_ip or "").strip()
        port = int(peer_port or 0)
        if not ip or port <= 0:
            return {"pid": 0, "name": "", "path": "", "remote": False}
        is_loopback = ip in ("127.0.0.1", "::1", "::ffff:127.0.0.1") or ip.startswith("127.")
        if not is_loopback:
            clean_ip = ip.replace("::ffff:", "")
            return {"pid": 0, "name": f"局域网 ({clean_ip})", "path": "", "remote": True}
        now = time.monotonic()
        cache_key = (ip, port)
        with self._lock:
            cached = self._port_cache.get(cache_key)
            if cached and now - cached[0] < 10.0:
                return dict(cached[1])
        pid = 0
        if sys.platform == "win32":
            try:
                if ":" in ip and not ip.startswith("::ffff:"):
                    pid = self._find_pid_ipv6(port, proxy_port)
                else:
                    pid = self._find_pid_ipv4(port, proxy_port)
                    if not pid:
                        pid = self._find_pid_ipv6(port, proxy_port)
            except Exception:
                pid = 0
        name, path = self._query_pid_name(pid) if pid else ("", "")
        result = {"pid": pid, "name": name, "path": path, "remote": False}
        with self._lock:
            self._port_cache[cache_key] = (now, result)
            if len(self._port_cache) > 1024:
                cutoff = now - 20.0
                self._port_cache = {k: v for k, v in self._port_cache.items() if v[0] >= cutoff}
        return result
