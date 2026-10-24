"""文件上传到 OSS（文件库）：流式接收 → 后台 resumable_upload → 列表即历史。

链路（大文件不进内存、不阻塞 HTTP 线程）：
1. POST /api/upload/file?name=xxx —— app.py 前置分支把裸字节流式落到
   数据目录 tmp/upload/（web_streams._upload_file_put），未配置 OSS 在读
   body 之前就拒绝；
2. upload_begin 起 daemon 线程调 cloud 的 resumable_upload（分片/并发/
   断点全部交给 oss2 SDK），进度与结果写 uploads 表——文件库列表直接读表，
   刷新/重启都不丢；完成后生成签名 GET 链接；
3. 存活任务的取消事件登记在 _LIVE：列表读到 uploading 行不在注册表里
   （应用中途重启）就归为 error 并清理残留临时文件。

对象键 {prefix}/{space}/uploads/YYYY/MM/… —— 落在 RAM 常见授权
`daymark/<space>/*` 前缀内，又在 v1/ 之外，「清空云端」不会误删上传的文件。
"""
from __future__ import annotations

import datetime
import logging
import os
import re
import threading
import time
import uuid
from urllib.parse import quote

from .common import ApiError, _clamp_int

log = logging.getLogger("vigil.upload")

# 接收上限：磁盘是实际约束（临时落盘一份），100GB 覆盖一切现实场景
UPLOAD_MAX = 100 * 1024 ** 3

# 文件类型白名单（上传时可选，详情可改）；空串 = 按扩展名推断
UPLOAD_TYPES = ("doc", "img", "video", "zip", "other")

# 图片扩展名（type 为空时按扩展名推断，与前端 typeOf 同规则）
IMG_EXTS = {"png", "jpg", "jpeg", "gif", "webp", "svg", "bmp", "ico", "tif", "tiff"}

# 缩略图处理参数：列表磁贴/预览用（阿里云 OSS 图片处理，随签名一起加签）
THUMB_PARAMS = {"x-oss-process": "image/resize,m_lfit,w_480"}

# 存活任务：job_id -> 取消事件。线程收尾时弹出；进程崩溃后字典自然消失，
# 列表据此把残留的 uploading 行判定为中断。
_LIVE: dict = {}
_LIVE_LOCK = threading.Lock()

# 僵尸回收节流：这条路也挂在 upload_progress 的秒级轮询上，不节流的话
# 每次轮询都全表扫 500 行——uploads 表只增不减，成本线性上涨。
# 首调立即执行（覆盖「应用重启后第一次轮询就把中断行归位」的语义）。
_REAP_INTERVAL = 60.0
_REAP_LOCK = threading.Lock()
_REAP_LAST = 0.0


def upload_key(cfg: dict, name: str, when=None) -> str:
    """对象键：前缀与空间跟随云同步配置，日期分桶 + uuid 防重名。"""
    when = when or datetime.datetime.now()
    safe = os.path.basename(str(name or "").replace("\\", "/")).strip() or "file"
    safe = re.sub(r'[<>:"|?*\x00-\x1f]', "_", safe)[:120]
    prefix = (cfg.get("prefix") or "daymark").strip("/")
    space = (cfg.get("space_id") or "default").strip("/")
    return f"{prefix}/{space}/uploads/{when:%Y/%m}/{uuid.uuid4().hex[:8]}-{safe}"


def _row_out(row: dict) -> dict:
    """API 输出：去掉内部字段（临时文件路径不出后端）。"""
    d = dict(row)
    d.pop("tmp", None)
    return d


def _row_is_image(row: dict) -> bool:
    """展示类型是否图片：显式 type 优先（白名单内才信任），空则按扩展名。"""
    t = (row.get("type") or "").strip()
    if t in UPLOAD_TYPES:
        return t == "img"
    name = str(row.get("name") or "")
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    return ext in IMG_EXTS


class UploadApiMixin:
    def _out_rows(self, rows: list) -> list:
        """API 输出：去内部字段，并给已完成行重签下载链接——库里的签名
        24 小时过期，跨设备同步过来的更是别机签的；sign_get_url 是本地
        签名无网络开销，重签失败时保留原链接。"""
        from .. import cloud
        from .. import sync as sync_mod
        client = None
        cfg = sync_mod.settings(self.storage)
        if sync_mod.cfg_ready(cfg)[0] and cloud.sdk_available():
            try:
                client = cloud.build_client(cfg)
            except cloud.CloudError:
                client = None
        out = []
        for row in rows:
            d = _row_out(row)
            if client is not None and d.get("state") == "done" and d.get("key"):
                try:
                    d["url"] = client.sign_get_url(d["key"]) or d.get("url") or ""
                except Exception as e:
                    log.debug("重签下载链接失败（保留旧链接）：%s", e)
                if _row_is_image(d):
                    try:
                        d["thumb_url"] = client.sign_get_url(
                            d["key"], params=dict(THUMB_PARAMS))
                    except Exception as e:
                        # 缩略图失败不影响主链接，前端回退字形磁贴
                        log.debug("重签缩略图链接失败（前端回退磁贴）：%s", e)
                # 下载专用链接：签 response-content-disposition，点击即存盘
                # （文件名整体百分号编码，既保中文完整也杜绝头注入）
                try:
                    fname = quote(d.get("name") or "file", safe="")
                    d["download_url"] = client.sign_get_url(d["key"], params={
                        "response-content-disposition":
                            f"attachment; filename*=UTF-8''{fname}"
                    })
                except Exception as e:
                    # 下载链接失败不影响主链接，前端回退用 url
                    log.debug("重签附件下载链接失败（前端回退 url）：%s", e)
            out.append(d)
        return out
    def _upload_ready(self):
        """(cfg, 错误人话)。错误文案直接来自 sync.cfg_ready——告诉用户去哪配。"""
        from .. import cloud
        from .. import sync as sync_mod
        cfg = sync_mod.settings(self.storage)
        ok, err = sync_mod.cfg_ready(cfg)
        if not ok:
            return cfg, err
        if not cloud.sdk_available():
            return cfg, ("文件上传依赖 oss2 库：请先 pip install oss2"
                         "（桌面安装包已内置，无需手动安装）")
        return cfg, ""

    def upload_precheck(self):
        """流式分支在读 body 之前调用；未就绪抛 ApiError（调用方负责断链）。"""
        _, err = self._upload_ready()
        if err:
            raise ApiError(400, err)

    def upload_config(self, match, query, body):
        cfg, err = self._upload_ready()
        return 200, {
            "configured": not err,
            "reason": err,
            "bucket": (cfg.get("bucket") or "").strip(),
            "max_bytes": UPLOAD_MAX,
        }

    # ---------- 任务生命周期 ----------

    def upload_begin(self, query: dict, path: str) -> tuple:
        """接收完成的临时文件转入后台上传。由 web_streams 调用（非路由）。

        元数据随 URL 一并带来（上传前弹窗里设置）：name=显示名（并进对象键）、
        desc=描述、type=类型白名单值。"""
        from .. import cloud
        cfg, err = self._upload_ready()
        if err:
            raise ApiError(400, err)
        try:
            client = cloud.build_client(cfg)
        except cloud.CloudError as e:
            raise ApiError(400, str(e))
        name = str((query.get("name") or [""])[0] or "").strip() or \
            os.path.basename(path)
        desc = str((query.get("desc") or [""])[0] or "").strip()
        ftype = str((query.get("type") or [""])[0] or "").strip()
        if len(desc) > 300:
            raise ApiError(400, "描述最长 300 字")
        if ftype and ftype not in UPLOAD_TYPES:
            raise ApiError(400, f"未知文件类型：{ftype}")
        try:
            size = os.path.getsize(path)
        except OSError as e:
            raise ApiError(500, f"临时文件丢失：{e}")
        if size <= 0:
            raise ApiError(400, "文件为空")
        key = upload_key(cfg, name)
        uid = uuid.uuid4().hex[:16]
        # 先登记存活事件再建行：列表的中断判定以 _LIVE 为准，顺序反了会误伤
        cancel = threading.Event()
        with _LIVE_LOCK:
            _LIVE[uid] = cancel
        try:
            self.storage.add_upload(uid, name, key=key, size=size, tmp=path,
                                    desc=desc, ftype=ftype)
        except Exception:
            with _LIVE_LOCK:
                _LIVE.pop(uid, None)
            raise

        def run():
            last_pct = -1
            try:
                def cb(done, total):
                    if cancel.is_set():
                        raise InterruptedError("已取消")
                    pct = int(done * 100 / total) if total else 0
                    nonlocal last_pct
                    if pct != last_pct:         # 节流：一次上传最多 ~100 次写库
                        last_pct = pct
                        self.storage.update_upload(
                            uid, done=int(done), progress=min(100, pct))
                client.resumable_upload(path, key, progress=cb)
                url = ""
                try:
                    url = client.sign_get_url(key)
                except Exception as e:          # 链接生成失败不否定上传本身
                    log.debug("上传后签名下载链接失败（上传本身成功）：%s", e)
                self.storage.update_upload(
                    uid, state="done", done=size, progress=100, url=url,
                    tmp="")
            except Exception as e:
                if cancel.is_set():
                    self.storage.update_upload(uid, state="cancelled",
                                               error="已取消", tmp="")
                else:
                    self.storage.update_upload(uid, state="error",
                                               error=str(e), tmp="")
            finally:
                try:
                    os.remove(path)
                except OSError:
                    pass
                with _LIVE_LOCK:
                    _LIVE.pop(uid, None)
                # 上传终态后事件触发自动推送：开关+配置就绪才推，submit_sync 单飞
                # 去重。put 阶段在服务端跑（页面关了也在传），所以触发必须在后端。
                try:
                    from .. import sync as sync_mod
                    if self.scheduler is not None \
                            and sync_mod.auto_sync_on(self.storage):
                        self.scheduler.submit_sync("push")
                except Exception:
                    log.exception("上传完成后自动推送触发失败（不影响上传结果）")

        threading.Thread(target=run, name=f"vigil-upload-{uid}",
                         daemon=True).start()
        return 200, {"job_id": uid, "name": name, "key": key, "size": size}

    def _reap_stale_uploads(self):
        """把「uploading 但已无存活线程」的行归为中断（应用重启过），顺手
        清掉残留临时文件。条件更新防覆盖线程刚写入的终态。
        60 秒内最多跑一次（见 _REAP_INTERVAL 注释）。"""
        global _REAP_LAST
        with _REAP_LOCK:
            now = time.time()
            if now - _REAP_LAST < _REAP_INTERVAL:
                return
            _REAP_LAST = now
        with _LIVE_LOCK:
            live = set(_LIVE)
        for row in self.storage.list_uploads(limit=500):
            if row["state"] != "uploading" or row["id"] in live:
                continue
            if not self.storage.transition_upload_if_uploading(
                    row["id"], "error", "应用重启，上传中断"):
                continue
            tmp = row.get("tmp") or ""
            if tmp:
                try:
                    os.remove(tmp)
                except OSError:
                    pass

    def upload_progress(self, match, query, body):
        uid = str((query.get("job") or [""])[0])
        row = self.storage.get_upload(uid)
        if row is None:
            raise ApiError(404, "上传任务不存在或已过期")
        if row["state"] == "uploading":
            self._reap_stale_uploads()
            row = self.storage.get_upload(uid)
        total = int(row["size"] or 0)
        done = int(row["done"] or 0)
        return 200, {
            "job_id": uid, "state": row["state"], "name": row["name"],
            "key": row["key"], "size": total, "done": done, "total": total,
            "percent": int(row["progress"] or 0),
            "url": row["url"], "error": row["error"],
        }

    def upload_cancel(self, match, query, body):
        uid = str(body.get("job_id") or "")
        row = self.storage.get_upload(uid)
        if row is None:
            raise ApiError(404, "上传任务不存在或已过期")
        with _LIVE_LOCK:
            ev = _LIVE.get(uid)
        if ev:
            ev.set()
        self.storage.transition_upload_if_uploading(uid, "cancelled", "已取消")
        return 200, {"ok": True}

    # ---------- 文件库 ----------

    def upload_list(self, match, query, body):
        self._reap_stale_uploads()
        rows = self.storage.list_uploads(limit=200)
        return 200, {"files": self._out_rows(rows)}

    def upload_remove(self, match, query, body):
        """删除记录。已完成的文件连云端对象一起删（配置缺失/云端失败时报错
        保留记录，不撒谎说删掉了）；失败/取消的记录只删本地。"""
        uid = match.group(1)
        row = self.storage.get_upload(uid)
        if row is None:
            raise ApiError(404, "记录不存在")
        if row["state"] == "uploading":
            with _LIVE_LOCK:
                ev = _LIVE.get(uid)
            if ev:
                ev.set()
            self.storage.transition_upload_if_uploading(uid, "cancelled",
                                                       "已取消")
            row = self.storage.get_upload(uid) or row   # 线程可能刚好写完终态
        if row["state"] == "done" and row["key"]:
            from .. import cloud
            cfg, err = self._upload_ready()
            if err:
                raise ApiError(400, f"无法删除云端文件：{err}")
            try:
                client = cloud.build_client(cfg)
                client.delete_object(row["key"])
            except cloud.CloudError as e:
                raise ApiError(400, str(e))
        self.storage.delete_upload(uid)
        return 200, {"ok": True}

    def upload_update(self, match, query, body):
        """编辑显示名 / 描述。对象键不可变（key 内嵌上传时的原始文件名）。"""
        uid = match.group(1)
        if self.storage.get_upload(uid) is None:
            raise ApiError(404, "记录不存在")
        fields = {}
        if "name" in body:
            name = str(body.get("name") or "").strip()
            if not name:
                raise ApiError(400, "文件名不能为空")
            if len(name) > 200:
                raise ApiError(400, "文件名最长 200 字")
            fields["name"] = name
        if "desc" in body:
            desc = str(body.get("desc") or "").strip()
            if len(desc) > 300:
                raise ApiError(400, "描述最长 300 字")
            fields["desc"] = desc
        if "type" in body:
            ftype = str(body.get("type") or "").strip()
            if ftype and ftype not in UPLOAD_TYPES:
                raise ApiError(400, f"未知文件类型：{ftype}")
            fields["type"] = ftype
        if not fields:
            raise ApiError(400, "没有要更新的字段")
        self.storage.update_upload(uid, **fields)
        return 200, {"ok": True,
                     "file": self._out_rows([self.storage.get_upload(uid)])[0]}

    # 分享时效白名单语义交给前端预设；后端只钳制合理区间（1 分钟 ~ 30 天）
    SHARE_EXPIRES_MIN, SHARE_EXPIRES_MAX, SHARE_EXPIRES_DEFAULT = 60, 2_592_000, 86_400

    def upload_share(self, match, query, body):
        """生成自定义时效的分享链接：按 body.expires（秒）签 GET URL。

        无状态——签名即授权，过期自动失效。不做访问次数：链接可转发，
        本地计次挡不住 OSS 直链再分享，意义有限。"""
        uid = match.group(1)
        row = self.storage.get_upload(uid)
        if row is None:
            raise ApiError(404, "记录不存在")
        if row["state"] != "done" or not row["key"]:
            raise ApiError(400, "只有上传完成的文件才能生成分享链接")
        expires = _clamp_int(body.get("expires") or self.SHARE_EXPIRES_DEFAULT,
                             self.SHARE_EXPIRES_MIN, self.SHARE_EXPIRES_MAX,
                             self.SHARE_EXPIRES_DEFAULT)
        from .. import cloud
        cfg, err = self._upload_ready()
        if err:
            raise ApiError(400, f"无法生成分享链接：{err}")
        try:
            client = cloud.build_client(cfg)
            url = client.sign_get_url(row["key"], expires=expires)
        except cloud.CloudError as e:
            raise ApiError(400, str(e))
        return 200, {"ok": True, "url": url, "expires": expires,
                     "expire_at": int(time.time() * 1000) + expires * 1000}
