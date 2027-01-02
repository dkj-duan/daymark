"""手机伴侣受控电脑遥控动作、安全系统探针、低清桌面预览与有线网卡 MAC 探测。

安全边界：
- 仅支持明确白名单动作，禁止任意命令或脚本执行；
- open_url 仅允许 http:// 与 https://，严禁 file://、cmd:、ms-msdt: 等协议；
- 定时关机仅接受预设安全时长（1~720 分钟），通过参数数组调用 shutdown.exe（无 shell=True）。
"""
from __future__ import annotations

import base64
import io
import logging
import os
import re
import shutil
import subprocess
import threading
import time
import webbrowser
from urllib.parse import urlparse

log = logging.getLogger("vigil.mobile.remote")

_MAC_CACHE_LOCK = threading.Lock()
_MAC_CACHE: dict[str, tuple[float, str]] = {}
_MAC_CACHE_TTL_SEC = 300.0

_SYSINFO_CACHE_LOCK = threading.Lock()
_SYSINFO_CACHE: tuple[float, str, dict] | None = None
_SYSINFO_CACHE_TTL_SEC = 3.0
_CPU_PRIMED = False

ALLOWED_REMOTE_ACTIONS = (
    "lock",
    "screen_off",
    "sleep",
    "shutdown_now",
    "shutdown_delay",
    "shutdown_cancel",
    "media_play_pause",
    "media_next",
    "media_prev",
    "vol_up",
    "vol_down",
    "vol_mute",
    "show_desktop",
    "switch_window",
    "key_space",
    "key_left",
    "key_right",
    "key_esc",
    "key_enter",
    "key_f11",
)

_SINGLE_VK = {
    "media_play_pause": (0xB3, True),   # VK_MEDIA_PLAY_PAUSE
    "media_next": (0xB0, True),         # VK_MEDIA_NEXT_TRACK
    "media_prev": (0xB1, True),         # VK_MEDIA_PREV_TRACK
    "vol_mute": (0xAD, True),           # VK_VOLUME_MUTE
    "vol_down": (0xAE, True),           # VK_VOLUME_DOWN
    "vol_up": (0xAF, True),             # VK_VOLUME_UP
    "key_space": (0x20, False),         # VK_SPACE
    "key_left": (0x25, True),           # VK_LEFT
    "key_right": (0x27, True),          # VK_RIGHT
    "key_esc": (0x1B, False),           # VK_ESCAPE
    "key_enter": (0x0D, False),         # VK_RETURN
    "key_f11": (0x7A, False),           # VK_F11
}

_COMBO_VK = {
    "show_desktop": (0x5B, 0x44),       # Win + D
    "switch_window": (0x12, 0x09),      # Alt + Tab
}

_ACTION_LABELS = {
    "lock": "已锁定电脑屏幕",
    "screen_off": "已关闭显示器",
    "sleep": "电脑即将进入睡眠",
    "shutdown_now": "电脑将在 2 秒后立即关机",
    "shutdown_delay": "已设置定时关机",
    "shutdown_cancel": "已取消定时关机",
    "media_play_pause": "已切换播放 / 暂停",
    "media_next": "已切换下一曲",
    "media_prev": "已切换上一曲",
    "vol_up": "已调大音量",
    "vol_down": "已调小音量",
    "vol_mute": "已切换静音",
    "show_desktop": "已切换显示桌面",
    "switch_window": "已切换前台窗口",
    "key_space": "已发送空格键",
    "key_left": "已发送左方向键",
    "key_right": "已发送右方向键",
    "key_esc": "已发送 Esc 键",
    "key_enter": "已发送回车键",
    "key_f11": "已切换全屏（F11）",
}

_MAC_RE = re.compile(r"^[0-9A-Fa-f]{2}(?:[:-][0-9A-Fa-f]{2}){5}$")
_VIRTUAL_NIC_HINTS = (
    "clash",
    "mihomo",
    "wintun",
    "utun",
    "tun",
    "tap-",
    "wireguard",
    "tailscale",
    "zerotier",
    "vmware",
    "virtualbox",
    "hyper-v",
    "vethernet",
    "wsl",
    "docker",
    "loopback",
    "bluetooth",
    "miniport",
    "teredo",
)


def normalize_mac(raw: str) -> str:
    """校验并规范化 MAC 地址为 AA:BB:CC:DD:EE:FF；非法、全 0 或广播地址返回空串。"""
    s = str(raw or "").strip().replace("-", ":").upper()
    if not _MAC_RE.fullmatch(s):
        return ""
    if s in ("00:00:00:00:00:00", "FF:FF:FF:FF:FF:FF"):
        return ""
    return s


def detect_primary_mac(preferred_ip: str = "") -> str:
    """探测本机物理局域网网卡 MAC（优先匹配 preferred_ip 及有线网卡，自动跳过虚拟/TUN 网卡，带 5 分钟缓存）。"""
    pref = str(preferred_ip or "").strip()
    now = time.monotonic()
    with _MAC_CACHE_LOCK:
        hit = _MAC_CACHE.get(pref)
        if hit is not None and (now - hit[0]) < _MAC_CACHE_TTL_SEC:
            return hit[1]

    result = ""
    if os.name == "nt":
        result = _detect_windows_mac_psutil(pref) or _detect_windows_mac_getmac(pref)
    else:
        result = _detect_windows_mac_psutil(pref)
    if not result:
        # 兜底：uuid.getnode()（过滤掉随机多播位，仅在硬件 MAC 有效时返回）
        try:
            import uuid

            node = uuid.getnode()
            # IEEE 802: 最高字节 bit0 (multicast) 为 0 才是真实硬件地址
            if ((node >> 40) & 0x01) == 0:
                raw = ":".join(f"{(node >> shift) & 0xFF:02X}" for shift in range(40, -1, -8))
                result = normalize_mac(raw)
        except Exception as exc:
            log.debug("uuid.getnode 探测 MAC 跳过：%s", exc)

    with _MAC_CACHE_LOCK:
        if len(_MAC_CACHE) > 16:
            _MAC_CACHE.clear()
        _MAC_CACHE[pref] = (now, result)
    return result


def _is_virtual_name(name: str) -> bool:
    low = (name or "").lower()
    return any(h in low for h in _VIRTUAL_NIC_HINTS)


def _detect_windows_mac_psutil(preferred_ip: str) -> str:
    try:
        import psutil  # type: ignore
    except ImportError:
        return ""
    except Exception as exc:
        log.debug("psutil 不可用，跳过 MAC 探测：%s", exc)
        return ""

    try:
        addrs = psutil.net_if_addrs()
        stats = psutil.net_if_stats()
    except Exception as exc:
        log.debug("读取网卡列表失败：%s", exc)
        return ""

    af_link = getattr(psutil, "AF_LINK", -1)
    candidates: list[tuple[int, str]] = []
    for if_name, items in addrs.items():
        if _is_virtual_name(if_name):
            continue
        mac = ""
        ipv4s: list[str] = []
        for a in items:
            fam = getattr(a, "family", None)
            addr = str(getattr(a, "address", "") or "")
            if fam == af_link:
                mac = normalize_mac(addr)
            elif str(fam).endswith("AF_INET"):
                ipv4s.append(addr)
        if not mac:
            continue
        st = stats.get(if_name)
        is_up = bool(st and st.isup)
        score = 0
        if preferred_ip and preferred_ip in ipv4s:
            score += 100
        if is_up:
            score += 30
        low = if_name.lower()
        if any(k in low for k in ("以太网", "ethernet", "lan", "本地连接")):
            score += 20
        candidates.append((score, mac))

    if not candidates:
        return ""
    candidates.sort(key=lambda x: x[0], reverse=True)
    return candidates[0][1]


def _detect_windows_mac_getmac(preferred_ip: str) -> str:
    """无 psutil 时通过系统 ipconfig /all 轻量提取物理有线网卡 MAC（隐藏控制台窗口）。"""
    try:
        kwargs: dict = {
            "capture_output": True,
            "timeout": 4,
            "check": False,
        }
        if hasattr(subprocess, "CREATE_NO_WINDOW"):
            kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
        res = subprocess.run(["ipconfig", "/all"], **kwargs)
        if res.returncode != 0 or not res.stdout:
            return ""
        text = res.stdout.decode("mbcs", errors="ignore")
    except Exception as exc:
        log.debug("ipconfig 读取 MAC 跳过：%s", exc)
        return ""

    blocks = re.split(r"\r?\n(?=\S)", text)
    candidates: list[tuple[int, str]] = []
    mac_pat = re.compile(r"([0-9A-Fa-f]{2}(?:-[0-9A-Fa-f]{2}){5})")
    for blk in blocks:
        header = blk.splitlines()[0] if blk.splitlines() else ""
        if _is_virtual_name(header) or _is_virtual_name(blk[:260]):
            continue
        m = mac_pat.search(blk)
        if not m:
            continue
        mac = normalize_mac(m.group(1))
        if not mac:
            continue
        score = 0
        if preferred_ip and preferred_ip in blk:
            score += 100
        low_h = header.lower()
        if any(k in low_h for k in ("以太网", "ethernet")):
            score += 25
        elif any(k in low_h for k in ("无线", "wi-fi", "wlan")):
            score += 10
        if "媒体已断开" in blk or "media disconnected" in blk.lower():
            score -= 20
        candidates.append((score, mac))

    if not candidates:
        return ""
    candidates.sort(key=lambda x: x[0], reverse=True)
    return candidates[0][1]


def validate_http_url(url: str) -> str:
    clean = str(url or "").strip()
    if not clean or len(clean) > 4096:
        raise ValueError("链接为空或长度超限")
    parsed = urlparse(clean)
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
        raise ValueError("仅允许打开 http:// 或 https:// 网页链接")
    return clean


def open_http_url(url: str) -> str:
    safe = validate_http_url(url)
    webbrowser.open(safe, new=2)
    return safe


def _send_vk(user32, vk: int, extended: bool = False) -> None:
    ext = 0x0001 if extended else 0x0000
    keyup = 0x0002
    user32.keybd_event(vk, 0, ext, 0)
    user32.keybd_event(vk, 0, ext | keyup, 0)


def _send_combo(user32, mod_vk: int, key_vk: int) -> None:
    keyup = 0x0002
    user32.keybd_event(mod_vk, 0, 0, 0)
    user32.keybd_event(key_vk, 0, 0, 0)
    user32.keybd_event(key_vk, 0, keyup, 0)
    user32.keybd_event(mod_vk, 0, keyup, 0)


def execute_remote_action(action: str, *, minutes: int | None = None) -> dict:
    act = str(action or "").strip().lower()
    if act not in ALLOWED_REMOTE_ACTIONS:
        raise ValueError(f"不支持的遥控动作：{act}")

    if act == "shutdown_now":
        if os.name != "nt":
            return {"action": act, "message": "电脑即将立即关机（非 Windows 模拟）", "simulated": True}
        kwargs: dict = {"capture_output": True, "timeout": 5, "check": False}
        if hasattr(subprocess, "CREATE_NO_WINDOW"):
            kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
        subprocess.run(["shutdown", "/a"], **kwargs)
        # 预留 2 秒缓冲让 HTTP 响应先安全回到手机端，随后立即执行系统关机
        res = subprocess.run(
            ["shutdown", "/s", "/t", "2", "/c", "日迹伴侣远程立即关机"],
            **kwargs,
        )
        if res.returncode != 0:
            raise RuntimeError("系统拒绝执行立即关机")
        log.info("手机伴侣触发立即关机")
        return {"action": act, "message": _ACTION_LABELS[act]}

    if act == "shutdown_delay":
        mins = 30 if minutes is None else int(minutes)
        if mins < 1 or mins > 720:
            raise ValueError("定时关机时长需在 1 ~ 720 分钟之间")
        if os.name != "nt":
            return {"action": act, "minutes": mins, "message": f"将在 {mins} 分钟后关机（非 Windows 模拟）", "simulated": True}
        kwargs: dict = {"capture_output": True, "timeout": 5, "check": False}
        if hasattr(subprocess, "CREATE_NO_WINDOW"):
            kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
        subprocess.run(["shutdown", "/a"], **kwargs)
        res = subprocess.run(["shutdown", "/s", "/t", str(mins * 60)], **kwargs)
        if res.returncode != 0:
            raise RuntimeError("系统拒绝设置定时关机")
        log.info("手机伴侣设置定时关机：%d 分钟", mins)
        return {"action": act, "minutes": mins, "message": f"已设置 {mins} 分钟后自动关机"}

    if act == "shutdown_cancel":
        if os.name != "nt":
            return {"action": act, "message": _ACTION_LABELS[act], "simulated": True}
        kwargs = {"capture_output": True, "timeout": 4, "check": False}
        if hasattr(subprocess, "CREATE_NO_WINDOW"):
            kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
        subprocess.run(["shutdown", "/a"], **kwargs)
        log.info("手机伴侣取消定时关机")
        return {"action": act, "message": _ACTION_LABELS[act]}

    if os.name != "nt":
        return {"action": act, "message": f"{_ACTION_LABELS[act]}（非 Windows 模拟）", "simulated": True}

    import ctypes

    user32 = ctypes.windll.user32
    if act == "lock":
        user32.LockWorkStation()
    elif act == "screen_off":
        # HWND_BROADCAST=0xFFFF, WM_SYSCOMMAND=0x0112, SC_MONITORPOWER=0xF170, POWER_OFF=2
        user32.PostMessageW(0xFFFF, 0x0112, 0xF170, 2)
    elif act == "sleep":
        ctypes.windll.powrprof.SetSuspendState(0, 1, 0)
    elif act in _COMBO_VK:
        mod_vk, key_vk = _COMBO_VK[act]
        _send_combo(user32, mod_vk, key_vk)
    else:
        vk, is_ext = _SINGLE_VK[act]
        _send_vk(user32, vk, extended=is_ext)
    log.info("手机伴侣执行遥控动作：%s", act)
    return {"action": act, "message": _ACTION_LABELS[act]}


def collect_sysinfo(preferred_ip: str = "", *, force: bool = False) -> dict:
    """采集电脑轻量运行状态（非阻塞 CPU 采样 + 3s 短缓存，消除 100ms 同步阻塞）。"""
    global _SYSINFO_CACHE, _CPU_PRIMED
    pref = str(preferred_ip or "").strip()
    now_mono = time.monotonic()
    if not force:
        with _SYSINFO_CACHE_LOCK:
            if (
                _SYSINFO_CACHE is not None
                and _SYSINFO_CACHE[1] == pref
                and (now_mono - _SYSINFO_CACHE[0]) < _SYSINFO_CACHE_TTL_SEC
            ):
                return dict(_SYSINFO_CACHE[2])

    info: dict = {
        "cpu_percent": None,
        "mem_percent": None,
        "mem_used_gb": None,
        "mem_total_gb": None,
        "disk_free_gb": None,
        "disk_total_gb": None,
        "uptime_sec": None,
        "active_window": "",
        "wol_mac": detect_primary_mac(pref),
        "ts": int(time.time()),
    }

    try:
        root = os.environ.get("SystemDrive", "C:") + os.sep if os.name == "nt" else "/"
        du = shutil.disk_usage(root)
        info["disk_free_gb"] = round(du.free / (1024 ** 3), 1)
        info["disk_total_gb"] = round(du.total / (1024 ** 3), 1)
    except Exception as exc:
        log.debug("读取磁盘空间跳过：%s", exc)

    if os.name == "nt":
        try:
            import ctypes
            from ctypes import wintypes

            class _MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [
                    ("dwLength", wintypes.DWORD),
                    ("dwMemoryLoad", wintypes.DWORD),
                    ("ullTotalPhys", ctypes.c_uint64),
                    ("ullAvailPhys", ctypes.c_uint64),
                    ("ullTotalPageFile", ctypes.c_uint64),
                    ("ullAvailPageFile", ctypes.c_uint64),
                    ("ullTotalVirtual", ctypes.c_uint64),
                    ("ullAvailVirtual", ctypes.c_uint64),
                    ("ullAvailExtendedVirtual", ctypes.c_uint64),
                ]

            ms = _MEMORYSTATUSEX()
            ms.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(ms)):
                info["mem_percent"] = int(ms.dwMemoryLoad)
                total_gb = ms.ullTotalPhys / (1024 ** 3)
                used_gb = (ms.ullTotalPhys - ms.ullAvailPhys) / (1024 ** 3)
                info["mem_total_gb"] = round(total_gb, 1)
                info["mem_used_gb"] = round(used_gb, 1)

            tick_ms = ctypes.windll.kernel32.GetTickCount64()
            info["uptime_sec"] = int(tick_ms // 1000)

            hwnd = ctypes.windll.user32.GetForegroundWindow()
            if hwnd:
                buf = ctypes.create_unicode_buffer(256)
                ctypes.windll.user32.GetWindowTextW(hwnd, buf, 256)
                info["active_window"] = buf.value.strip()[:120]
        except Exception as exc:
            log.debug("读取 Windows 系统状态跳过：%s", exc)

    try:
        import psutil  # type: ignore

        # 非阻塞采样：首次热身不阻塞请求线程，后续直接返回上一周期真实 CPU 占比
        val = psutil.cpu_percent(interval=None)
        if not _CPU_PRIMED:
            _CPU_PRIMED = True
            info["cpu_percent"] = int(round(val)) if val > 0 else 0
        else:
            info["cpu_percent"] = int(round(val))
    except ImportError:
        log.debug("未安装 psutil，跳过 CPU 占比采集")
    except Exception as exc:
        log.debug("psutil 采集 CPU 跳过：%s", exc)

    with _SYSINFO_CACHE_LOCK:
        _SYSINFO_CACHE = (now_mono, pref, dict(info))
    return info


def capture_screen_preview(max_width: int = 960, quality: int = 68) -> dict:
    """抓取主屏幕低清缩略图（JPEG base64），仅用于手机端远看桌面进度。"""
    try:
        from PIL import Image, ImageGrab
    except ImportError as exc:
        raise RuntimeError("电脑端未安装 Pillow，无法抓取屏幕预览") from exc

    try:
        img = ImageGrab.grab()
    except OSError as exc:
        raise RuntimeError("电脑当前可能处于锁屏或熄屏状态，暂时无法抓取画面") from exc

    try:
        if img.mode != "RGB":
            img = img.convert("RGB")
        w, h = img.size
        mw = max(320, min(1440, int(max_width)))
        if w > mw:
            nh = max(1, int(round(h * (mw / w))))
            img = img.resize((mw, nh), Image.Resampling.BILINEAR)
            w, h = img.size
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=max(40, min(85, int(quality))), optimize=False)
        raw = buf.getvalue()
    finally:
        img.close()

    return {
        "image_b64": base64.b64encode(raw).decode("ascii"),
        "mime": "image/jpeg",
        "width": w,
        "height": h,
        "bytes": len(raw),
        "ts": int(time.time()),
    }
