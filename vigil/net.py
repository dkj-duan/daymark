"""出网代理的唯一真源：让「后开的代理」在同一个进程里立刻生效。

**为什么要有这个模块（2026-10-17 真实反馈：「刚开始打开电脑没开代理，
后续开了代理，这软件不走代理网络了，必须关掉重开」）**：

`urllib.request` 的全局 opener（`urlopen` 内部用的那个）只在**第一次发请求**
时构造一次默认 `OpenerDirector`，而 `ProxyHandler.__init__` 会把
`getproxies()` 的结果**拷进自己实例**（`self.proxies = proxies`）——也就是说
「有没有代理、代理地址是多少」这个快照，被冻在第一次出网那一刻：

    开机（无代理）→ 应用启动 → 第一次出网 → 缓存「无代理」
    → 用户打开 Clash（注册表 ProxyEnable=1, 127.0.0.1:7890）
    → 应用再出网，仍然直连 → 撞墙/超时 → 用户以为「必须重启软件」

`getproxies()` 本身**每次调用都重读注册表**（stdlib `getproxies_registry`
不做缓存，实测过），所以不需要任何注册表变动通知，只要在出网前拿它和上次的
快照比一下、变了就重建 opener 即可。成本是每请求一次本地注册表读（微秒级，
对比一次 HTTP 超时的秒级完全可以忽略）。

**作用范围**：本模块只动 `urllib.request` 的全局 opener——全仓出网（报告 /
热榜 / 更新 / 模型下载 / 通知 / ip_tools）都走 `urlopen`，因此一处生效。
`socket` 直连、`api/ip_tools.py` 的 `_DIRECT_OPENER`（显式 `ProxyHandler({})`，
用来测国内直连出口）都不受影响，这正是它们要的语义。

**降级**：读不到注册表（权限/非 Windows）时不改 opener，交给 urllib 自己的
回落（环境变量 / 直连）；只写日志，不抛给调用方——出网失败该由调用点自己报。
"""
from __future__ import annotations

import fnmatch
import ipaddress
import logging
import os
import sys
import threading
import urllib.parse
import urllib.request
from urllib.parse import urlsplit

log = logging.getLogger("vigil.net")

# 应用是多线程出网的（报告 / 热榜 / 更新 / 模型下载可能同时在跑），
# install_opener 内部是「先赋 _opener 再赋 opener」两次赋值——并发下会有人
# 读到半更新的 opener；锁住它，顺带让 install() 首次接管也是原子的。
_lock = threading.RLock()

# 不用 {} 当「上次仍是空的」哨兵：空 dict 与「读不到」必须区分开，
# 否则第一次探测失败后会永远停在直连、再也不重读。
_UNKNOWN = object()
_seen = _UNKNOWN     # 上次生效的代理表；_UNKNOWN = 还没装过 / 上次读失败

_orig_urlopen = urllib.request.urlopen
_installed = False


def current_proxies() -> dict | None:
    """当前的系统代理表（每次调用都重读注册表）；读不到时返回 None。

    返回 None 是给调用方「别改现状」的信号——把读失败误当成「没有代理」
    会把本来走代理的请求改成直连，比不刷新更糟。"""
    try:
        return urllib.request.getproxies()
    except Exception:  # noqa: BLE001 - 读注册表失败按「不知道」处理
        log.warning("读取系统代理失败，本次不刷新出网代理", exc_info=True)
        return None


def _bare_host(hostport: str) -> str:
    """剥掉 :port 与 [] 得到裸 host。

    不能简单 `split(":", 1)`：`::1` 会被切成 `:`，IPv6 判定就废了。
    括号形式 `[::1]:8686` 与「单个非数字冒号段」才是 host:port。"""
    text = (hostport or "").strip()
    if text.startswith("["):                     # [::1]:8686 / [::1]
        return text[1:].split("]", 1)[0].strip().lower()
    head, sep, tail = text.partition(":")
    if sep and tail.isdigit():                   # host:port
        return head.strip().lower()
    return text.lower()                          # 裸 IPv6 或普通主机名


def _is_local_host(host: str) -> bool:
    """本机地址：localhost / *.localhost / 回环 IP。

    单独写一份而不是只信 `proxy_bypass()`：Windows 的 `proxy_bypass_registry`
    走的是 `ProxyOverride` 的 fnmatch 列表，只在用户配了覆盖项时才生效；
    注册表里没配覆盖项（Clash 之类通常配了，但不保证）时 `127.0.0.1`
    会被丢给代理——本应用的局域网共享和自更新回环就断在那儿了。"""
    if not host:
        return True
    host = _bare_host(host)
    if not host:
        return True
    if host == "localhost" or host.endswith(".localhost"):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _windows_override_bypass(host: str) -> bool | None:
    """无 DNS 阻断的 Windows ProxyOverride 匹配（避开 stdlib proxy_bypass_registry
    在含 127.*/192.168.* 时对域名调 socket.gethostbyname() 卡死 5~16s 的坑）。

    返回 True/False；非 Windows 或读注册表失败返回 None 交给调用方兜底。"""
    if sys.platform != "win32":
        return None
    try:
        import winreg
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Internet Settings",
        ) as k:
            raw_override, _ = winreg.QueryValueEx(k, "ProxyOverride")
    except OSError:
        return None
    raw_override = str(raw_override or "").strip()
    if not raw_override:
        return False
    bare = _bare_host(host)
    if not bare:
        return True
    is_ip = False
    try:
        ipaddress.ip_address(bare)
        is_ip = True
    except ValueError:
        is_ip = False
    for entry in raw_override.split(";"):
        pat = entry.strip().lower()
        if not pat:
            continue
        if pat == "<local>":
            if "." not in bare and ":" not in bare:
                return True
            continue
        # 仅当目标本身是 IP 字面量时才拿 IP 规则匹配；域名绝不做阻塞 DNS 解析
        if not is_ip and pat.replace(".", "").replace("*", "").isdigit():
            continue
        if bare == pat or fnmatch.fnmatchcase(bare, pat):
            return True
    return False


def _env_no_proxy_bypass(host: str) -> bool:
    no_proxy = os.environ.get("no_proxy") or os.environ.get("NO_PROXY") or ""
    if not no_proxy:
        return False
    bare = _bare_host(host)
    for item in no_proxy.split(","):
        pat = item.strip().lower()
        if not pat:
            continue
        if pat == "*":
            return True
        norm = pat.lstrip(".")
        if bare == norm or bare.endswith("." + norm):
            return True
    return False


def proxy_bypass(host: str) -> bool:
    """该主机是否应绕过代理（本机 / no_proxy / Windows ProxyOverride 直连项）。

    只在确有代理时才有意义，所以调用方先看代理表：没代理就没这回事。
    Windows 下优先走无 DNS 匹配的 `_windows_override_bypass`，防止
    `urllib.request.proxy_bypass_registry` 调 `socket.gethostbyname` 造成数秒卡顿。"""
    if _is_local_host(host):
        return True
    if not host:
        return False
    if _env_no_proxy_bypass(host):
        return True
    win_hit = _windows_override_bypass(host)
    if win_hit is not None:
        return win_hit
    try:
        return bool(urllib.request.proxy_bypass(host))
    except Exception:  # noqa: BLE001 - 判定失败按「不绕过」，与装饰器口径一致
        log.debug("proxy_bypass(%s) 判定失败", host, exc_info=True)
        return False


def _host_of(req) -> str:
    if isinstance(req, urllib.request.Request):
        if req.host:
            return req.host
        return urlsplit(req.full_url).hostname or ""
    return urlsplit(str(req)).hostname or ""


def refresh() -> bool:
    """系统代理变了就重装全局 opener；返回是否真的重装了。

    `getproxies()` 每次重读注册表，所以关掉代理、换节点端口、改 ProxyOverride
    都能在同一个进程里立刻生效——不需要用户重启应用。"""
    global _seen
    cur = current_proxies()
    if cur is None:              # 读不到：保持现状，别把代理请求改成直连
        return False
    if cur == _seen:
        return False
    with _lock:
        if cur == _seen:         # 别的线程已经刷过了
            return False
        urllib.request.install_opener(urllib.request.build_opener(
            _BypassHandler(), _VigilProxyHandler(cur)))
        _seen = dict(cur)
    if cur:
        shown = cur.get("https") or cur.get("http") or next(iter(cur.values()))
        log.info("出网代理已更新：%s（共 %d 项）", shown, len(cur))
    else:
        log.info("出网代理已关闭：改为直连")
    return True


def _make_opener(req, timeout=None):
    """出网装饰器：换过代理就重建 opener，再交给真正的 urlopen。

    用装饰器而不是在第 25 个调用点各写一遍——出网代理是**全局**语义，
    复制到各域必然漂移（ip_tools 那种要显式绕过的，自己传 opener 即可）。"""
    refresh()
    if timeout is None:
        return _orig_urlopen(req)
    return _orig_urlopen(req, timeout=timeout)


def install() -> None:
    """装上「每请求刷新代理」；重复调用无副作用。

    `urlopen` 是模块级函数、被 `urllib.request.urlopen(...)` 这种写法到处调，
    所以只能替换这个属性（不是某个类的方法）——`_make_opener` 持有的
    `_orig_urlopen` 是替换前抓的真身，不会自递归。"""
    global _installed
    with _lock:
        if _installed:
            return
        _orig_urlopen = urllib.request.urlopen
        refresh()                              # 启动即按当前设置装一次
        urllib.request.urlopen = _make_opener
        _installed = True


class _BypassHandler(urllib.request.BaseHandler):
    """按本机 / `ProxyOverride` 让请求绕过代理。

    普通 `ProxyHandler` 判 bypass 的方式是**直接返回 None**（放行给下一个
    处理器），但那是它**自己**在链上的位置才能这么干；一旦它已经改过
    `req.host`/`req.selector`，后续处理器就没机会撤回了。所以换一种做法：
    本处理器排在 `ProxyHandler` **之前**（同档 100 + 先入先出），把命中
    bypass 的请求**按直连重新装填一次** `set_proxy(原 host, 原 scheme)`——
    `set_proxy` 会把 selector 还原成相对路径、host 还原成目标主机、
    HTTPS 的 `_tunnel_host` 清空，等于「这条请求没有代理」。

    不这么写会踩两个坑（2026-10-17 实测）：① 直接 `set_proxy(None, None)`
    把 host 置空 → `AbstractHTTPHandler.do_open` 抛 `URLError('no host given')`，
    本机请求全炸；② 什么都不做 → `ProxyOverride` 里的 `localhost`/`127.*`
    被丢给代理，局域网共享与自更新回环断掉。
    """

    handler_order = 100     # 与 ProxyHandler 同档，靠前即可

    def http_request(self, req):
        return self._relay_direct(req)

    def https_request(self, req):
        return self._relay_direct(req)

    @staticmethod
    def _relay_direct(req):
        if _seen is _UNKNOWN or not _seen:
            return req              # 没代理：绕不绕都无差别，别白算
        host = _host_of(req)
        if not host or not proxy_bypass(host):
            return req
        # set_proxy(host, scheme)：selector 还原成相对路径、host 换成目标主机，
        # 于是下一个 ProxyHandler 收到时已是「正常直连请求」，不会再套代理
        req.set_proxy(host, req.type)
        req._tunnel_host = None
        return req


class _VigilProxyHandler(urllib.request.ProxyHandler):
    """ProxyHandler，但「该不该绕过」用本项目口径判定。

    stdlib 的 `proxy_open` 自己也做了一次 bypass 检查，用的是 stdlib 的
    `proxy_bypass()`——Windows 上只认注册表 ProxyOverride。用户没配
    `127.*`（默认空就是没配）时，`_BypassHandler` 刚把本机请求还原成直连，
    ProxyHandler 又按「不绕过」把死代理套回去，本机请求照样连不上。
    2026-10-19 实测：系统代理指向已关闭的端口时，`http://127.0.0.1:PORT/`
    直接被丢给死代理（WinError 10061），局域网共享/自更新回环全断。

    所以这里覆写 proxy_open，让绕过判定统一走模块级的 `proxy_bypass()`
    （先认本机地址，再问 ProxyOverride/no_proxy）。"""

    def proxy_open(self, req, proxy, type):
        import base64
        orig_type = req.type
        proxy_type, user, password, hostport = urllib.request._parse_proxy(proxy)
        if proxy_type is None:
            proxy_type = orig_type
        if proxy_bypass(_host_of(req)):
            return None
        if user and password:
            user_pass = f"{urllib.parse.unquote(user)}:{urllib.parse.unquote(password)}"
            creds = base64.b64encode(user_pass.encode("ascii")).strip()
            req.add_header("Proxy-authorization", "Basic " + creds.decode("ascii"))
        hostport = urllib.parse.unquote(hostport)
        req.set_proxy(hostport, proxy_type)
        if orig_type == proxy_type or orig_type == "https":
            return None
        return self.parent.open(req, timeout=req.timeout)
