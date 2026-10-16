"""OCR / 截图工具：状态探测与 base64 编解码（不真截图、不真 OCR）。"""
import importlib.util
import os
import sys
import unittest
import unittest.mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil.tools import ocr_tools

HAS_PIL = importlib.util.find_spec("PIL") is not None


class OcrToolsTest(unittest.TestCase):
    def test_status_shape(self):
        d = ocr_tools.ocr_status()
        self.assertIn("available", d)
        self.assertIn("engines", d)

    def test_base64_roundtrip(self):
        png = b"\x89PNG\r\n\x1a\n" + b"x" * 32
        b64 = ocr_tools.png_to_base64(png)
        self.assertEqual(ocr_tools.base64_to_bytes(b64), png)
        self.assertEqual(ocr_tools.base64_to_bytes("data:image/png;base64," + b64), png)

    def test_bad_base64(self):
        with self.assertRaises(ocr_tools.OcrError):
            ocr_tools.base64_to_bytes("!!!not-b64")


@unittest.skipUnless(HAS_PIL, "需要 Pillow")
class RenderAnnotationsTest(unittest.TestCase):
    """标注烙图：矩形描边落在坐标上、裁剪原点平移正确、马赛克区域被像素化。"""

    def _img(self):
        from PIL import Image
        return Image.new("RGB", (100, 100), "white")

    def test_rect_border_rendered(self):
        from vigil.tools.ocr_tools import _render_annotations
        out = _render_annotations(self._img(), [
            {"type": "rect", "x0": 10, "y0": 10, "x1": 50, "y1": 40,
             "color": "#ff0000"}], 0, 0)
        self.assertEqual(out.size, (100, 100))
        px = out.getpixel((11, 25))          # 左描边（宽 3）中点
        self.assertGreater(px[0], 180)       # 偏红
        self.assertLess(px[1], 120)

    def test_origin_offset(self):
        from vigil.tools.ocr_tools import _render_annotations
        base = self._img()
        annot = {"type": "rect", "x0": 10, "y0": 10, "x1": 50, "y1": 40,
                 "color": "#ff0000"}
        out = _render_annotations(base.crop((5, 5, 55, 45)), [annot], 5, 5)
        self.assertEqual(out.size, (50, 40))
        px = out.getpixel((6, 20))           # 屏幕坐标 (11,25) → 裁剪坐标 (6,20)
        self.assertGreater(px[0], 180)

    def test_mosaic_pixelates(self):
        from vigil.tools.ocr_tools import _render_annotations
        img = self._img()
        for x in range(30, 70):
            for y in range(30, 70):
                img.putpixel((x, y), (x * 4 % 256, y * 4 % 256, 128))
        out = _render_annotations(img, [
            {"type": "mosaic", "x0": 30, "y0": 30, "x1": 70, "y1": 70}], 0, 0)
        # 像素化后细节丢失：小区域内部不再等于原值
        self.assertNotEqual(out.getpixel((35, 35)), img.getpixel((35, 35)))

    def test_unknown_type_no_crash(self):
        from vigil.tools.ocr_tools import _render_annotations
        out = _render_annotations(self._img(), [{"type": "???", "x0": 0}], 0, 0)
        self.assertEqual(out.size, (100, 100))


class SnipCanvasColorTest(unittest.TestCase):
    """tkinter 颜色不支持 8 位 #RRGGBBAA——混入即在交互时 TclError 崩回调
    （曾把工具条炸成花屏、吞掉确认按钮）。锁定为源码级禁用。"""

    def test_no_alpha_hex_colors(self):
        import inspect
        import re
        from vigil.tools import ocr_tools
        src = inspect.getsource(ocr_tools)
        bad = re.findall(r'["\']#[0-9a-fA-F]{8}["\']', src)
        self.assertEqual(bad, [], f"tk 颜色不允许 8 位 alpha：{bad}")


class SnipPhotoImageMasterTest(unittest.TestCase):
    """PhotoImage 不传 master 会绑到 tkinter 跨线程全局 _default_root：
    钉图窗口活着时再截图，图片挂到钉图解释器上，create_image 直接
    "image doesn't exist"。锁定为必须显式 master=。"""

    def test_photomaster_always_explicit(self):
        import inspect
        import re
        from vigil.tools import ocr_tools
        src = inspect.getsource(ocr_tools)
        for m in re.finditer(r"ImageTk\.PhotoImage\(([^)]*)\)", src, re.S):
            self.assertIn("master=", m.group(1),
                          f"PhotoImage 缺 master={m.group(0)}")


class SnipOcrPanelMultiMonitorTest(unittest.TestCase):
    """识别结果浮窗（show_ocr_panel）定位必须带虚拟屏原点 (vx,vy) 偏移：
    选区坐标是画布坐标（相对虚拟屏原点），结果窗要屏幕坐标。多显示器下
    副屏在主屏左/上时虚拟原点为负，漏加偏移结果窗就整体错开一块屏宽度，
    不跟着截图走（prompt_text_input 的坐标折算就是正确写法）。
    折算收口在 show_ocr_panel 一处，antd 小窗 / Tk 兜底两条渲染路共用。"""

    def test_panel_geometry_offsets_virtual_origin(self):
        import inspect
        from vigil.tools import ocr_tools
        src = inspect.getsource(ocr_tools)
        seg = src.split("def show_ocr_panel", 1)[1].split("\n        def ", 1)[0]
        self.assertIn('"x": px + vx', seg,
                      "OCR 结果窗屏幕坐标漏加虚拟屏原点偏移（多显示器不跟随截图）")
        self.assertIn('"y": py + vy', seg,
                      "OCR 结果窗屏幕坐标漏加虚拟屏原点偏移（多显示器不跟随截图）")


class DragTargetTest(unittest.TestCase):
    """拖动选区的绝对定位算法（真 bug 回归锁）：

    曾经把「当前指针 − 按下点」累加到已被上个事件更新过的位置上，选区
    每个事件都多走一截、甩开鼠标越跑越偏。_drag_target 必须以按下时
    记录的基准 (base/press) 做绝对定位。"""

    def test_follows_mouse_exactly_without_accumulation(self):
        base, press = 50, 100        # 按下时：选区原点 50、指针 100
        # 连续拖动事件（每步 +2）：位置必须严格 = base + (cur - press)
        for i, cur in enumerate(range(102, 112, 2)):
            x = ocr_tools._drag_target(base, press, cur, 20, 200)
            self.assertEqual(x, 50 + (cur - 100), f"第 {i + 1} 拖动事件位置漂移")

    def test_clamps_to_bounds(self):
        # 往左拖过头：钳在 0；往右拖过头：钳在 limit - extent
        self.assertEqual(ocr_tools._drag_target(50, 100, 0, 20, 200), 0)
        self.assertEqual(ocr_tools._drag_target(50, 100, 400, 20, 200), 180)

    def test_grab_offset_preserved(self):
        # 抓在选区中间拖动：抓点偏移保持不变（跟手）
        base, press = 30, 140       # 抓点在选区内偏右 110
        x = ocr_tools._drag_target(base, press, 150, 20, 200)
        self.assertEqual(x, 40)     # 指针 +10，选区 +10


class OcrPanelDispatchTest(unittest.TestCase):
    """识别结果窗分发：antd 小窗优先，缺席/打开失败回 Tk 兜底。"""

    def tearDown(self):
        ocr_tools.set_panel_opener(None)

    def test_opener_preferred_and_handle_returned(self):
        calls = {}

        def opener(text, err, geom):
            calls["args"] = (text, err, geom)
            return object()          # 有 close() 的句柄

        ocr_tools.set_panel_opener(opener)
        with unittest.mock.patch.object(ocr_tools, "_show_result_panel_tk") as tk:
            handle = ocr_tools._open_result_panel("你好", "", {"x": 1, "y": 2,
                                                              "w": 480, "h": 320})
        self.assertIsNotNone(handle)
        self.assertEqual(calls["args"][0], "你好")
        self.assertEqual(calls["args"][2]["x"], 1)
        tk.assert_not_called()

    def test_opener_none_falls_back_to_tk(self):
        ocr_tools.set_panel_opener(None)
        with unittest.mock.patch.object(ocr_tools, "_show_result_panel_tk") as tk:
            handle = ocr_tools._open_result_panel("你好", "", {})
        self.assertIsNone(handle)
        tk.assert_called_once()

    def test_opener_failure_falls_back_to_tk(self):
        def opener(text, err, geom):
            raise RuntimeError("webview 不可用")

        ocr_tools.set_panel_opener(opener)
        with unittest.mock.patch.object(ocr_tools, "_show_result_panel_tk") as tk:
            handle = ocr_tools._open_result_panel("你好", "", {})
        self.assertIsNone(handle)
        tk.assert_called_once()

    def test_opener_returning_none_falls_back_to_tk(self):
        ocr_tools.set_panel_opener(lambda text, err, geom: None)
        with unittest.mock.patch.object(ocr_tools, "_show_result_panel_tk") as tk:
            ocr_tools._open_result_panel("你好", "", {})
        tk.assert_called_once()


class OcrPanelDesignTokenTest(unittest.TestCase):
    """识别结果窗配色必须取自前端设计令牌（frontend/src/styles/base.css 的
    [data-theme="dark"]——面板悬浮在压暗截图上走黑夜令牌）。两边一起改，
    防止 Tk 面板和 Web 界面漂移成两套设计语言。"""

    def _dark_token(self, name):
        import re
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        path = os.path.join(root, "frontend", "src", "styles", "base.css")
        with open(path, encoding="utf-8") as f:
            css = f.read()
        dark = css.split('html[data-theme="dark"]', 1)[1]
        m = re.search(r"--%s:\s*(#[0-9a-fA-F]{6})" % re.escape(name), dark)
        self.assertIsNotNone(m, f"base.css 黑夜主题缺 --{name}")
        return m.group(1).lower()

    def test_panel_tokens_match_dark_theme(self):
        from vigil.tools import ocr_tools
        pairs = [("_PN_CARD", "card"), ("_PN_BORDER", "border"),
                 ("_PN_TEXT", "text"), ("_PN_TEXT2", "text2"),
                 ("_PN_TEXT3", "text3"), ("_PN_PRIMARY", "primary"),
                 ("_PN_PRIMARY_HOVER", "primary-hover"), ("_PN_HOVER", "hover")]
        for attr, token in pairs:
            self.assertEqual(getattr(ocr_tools, attr).lower(),
                             self._dark_token(token),
                             f"ocr_tools.{attr} 与 base.css --{token} 不一致")


class OcrPanelWiringContractTest(unittest.TestCase):
    """识字结果窗 antd 化的接线契约：desktop GUI 注入打开器、前端小窗入口
    在构建表里、打开器加载的就是那个入口（防三处漂移成两套窗）。"""

    def _read(self, *parts):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(root, *parts), encoding="utf-8") as f:
            return f.read()

    def test_desktop_injects_panel_opener(self):
        src = self._read("vigil", "desktop", "__init__.py")
        self.assertIn("set_panel_opener", src,
                      "desktop.py 未注入识别结果窗打开器（识字面板会退回 Tk）")
        self.assertIn("ocr_panel", src)

    def test_frontend_entry_registered(self):
        vite = self._read("frontend", "vite.config.js")
        self.assertIn("ocr-panel.html", vite, "vite 构建表缺 ocr-panel.html 入口")
        html = self._read("frontend", "ocr-panel.html")
        self.assertIn("/src/entries/ocr-panel.jsx", html)

    def test_opener_loads_frontend_entry(self):
        src = self._read("vigil", "desktop", "ocr_panel.py")
        self.assertIn("/static/ocr-panel.html", src,
                      "打开器加载的小窗地址与前端入口不一致")

    def test_panel_window_not_draggable(self):
        """无边框窗必须显式关 easy_drag（pywebview 默认 True＝任意位置按住拖动
        都移窗，文本选区都会拽走窗口）；定位由 _place 摆，窗不许拖。"""
        src = self._read("vigil", "desktop", "ocr_panel.py")
        self.assertIn("easy_drag=False", src)

    def test_forced_dark_panel_does_not_poison_shared_theme(self):
        """识字面板强制深色，但不许写共享的 localStorage 主题快取：桌面所有窗口
        共用一份 WebView2 存储（private_mode=False + storage_path），同源小窗写进去
        会被主窗 watchTheme 当成「用户切了主题」，接着 reportTheme 落库
        app.theme=dark——截图一次，整个界面永久变深色（2026-10 真实反馈）。"""
        src = self._read("frontend", "src", "entries", "ocr-panel.jsx")
        self.assertIn("applyTheme('dark', { persist: false })", src)
        util = self._read("frontend", "src", "lib", "util.js")
        self.assertIn("persist = true", util)
        self.assertIn("if (!persist) return t;", util)

    def test_result_panel_waits_for_js_bridge(self):
        """取识别文字必须等桥真的能用：一次性调用失败就降级读 URL，而生产路径
        URL 里根本没有文字 → 第一次识字显示「未识别到文字」（2026-10 真实反馈）。
        要求：有等待预算 + 单次调用超时（未就绪的 Promise 可能永不 settle）。"""
        src = self._read("frontend", "src", "components", "OcrResultPanel.jsx")
        self.assertIn("BRIDGE_WAIT_MS", src)
        self.assertIn("CALL_TIMEOUT_MS", src)
        self.assertIn("isResult", src)

    def test_panel_layout_does_not_use_percent_height_chain(self):
        """面板必须 position:fixed 直接铺视口——antd <App> 在 #root 与面板之间
        包一层 .ant-app（高度 auto），height:100% 链在它那儿断掉，面板会塌成
        内容高（正文被折叠）。"""
        css = self._read("frontend", "src", "styles", "ocr-panel.css")
        seg = css.split(".ocrp {", 1)[1].split("}", 1)[0]
        self.assertIn("position: fixed", seg,
                      ".ocrp 不再是 position:fixed——百分比高度链会随 antd 包装层塌陷")
        self.assertIn("inset: 0", seg)


class OcrInstallApiTest(unittest.TestCase):
    """一键安装端点：已装 rapidocr 时直接短路返回就绪；
    路由必须注册（防契约漂移）。未装 rapidocr 的环境跳过——
    真跑安装会触发 pip 下载，不属于单元测试。"""

    def test_short_circuit_when_ready(self):
        import importlib.util
        if importlib.util.find_spec("rapidocr_onnxruntime") is None:
            self.skipTest("rapidocr 未安装")
        from vigil.api.ocr import OcrApiMixin
        code, body = OcrApiMixin().ocr_install(None, None, {})
        self.assertEqual(code, 200)
        self.assertTrue(body["ok"])
        self.assertIn("就绪", body["message"])

    def test_route_registered(self):
        import inspect
        from vigil import api
        # routes 是实例属性，取源码里的字面路由表做契约检查
        self.assertIn("^/api/ocr/install$", inspect.getsource(api.Api.__init__))


class SnipClipboardNativeTest(unittest.TestCase):
    """截图/识字的剪贴板写入必须走原生直写（clipboard.write_*），不许起子进程：
    曾经拉起 powershell.exe 写剪贴板，启动 + 加载 WinForms/Drawing 实测 0.5~1.5s，
    且 subprocess.run 阻塞 Tk 主线程——截图点「确认」后遮罩卡 ~1s 才收就是它。
    写失败必须降级（图片存文件），不许静默丢截图。"""

    def test_copy_image_delegates_without_subprocess(self):
        from vigil import clipboard
        calls = []
        with unittest.mock.patch.object(
                clipboard, "write_image",
                side_effect=lambda img: calls.append(img) or True):
            with unittest.mock.patch.object(
                    ocr_tools.subprocess, "run",
                    side_effect=AssertionError("剪贴板写入不许起子进程")):
                ok = ocr_tools._copy_image_clipboard(object())
        self.assertTrue(ok)
        self.assertEqual(len(calls), 1)

    def test_copy_image_falls_back_to_file(self):
        from vigil import clipboard
        saved = []
        with unittest.mock.patch.object(clipboard, "write_image", return_value=False):
            with unittest.mock.patch.object(
                    ocr_tools, "_save_image_file",
                    side_effect=lambda img: saved.append(img) or "C:/x.png"):
                ok = ocr_tools._copy_image_clipboard(object())
        self.assertFalse(ok)
        self.assertEqual(len(saved), 1)

    def test_copy_text_delegates_without_subprocess(self):
        from vigil import clipboard
        calls = []
        with unittest.mock.patch.object(
                clipboard, "write_text",
                side_effect=lambda t: calls.append(t) or True):
            with unittest.mock.patch.object(
                    ocr_tools.subprocess, "run",
                    side_effect=AssertionError("剪贴板写入不许起子进程")):
                ok = ocr_tools._copy_text_clipboard("hello")
        self.assertTrue(ok)
        self.assertEqual(calls, ["hello"])
        self.assertFalse(ocr_tools._copy_text_clipboard(""))


class SnipTextCommitContractTest(unittest.TestCase):
    """文字标注不许丢 + 标注可编辑的接线契约（源码级，Tk 闭环无头测不了）：

    失焦=提交（点击别处不再消失）、动作/取消前先落盘、双击再编辑、Delete 删除。"""

    def _src(self):
        import inspect
        return inspect.getsource(ocr_tools)

    def test_focus_out_commits_text(self):
        # 曾经只绑 Return/Esc：点击别处输入框被丢弃，打的字直接消失（真反馈）
        self.assertIn('entry.bind("<FocusOut>", on_focus_out)', self._src())

    def test_pending_text_flushed_before_action(self):
        src = self._src()
        self.assertIn("flush_text_prompt()          # 正在输入的文字先落盘，绝不静默丢", src)
        self.assertIn("flush_text_prompt()          # 正在输入的文字先落盘，再执行动作", src)

    def test_double_click_edits_text(self):
        self.assertIn('canvas.bind("<Double-Button-1>", on_double)', self._src())

    def test_delete_key_removes_selected_annot(self):
        src = self._src()
        self.assertIn('root.bind("<Delete>", on_delete)', src)
        self.assertIn('root.bind("<BackSpace>", on_delete)', src)


class SnipPanelRegressionContractTest(unittest.TestCase):
    """识字结果窗「不出现」事故的防回归契约（2026-10 真实反馈）：

    ① 摆位线程不许在隐藏窗上调 evaluate_js——JS 永不回包时 win.show() 永远
    执行不到，现象是「面板不出现、日志零报错」；dpr 必须走 Win32；
    ② flush_text_prompt 是每次点击的必经路，commit 抛错只许记日志并清挂起
    输入框，绝不能把工具条点击整个打断（识字按钮从此点了没反应）；
    ③ 识字结果回不到主线程时必须自愈 ocr_busy 并留痕（按钮不许永久卡死）。"""

    def _src(self, *parts):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(root, *parts), encoding="utf-8") as f:
            return f.read()

    def test_place_takes_dpr_without_evaluate_js(self):
        src = self._src("vigil", "desktop", "ocr_panel.py")
        place = src[src.index("def _place"):]
        self.assertNotIn("win.evaluate_js", place,
                         "摆位不许依赖页面 JS（隐藏窗 evaluate_js 可能永不返回）")
        self.assertIn("GetDpiForWindow", place)

    def test_flush_text_prompt_never_breaks_clicks(self):
        src = self._src("vigil", "tools", "ocr_tools.py")
        block = src[src.index("def flush_text_prompt"):]
        block = block[:block.index("def ", 1)]
        self.assertIn("except Exception", block)
        self.assertIn('st["text_prompt"] = None', block)

    def test_do_ocr_selfheals_when_thread_cannot_report(self):
        src = self._src("vigil", "tools", "ocr_tools.py")
        block = src[src.index("def do_ocr"):]
        block = block[:block.index("def show_ocr_panel")]
        self.assertIn('st["ocr_busy"] = False', block)
        self.assertIn("log.exception", block)


if __name__ == "__main__":
    unittest.main()
