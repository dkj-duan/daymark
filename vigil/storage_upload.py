"""文件库（工具箱 → OSS 上传记录）的存取 Mixin，由 storage_core.Storage 组合。"""
from .storage_util import now_ms


class UploadStorageMixin:
    def add_upload(self, uid: str, name: str, key: str = "", size: int = 0,
                   tmp: str = "", desc: str = "", ftype: str = "") -> dict:
        """登记一次上传（id 由调用方生成：注册存活事件与建行必须同序，
        否则列表读取会把刚建的任务误判为「已中断」）。"""
        t = now_ms()
        self._execute(
            "INSERT INTO uploads (id, name, desc, type, key, size, done,"
            " progress, state, tmp, created_at, updated_at)"
            " VALUES (?, ?, ?, ?, ?, ?, 0, 0, 'uploading', ?, ?, ?)",
            (uid, str(name or "")[:200], desc or "", ftype or "", key or "",
             int(size or 0), tmp or "", t, t))
        return self.get_upload(uid)

    def get_upload(self, uid: str):
        return self._fetch_one("SELECT * FROM uploads WHERE id = ?", (uid,))

    def list_uploads(self, limit: int = 200) -> list:
        return self._fetch_all(
            "SELECT * FROM uploads ORDER BY created_at DESC, id DESC LIMIT ?",
            (max(1, int(limit)),))

    def update_upload(self, uid: str, **fields) -> bool:
        return self._patch_row(
            "uploads", uid, fields,
            {"key": None, "name": None, "desc": None, "type": None,
             "size": int, "done": int, "progress": int, "state": None,
             "url": None, "error": None, "tmp": None},
            touch="updated_at")

    def transition_upload_if_uploading(self, uid: str, state: str,
                                       error: str = "") -> bool:
        """条件迁移：仅当行仍是 uploading 才改写。中断回收/取消必须走它——
        无条件覆盖会跟线程刚写入的 done/error 打架（读-改竞态）。"""
        cur = self._execute(
            "UPDATE uploads SET state = ?, error = ?, updated_at = ? "
            "WHERE id = ? AND state = 'uploading'",
            (state, error, now_ms(), uid))
        return cur.rowcount > 0

    def delete_upload(self, uid: str):
        row = self.get_upload(uid)
        if row is None:
            return None
        self._execute("DELETE FROM uploads WHERE id = ?", (uid,))
        return row
