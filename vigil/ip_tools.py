"""IP 工具：内网 / 公网归属 / 站点延迟 / DNS 出口探测。

全部只读探测，纯标准库：
- 内网：UDP 试连 + hostname 解析并集（过滤回环）；
- 公网：ipwho.is（HTTPS 主源）+ ip-api.com（HTTP 备源），两源出口不同
  视为存在代理/分流，第二条按「代理出口」呈现；
- 延迟：固定站点表并发 TCP connect 443 计时（3s 超时）；
- DNS 出口：手搓 DNS TXT 查询 ``o-o.myaddr.l.google.com`` 到几个公共 DNS——
  「不同 DNS 看到不同出口」即存在分流（参考各类 IP 检测站的 DNS out 语义）。
"""
from __future__ import annotations

import concurrent.futures
import json
import logging
import re
import socket
import struct
import threading
import time
import urllib.request

log = logging.getLogger("vigil.ip")

UA = "Daymark/1.0 (local-first ip tool)"
TIMEOUT_S = 6.0
LATENCY_TIMEOUT_S = 3.0
LOCAL_NAME_WAIT_S = 0.2
_LOCAL_NAME_RESOLVE_LOCK = threading.Lock()
_RACE_BUDGET_S = TIMEOUT_S + 1       # 单类别（国内/国外）双源竞速预算
_PUB_SRC_BUDGET = _RACE_BUDGET_S + 1  # 双类别合计预算（比竞速宽，竞速必先返回）
INFO_BUDGET_S = _PUB_SRC_BUDGET + 2   # /api/ip/info 整屏预算：到点返回已有部分

# (显示名, 类别, 探测域名)
LATENCY_TARGETS = [
    ("百度", "境内", "www.baidu.com"),
    ("网易云", "境内", "music.163.com"),
    ("GitHub", "境外", "github.com"),
    ("Google", "境外", "www.google.com"),
    ("阿里云", "境内", "www.aliyun.com"),
    ("腾讯云", "境内", "www.qq.com"),
    ("Youtube", "境外", "www.youtube.com"),
    ("亚马逊", "境外", "www.amazon.com"),
]

DNS_PROBES = [
    ("1.1.1.1", "Cloudflare DNS"),
    ("8.8.8.8", "Google DNS"),
    ("223.5.5.5", "阿里 DNS"),
    ("119.29.29.29", "腾讯 DNS"),
]
_DNS_TXT_NAME = "o-o.myaddr.l.google.com"
_IPV4_RE = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")


# 探测请求的路径语义（别混）：
# - 国内出口＝直连出口，必须绕过系统代理测（urllib 会从注册表读代理；
#   2026-10 实测 127.0.0.1:7890 的分流代理下 myip 16s / 3322 5s，直连 0.3s/0.1s）；
# - 国外出口＝实际走代理出去的路径，显式走系统代理——这正是分流检测的意义
#   （国内直连 + 境外代理两 IP 不同＝分流）；没配代理的机器两者行为一致。
_DIRECT_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _fetch_json(url: str, timeout: float = TIMEOUT_S,
                via_proxy: bool = False) -> dict:
    opener = urllib.request.urlopen if via_proxy else _DIRECT_OPENER.open
    req = urllib.request.Request(url, headers={"User-Agent": UA,
                                               "Accept": "application/json"})
    with opener(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", "replace"))


def _fetch_text(url: str, timeout: float = TIMEOUT_S,
                via_proxy: bool = False) -> str:
    opener = urllib.request.urlopen if via_proxy else _DIRECT_OPENER.open
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with opener(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", "replace").strip()


# ------------------------------- 内网 -------------------------------

def local_ips() -> list[dict]:
    """本机内网 IPv4：UDP 试连得到的主网卡地址优先，hostname 解析并集补充。"""
    seen: dict = {}

    def _add(ip: str, via: str):
        if ip and not ip.startswith("127.") and ip not in seen:
            seen[ip] = via

    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect(("223.5.5.5", 443))     # 不发包，只让内核选源地址
            _add(s.getsockname()[0], "主网卡")
        finally:
            s.close()
    except OSError:
        pass
    resolved: list = []
    finished = threading.Event()

    def _resolve_hostname():
        try:
            resolved.extend(socket.getaddrinfo(
                socket.gethostname(), None, socket.AF_INET, socket.SOCK_STREAM))
        except OSError as e:
            log.debug("本机名地址补充失败：%s", e)
        finally:
            finished.set()

    if _LOCAL_NAME_RESOLVE_LOCK.acquire(blocking=False):
        def _resolve_once():
            try:
                _resolve_hostname()
            finally:
                _LOCAL_NAME_RESOLVE_LOCK.release()

        try:
            threading.Thread(
                target=_resolve_once, name="ip-local-resolve", daemon=True,
            ).start()
        except RuntimeError as e:
            _LOCAL_NAME_RESOLVE_LOCK.release()
            log.warning("启动本机名解析线程失败：%s", e)
        else:
            if finished.wait(LOCAL_NAME_WAIT_S):
                for info in resolved:
                    _add(info[4][0], "本机名")
            else:
                # getaddrinfo 不支持可靠超时；守护线程避免卡住首屏。
                log.debug("本机名解析超过 %.1fs，先返回已发现的网卡地址",
                          LOCAL_NAME_WAIT_S)
    else:
        log.debug("本机名解析仍在进行，先返回已发现的网卡地址")
    return [{"ip": ip, "via": via} for ip, via in seen.items()]


# ------------------------------- 公网 -------------------------------

def _from_ipwho() -> dict:
    d = _fetch_json("https://ipwho.is/", via_proxy=True)
    if d.get("success") is False:
        raise ValueError(d.get("message") or "ipwho.is 查询失败")
    conn = d.get("connection") or {}
    return {
        "ip": d.get("ip") or "", "country": d.get("country") or "",
        "region": d.get("region") or "", "city": d.get("city") or "",
        "lat": d.get("latitude"), "lon": d.get("longitude"),
        "isp": conn.get("isp") or "", "org": conn.get("org") or "",
        "asn": conn.get("asn") or 0,
    }


def _from_ipapi() -> dict:
    fields = "status,message,country,regionName,city,lat,lon,isp,org,as,query"
    d = _fetch_json(f"http://ip-api.com/json/?lang=zh-CN&fields={fields}",
                    via_proxy=True)
    if d.get("status") != "success":
        raise ValueError(d.get("message") or "ip-api 查询失败")
    return {
        "ip": d.get("query") or "", "country": d.get("country") or "",
        "region": d.get("regionName") or "", "city": d.get("city") or "",
        "lat": d.get("lat"), "lon": d.get("lon"),
        "isp": d.get("isp") or "", "org": d.get("org") or "",
        "asn": (d.get("as") or "").split(" ")[0].replace("AS", ""),
    }


def _from_domestic() -> dict:
    """国内出口：myip.ipip.net（含归属）与 ip.3322.net（纯 IP）**并行竞速**。

    串行回落的坑（2026-10 实测）：慢线路上 myip.ipip.net 单次要 16s，
    「主源超时才轮备源」在整屏预算内永远等不到 → 页面报「不可用」。
    竞速后总耗时=最快可用源；快线路上归属源先回，归属照样有。
    """
    return _race_sources([_dom_ipip, _dom_3322])


def domestic_info() -> dict:
    """读取境内直连出口，供分块加载的 API 使用。"""
    return _from_domestic()


def _dom_ipip() -> dict:
    txt = _fetch_text("https://myip.ipip.net/", timeout=5)
    m = re.search(r"当前 IP：\s*((?:\d{1,3}\.){3}\d{1,3})", txt)
    if not m:
        raise ValueError("myip.ipip.net 响应格式异常")
    pm = re.search(r"来自于：\s*(.+)", txt)
    return {"ip": m.group(1), "place": (pm.group(1).strip() if pm else "")}


def _dom_3322() -> dict:
    txt = _fetch_text("http://ip.3322.net/", timeout=5)
    m = _IPV4_RE.search(txt)
    if not m:
        raise ValueError("ip.3322.net 响应格式异常")
    return {"ip": m.group(0), "place": ""}


def _race_sources(fns, budget: float = _RACE_BUDGET_S, grace: float = 1.0):
    """并行竞速取结果：fns 顺序即偏好序，先成功先出，慢源不拖累。

    - 第一个成功结果出现后，再给偏好序更靠前的源 grace 秒补胜机会
      （快线路上归属更全的主源几乎都在 grace 内到，直接升级）；
    - 最偏好源成功即刻返回；预算耗尽取已有的最好结果；
    - 全部失败抛最快失败的异常；残留线程不 join（同 probe_latency 口径）。
    """
    import concurrent.futures
    pool = concurrent.futures.ThreadPoolExecutor(max_workers=len(fns))
    try:
        futs = [pool.submit(f) for f in fns]
        pending = set(futs)
        best = None            # (偏好序下标, 值)
        first_at: float | None = None
        err: Exception | None = None
        deadline = time.time() + budget
        while pending:
            limit = deadline if first_at is None else min(deadline, first_at + grace)
            finished, pending = concurrent.futures.wait(
                pending, timeout=max(0.05, limit - time.time()),
                return_when=concurrent.futures.FIRST_COMPLETED)
            if not finished:
                break                       # 预算/补胜窗口耗尽
            now = time.time()
            for f in sorted(finished, key=futs.index):
                idx = futs.index(f)
                try:
                    v = f.result()
                except Exception as e:   # noqa: BLE001
                    err = err or e
                    continue
                if not v:
                    err = err or ValueError("查询无结果")
                    continue
                if first_at is None:
                    first_at = now
                if best is None or idx < best[0]:
                    best = (idx, v)
            if best is not None and (best[0] == 0 or now >= first_at + grace):
                break
        if best is not None:
            return best[1]
        raise err or TimeoutError("探测超时")
    finally:
        pool.shutdown(wait=False, cancel_futures=True)


def _from_foreign() -> dict:
    """国外出口：ipwho.is（含 ISP/ASN/经纬）与 ip-api **并行竞速**，先成功先用。

    两源字段相当；串行回落的坑同国内：慢线路 ipwho.is 要 17s，
    0.9s 就回的 ip-api 会被拖到 20s+（2026-10 实测），竞速后=最快可用源。
    """
    return _race_sources([_from_ipwho, _from_ipapi])


def foreign_info() -> dict:
    """读取境外代理出口，供分块加载的 API 使用。"""
    return _from_foreign()


def public_info() -> dict:
    """国内 / 国外双出口：分流网络下两源可能看到不同 IP。

    返回 {success, domestic, foreign, dual}：
    - domestic {ip, place}（境内源）、foreign {ip,country,region,city,isp,asn,…}（境外源）；
    - dual = 两侧都有且 IP 不同（国内直连 + 国外代理的分流形态）。
    两源各自独立降级——任一源超时/异常只当该源不可用，绝不整体抛错。
    """
    import concurrent.futures
    pool = concurrent.futures.ThreadPoolExecutor(max_workers=2)
    try:
        f_dom = pool.submit(_from_domestic)
        f_for = pool.submit(_from_foreign)
        # 两源共享一份预算（同时启动，逐个收只用剩余时间，不串行累加）
        deadline = time.time() + _PUB_SRC_BUDGET
        try:
            dom = f_dom.result(timeout=max(0.1, deadline - time.time()))
        except Exception as e:   # noqa: BLE001
            log.debug("国内出口获取失败：%s", e)
            dom = None
        try:
            forx = f_for.result(timeout=max(0.1, deadline - time.time()))
        except Exception as e:   # noqa: BLE001
            log.debug("国外出口获取失败：%s", e)
            forx = None
    finally:
        # 不 join：getaddrinfo 卡住不受 urlopen timeout 管，join 会把请求拖到 20s+
        pool.shutdown(wait=False, cancel_futures=True)
    if not dom and not forx:
        return {"success": False,
                "error": "公网出口查询失败（境内与境外源均不可用），稍后重试"}
    dual = bool(dom and forx and dom["ip"] != forx["ip"])
    return {"success": True, "domestic": dom, "foreign": forx, "dual": dual}


# ------------------------------- 延迟 -------------------------------

# 站点探测超时：被墙域名境内基本必超时，用短探针省 1.5s（否则整体总被拖满）
_FAST_FAIL_HOSTS = {"www.google.com", "www.youtube.com"}


def _tcp_latency(host: str) -> int | None:
    timeout = 1.5 if host in _FAST_FAIL_HOSTS else LATENCY_TIMEOUT_S
    t0 = time.perf_counter()
    try:
        with socket.create_connection((host, 443), timeout=timeout):
            return int((time.perf_counter() - t0) * 1000)
    except OSError:
        return None


def probe_latency() -> list[dict]:
    """并发 TCP 握手计时；超时/不可达 ms 为 None（页面显示超时）。

    逐 future 收结果（单个最多等 LATENCY_TIMEOUT_S+1s），慢域名的
    getaddrinfo 卡住也不拖累整体；残留线程随池退出，不 join。
    """
    pool = concurrent.futures.ThreadPoolExecutor(max_workers=8)
    futs = [pool.submit(_tcp_latency, h)
            for _n, _c, h in LATENCY_TARGETS]
    # 一轮 wait 统一收割（2.8s 封顶）：多个卡在 getaddrinfo 的被墙域名
    # 若逐个 f.result() 会串行各等一轮超时，总时长被累加拖垮
    done, _pending = concurrent.futures.wait(futs, timeout=2.8)
    ms: list = []
    for f in futs:
        if f in done:
            try:
                ms.append(f.result())
            except Exception:   # noqa: BLE001 - 线程内异常按超时展示
                ms.append(None)
        else:
            ms.append(None)
    pool.shutdown(wait=False)
    return [{"name": n, "cat": c, "host": h, "ms": ms[i]}
            for i, (n, c, h) in enumerate(LATENCY_TARGETS)]


# ------------------------------- DNS 出口 -------------------------------

def _read_name(buf: bytes, off: int) -> tuple[str, int]:
    """解 DNS 名（支持 0xC0 指针）；返回 (名字, 新 offset)。"""
    parts = []
    jumped = False
    end = off
    while True:
        if off >= len(buf):
            break
        ln = buf[off]
        if ln == 0:
            off += 1
            break
        if ln & 0xC0 == 0xC0:
            ptr = ((ln & 0x3F) << 8) | buf[off + 1]
            if not jumped:
                end = off + 2
                jumped = True
            off = ptr
            continue
        off += 1
        parts.append(buf[off:off + ln].decode("ascii", "replace"))
        off += ln
        if not jumped:
            end = off
    return ".".join(parts), (end if jumped else off)


def _dns_txt(server: str, name: str, timeout: float = 2.5) -> str:
    """向指定 DNS 发一条 TXT 查询，返回拼接的 TXT 文本（失败返回 ''）。"""
    tid = int.from_bytes(b"\x12\x34", "big")  # 单查询固定 id，够用
    qname = b"".join(bytes([len(p)]) + p.encode("ascii")
                     for p in name.split(".")) + b"\x00"
    packet = struct.pack(">HHHHHH", tid, 0x0100, 1, 0, 0, 0) \
        + qname + struct.pack(">HH", 16, 1)     # QTYPE=TXT(16)
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.settimeout(timeout)
        sock.sendto(packet, (server, 53))
        buf, _ = sock.recvfrom(512)
    except OSError:
        return ""
    finally:
        sock.close()
    try:
        _tid, flags, qd, an, _ns, _ar = struct.unpack(">HHHHHH", buf[:12])
        if not (flags & 0x8000) or an == 0:     # 无响应/无答案
            return ""
        off = 12
        for _ in range(qd):                      # 跳过 question
            _n, off = _read_name(buf, off)
            off += 4
        texts = []
        for _ in range(an):
            _n, off = _read_name(buf, off)
            rtype, _cls, _ttl, rdlen = struct.unpack(">HHIH", buf[off:off + 10])
            off += 10
            rdata = buf[off:off + rdlen]
            off += rdlen
            if rtype == 16:                      # TXT
                i = 0
                while i < len(rdata):
                    ln = rdata[i]
                    texts.append(rdata[i + 1:i + 1 + ln].decode("utf-8", "replace"))
                    i += 1 + ln
        return " ".join(texts)
    except Exception:   # noqa: BLE001 - 报文解析失败按无结果处理
        log.debug("DNS TXT 解析失败 %s", server, exc_info=True)
        return ""


def dns_out() -> list[dict]:
    """公共 DNS 看到的「你的出口」：不同 DNS 返回不同 IP = 存在分流。"""
    out: list = [None] * len(DNS_PROBES)

    def _one(i: int, server: str):
        txt = _dns_txt(server, _DNS_TXT_NAME)
        m = _IPV4_RE.search(txt)
        out[i] = m.group(0) if m else ""

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        futs = [pool.submit(_one, i, s)
                for i, (s, _l) in enumerate(DNS_PROBES)]
        concurrent.futures.wait(futs)
    return [{"server": s, "label": lab, "ip": out[i] or ""}
            for i, (s, lab) in enumerate(DNS_PROBES)]


# ------------------------------- 汇总 -------------------------------

def info_report() -> dict:
    """IP 信息一屏：内网 + 双出口 + DNS 出口（三块并行、互不拖累）。

    任何一块失败/超时只降级自己那块（public 带 error、dns 空表），绝不整体
    抛错——探测页不因一个源挂掉就整页空白（内网是本地探测，必然有结果）。
    超时口径同 probe_latency：到点就返回，残留线程不 join（urlopen 的 timeout
    管不住 getaddrinfo，境外源域名被黑洞时解析能卡 20s+，join 会把整请求拖死）。
    """
    import concurrent.futures
    t0 = time.time()
    deadline = t0 + INFO_BUDGET_S
    local: list = []
    try:
        local = local_ips()
    except Exception as e:   # noqa: BLE001
        log.debug("内网地址探测失败：%s", e)
    pub: dict = {"success": False, "error": "公网出口探测超时，稍后重试"}
    dns: list = []
    pool = concurrent.futures.ThreadPoolExecutor(max_workers=2)
    try:
        f_pub = pool.submit(public_info)
        f_dns = pool.submit(dns_out)
        try:
            pub = f_pub.result(timeout=max(0.1, deadline - time.time()))
        except concurrent.futures.TimeoutError:
            pass                        # 保留「探测超时」占位，回填交给人点重试
        except Exception as e:   # noqa: BLE001
            log.debug("公网出口探测失败：%s", e)
            pub = {"success": False, "error": f"公网出口探测失败：{e}"}
        try:
            dns = f_dns.result(timeout=max(0.1, deadline - time.time()))
        except Exception as e:   # noqa: BLE001
            log.debug("DNS 出口探测失败：%s", e)
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    return {
        "ok": True,
        "local": local,
        "public": pub,
        "dns": dns,
        "elapsed_ms": int((time.time() - t0) * 1000),
    }
