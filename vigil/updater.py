"""应用自更新：检查更新清单 → 下载安装包 → 静默升级。

流程（像常见桌面软件一样）：
1. 应用启动/用户点击"检查更新"，拉取 update.json（放在 Gitee 仓库或任意静态地址）；
2. 有新版本时在关于页一键下载（带进度）；
3. 下载完成后点"立即安装"，应用退出，安装包以静默模式覆盖升级并自动重启。

update.json 格式：
{
  "version": "1.1.0",                          // 最新版本号
  "notes": "修复xxx，新增yyy",                  // 更新说明（展示给用户）
  "url": "https://.../VigilSetup-1.1.0.exe",    // 安装包下载地址
  "sha256": "可选，安装包校验值"                  // 提供则下载后校验
}
"""
import hashlib
import json
import os
import re
import sys
import tempfile
import urllib.request

MANIFEST_URL = "https://gitee.com/duan_kangjia/vigil/raw/master/update.json"
MANIFEST_FALLBACK_URL = "https://gitee.com/api/v5/repos/duan_kangjia/vigil/contents/update.json"


def current_version() -> str:
    from . import __version__
    return __version__


def _clean(v) -> str:
    """清单字段归一化：null/空白 → 空串（避免 str(None)='None' 触发假校验）。"""
    return "" if v is None else str(v).strip()


def _ver_tuple(v: str) -> tuple:
    nums = [int(x) for x in re.findall(r"\d+", v)[:3]]
    while len(nums) < 3:
        nums.append(0)
    return tuple(nums)


def fetch_manifest(url: str = None, timeout: int = 10) -> dict:
    """拉取更新清单。默认地址失败时自动重试并回退到 Gitee API 端点。"""
    import time
    candidates = [url] if url else [MANIFEST_URL, MANIFEST_FALLBACK_URL]
    last_err = None
    for u in candidates:
        for attempt in range(3):
            try:
                req = urllib.request.Request(u, headers={"User-Agent": "Vigil-Updater"})
                with urllib.request.urlopen(req, timeout=timeout) as r:
                    raw = r.read(65536).decode("utf-8")
                data = json.loads(raw)
                # 兼容 Gitee/GitHub contents API 形态（content 为 base64 的清单内容）
                if isinstance(data, dict) and data.get("encoding") == "base64" and "content" in data:
                    import base64
                    data = json.loads(base64.b64decode(data["content"]).decode("utf-8"))
                return {
                    "version": _clean(data.get("version")),
                    "notes": _clean(data.get("notes")),
                    "url": _clean(data.get("url")),
                    "sha256": _clean(data.get("sha256")),
                }
            except Exception as e:
                last_err = e
                time.sleep(0.6)
    raise last_err or ValueError("更新清单拉取失败")


def check_update(url: str = None) -> dict:
    """检查更新。始终返回清单信息，has_update 标记是否需要升级。"""
    current = current_version()
    m = fetch_manifest(url)
    latest = m["version"]
    has = bool(latest) and bool(m["url"]) and _ver_tuple(latest) > _ver_tuple(current)
    return {"current": current, "latest": latest, "has_update": has,
            "notes": m["notes"], "url": m["url"], "sha256": m["sha256"]}


def download_installer(url: str, dest: str = None, sha256: str = "",
                       progress_cb=None) -> str:
    """下载安装包到临时目录，可选 sha256 校验。返回文件路径。"""
    dest = dest or os.path.join(
        tempfile.gettempdir(), "VigilSetup_" + os.path.basename(url))
    req = urllib.request.Request(url, headers={"User-Agent": "Vigil-Updater"})
    with urllib.request.urlopen(req, timeout=30) as resp, open(dest, "wb") as f:
        total = int(resp.headers.get("Content-Length") or 0)
        done = 0
        while True:
            chunk = resp.read(256 * 1024)
            if not chunk:
                break
            f.write(chunk)
            done += len(chunk)
            if progress_cb:
                try:
                    progress_cb(done, total)
                except Exception:
                    pass
    if sha256:
        h = hashlib.sha256()
        with open(dest, "rb") as f:
            for chunk in iter(lambda: f.read(1024 * 1024), b""):
                h.update(chunk)
        if h.hexdigest().lower() != sha256.lower():
            os.remove(dest)
            raise ValueError("安装包校验失败（sha256 不匹配），已删除下载文件")
    return dest


def _short_path(path: str) -> str:
    """Windows 8.3 短路径（纯 ASCII），供 cmd 批处理使用；取不到返回空串。"""
    if sys.platform != "win32":
        return ""
    import ctypes
    buf = ctypes.create_unicode_buffer(260)
    if not ctypes.windll.kernel32.GetShortPathNameW(path, buf, len(buf)):
        return ""
    return buf.value


def launch_silent_install(installer_path: str, app_exe: str = None):
    """安排静默升级：写一个独立脚本，等本应用完全退出后再运行安装包并重启应用。

    时序要点（都曾踩坑）：
    - 安装器启动瞬间会检查 AppMutex，应用必须先完全退出（释放互斥体），
      否则 /SUPPRESSMSGBOXES 下安装器默认按 Cancel 处理，静默放弃（日志 EAbort）；
    - `timeout` 命令在无控制台的分离进程里会立即失败，延时用 ping 实现；
    - 安装完成后由 bat 显式重启应用：/RESTARTAPPLICATIONS 依赖 Restart Manager，
      而"应用先退出"的场景下 RM 没有可重启的对象，靠不住。

    app_exe：当前应用 exe 的绝对路径（打包环境传 sys.argv[0]），用于升级完成后
    自动重启；传 None（开发模式）则只升级、不等待也不重启。
    """
    import subprocess
    bat = installer_path + "_upgrade.bat"
    log = installer_path + ".log"

    def build_lines(installer: str, log_file: str, exe: str) -> list:
        lines = ["@echo off"]
        if exe:
            # 等待应用完全退出（AppMutex 释放），每秒检查一次，最多约 20 次
            name = os.path.basename(exe)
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
        lines.append(
            '"{installer}" /VERYSILENT /SUPPRESSMSGBOXES /NORESTART '
            '/CLOSEAPPLICATIONS /FORCECLOSEAPPLICATIONS '
            '/LOG="{log_file}"'.format(installer=installer, log_file=log_file))
        if exe:
            lines.append('start "" "{exe}"'.format(exe=exe))
        lines.append('del "%~f0"')
        return lines

    # cmd 批处理按 ANSI（中文系统即 GBK）解码；路径含 GBK 外字符时退回 8.3 短路径
    try:
        data = "\r\n".join(build_lines(installer_path, log, app_exe)).encode("gbk")
    except UnicodeEncodeError:
        installer_short = _short_path(installer_path)
        log_short = _short_path(log)
        exe_short = _short_path(app_exe) if app_exe else None
        if not installer_short or not log_short or (app_exe and not exe_short):
            raise ValueError("安装包路径无法用系统 ANSI 编码表示，请将其移到纯 ASCII 路径后重试")
        data = "\r\n".join(build_lines(installer_short, log_short, exe_short)).encode("gbk")
    with open(bat, "wb") as f:
        f.write(data)
    detached = 0x00000008 | 0x00000200  # DETACHED_PROCESS | NEW_PROCESS_GROUP
    subprocess.Popen(["cmd", "/c", bat], creationflags=detached, close_fds=True,
                     cwd=tempfile.gettempdir())
