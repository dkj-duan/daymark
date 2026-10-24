"""模型下载共用件：清单拉取 + 后台下载 + 进度状态 + 校验 + 原子替换。

上色模型（colorize）与音频分离模型（htdemucs）共用同一套流程——同一件事只留一份
实现，别给第二个模型再抄一遍。

清单格式（JSON 对象）：
    {"url": 直链, "sha256": 校验值, "size": 字节数,
     "source": 来源, "license": 协议, "notes": 说明}
也兼容 Gitee / GitHub contents API（返回带 base64 content 的 dict）。

落盘位置由调用方给：数据目录 bin/ 免管理员权限，打包资源目录随安装包走。
"""
from __future__ import annotations

import logging
import hashlib
import json
import os
import threading
import time
import urllib.request

log = logging.getLogger("vigil.modeldl")


class ModelDownloader:
    """单个模型的下载器（线程安全状态机）。

    status: idle | downloading | done | error
    """

    def __init__(self, model_name: str, manifest_urls: list, label: str = "模型"):
        self.model_name = model_name
        self.manifest_urls = [str(u) for u in manifest_urls if str(u).strip()]
        self.label = label
        self._lock = threading.Lock()
        self._state = {
            "status": "idle",
            "percent": 0,
            "downloaded": 0,
            "total": 0,
            "error": "",
            "path": "",
            "message": "",
        }

    # ---------- 状态 ----------

    def state(self) -> dict:
        with self._lock:
            return dict(self._state)

    def _update(self, **kw) -> None:
        with self._lock:
            self._state.update(kw)

    def mark_started(self, message: str = "") -> None:
        """线程启动**前**把状态置成 downloading。

        否则接口返回的状态快照可能还是上一轮的 idle——前端若拿快照决定
        "要不要轮询进度"，就会整个不轮询，用户点了下载看不到任何动静
        （后台其实在下，模型文件会悄悄出现）。
        """
        self._update(status="downloading", percent=0, downloaded=0, total=0,
                     error="", path="", message=message or f"正在下载{self.label}…")

    def mark_failed(self, message: str = "") -> None:
        """下载线程的兜底收口：download() 之外的异常（如 wrapper 在进
        download() 前就抛错）也得把状态从 downloading 里捞出来——
        否则线程已死、界面永远停在"正在下载"，且没有任何错误出口。"""
        msg = str(message).strip() or "下载失败"
        self._update(status="error", error=msg, message=msg)

    # ---------- 清单 ----------

    def fetch_manifest(self, url: str = "", timeout: int = 10) -> dict:
        """拉取模型清单；url 为空时按 manifest_urls 依次尝试。"""
        import base64 as _b64
        candidates = [url] if str(url).strip() else list(self.manifest_urls)
        last = None
        for u in candidates:
            try:
                req = urllib.request.Request(u, headers={"User-Agent": "Daymark-ModelDl"})
                with urllib.request.urlopen(req, timeout=timeout) as r:
                    raw = r.read(262144)
                data = json.loads(raw.decode("utf-8", "replace"))
                # contents API 可能返回 list（目录）→ 取第一个 JSON 文件
                if isinstance(data, list):
                    data = next((x for x in data if isinstance(x, dict)), {})
                if isinstance(data, dict) and data.get("encoding") == "base64" and "content" in data:
                    data = json.loads(_b64.b64decode(data["content"]).decode("utf-8"))
                if not isinstance(data, dict):
                    raise ValueError("清单格式不是 JSON 对象")
                return {
                    "url": str(data.get("url") or "").strip(),
                    "sha256": str(data.get("sha256") or "").strip().lower(),
                    "size": int(data.get("size") or 0),
                    "source": str(data.get("source") or "").strip(),
                    "license": str(data.get("license") or "").strip(),
                    "notes": str(data.get("notes") or "").strip(),
                }
            except Exception as e:
                last = e
        raise ValueError(f"{self.label}清单拉取失败：{last or '无可用地址'}")

    # ---------- 下载 ----------

    def download(self, dest: str, url: str = "", sha256: str = "",
                 progress_cb=None, after_install=None) -> str:
        """下载模型到 dest，可选 sha256 校验；原子替换（先写 .part 再 os.replace）。

        url 为空时先拉清单。线程安全状态见 state()。
        """
        url = str(url or "").strip()
        sha = str(sha256 or "").strip().lower()
        if not url:
            try:
                m = self.fetch_manifest()
            except Exception as e:
                self._update(status="error", error=str(e), message=str(e))
                raise
            url = m["url"]
            sha = sha or m["sha256"]
            if not url:
                err = f"清单里没有可用下载地址，请粘贴{self.label}直链"
                self._update(status="error", error=err, message=err)
                raise ValueError(err)

        self._update(status="downloading", percent=0, downloaded=0, total=0,
                     error="", path="", message=f"正在下载{self.label}…")
        part = dest + ".part"
        os.makedirs(os.path.dirname(dest) or ".", exist_ok=True)
        try:
            req = urllib.request.Request(
                url, headers={"User-Agent": "Daymark-ModelDl"})
            with urllib.request.urlopen(req, timeout=30) as resp, open(part, "wb") as f:
                total = int(resp.headers.get("Content-Length") or 0)
                done = 0
                while True:
                    chunk = resp.read(256 * 1024)
                    if not chunk:
                        break
                    f.write(chunk)
                    done += len(chunk)
                    pct = min(100, int(done * 100 / total)) if total > 0 else 0
                    self._update(percent=pct, downloaded=done, total=total)
                    if progress_cb:
                        try:
                            progress_cb(done, total)
                        except Exception as e:
                            log.debug("下载进度回调抛错（不中断下载）：%s", e)
            if sha:
                h = hashlib.sha256()
                with open(part, "rb") as f:
                    for chunk in iter(lambda: f.read(1024 * 1024), b""):
                        h.update(chunk)
                if h.hexdigest().lower() != sha:
                    os.remove(part)
                    err = "模型校验失败（sha256 不匹配），已删除下载文件"
                    self._update(status="error", error=err, message=err)
                    raise ValueError(err)
            if os.path.isfile(dest):
                os.remove(dest)
            os.replace(part, dest)
            # 旁路写一份来源说明（便于用户知情；LICENSE 可另放）
            try:
                with open(dest + ".SOURCE.txt", "w", encoding="utf-8") as f:
                    f.write(f"source_url: {url}\nsha256: {sha or '(未提供)'}\n"
                            f"downloaded_at: {time.strftime('%Y-%m-%d %H:%M:%S')}\n")
            except OSError:
                pass
            if after_install:
                try:
                    after_install()
                except Exception as e:
                    log.debug("下载后钩子抛错（不影响安装结果）：%s", e)
            self._update(status="done", percent=100, path=dest, error="",
                         message=f"{self.label}已就绪")
            return dest
        except Exception as e:
            try:
                if os.path.isfile(part):
                    os.remove(part)
            except OSError:
                pass
            msg = str(e) or "下载失败"
            self._update(status="error", error=msg, message=msg)
            raise
