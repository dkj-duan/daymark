"""内存版云对象存储：与 vigil.cloud.OssClient 同接口，单测不真连。

不引入 moto（要装依赖、且只模拟 S3，对 OSS 的差异一无所知，是假绿灯）。
故障注入：fail_next=[("put_object", exc), ...] 按次消耗，模拟 403/超时/断网。
"""
import os
import threading

from vigil.cloud import CloudError


class MemoryCloud:
    provider = "oss"

    def __init__(self, fail_next=None):
        self.store = {}            # key -> bytes
        self.parts = {}            # key -> 组数（模拟未完成分片上传）
        self.fail_next = list(fail_next or [])
        self.calls = []            # (op, key) 审计
        self.lock = threading.Lock()

    # ---- 故障注入 ----

    def _gate(self, op, key=""):
        with self.lock:
            for i, (fop, exc) in enumerate(self.fail_next):
                if fop == op:
                    self.fail_next.pop(i)
                    raise exc
            self.calls.append((op, key))

    # ---- 与 OssClient 同名同参 ----

    def put_object(self, key, data):
        self._gate("put_object", key)
        self.store[key] = bytes(data)

    def get_object(self, key):
        self._gate("get_object", key)
        if key not in self.store:
            raise CloudError(f"云端下载 404（{key}）：对象不存在")
        return self.store[key]

    def object_exists(self, key):
        self._gate("object_exists", key)
        return key in self.store

    def delete_object(self, key):
        self._gate("delete_object", key)
        self.store.pop(key, None)

    def sign_get_url(self, key, expires=86400, params=None):
        """与 OssClient 同名同参；params 回显进 URL 便于断言参数透传。"""
        self._gate("sign_get_url", key)
        qs = f"&{params['x-oss-process']}" if params else ""
        return f"https://bucket.example/{key}?sig=demo{qs}"

    def list_dirs(self, prefix):
        self._gate("list_dirs", prefix)
        out = set()
        for k in self.store:
            if k.startswith(prefix):
                rest = k[len(prefix):]
                if "/" in rest:
                    out.add(prefix + rest.split("/", 1)[0] + "/")
        return sorted(out)

    def list_keys(self, prefix, limit=1000):
        self._gate("list_keys", prefix)
        return sorted(k for k in self.store if k.startswith(prefix))[:limit]

    def resumable_upload(self, local_path, key, progress=None, store_root=None):
        """按 1MB 分块读文件调 progress，模拟分片；可中途注入失败。"""
        self._gate("resumable_upload", key)
        total = os.path.getsize(local_path)
        done = 0
        with open(local_path, "rb") as f:
            with self.lock:
                self.store[key] = b""
            while True:
                block = f.read(1024 * 1024)
                if not block:
                    break
                with self.lock:
                    self.store[key] = self.store[key] + block
                done += len(block)
                if progress:
                    progress(done, total)
        assert done == total

    def download_to(self, key, local_path, progress=None, tmp_dir=None):
        self._gate("download_to", key)
        if key not in self.store:
            raise CloudError(f"云端下载 404（{key}）：对象不存在")
        data = self.store[key]
        with open(local_path, "wb") as f:
            f.write(data)
        if progress:
            progress(len(data), len(data))

    def abort_stale_multipart_uploads(self, prefix, older_than_days=7):
        n = 0
        for k in list(self.parts):
            if k.startswith(prefix):
                self.parts.pop(k)
                n += 1
        return n

    # ---- 断言辅助 ----

    def put_parts(self, key, n=1):
        self.parts[key] = n
