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
import tempfile
import urllib.request

MANIFEST_URL = "https://gitee.com/duan_kangjia/vigil/raw/master/update.json"


def current_version() -> str:
    from . import __version__
    return __version__


def _ver_tuple(v: str) -> tuple:
    nums = [int(x) for x in re.findall(r"\d+", v)[:3]]
    while len(nums) < 3:
        nums.append(0)
    return tuple(nums)


def fetch_manifest(url: str = None, timeout: int = 10) -> dict:
    url = url or MANIFEST_URL
    with urllib.request.urlopen(url, timeout=timeout) as r:
        raw = r.read(65536).decode("utf-8")
    data = json.loads(raw)
    # 兼容 Gitee/GitHub contents API 形态（content 为 base64 的清单内容）
    if isinstance(data, dict) and "content" in data and data.get("encoding") == "base64":
        import base64
        data = json.loads(base64.b64decode(data["content"]).decode("utf-8"))
    return {
        "version": str(data.get("version", "")),
        "notes": str(data.get("notes", "")),
        "url": str(data.get("url", "")),
        "sha256": str(data.get("sha256", "")),
    }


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


def launch_silent_install(installer_path: str):
    """静默运行安装包：覆盖升级，完成后自动重启应用。

    /CLOSEAPPLICATIONS 借助命名互斥体等待本应用退出；
    /RESTARTAPPLICATIONS 在升级完成后把应用拉起来。
    """
    flags = 0x00000008  # DETACHED_PROCESS：独立于本进程，退出后安装继续
    subprocess_args = [
        installer_path,
        "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART",
        "/CLOSEAPPLICATIONS", "/RESTARTAPPLICATIONS",
    ]
    import subprocess
    subprocess.Popen(subprocess_args, creationflags=flags,
                     close_fds=True, cwd=tempfile.gettempdir())
