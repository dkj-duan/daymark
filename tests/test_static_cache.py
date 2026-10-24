"""静态资源缓存语义：入口 HTML 不缓存、带 hash 的构建产物永久缓存、其余走 ETag/304。

为什么值得一条独立测试：这三档一旦写错，症状都不报错——HTML 被缓存表现成
「发版后改了没生效」，全量 no-cache 表现成「每次启动白等几秒」，而用户和
开发者都只会觉得「这软件打开有点慢」。
"""
import glob
import http.client
import os
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil.app import VigilApp, VigilServer
from vigil.notify import Notifier
from vigil.scheduler import Scheduler
from vigil.storage import Storage
from vigil.web_pages import STATIC_DIR
from vigil.web_streams import _static_cache_policy


class StaticCachePolicyTest(unittest.TestCase):
    """纯函数：三档判定的边界。"""

    def test_entry_html_is_never_cached(self):
        self.assertEqual(_static_cache_policy("index.html", ".html"),
                         ("no-store", False))

    def test_hashed_asset_is_immutable(self):
        for rel in ("assets/main-CODhFZ02.js",
                    "assets/useBreakpoint-C6NxL4-W.js",   # hash 里带连字符
                    "assets/pptx-preview.es-sVrqOVga.js",  # 名字里有多个连字符
                    "assets/index-C94EEVD2.css"):
            cache, use_etag = _static_cache_policy(rel, os.path.splitext(rel)[1])
            self.assertIn("immutable", cache, rel)
            self.assertTrue(use_etag, rel)

    def test_same_name_static_file_is_revalidated(self):
        # 同名覆盖的文件（图标、手写 svg）用 immutable 就再也刷不新了
        for rel in ("favicon.svg", "assets/logo.png", "assets/icon-32.png"):
            cache, use_etag = _static_cache_policy(rel, os.path.splitext(rel)[1])
            self.assertEqual(cache, "no-cache", rel)
            self.assertTrue(use_etag, rel)

    def test_hash_pattern_only_applies_under_assets(self):
        # 根目录下即使名字长得像 hash 也不猜——宁可多一次 304
        cache, _ = _static_cache_policy("main-CODhFZ02.js", ".js")
        self.assertEqual(cache, "no-cache")


class StaticCacheHttpTest(unittest.TestCase):
    """真实 HTTP 栈：缓存头 + 条件请求 304 + 路径穿越仍被挡。"""

    @classmethod
    def setUpClass(cls):
        cls.d = tempfile.mkdtemp()
        cls.storage = Storage(os.path.join(cls.d, "vigil.db"))
        cls.notifier = Notifier(cls.storage)
        cls.scheduler = Scheduler(cls.storage, cls.notifier, threading.Event())
        cls.app = VigilApp(cls.storage, cls.scheduler, cls.notifier, self_port=0)
        cls.server = VigilServer(("127.0.0.1", 0), cls.app)
        cls.port = cls.server.server_address[1]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.scheduler.stop()
        cls.storage.close()

    def _get(self, path, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            conn.request("GET", path, headers=headers or {})
            resp = conn.getresponse()
            body = resp.read()
            return resp.status, {k.lower(): v for k, v in resp.getheaders()}, body
        finally:
            conn.close()

    def _first_hashed_asset(self):
        """从当前构建产物里挑一个带 hash 的文件——名字随构建变，不能写死。"""
        for full in sorted(glob.glob(os.path.join(STATIC_DIR, "assets", "*"))):
            rel = "assets/" + os.path.basename(full)
            if _static_cache_policy(rel, os.path.splitext(rel)[1])[0].startswith("public"):
                return rel
        self.skipTest("当前构建没有带 hash 的产物")

    def test_hashed_asset_sets_immutable_and_etag(self):
        rel = self._first_hashed_asset()
        status, headers, body = self._get("/static/" + rel)
        self.assertEqual(status, 200)
        self.assertIn("immutable", headers.get("cache-control", ""))
        self.assertTrue(headers.get("etag"))
        self.assertTrue(body)

    def test_conditional_get_returns_304_without_body(self):
        rel = self._first_hashed_asset()
        _, headers, _ = self._get("/static/" + rel)
        etag = headers["etag"]
        status, headers2, body = self._get("/static/" + rel,
                                           {"If-None-Match": etag})
        self.assertEqual(status, 304)
        self.assertEqual(body, b"")
        self.assertEqual(headers2.get("content-length"), "0")

    def test_entry_html_is_not_cached(self):
        for path in ("/static/index.html", "/"):
            status, headers, _ = self._get(path)
            self.assertEqual(status, 200, path)
            self.assertEqual(headers.get("cache-control"), "no-store", path)
            self.assertNotIn("etag", headers, path)

    def test_plain_static_revalidates_with_etag(self):
        status, headers, body = self._get("/static/favicon.svg")
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("cache-control"), "no-cache")
        etag = headers.get("etag")
        self.assertTrue(etag)
        status2, _, body2 = self._get("/static/favicon.svg", {"If-None-Match": etag})
        self.assertEqual(status2, 304)
        self.assertEqual(body2, b"")

    def test_path_traversal_still_404(self):
        status, _, _ = self._get("/static/../app.py")
        self.assertEqual(status, 404)
        status, _, _ = self._get("/static/../vigil.py")
        self.assertEqual(status, 404)


class PageHtmlReadCacheTest(unittest.TestCase):
    """小窗入口 HTML 的进程内读缓存：命中不读盘、文件变了自动重读、
    缺文件回落内联兜底页。"""

    def _with_dir(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return tmp.name

    def test_cache_hit_and_invalidate_on_change(self):
        import vigil.web_pages as wp
        td = self._with_dir()
        path = os.path.join(td, "x.html")
        with open(path, "w", encoding="utf-8") as f:
            f.write("v1")
        with mock.patch.object(wp, "STATIC_DIR", td):
            wp._PAGE_CACHE.clear()
            self.addCleanup(wp._PAGE_CACHE.clear)
            self.assertEqual(wp._page_html("x.html", "fb"), "v1")
            self.assertEqual(wp._page_html("x.html", "fb"), "v1")
            time.sleep(0.02)     # 保证 mtime_ns 推进
            with open(path, "w", encoding="utf-8") as f:
                f.write("v2")
            self.assertEqual(wp._page_html("x.html", "fb"), "v2")

    def test_missing_file_returns_fallback(self):
        import vigil.web_pages as wp
        td = self._with_dir()
        with mock.patch.object(wp, "STATIC_DIR", td):
            wp._PAGE_CACHE.clear()
            self.assertEqual(wp._page_html("nope.html", "FALLBACK"), "FALLBACK")


if __name__ == "__main__":
    unittest.main()
