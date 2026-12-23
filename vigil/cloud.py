"""云对象存储接入：oss2 薄封装 + provider 注册表。

- 只在这一层碰 oss2：签名、分片、并发、断点续传、进度回调全部交给官方 SDK。
- 所有 SDK 异常翻译成 CloudError（带状态码与 <Code>，文案可直接给用户）。
  约定：本模块只 log 方法 + key + 状态码，绝不 log 签名相关内容——AK/SK
  不能落日志，脱敏规则另见 vigil_logging（那里也要兜底）。
- oss2 是可选依赖：CLI 模式没装时 sdk_available() 为 False，云同步整体降级
  为"不可用"并提示安装（照 Pillow 的可选 import 先例），其余功能不受影响。
"""
import logging
import os
import time

log = logging.getLogger("vigil.cloud")

# oss2 对"探测对象是否存在"这类预期内的 404 也会以 INFO 记 Exception，
# 噪音吓人且无动作价值；真正的失败由 vigil.sync/vigil.cloud 自己记 warning。
logging.getLogger("oss2.api").setLevel(logging.WARNING)

PROVIDERS = {
    "oss": {
        "label": "阿里云 OSS",
        "sdk": "oss2",
        "region_hint": "oss-cn-hangzhou",
        "console": "https://ram.console.aliyun.com",
        "help": "建议使用 RAM 子账号 AccessKey，只授予 daymark/<空间ID>/* 前缀的读写权限",
    },
    "webdav": {
        "label": "WebDAV（坚果云 / Nextcloud / Alist）",
        "sdk": "",
        "region_hint": "",
        "console": "",
        "help": "纯标准库直连，无需额外依赖；坚果云请填写应用密码而非登录密码",
    },
}


def sdk_available() -> bool:
    try:
        import oss2  # noqa: F401
        return True
    except ImportError:
        return False


class CloudError(Exception):
    """统一云错误：消息可直接展示给用户。"""


def _friendly(e, action: str, key: str = "") -> CloudError:
    """把 oss2/网络异常翻译成人话。403/超时是最常见的两类配置问题。"""
    status = getattr(e, "status", "") or ""
    code = getattr(e, "code", "") or ""
    detail = str(e)
    where = f"（{key[:24]}…）" if len(key) > 24 else (f"（{key}）" if key else "")
    if status in (401, 403) or code in ("AccessDenied", "InvalidAccessKeyId",
                                        "SignatureDoesNotMatch"):
        return CloudError(
            f"云端{action}被拒绝 {status} {where}：请检查 AccessKey 是否有效、"
            "是否给该账号授权了此桶的读写权限，以及 region / 桶名是否正确")
    if status == 404 or code == "NoSuchBucket":
        return CloudError(f"云端{action} 404 {where}：对象或桶不存在，检查桶名与 region")
    s = detail.lower()
    if "timed out" in s or "timeout" in s or "unreachable" in s or "connection" in s:
        return CloudError(f"云端{action}网络失败 {where}：连接超时或不通，检查网络与代理")
    return CloudError(f"云端{action}失败 {status} {code} {where}：{detail[:200]}")


class OssClient:
    """oss2.Bucket 的窄接口。方法名即语义，测试用内存实现等价替换。"""

    provider = "oss"
    PART_SIZE = 10 * 1024 * 1024        # 分片 10MB： oss2 默认下限 100KB，够小够稳
    MULTIPART_THRESHOLD = 100 * 1024 * 1024

    def __init__(self, cfg: dict):
        import oss2
        self._oss2 = oss2
        region = (cfg.get("region") or "").strip() or "oss-cn-hangzhou"
        if not region.startswith(("http://", "https://")):
            if not region.startswith("oss-"):
                region = "oss-" + region
            region = f"https://{region}.aliyuncs.com"
        self.endpoint = region
        self.bucket_name = cfg["bucket"]
        auth = oss2.Auth(cfg["access_key_id"], cfg["access_key_secret"])
        self.bucket = oss2.Bucket(auth, region, cfg["bucket"], connect_timeout=30)

    # ---------- 基础对象操作 ----------

    def put_object(self, key: str, data: bytes):
        try:
            self.bucket.put_object(key, data)
        except Exception as e:
            raise _friendly(e, "上传", key) from e

    def sign_get_url(self, key: str, expires: int = 86400, params=None) -> str:
        """GET 签名链接（默认 24 小时）：私有桶也能直接分享打开。
        params 会一起参与签名（如 x-oss-process 图片处理参数）。"""
        try:
            return str(self.bucket.sign_url("GET", key, expires, params=params))
        except Exception as e:
            raise _friendly(e, "生成链接", key) from e

    def get_object(self, key: str) -> bytes:
        try:
            return self.bucket.get_object(key).read()
        except Exception as e:
            raise _friendly(e, "下载", key) from e

    def object_exists(self, key: str) -> bool:
        try:
            return bool(self.bucket.object_exists(key))
        except Exception as e:
            raise _friendly(e, "检查", key) from e

    def delete_object(self, key: str):
        try:
            self.bucket.delete_object(key)
        except Exception as e:
            raise _friendly(e, "删除", key) from e

    def list_dirs(self, prefix: str) -> list:
        """prefix 下一层的"子目录"前缀列表（CommonPrefixes）。"""
        try:
            out = []
            for obj in self._oss2.ObjectIteratorV2(self.bucket, prefix=prefix,
                                                   delimiter="/"):
                if obj.is_prefix():
                    out.append(obj.key)
            return out
        except Exception as e:
            raise _friendly(e, "列目录", prefix) from e

    def list_keys(self, prefix: str, limit: int = 1000) -> list:
        try:
            out = []
            for obj in self._oss2.ObjectIteratorV2(self.bucket, prefix=prefix):
                if not obj.is_prefix():
                    out.append(obj.key)
                    if len(out) >= limit:
                        break
            return out
        except Exception as e:
            raise _friendly(e, "列对象", prefix) from e

    # ---------- 大文件（分片 / 断点续传 / 进度） ----------

    def resumable_store(self, root_dir: str):
        """断点信息落盘位置（数据目录内），杀进程后重传才能续。"""
        os.makedirs(root_dir, exist_ok=True)
        return self._oss2.ResumableStore(root=root_dir)

    def download_store(self, root_dir: str):
        os.makedirs(root_dir, exist_ok=True)
        return self._oss2.make_download_store(root=root_dir)

    def resumable_upload(self, local_path: str, key: str, progress=None,
                         store_root: str = None):
        """分片上传（>100MB 自动走 multipart），progress(bytes_done, total)。"""
        try:
            kwargs = {"part_size": self.PART_SIZE, "num_threads": 3,
                      "multipart_threshold": self.MULTIPART_THRESHOLD}
            if progress:
                kwargs["progress_callback"] = progress
            if store_root:
                kwargs["store"] = self.resumable_store(store_root)
            self._oss2.resumable_upload(self.bucket, key, local_path, **kwargs)
        except Exception as e:
            raise _friendly(e, "上传", key) from e

    def download_to(self, key: str, local_path: str, progress=None,
                    tmp_dir: str = None):
        """下载到本地（大文件自动分片并发），完成后由调用方做 sha256 校验再启用。
        注意 oss2 下载的阈值参数叫 multiget_threshold（上传才是 multipart_threshold），
        传错名字会直接 TypeError，整个补拉队列全挂。"""
        try:
            kwargs = {"multiget_threshold": self.MULTIPART_THRESHOLD,
                      "part_size": self.PART_SIZE, "num_threads": 3}
            if progress:
                kwargs["progress_callback"] = progress
            if tmp_dir:
                os.makedirs(tmp_dir, exist_ok=True)
                kwargs["store"] = self.download_store(tmp_dir)
            self._oss2.resumable_download(self.bucket, key, local_path, **kwargs)
        except Exception as e:
            raise _friendly(e, "下载", key) from e

    def abort_stale_multipart_uploads(self, prefix: str, older_than_days: int = 7) -> int:
        """清理超过 N 天未完成的分片——未完成分片会一直计费，控制台生命周期
        规则之外的一道保险（设置页帮助里也会提醒用户配 7 天自动清理）。"""
        n = 0
        try:
            for up in self._oss2.MultipartUploadIterator(self.bucket, prefix=prefix):
                initiated = getattr(up, "initiated", None)
                if initiated is None:
                    continue
                age = time.time() - time.mktime(initiated.timetuple())
                if age > older_than_days * 86400:
                    try:
                        self.bucket.abort_multipart_upload(up.key, up.upload_id)
                        n += 1
                    except Exception as e:  # 单个失败不影响其余
                        log.warning("放弃未完成分片失败 %s：%s", up.key[:32], getattr(e, "status", e))
            if n:
                log.info("已清理 %s 组未完成的分片上传", n)
        except Exception as e:
            log.warning("清理未完成分片失败：%s", getattr(e, "status", e))
        return n


def build_client(cfg: dict):
    """按设置构建云客户端；配置问题以 CloudError 抛出（消息可直接展示）。"""
    provider = cfg.get("provider") or "oss"
    if provider not in PROVIDERS:
        raise CloudError(f"暂不支持的云服务商：{provider}")
    if provider == "webdav":
        from .cloud_webdav import WebDavClient
        missing = [label for key, label in (
            ("webdav_url", "WebDAV 地址"),
            ("webdav_user", "用户名"),
            ("webdav_password", "密码"),
        ) if not (cfg.get(key) or "").strip()]
        if missing:
            raise CloudError("WebDAV 配置不完整：缺少 " + "、".join(missing))
        return WebDavClient(cfg)
    # 先校验配置再查 SDK：没装 oss2 时也应指出「缺桶名/缺 AK」，
    # 而不是笼统让先 pip install（配置错误不该被依赖缺失盖住）
    missing = [label for key, label in (
        ("access_key_id", "AccessKeyId"), ("access_key_secret", "AccessKeySecret"),
        ("bucket", "桶名")) if not (cfg.get(key) or "").strip()]
    if missing:
        raise CloudError("云端配置不完整：缺少 " + "、".join(missing))
    if not sdk_available():
        raise CloudError("云同步依赖 oss2 库：请先 pip install oss2"
                         "（桌面安装包已内置，无需手动安装）")
    try:
        return OssClient(cfg)
    except CloudError:
        raise
    except Exception as e:
        # oss2 在本地就校验桶名/endpoint（3-63 位小写字母数字），不用联网也能发现手误
        raise CloudError(f"云端配置无法使用：{e}") from e
