"""Quick Look 全局文件预览：类型判定 / 信息载荷 / CURRENT 流转 / API 契约。

选中项探测（comtypes COM）与低级键盘钩子需要真实 Explorer 焦点，无头
不可测——它们的守卫口径由实现里的注释与真实使用兜底；这里锁纯函数与
API 面。
"""
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil import peek  # noqa: E402


class ClassifyTest(unittest.TestCase):

    def test_kinds(self):
        cases = {
            "a.png": "image", "b.JPG": "image", "c.webp": "image",
            "d.mp4": "video", "e.mkv": "video",
            "f.mp3": "audio", "g.flac": "audio",
            "h.pdf": "pdf", "i.md": "text", "j.py": "text", "k.json": "text",
            "l.docx": "office", "m.xlsx": "office",
            "n.exe": "other", "o.zip": "other", "": "other",
        }
        for name, want in cases.items():
            self.assertEqual(peek.classify(os.path.join("x", name)), want, name)

    def test_classify_matches_file_manager_kind(self):
        """peek.classify 只用于钩子侧的粗判；载荷分类以 file_manager.kind_of
        为准（FmPreview 的注册表）。两份口径对常见类型必须同向，避免
        「预览页以为是文本、渲染层按 office 处理」的分裂。"""
        from vigil.tools import file_manager as fm
        # classify 的 text 吸收 fm 的 markdown/table（钩子侧不区分渲染形态）；
        # archive 同理粗判为 other（载荷与渲染以 fm 口径为准）
        alias = {"markdown": "text", "table": "text",
                 "archive": "other", "unknown": "other"}
        for name in ("a.png", "b.mp4", "c.mp3", "d.pdf", "e.md",
                     "f.docx", "g.xlsx", "h.zip", "i.csv", "j.py", "k.exe"):
            want = alias.get(fm.kind_of("x/" + name), fm.kind_of("x/" + name))
            self.assertEqual(peek.classify("x/" + name), want, name)




class ShouldSwallowTest(unittest.TestCase):
    """钩子吞键判定（纯函数）：只吞「资源管理器文件列表」的空格。

    预览窗自己的前台必须放行——否则预览悬浮在 Explorer 上方时钩子按
    「前台是 Explorer」吞键触发 Quake 收起，空格永远到不了视频
    （2026-10-25 真机）。收起只留 Esc（用户口径）。"""

    def test_explorer_file_list_swallowed(self):
        self.assertTrue(peek.should_swallow(111, "CabinetWClass", "DirectUIHWND"))

    def test_explorer_edit_focus_released(self):
        self.assertFalse(peek.should_swallow(111, "CabinetWClass", "Edit"))

    def test_other_app_released(self):
        self.assertFalse(peek.should_swallow(222, "Chrome_WidgetWin_1", ""))
        self.assertFalse(peek.should_swallow(222, "Notepad", "Edit"))

    def test_preview_alive_releases_space_unconditionally(self):
        """预览在屏时钩子对空格完全不参与：无论前台是什么（包括
        Explorer），空格都放行——媒体控制 100% 归页面，物理消除
        「空格关窗」。这是用户口径的硬保证。"""
        peek.set_alive_fn(lambda: True)
        self.addCleanup(peek.set_alive_fn, None)
        self.assertFalse(peek.should_swallow(111, "CabinetWClass", ""))
        self.assertFalse(peek.should_swallow(111, "CabinetWClass", "DirectUIHWND"))

    def test_preview_dead_normal_swallow(self):
        peek.set_alive_fn(lambda: False)
        self.addCleanup(peek.set_alive_fn, None)
        self.assertTrue(peek.should_swallow(111, "CabinetWClass", "DirectUIHWND"))

    def test_own_preview_window_released(self):
        """前台是自己的预览窗：空格归页面（媒体播放暂停），不吞。"""
        peek.set_own_hwnd(333)
        self.addCleanup(peek.set_own_hwnd, None)
        self.assertFalse(peek.should_swallow(333, "CabinetWClass", ""))
        # 别的 Explorer 照常吞
        self.assertTrue(peek.should_swallow(111, "CabinetWClass", ""))

    def test_modifier_down_releases_space(self):
        """修饰键按着时空格是组合键的一部分：无条件放行。

        Ctrl+Alt+Space 召唤启动器这类组合键必须能凑齐——低级钩子先于
        RegisterHotKey 看到按键，吞了空格对方的快捷键就永远触发不了
        （2026-10-28 用户实撞：资源管理器里按 Ctrl+Alt+Space 弹出的是预览）。
        Ctrl+Space 输入法切换 / Shift+Space 全半角 / Alt+Space 窗口菜单同理。"""
        self.assertFalse(peek.should_swallow(
            111, "CabinetWClass", "DirectUIHWND", modifier_down=True))


class NeighborTest(unittest.TestCase):
    """←/→ 切换的邻项计算（纯函数）：名称排序、首尾停住不循环、
    当前文件不在清单（刚被改名）时就近定位。"""

    def test_next_prev_and_edges(self):
        j = lambda n: os.path.join("/d", n)      # 邻项用平台分隔符拼回
        listing = [j("a.png"), j("c.txt"), j("e.mp4")]
        self.assertEqual(peek.neighbor(j("a.png"), listing, 1), j("c.txt"))
        self.assertEqual(peek.neighbor(j("c.txt"), listing, 1), j("e.mp4"))
        self.assertIsNone(peek.neighbor(j("e.mp4"), listing, 1))    # 尾部停住
        self.assertEqual(peek.neighbor(j("e.mp4"), listing, -1), j("c.txt"))
        self.assertIsNone(peek.neighbor(j("a.png"), listing, -1))   # 首部停住

    def test_unsorted_listing_and_missing_current(self):
        j = lambda n: os.path.join("/d", n)
        listing = [j("e.mp4"), j("a.png"), j("c.txt")]              # 乱序入参
        self.assertEqual(peek.neighbor(j("a.png"), listing, 1), j("c.txt"))
        # 当前文件刚被改名：next 就近取字母序靠后的
        self.assertEqual(peek.neighbor(j("b.txt"), listing, 1), j("c.txt"))
        self.assertEqual(peek.neighbor(j("b.txt"), listing, -1), j("a.png"))

    def test_empty_listing(self):
        self.assertIsNone(peek.neighbor("/d/a.png", [], 1))


class PeekApiTest(unittest.TestCase):

    def setUp(self):
        import threading
        from vigil.api import Api
        from vigil.notify import Notifier
        from vigil.scheduler import Scheduler
        from vigil.storage import Storage
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.storage = Storage(os.path.join(self.tmp.name, "t.db"))
        self.addCleanup(self.storage.close)
        self.scheduler = Scheduler(self.storage, Notifier(self.storage),
                                   threading.Event())
        self.addCleanup(self.scheduler.stop)
        self.api = Api(self.storage, self.scheduler, self.scheduler.notifier,
                       self_port=8686)
        self.addCleanup(peek.CURRENT.update, path="", paths=[], index=0, at=0.0)

    def test_fast_metadata_skips_directory_and_key_repeat_reuses_listing(self):
        root = os.path.join(self.tmp.name, "sequence")
        os.mkdir(root)
        files = [os.path.join(root, f"{i}.txt") for i in range(8)]
        for path in files:
            with open(path, "wb"):
                pass
        peek.CURRENT.update(path=files[0], paths=[files[0]])
        with mock.patch("vigil.peek.os.scandir", wraps=os.scandir) as scan:
            _, meta = self.api.peek_current(None, {"fast": ["1"]}, {})
            self.assertEqual(meta["path"], files[0])
            scan.assert_not_called()
            _, current = self.api.peek_current(None, {}, {})
            self.assertEqual(current["total"], 8)
            _, target = self.api.peek_step(None, {"count": ["5"]}, {})
            self.assertEqual(target["path"], files[5])
            self.assertEqual(target["position"], 6)
            self.assertEqual(scan.call_count, 1)
            os.remove(files[-1])
            os.utime(root, (1000000000, 1000000000))
            _, refreshed = self.api.peek_current(None, {}, {})
            self.assertEqual(refreshed["total"], 7)
            self.assertEqual(scan.call_count, 2)

    def test_multiselect_preserves_order_and_skips_deleted_files(self):
        paths = [os.path.join(self.tmp.name, n) for n in ("z.txt", "gone.txt", "a.txt")]
        for name in (paths[0], paths[2]):
            with open(name, "wb"):
                pass
        peek.CURRENT.update(path=paths[0], paths=paths)
        self.assertEqual(peek.step_file(1), paths[2])
        self.assertIsNone(peek.step_file(1))
        self.assertEqual(peek.step_file(-1), paths[0])

    def test_current_with_text_file(self):
        """载荷是 path_info 形状（FmPreview 直接吃）；文本内容经
        /api/files/text 由会话白名单放行（peek_current 顺手登记）。"""
        p = os.path.join(self.tmp.name, "hello.txt")
        with open(p, "w", encoding="utf-8") as f:
            f.write("你好世界")
        peek.CURRENT.update(path=p, at=1.0)
        code, d = self.api.peek_current(None, {}, {})
        self.assertEqual(code, 200)
        self.assertTrue(d["ok"])
        self.assertEqual(d["kind"], "text")     # file_manager 分类口径
        self.assertEqual(d["ext"], ".txt")
        self.assertIn("/api/files/raw?path=", d["url"])
        # FmPreview 的 TextPane 拉 /api/files/text：同一白名单必须放行
        code2, t = self.api.files_text(None, {"path": [p]}, {})
        self.assertEqual(code2, 200)
        self.assertEqual(t["text"], "你好世界")


    def test_dismiss_via_http_channel(self):
        """Esc 的 HTTP 关闭通道：桌面壳未注入时 no-op（ok=False），
        注入后调到回调（PeekPopup.dismiss 真销毁的返回值透传）。"""
        peek.CURRENT.update(path="", at=0.0)
        called = {}
        peek.set_dismiss(lambda: called.setdefault("hit", True) or True)
        self.addCleanup(peek.set_dismiss, None)
        code, d = self.api.peek_dismiss(None, {}, {})
        self.assertEqual(code, 200)
        self.assertTrue(d["ok"])
        self.assertTrue(called.get("hit"))

    def test_dismiss_without_callback_is_noop(self):
        code, d = self.api.peek_dismiss(None, {}, {})
        self.assertEqual(code, 200)
        self.assertFalse(d["ok"])

    def test_step_switches_and_allows_new_file(self):
        """←/→ 切换：CURRENT 更新、载荷为新文件、白名单放行新文件
        （切到哪放行哪，权限面不因可切换而变大）。"""
        d = os.path.join(self.tmp.name, "stepdir")
        os.makedirs(d)
        for name, body in (("a.txt", "AAA"), ("b.txt", "BBB"), ("c.txt", "CCC")):
            with open(os.path.join(d, name), "w", encoding="utf-8") as f:
                f.write(body)
        peek.CURRENT.update(path=os.path.join(d, "a.txt"), at=1.0)
        code, info = self.api.peek_step(None, {"dir": ["next"]}, {})
        self.assertEqual(code, 200)
        self.assertFalse(info.get("edge"))
        self.assertEqual(info["name"], "b.txt")
        self.assertEqual(info["kind"], "text")
        # 新文件已被放行：/api/files/text 直读成功
        code2, t = self.api.files_text(
            None, {"path": [info["path"].replace('/', os.sep)]}, {})
        self.assertEqual(code2, 200)
        self.assertEqual(t["text"], "BBB")
        # CURRENT 已跟进：下一次 step 从 b 继续
        _, info2 = self.api.peek_step(None, {"dir": ["next"]}, {})
        self.assertEqual(info2["name"], "c.txt")

    def test_step_edge_at_ends(self):
        d = os.path.join(self.tmp.name, "edgedir")
        os.makedirs(d)
        with open(os.path.join(d, "only.txt"), "w", encoding="utf-8") as f:
            f.write("only")
        peek.CURRENT.update(path=os.path.join(d, "only.txt"), at=1.0)
        _, d1 = self.api.peek_step(None, {"dir": ["next"]}, {})
        self.assertTrue(d1.get("edge"))
        _, d2 = self.api.peek_step(None, {"dir": ["prev"]}, {})
        self.assertTrue(d2.get("edge"))

    def test_current_missing_target(self):
        peek.CURRENT.update(path="", at=0.0)
        code, d = self.api.peek_current(None, {}, {})
        self.assertEqual(code, 200)
        self.assertFalse(d["ok"])

    def test_current_dead_path(self):
        peek.CURRENT.update(path=os.path.join(self.tmp.name, "gone.txt"), at=1.0)
        _, d = self.api.peek_current(None, {}, {})
        self.assertFalse(d["ok"])

    def test_raw_stream_allowed_after_current(self):
        """CURRENT 命中后该文件进会话媒体白名单，/api/files/raw 可流式读取。"""
        import http.client
        from urllib.parse import quote

        from vigil.app import VigilApp, VigilServer
        p = os.path.join(self.tmp.name, "img.png")
        with open(p, "wb") as f:
            f.write(b"\x89PNG\r\n\x1a\nfake")
        peek.CURRENT.update(path=p, at=1.0)
        _, d = self.api.peek_current(None, {}, {})
        self.assertTrue(d["ok"])
        server = VigilServer(("127.0.0.1", 0), VigilApp(
            self.storage, self.scheduler, self.scheduler.notifier))
        thread = __import__("threading").Thread(target=server.serve_forever,
                                                daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        port = server.server_address[1]
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        self.addCleanup(conn.close)
        conn.request("GET", "/api/files/raw?path=" + quote(p))
        resp = conn.getresponse()
        self.assertEqual(resp.status, 200)
        self.assertEqual(resp.read(), b"\x89PNG\r\n\x1a\nfake")


class PeekSettingsTest(unittest.TestCase):

    def test_files_view_carries_peek_enabled(self):
        from vigil.settings_contract import files_view
        self.assertIs(files_view({}).get("peek_enabled"), True)
        self.assertIs(files_view({"peek_enabled": False})["peek_enabled"], False)
        # 文件页内联保存（只带索引键）不许把开关弄丢
        cur = files_view({"peek_enabled": False})
        cur.update({"auto_interval_min": 120})
        self.assertIs(files_view(cur)["peek_enabled"], False)


class PeekSizingTest(unittest.TestCase):

    def test_preview_profiles_and_sizes(self):
        self.assertEqual(peek.preview_profile("song.mp3"), "audio")
        self.assertEqual(peek.preview_profile("sheet.xlsx"), "xlsx")
        self.assertEqual(peek.preview_profile("deck.pptx"), "pptx")
        self.assertEqual(peek.preview_profile("doc.docx"), "docx")
        self.assertEqual(peek.preview_profile("bundle.zip"), "archive")
        self.assertEqual(peek.preview_profile("data.csv"), "table")
        self.assertEqual(peek.preview_profile("app.py"), "text")
        self.assertEqual(peek.preview_profile("report.pdf"), "pdf")
        self.assertEqual(peek.preview_profile("photo.png"), "image")
        self.assertEqual(peek.preview_profile("clip.mp4"), "video")
        self.assertEqual(peek.preview_profile("blob.bin"), "other")

        # 1920x1040 工作区：音频紧凑、表格宽、PDF 偏高
        aw, ah = peek.preferred_window_size("song.mp3", 1920, 1040)
        xw, xh = peek.preferred_window_size("sheet.xlsx", 1920, 1040)
        pw, ph = peek.preferred_window_size("report.pdf", 1920, 1040)
        self.assertLess(aw, xw)
        self.assertLess(ah, ph)
        self.assertGreaterEqual(xw, 1200)
        self.assertGreaterEqual(ph, 860)

        # 横图宽、竖图高
        lw, lh = peek.preferred_window_size("wide.png", 1920, 1040, image_size=(2560, 1440))
        tw, th = peek.preferred_window_size("tall.png", 1920, 1040, image_size=(1080, 1920))
        self.assertGreater(lw, lh)
        self.assertGreater(th, tw)

        # 极小屏钳制不越界
        sw, sh = peek.preferred_window_size("sheet.xlsx", 1024, 600)
        self.assertLessEqual(sw, int(1024 * 0.88))
        self.assertLessEqual(sh, int(600 * 0.90))

    def test_toggle_expand_roundtrip(self):
        from types import SimpleNamespace
        from unittest.mock import Mock, patch
        from vigil.desktop import peek_window as pw

        api_factory = SimpleNamespace(drag_pos={"peek": (1, 2)}, drag_at={"peek": 3.0})
        popup = pw.PeekPopup("http://localhost", SimpleNamespace(key="peek", path="/preview", width=1200, height=840), api_factory, Mock())
        win = popup._win = Mock()
        win.x, win.y, win.width, win.height = 200, 120, 1100, 800
        with patch.object(pw.win32, "window_hwnd", return_value=42), \
                patch.object(pw.win32, "window_work_area_logical", return_value=(0, 0, 1920, 1040)):
            r1 = popup.toggle_expand()
            self.assertEqual(r1, {"ok": True, "expanded": True})
            win.move.assert_called_with(8, 8)
            win.resize.assert_called_with(1904, 1024)
            r2 = popup.toggle_expand()
            self.assertEqual(r2, {"ok": True, "expanded": False})
            win.move.assert_called_with(200, 120)
            win.resize.assert_called_with(1100, 800)


if __name__ == "__main__":
    unittest.main()
