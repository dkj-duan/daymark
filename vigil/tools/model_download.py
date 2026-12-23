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


class _Redirect308Handler(urllib.request.HTTPRedirectHandler):
    """Python 3.10 的 urllib 不识别 308（hf-mirror 会 308 跳 huggingface.co）。"""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if code == 308 and req.get_method() in ("GET", "HEAD"):
            return super().redirect_request(req, fp, 307, msg, headers, newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)

    http_error_308 = urllib.request.HTTPRedirectHandler.http_error_302


_OPENER = urllib.request.build_opener(_Redirect308Handler)


class ModelDownloader:
    """单个模型的下载器（线程安全状态机）。

    status: idle | downloading | done | error
    """

    def __init__(self, model_name: str, manifest_urls: list, label: str = "模型",
                 default_sources: list = None, default_sha256: str = ""):
        """default_sources：内置直链列表（按优先级），清单拉不到或清单源下载失败时依次回退；
        default_sha256：内置直链对应的校验值（所有内置源必须是同一个文件）。"""
        self.model_name = model_name
        self.manifest_urls = [str(u) for u in manifest_urls if str(u).strip()]
        self.default_sources = [str(u).strip() for u in (default_sources or []) if str(u).strip()]
        self.default_sha256 = str(default_sha256 or "").strip().lower()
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
                with _OPENER.open(req, timeout=timeout) as r:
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

    def _candidate_sources(self, url: str, sha: str) -> list:
        """下载源列表 [(url, sha256)]：显式 url → 清单 → 内置直链。

        显式 url（用户粘贴的自定义直链）只用它自己；否则清单优先（项目方可随时
        改指向），清单不可用再落到内置直链——内置直链有 default_sha256 兑底，稳定可用。
        """
        if url:
            return [(url, sha)]
        out = []
        manifest_err = None
        try:
            m = self.fetch_manifest()
            if m["url"]:
                out.append((m["url"], sha or m["sha256"]))
        except Exception as e:
            manifest_err = e
        for u in self.default_sources:
            if all(u != x[0] for x in out):
                out.append((u, sha or self.default_sha256))
        if not out:
            if manifest_err is not None:
                raise manifest_err
            raise ValueError(f"清单里没有可用下载地址，请粘贴{self.label}直链")
        if manifest_err is not None:
            log.info("%s清单不可用，改用内置下载源：%s", self.label, manifest_err)
        return out

    def _fetch_one(self, part: str, url: str, sha: str, progress_cb=None) -> None:
        """从单个源下载到 part 并校验；失败抛异常（调用方负责清理 part）。"""
        req = urllib.request.Request(
            url, headers={"User-Agent": "Daymark-ModelDl"})
        with _OPENER.open(req, timeout=30) as resp, open(part, "wb") as f:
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
            if total > 0 and done != total:
                raise ValueError(f"下载不完整（{done}/{total} 字节）")
        if sha:
            h = hashlib.sha256()
            with open(part, "rb") as f:
                for chunk in iter(lambda: f.read(1024 * 1024), b""):
                    h.update(chunk)
            if h.hexdigest().lower() != sha:
                raise ValueError("模型校验失败（sha256 不匹配），已删除下载文件")

    def download(self, dest: str, url: str = "", sha256: str = "",
                 progress_cb=None, after_install=None) -> str:
        """下载模型到 dest，可选 sha256 校验；原子替换（先写 .part 再 os.replace）。

        url 为空时按「清单 → 内置直链」的顺序逐个尝试，第一个成功的为准；
        网络错误、不完整、校验不匹配都会换下一个源。线程安全状态见 state()。
        """
        url = str(url or "").strip()
        sha = str(sha256 or "").strip().lower()
        try:
            sources = self._candidate_sources(url, sha)
        except Exception as e:
            self._update(status="error", error=str(e), message=str(e))
            raise

        part = dest + ".part"
        os.makedirs(os.path.dirname(dest) or ".", exist_ok=True)
        last_err = None
        for idx, (src, src_sha) in enumerate(sources, 1):
            tail = f"（源 {idx}/{len(sources)}）" if len(sources) > 1 else ""
            self._update(status="downloading", percent=0, downloaded=0, total=0,
                         error="", path="", message=f"正在下载{self.label}…{tail}")
            try:
                self._fetch_one(part, src, src_sha, progress_cb)
            except Exception as e:
                last_err = e
                log.warning("%s下载失败（%s）：%s", self.label, src, e)
                try:
                    if os.path.isfile(part):
                        os.remove(part)
                except OSError:
                    pass
                continue
            try:
                if os.path.isfile(dest):
                    os.remove(dest)
                os.replace(part, dest)
            except OSError as e:
                last_err = e
                break
            # 旁路写一份来源说明（便于用户知情；LICENSE 可另放）
            try:
                with open(dest + ".SOURCE.txt", "w", encoding="utf-8") as f:
                    f.write(f"source_url: {src}\nsha256: {src_sha or '(未提供)'}\n"
                            f"downloaded_at: {time.strftime('%Y-%m-%d %H:%M:%S')}\n")
            except OSError as e:
                log.debug("写模型来源说明失败（不影响安装）：%s", e)
            if after_install:
                try:
                    after_install()
                except Exception as e:
                    log.debug("下载后钩子抛错（不影响安装结果）：%s", e)
            self._update(status="done", percent=100, path=dest, error="",
                         message=f"{self.label}已就绪")
            return dest

        msg = str(last_err) or "下载失败"
        if len(sources) > 1:
            msg = f"已尝试 {len(sources)} 个下载源均失败：{msg}"
        self._update(status="error", error=msg, message=msg)
        if len(sources) == 1 and last_err is not None:
            raise last_err          # 单源：保持原异常类型（调用方按类型处理）
        if isinstance(last_err, ValueError):
            raise last_err
        raise RuntimeError(msg) from last_err
