"""应用自更新：多通道感知 → 双源清单拉取 → 断点续传/校验/缓存复用 → 静默或向导升级。

流程（对标主流桌面软件）：
1. 识别当前运行形态（精简包 slim / 轻量包 lite / 完整包 full / 源码运行 source），
   自动匹配对应通道清单（update-slim.json / update-lite.json / update.json），
   支持用户在设置中切换通道；
2. 拉取更新清单时按 Gitee Raw → GitHub Raw → Gitee API → GitHub API 顺序回退；
3. 下载安装包支持多源回退、HTTP Range 断点续传、实时网速/ETA 回调、随时取消、
   已校验本地缓存复用与强制 sha256 校验；
4. 下载完成后支持一键「重启并更新」（Inno Setup /SILENT 极简进度条静默覆盖升级，
   安装完毕自动拉起新版），并保留「打开完整安装向导」作为兜底。

update*.json 格式：
{
  "version": "2.4.5",
  "channel": "slim",                              // 可选：slim / lite / full
  "notes": "修复xxx，新增yyy",
  "url": "https://gitee.com/.../DaymarkSetup-slim-2.4.5.exe",
  "fallback_urls": ["https://github.com/.../DaymarkSetup-slim-2.4.5.exe"],
  "size": 148000000,                              // 可选：安装包字节数
  "published_at": "2026-12-25",                   // 可选：发布日期
  "sha256": "..."                                 // 生产环境必须提供用于校验
}
"""
from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import re
import sys
import tempfile
import time
import urllib.error
import urllib.request

log = logging.getLogger("vigil.updater")

GITEE_REPO = "duan_kangjia/vigil"
GITHUB_REPO = "dkj-duan/daymark"

MANIFEST_URL = f"https://gitee.com/{GITEE_REPO}/raw/master/update.json"
MANIFEST_FALLBACK_URL = f"https://gitee.com/api/v5/repos/{GITEE_REPO}/contents/update.json"

CHANNELS = ("slim", "lite", "full")
CHANNEL_FILES = {
    "full": "update.json",
    "lite": "update-lite.json",
    "slim": "update-slim.json",
}
PACK_MODE_LABELS = {
    "slim": "精简版",
    "lite": "轻量版",
    "full": "完整版",
    "source": "源码运行",
}


class DownloadCancelled(RuntimeError):
    """用户主动取消下载时抛出，不视为异常失败。"""


def current_version() -> str:
    from . import __version__
    return __version__


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def detect_pack_mode() -> str:
    """探测当前运行包的档位：slim / lite / full / source。"""
    if not is_frozen():
        return "source"
    exe_dir = os.path.dirname(os.path.abspath(sys.argv[0]))
    meipass = getattr(sys, "_MEIPASS", exe_dir)
    for root in (meipass, exe_dir, os.path.join(exe_dir, "_internal")):
        marker = os.path.join(root, "pack_mode.txt")
        if os.path.isfile(marker):
            try:
                val = open(marker, encoding="utf-8").read().strip().lower()
                if val in CHANNELS:
                    return val
            except OSError as e:
                log.debug("读取 pack_mode.txt 失败：%s", e)
    # 兼容未携带 pack_mode.txt 的旧安装包：按随包模型文件推断
    search_dirs = [meipass, exe_dir, os.path.join(exe_dir, "_internal")]
    has_file = lambda name: any(os.path.isfile(os.path.join(d, name)) for d in search_dirs)
    if has_file("colorize.onnx") or has_file("gfpgan_v1.4.onnx"):
        return "full"
    if has_file("lama_fp32.onnx"):
        return "lite"
    return "slim"


def effective_channel(configured: str = "auto") -> str:
    """解析实际使用的更新通道：用户显式指定优先，否则跟随当前包档位（源码默认 slim）。"""
    c = str(configured or "auto").strip().lower()
    if c in CHANNELS:
        return c
    mode = detect_pack_mode()
    return mode if mode in CHANNELS else "slim"


STABLE_BRANCH = "master"
BETA_BRANCH = "dev"


def is_prerelease(v: str) -> bool:
    """判断版本号是否为预发布版本（含 -alpha / -beta / -rc 等）。"""
    s = (v or "").strip().lstrip("vV")
    return "-" in s and bool(s.split("-", 1)[1].strip())


def manifest_urls_for_channel(channel: str = "full", *, branch: str = STABLE_BRANCH) -> list[str]:
    """返回某通道在指定分支的多源清单候选地址（Gitee Raw → GitHub Raw → Gitee API → GitHub API）。"""
    ch = str(channel or "full").strip().lower()
    br = str(branch or STABLE_BRANCH).strip() or STABLE_BRANCH
    fname = CHANNEL_FILES.get(ch, "update.json")
    ref_qs = "" if br == STABLE_BRANCH else f"?ref={br}"
    return [
        f"https://gitee.com/{GITEE_REPO}/raw/{br}/{fname}",
        f"https://raw.githubusercontent.com/{GITHUB_REPO}/{br}/{fname}",
        f"https://gitee.com/api/v5/repos/{GITEE_REPO}/contents/{fname}{ref_qs}",
        f"https://api.github.com/repos/{GITHUB_REPO}/contents/{fname}{ref_qs}",
    ]


def release_page_url(version: str = "") -> str:
    tag = f"/tag/v{version.lstrip('v')}" if version else ""
    return f"https://gitee.com/{GITEE_REPO}/releases{tag}"


def _clean(v) -> str:
    """清单字段归一化：null/空白 → 空串（避免 str(None)='None' 触发假校验）。"""
    return "" if v is None else str(v).strip()


def _clean_urls(raw) -> list[str]:
    if not isinstance(raw, list):
        return []
    out: list[str] = []
    for item in raw:
        u = _clean(item)
        if u and u not in out:
            out.append(u)
    return out


def _clean_int(v) -> int:
    try:
        n = int(v)
        return n if n > 0 else 0
    except (TypeError, ValueError):
        return 0


def _ver_tuple(v: str) -> tuple:
    nums = [int(x) for x in re.findall(r"\d+", v)[:3]]
    while len(nums) < 3:
        nums.append(0)
    return tuple(nums)


_PRE_STAGE_RANK = {"alpha": 1, "beta": 2, "rc": 3}


def _ver_key(v: str) -> tuple:
    """SemVer 比较键：支持 x.y.z 与 x.y.z-(alpha|beta|rc).N，确保 2.6.0-beta.1 < 2.6.0。"""
    s = (v or "").strip().lstrip("vV")
    core, sep, pre = s.partition("-")
    major, minor, patch = _ver_tuple(core)
    if not sep or not pre:
        return (major, minor, patch, 1, 0, 0)
    m = re.match(r"([a-zA-Z]+)\.?(\d+)?", pre)
    if m:
        stage = _PRE_STAGE_RANK.get(m.group(1).lower(), 0)
        num = int(m.group(2)) if m.group(2) else 0
    else:
        stage, num = 0, 0
    return (major, minor, patch, 0, stage, num)


def _file_sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest().lower()


def _default_installer_dest(url: str) -> str:
    base = os.path.basename(url.split("?", 1)[0]) or "installer.exe"
    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", base)
    return os.path.join(tempfile.gettempdir(), "DaymarkSetup_" + safe)


def find_cached_installer(url: str, sha256: str) -> str:
    """检查临时目录中是否已有校验通过的同版本安装包，有则返回路径复用。"""
    if not url or not sha256:
        return ""
    dest = _default_installer_dest(url)
    if not os.path.isfile(dest):
        return ""
    try:
        if _file_sha256(dest) == sha256.lower():
            return dest
    except OSError as e:
        log.debug("校验缓存安装包失败：%s", e)
    return ""


def fetch_manifest(url: str = None, timeout: int = 10, *,
                   channel: str = None, branch: str = STABLE_BRANCH) -> dict:
    """拉取更新清单。支持自定义地址或按通道与分支多源自动回退。"""
    br = str(branch or STABLE_BRANCH).strip() or STABLE_BRANCH
    if url:
        candidates = [url]
        retries = 2
    elif channel:
        candidates = manifest_urls_for_channel(channel, branch=br)
        retries = 2
    else:
        candidates = [MANIFEST_URL, MANIFEST_FALLBACK_URL]
        retries = 3
    last_err = None
    for u in candidates:
        for _ in range(retries):
            try:
                req = urllib.request.Request(u, headers={"User-Agent": "Daymark-Updater"})
                with urllib.request.urlopen(req, timeout=timeout) as r:
                    raw = r.read(65536).decode("utf-8")
                data = json.loads(raw)
                # 兼容 Gitee/GitHub contents API 形态（content 为 base64 的清单内容）
                if isinstance(data, dict) and data.get("encoding") == "base64" and "content" in data:
                    data = json.loads(base64.b64decode(data["content"]).decode("utf-8"))
                primary_url = _clean(data.get("url"))
                fallbacks = [x for x in _clean_urls(data.get("fallback_urls")) if x != primary_url]
                ver = _clean(data.get("version"))
                return {
                    "version": ver,
                    "channel": _clean(data.get("channel")) or (channel or ""),
                    "notes": _clean(data.get("notes")),
                    "url": primary_url,
                    "fallback_urls": fallbacks,
                    "size": _clean_int(data.get("size")),
                    "published_at": _clean(data.get("published_at")),
                    "sha256": _clean(data.get("sha256")),
                    "is_prerelease": is_prerelease(ver),
                    "source_branch": br,
                }
            except Exception as e:
                last_err = e
                time.sleep(0.4)
    raise last_err or ValueError("更新清单拉取失败")


def check_update(url: str = None, *, channel: str = None,
                 include_prerelease: bool = False) -> dict:
    """检查更新。始终返回清单信息与当前环境元数据，has_update 标记是否需要升级。

    当 include_prerelease=True 时，同时拉取 master（正式版）与 dev（测试版）清单，
    按 SemVer 比较取版本更高的一方，支持 beta.1 → beta.2 → 正式版平滑升级。
    """
    current = current_version()
    pack_mode = detect_pack_mode()
    resolved_channel = effective_channel(channel) if (channel or not url) else ""
    if url:
        m = fetch_manifest(url)
    elif include_prerelease:
        m_stable = None
        m_beta = None
        last_err = None
        try:
            m_stable = fetch_manifest(channel=resolved_channel, branch=STABLE_BRANCH)
        except Exception as e:
            last_err = e
            log.debug("拉取正式分支更新清单失败（将继续尝试测试分支）：%s", e)
        try:
            m_beta = fetch_manifest(channel=resolved_channel, branch=BETA_BRANCH)
        except Exception as e:
            last_err = last_err or e
            log.debug("拉取测试分支更新清单失败：%s", e)
        if m_stable and m_beta:
            m = m_beta if _ver_key(m_beta["version"]) > _ver_key(m_stable["version"]) else m_stable
        elif m_stable:
            m = m_stable
        elif m_beta:
            m = m_beta
        else:
            raise last_err or ValueError("更新清单拉取失败")
    else:
        m = fetch_manifest(channel=resolved_channel, branch=STABLE_BRANCH)
    latest = m["version"]
    latest_is_pre = is_prerelease(latest)
    allow_version = bool(url or include_prerelease or is_prerelease(current) or not latest_is_pre)
    has = bool(latest) and bool(m["url"]) and allow_version and _ver_key(latest) > _ver_key(current)
    cached_path = find_cached_installer(m["url"], m["sha256"]) if has else ""
    return {
        "current": current,
        "latest": latest,
        "has_update": has,
        "is_prerelease": latest_is_pre,
        "include_prerelease": bool(include_prerelease),
        "source_branch": m.get("source_branch") or STABLE_BRANCH,
        "notes": m["notes"],
        "url": m["url"],
        "fallback_urls": m["fallback_urls"],
        "sha256": m["sha256"],
        "size": m["size"],
        "published_at": m["published_at"],
        "channel": m["channel"] or resolved_channel,
        "pack_mode": pack_mode,
        "is_frozen": is_frozen(),
        "cached_path": cached_path,
        "release_url": release_page_url(latest),
        "checked_at": int(time.time() * 1000),
    }


def _download_one_source(src_url: str, part_path: str, *,
                         progress_cb=None, cancel_event=None) -> None:
    """单源下载到 part_path：HTTP(S) 自动尝试 Range 断点续传，支持取消。"""
    is_http = src_url.lower().startswith(("http://", "https://"))
    existing = 0
    if is_http and os.path.isfile(part_path):
        try:
            existing = os.path.getsize(part_path)
        except OSError:
            existing = 0

    def _open_stream(offset: int):
        headers = {"User-Agent": "Daymark-Updater"}
        if is_http and offset > 0:
            headers["Range"] = f"bytes={offset}-"
        req = urllib.request.Request(src_url, headers=headers)
        return urllib.request.urlopen(req, timeout=30)

    try:
        resp = _open_stream(existing)
    except urllib.error.HTTPError as e:
        if e.code == 416 and existing > 0:
            # 远端文件变更或 .part 已超长：归零重下一次
            try:
                os.remove(part_path)
            except OSError:
                pass
            existing = 0
            resp = _open_stream(0)
        else:
            raise

    with resp:
        status = getattr(resp, "status", 200) or 200
        resumed = is_http and existing > 0 and status == 206
        mode = "ab" if resumed else "wb"
        done = existing if resumed else 0
        content_len = _clean_int(resp.headers.get("Content-Length"))
        total = (done + content_len) if (resumed and content_len) else content_len
        if progress_cb and done > 0:
            try:
                progress_cb(done, total)
            except Exception as e:
                log.debug("下载进度回调抛错（不中断下载）：%s", e)

        with open(part_path, mode) as f:
            while True:
                if cancel_event is not None and cancel_event.is_set():
                    raise DownloadCancelled("已暂停/取消下载")
                chunk = resp.read(256 * 1024)
                if not chunk:
                    break
                f.write(chunk)
                done += len(chunk)
                if progress_cb:
                    try:
                        progress_cb(done, total)
                    except Exception as e:
                        log.debug("下载进度回调抛错（不中断下载）：%s", e)


def download_installer(url: str, dest: str = None, sha256: str = "",
                       progress_cb=None, *, fallback_urls=None,
                       cancel_event=None, require_sha256: bool = False) -> str:
    """下载安装包到临时目录：支持本地缓存复用、多源回退、断点续传、取消与 sha256 校验。"""
    sha256 = str(sha256 or "").strip().lower()
    if require_sha256 and not sha256:
        raise ValueError("更新清单缺少 sha256 校验和，已拒绝下载")
    dest = dest or _default_installer_dest(url)
    parent = os.path.dirname(os.path.abspath(dest))
    if parent:
        os.makedirs(parent, exist_ok=True)

    # 已存在同路径且校验通过的安装包直接复用
    if sha256 and os.path.isfile(dest):
        try:
            if _file_sha256(dest) == sha256.lower():
                sz = os.path.getsize(dest)
                if progress_cb:
                    progress_cb(sz, sz)
                return dest
        except OSError as e:
            log.debug("检查已有安装包失败，重新下载：%s", e)

    sources = [url] + [u for u in (fallback_urls or []) if u and u != url]
    part_path = dest + ".part"
    last_err = None

    for idx, src in enumerate(sources):
        if cancel_event is not None and cancel_event.is_set():
            raise DownloadCancelled("已暂停/取消下载")
        try:
            _download_one_source(src, part_path, progress_cb=progress_cb,
                                 cancel_event=cancel_event)
            if sha256:
                actual = _file_sha256(part_path)
                if actual != sha256.lower():
                    try:
                        os.remove(part_path)
                    except OSError:
                        pass
                    raise ValueError("安装包校验失败（sha256 不匹配），已删除下载文件")
            os.replace(part_path, dest)
            return dest
        except DownloadCancelled:
            raise
        except Exception as e:
            last_err = e
            log.warning("安装包源 %d/%d 下载失败（%s）：%s", idx + 1, len(sources), src, e)
            # 切到下一源前若为校验失败已删 .part；网络中途失败则保留 .part 供续传
            if idx + 1 < len(sources) and isinstance(e, ValueError):
                continue

    if os.path.isfile(dest) and sha256:
        try:
            if _file_sha256(dest) != sha256.lower():
                os.remove(dest)
        except OSError:
            pass
    raise last_err or ValueError("安装包下载失败")


def _short_path(path: str) -> str:
    """Windows 8.3 短路径（纯 ASCII），供 cmd 批处理使用；取不到返回空串。"""
    if sys.platform != "win32":
        return ""
    import ctypes
    buf = ctypes.create_unicode_buffer(260)
    if not ctypes.windll.kernel32.GetShortPathNameW(path, buf, len(buf)):
        return ""
    return buf.value


def launch_install(installer_path: str, app_exe: str = None, *, silent: bool = False):
    """安排升级：写一个独立脚本，等本应用完全退出后拉起安装器。

    - silent=True：传入 Inno Setup 静默进度条参数（/SILENT /SUPPRESSMSGBOXES
      /NORESTART /CLOSEAPPLICATIONS /SP-），只展示极简安装进度，完成后安装器
      [Run] 段的 postinstall 自动重启新版应用；
    - silent=False：弹出完整安装向导，由用户手动逐步确认后重启。

    app_exe：当前应用 exe 的绝对路径（打包环境传 sys.argv[0]）；传 None
    （开发模式）则只延时，不等待应用退出。
    """
    import subprocess
    bat = installer_path + "_upgrade.bat"
    silent_args = " /SILENT /SUPPRESSMSGBOXES /NORESTART /CLOSEAPPLICATIONS /SP-" if silent else ""

    def _safe_bat_val(raw: str) -> str:
        s = str(raw or "")
        if any(ch in s for ch in ('"', "\r", "\n", "\x00")):
            raise ValueError("安装路径包含非法字符，已拒绝执行升级脚本")
        return s.replace("%", "%%")

    def build_lines(installer: str, exe: str) -> list:
        safe_installer = _safe_bat_val(installer)
        lines = ["@echo off"]
        if exe:
            # 等待应用完全退出（互斥体释放），每秒检查一次，最多约 20 次
            name = _safe_bat_val(os.path.basename(exe))
            lines += [
                "set N=0",
                ":wait",
                "ping -n 2 127.0.0.1 >nul",
                f'tasklist /FI "IMAGENAME eq {name}" 2>nul | find /I "{name}" >nul',
                "if errorlevel 1 goto :run",
                "set /a N=N+1",
                "if %N% LSS 20 goto :wait",
                ":run",
            ]
        else:
            lines.append("ping -n 3 127.0.0.1 >nul")
        lines.append('start "" "{installer}"{args}'.format(installer=safe_installer, args=silent_args))
        lines.append('del "%~f0"')
        return lines

    # cmd 批处理按 ANSI（中文系统即 GBK）解码；路径含 GBK 外字符时退回 8.3 短路径
    try:
        data = "\r\n".join(build_lines(installer_path, app_exe)).encode("gbk")
    except UnicodeEncodeError:
        installer_short = _short_path(installer_path)
        exe_short = _short_path(app_exe) if app_exe else None
        if not installer_short or (app_exe and not exe_short):
            raise ValueError("安装包路径无法用系统 ANSI 编码表示，请将其移到纯 ASCII 路径后重试")
        data = "\r\n".join(build_lines(installer_short, exe_short)).encode("gbk")
    with open(bat, "wb") as f:
        f.write(data)
    # CREATE_NO_WINDOW（不能用 DETACHED_PROCESS）：隐藏控制台，全程不闪黑窗
    hidden = 0x08000000 | 0x00000200  # CREATE_NO_WINDOW | NEW_PROCESS_GROUP
    subprocess.Popen(["cmd", "/c", bat], creationflags=hidden, close_fds=True,
                     cwd=tempfile.gettempdir())
