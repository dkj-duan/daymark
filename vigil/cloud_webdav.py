"""纯标准库 WebDAV 对象客户端：与 OssClient 保持同一窄接口。

兼容坚果云 / Nextcloud / Alist / 群晖 WebDAV，零第三方依赖。
只记方法 + key + 状态码，绝不打印账号或密码。
"""
from __future__ import annotations

import base64
import logging
import os
import posixpath
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

from .cloud import CloudError

log = logging.getLogger("vigil.cloud.webdav")


def _friendly_dav(exc, action: str, key: str = "") -> CloudError:
    status = getattr(exc, "code", "") or ""
    where = f"（{key[:28]}…）" if len(key) > 28 else (f"（{key}）" if key else "")
    if status in (401, 403):
        return CloudError(f"WebDAV {action}被拒绝 {status} {where}：请检查地址、用户名与密码/应用授权码")
    if status == 404:
        return CloudError(f"WebDAV {action} 404 {where}：目标路径或目录不存在")
    return CloudError(f"WebDAV {action}失败 {status} {where}：{str(exc)[:180]}")


class WebDavClient:
    """与 OssClient 同接口的轻量 WebDAV 客户端。"""

    provider = "webdav"

    def __init__(self, cfg: dict):
        base = str(cfg.get("webdav_url") or "").strip().rstrip("/")
        if not base.startswith(("http://", "https://")):
            raise CloudError("WebDAV 地址必须以 http:// 或 https:// 开头")
        self.base_url = base
        user = str(cfg.get("webdav_user") or "").strip()
        password = str(cfg.get("webdav_password") or "")
        token = base64.b64encode(f"{user}:{password}".encode("utf-8")).decode("ascii")
        self._auth = f"Basic {token}"
        self._timeout = 30

    def _url(self, key: str) -> str:
        parts = [urllib.parse.quote(p, safe="") for p in str(key or "").strip("/").split("/") if p]
        return self.base_url + ("/" + "/".join(parts) if parts else "")

    def _req(self, method: str, key: str, data: bytes | None = None,
             headers: dict | None = None) -> tuple[int, bytes]:
        hdrs = {"Authorization": self._auth}
        if headers:
            hdrs.update(headers)
        req = urllib.request.Request(self._url(key), data=data, headers=hdrs, method=method)
        try:
            with urllib.request.urlopen(req, timeout=self._timeout) as resp:
                return resp.status, resp.read()
        except urllib.error.HTTPError as e:
            if method == "HEAD" and e.code == 404:
                return 404, b""
            if method == "MKCOL" and e.code in (405, 301):
                return e.code, b""
            if method == "DELETE" and e.code == 404:
                return 404, b""
            raise

    def _ensure_dirs(self, key: str):
        parent = posixpath.dirname(str(key or "").strip("/"))
        if not parent or parent == ".":
            return
        cur = ""
        for part in parent.split("/"):
            if not part:
                continue
            cur = f"{cur}/{part}" if cur else part
            try:
                self._req("MKCOL", cur + "/")
            except Exception as e:
                status = getattr(e, "code", None)
                if status not in (405, 409, 301):
                    log.debug("WebDAV MKCOL %s 返回：%s", cur, status or e)

    def put_object(self, key: str, data: bytes):
        try:
            self._ensure_dirs(key)
            self._req("PUT", key, data=data, headers={"Content-Type": "application/octet-stream"})
        except Exception as e:
            raise _friendly_dav(e, "上传", key) from e

    def get_object(self, key: str) -> bytes:
        try:
            _, body = self._req("GET", key)
            return body
        except Exception as e:
            raise _friendly_dav(e, "下载", key) from e

    def object_exists(self, key: str) -> bool:
        try:
            status, _ = self._req("HEAD", key)
            return 200 <= status < 300
        except Exception as e:
            raise _friendly_dav(e, "检查", key) from e

    def delete_object(self, key: str):
        try:
            self._req("DELETE", key)
        except Exception as e:
            raise _friendly_dav(e, "删除", key) from e

    def _propfind(self, prefix: str, depth: str = "1") -> list[tuple[str, bool]]:
        try:
            status, body = self._req("PROPFIND", prefix.rstrip("/") + "/", headers={"Depth": depth})
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return []
            raise _friendly_dav(e, "列目录", prefix) from e
        except Exception as e:
            raise _friendly_dav(e, "列目录", prefix) from e
        if status not in (200, 207) or not body:
            return []
        try:
            root = ET.fromstring(body)
        except ET.ParseError as e:
            raise CloudError(f"WebDAV 目录响应解析失败：{e}") from e
        base_path = urllib.parse.urlparse(self.base_url).path.rstrip("/")
        norm_prefix = prefix.strip("/")
        out = []
        for resp_el in root.findall(".//{*}response"):
            href_el = resp_el.find("{*}href")
            if href_el is None or not href_el.text:
                continue
            raw_path = urllib.parse.unquote(urllib.parse.urlparse(href_el.text).path)
            is_dir = resp_el.find(".//{*}collection") is not None or raw_path.endswith("/")
            rel = raw_path
            if base_path and rel.startswith(base_path):
                rel = rel[len(base_path):]
            rel = rel.strip("/")
            if not rel or rel == norm_prefix:
                continue
            out.append((rel, is_dir))
        return out

    def list_dirs(self, prefix: str) -> list[str]:
        return [rel + "/" for rel, is_dir in self._propfind(prefix, depth="1") if is_dir]

    def list_keys(self, prefix: str, limit: int = 1000) -> list[str]:
        out = []
        for rel, is_dir in self._propfind(prefix, depth="infinity"):
            if not is_dir:
                out.append(rel)
                if len(out) >= limit:
                    break
        return out

    def resumable_upload(self, local_path: str, key: str, progress=None, store_root: str = None):
        total = os.path.getsize(local_path)
        with open(local_path, "rb") as f:
            data = f.read()
        self.put_object(key, data)
        if progress:
            progress(total, total)

    def download_to(self, key: str, local_path: str, progress=None, tmp_dir: str = None):
        data = self.get_object(key)
        os.makedirs(os.path.dirname(local_path) or ".", exist_ok=True)
        with open(local_path, "wb") as f:
            f.write(data)
        if progress:
            progress(len(data), len(data))

    def abort_stale_multipart_uploads(self, prefix: str, older_than_days: int = 7) -> int:
        return 0
