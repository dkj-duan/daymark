"""截图库（snips）测试：入库 / 检索 / 删除 / 保留期清理 / API 契约。

用真实临时文件库（snips 文件要落盘），不碰全局状态。
"""
import os
import shutil
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil import snip_tools  # noqa: E402
from vigil.api import Api, ApiError  # noqa: E402
from vigil.notify import Notifier  # noqa: E402
from vigil.scheduler import Scheduler  # noqa: E402
from vigil.storage import Storage  # noqa: E402
from vigil.storage.util import now_ms  # noqa: E402

PNG_1PX = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
    "0000000d49444154789c626001000000ffff03000006000557bfabd40000000049454e44ae426082")


class SnipsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.storage = Storage(os.path.join(self.tmp.name, "test.db"))
        self.addCleanup(self.storage.close)

    def test_archive_writes_file_and_row(self):
        sid = snip_tools.archive(self.storage, PNG_1PX, text="登录 页面 报错", ocr_ms=12)
        self.assertIsNotNone(sid)
        row = self.storage.get_snip(sid)
        self.assertEqual(row["ocr_state"], "done")
        self.assertEqual(row["size"], len(PNG_1PX))
        full = snip_tools.file_abspath(self.storage, row["file"])
        self.assertTrue(full and os.path.isfile(full))
        with open(full, "rb") as f:
            self.assertEqual(f.read(), PNG_1PX)

    def test_list_and_fts_search(self):
        s1 = snip_tools.archive(self.storage, PNG_1PX, text="部署脚本 permission denied")
        snip_tools.archive(self.storage, PNG_1PX, text="会议 白板 架构图")
        rows, total = self.storage.list_snips()
        self.assertEqual(total, 2)
        rows, total = self.storage.list_snips(q="permission denied")
        self.assertEqual(total, 1)
        self.assertEqual(rows[0]["id"], s1)
        # 中文按字短语命中
        rows, _ = self.storage.list_snips(q="白板")
        self.assertEqual(len(rows), 1)

    def test_delete_removes_row_and_file(self):
        sid = snip_tools.archive(self.storage, PNG_1PX, text="temp")
        row = self.storage.get_snip(sid)
        full = snip_tools.file_abspath(self.storage, row["file"])
        self.assertTrue(self.storage.delete_snip(sid))
        self.assertIsNone(self.storage.get_snip(sid))
        snip_tools.remove_file(self.storage, row["file"])
        self.assertFalse(os.path.exists(full))
        rows, total = self.storage.list_snips(q="temp")
        self.assertEqual((len(rows), total), (0, 0))   # FTS 触发器同步清索引

    def test_path_traversal_blocked(self):
        self.assertIsNone(snip_tools.file_abspath(self.storage, "../secret.png"))
        self.assertIsNone(snip_tools.file_abspath(self.storage, "C:/elsewhere/x.png"))

    def test_retention_cleanup(self):
        sid_old = snip_tools.archive(self.storage, PNG_1PX, text="old")
        self.storage._execute("UPDATE snips SET ts = ? WHERE id = ?",
                              (now_ms() - 200 * 86_400_000, sid_old))
        snip_tools.archive(self.storage, PNG_1PX, text="new")
        out = snip_tools.cleanup(self.storage, keep_days=180)
        self.assertEqual(out["snips"], 1)
        self.assertEqual(self.storage.snips_stats()["count"], 1)
        # keep_days=0：永久保留
        out = snip_tools.cleanup(self.storage, keep_days=0)
        self.assertEqual(out["snips"], 0)
        self.assertEqual(self.storage.snips_stats()["count"], 1)

    def test_purge_all(self):
        snip_tools.archive(self.storage, PNG_1PX, text="a")
        snip_tools.archive(self.storage, PNG_1PX, text="b")
        rows = self.storage.purge_snips()
        self.assertEqual(len(rows), 2)
        self.assertEqual(self.storage.snips_stats()["count"], 0)


class SnipsApiTest(unittest.TestCase):
    """API 契约：形状固定 + 参数错误 4xx + 设置回合不漂移。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.storage = Storage(os.path.join(self.tmp.name, "test.db"))
        self.notifier = Notifier(self.storage)
        self.scheduler = Scheduler(self.storage, self.notifier, threading.Event())
        self.api = Api(self.storage, self.scheduler, self.notifier, self_port=8686)
        # 临时目录由 tearDown 统一清（先停线程再删，避免 Windows 文件占用告警）

    def tearDown(self):
        self.scheduler.stop()
        self.storage.close()
        shutil.rmtree(self.tmp.name, ignore_errors=True)

    def _call(self, method, path, body=None, query=None):
        return self.api.handle(method, path, query or {}, body or {})

    def test_list_empty_shape(self):
        status, data = self._call("GET", "/api/snips")
        self.assertEqual(status, 200)
        self.assertEqual(data["total"], 0)
        self.assertEqual(data["items"], [])

    def test_delete_missing_404(self):
        with self.assertRaises(ApiError):
            self._call("DELETE", "/api/snips/999")

    def test_get_missing_404(self):
        with self.assertRaises(ApiError):
            self._call("GET", "/api/snips/999")

    def test_snips_settings_roundtrip(self):
        status, data = self._call("POST", "/api/settings", {
            "snips": {"enabled": False, "keep_days": 99999}})
        self.assertEqual(status, 200)
        _, view = self._call("GET", "/api/settings")
        self.assertEqual(view["snips"]["enabled"], False)
        self.assertEqual(view["snips"]["keep_days"], 3650)  # 超限被钳到上界

    def test_search_includes_snips_and_frames_groups(self):
        status, data = self._call("GET", "/api/search", query={"q": [""]})
        self.assertEqual(status, 200)
        self.assertIn("snips", data)
        self.assertIn("frames", data)
        status, data = self._call("GET", "/api/search", query={"q": ["部署"]})
        self.assertEqual(status, 200)
        self.assertIsInstance(data["snips"], list)
        self.assertIsInstance(data["frames"], list)


if __name__ == "__main__":
    unittest.main()
