"""OCR / 截图工具：状态探测与 base64 编解码（不真截图、不真 OCR）。"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil import ocr_tools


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


class RenderAnnotationsTest(unittest.TestCase):
    """标注烙图：矩形描边落在坐标上、裁剪原点平移正确、马赛克区域被像素化。"""

    def _img(self):
        from PIL import Image
        return Image.new("RGB", (100, 100), "white")

    def test_rect_border_rendered(self):
        from vigil.ocr_tools import _render_annotations
        out = _render_annotations(self._img(), [
            {"type": "rect", "x0": 10, "y0": 10, "x1": 50, "y1": 40,
             "color": "#ff0000"}], 0, 0)
        self.assertEqual(out.size, (100, 100))
        px = out.getpixel((11, 25))          # 左描边（宽 3）中点
        self.assertGreater(px[0], 180)       # 偏红
        self.assertLess(px[1], 120)

    def test_origin_offset(self):
        from vigil.ocr_tools import _render_annotations
        base = self._img()
        annot = {"type": "rect", "x0": 10, "y0": 10, "x1": 50, "y1": 40,
                 "color": "#ff0000"}
        out = _render_annotations(base.crop((5, 5, 55, 45)), [annot], 5, 5)
        self.assertEqual(out.size, (50, 40))
        px = out.getpixel((6, 20))           # 屏幕坐标 (11,25) → 裁剪坐标 (6,20)
        self.assertGreater(px[0], 180)

    def test_mosaic_pixelates(self):
        from vigil.ocr_tools import _render_annotations
        img = self._img()
        for x in range(30, 70):
            for y in range(30, 70):
                img.putpixel((x, y), (x * 4 % 256, y * 4 % 256, 128))
        out = _render_annotations(img, [
            {"type": "mosaic", "x0": 30, "y0": 30, "x1": 70, "y1": 70}], 0, 0)
        # 像素化后细节丢失：小区域内部不再等于原值
        self.assertNotEqual(out.getpixel((35, 35)), img.getpixel((35, 35)))

    def test_unknown_type_no_crash(self):
        from vigil.ocr_tools import _render_annotations
        out = _render_annotations(self._img(), [{"type": "???", "x0": 0}], 0, 0)
        self.assertEqual(out.size, (100, 100))


class SnipCanvasColorTest(unittest.TestCase):
    """tkinter 颜色不支持 8 位 #RRGGBBAA——混入即在交互时 TclError 崩回调
    （曾把工具条炸成花屏、吞掉确认按钮）。锁定为源码级禁用。"""

    def test_no_alpha_hex_colors(self):
        import inspect
        import re
        from vigil import ocr_tools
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
        from vigil import ocr_tools
        src = inspect.getsource(ocr_tools)
        for m in re.finditer(r"ImageTk\.PhotoImage\(([^)]*)\)", src, re.S):
            self.assertIn("master=", m.group(1),
                          f"PhotoImage 缺 master={m.group(0)}")


class SnipOcrPanelMultiMonitorTest(unittest.TestCase):
    """识别结果浮窗（show_ocr_panel）定位必须带虚拟屏原点 (vx,vy) 偏移：
    选区坐标是画布坐标（相对虚拟屏原点），geometry 要屏幕坐标。多显示器下
    副屏在主屏左/上时虚拟原点为负，漏加偏移结果窗就整体错开一块屏宽度，
    不跟着截图走（prompt_text_input 的 geometry 就是正确写法）。"""

    def test_panel_geometry_offsets_virtual_origin(self):
        import inspect
        from vigil import ocr_tools
        src = inspect.getsource(ocr_tools)
        seg = src.split("def show_ocr_panel", 1)[1].split("\n        def ", 1)[0]
        self.assertIn("win.geometry(f\"{w}x{h}+{px + vx}+{py + vy}\")", seg,
                      "OCR 结果窗 geometry 漏加虚拟屏原点偏移（多显示器不跟随截图）")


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
        from vigil import ocr_tools
        pairs = [("_PN_CARD", "card"), ("_PN_BORDER", "border"),
                 ("_PN_TEXT", "text"), ("_PN_TEXT2", "text2"),
                 ("_PN_TEXT3", "text3"), ("_PN_PRIMARY", "primary"),
                 ("_PN_PRIMARY_HOVER", "primary-hover"), ("_PN_HOVER", "hover")]
        for attr, token in pairs:
            self.assertEqual(getattr(ocr_tools, attr).lower(),
                             self._dark_token(token),
                             f"ocr_tools.{attr} 与 base.css --{token} 不一致")


class OcrInstallApiTest(unittest.TestCase):
    """一键安装端点：已装 rapidocr 时直接短路返回就绪；
    路由必须注册（防契约漂移）。未装 rapidocr 的环境跳过——
    真跑安装会触发 pip 下载，不属于单元测试。"""

    def test_short_circuit_when_ready(self):
        import importlib.util
        if importlib.util.find_spec("rapidocr_onnxruntime") is None:
            self.skipTest("rapidocr 未安装")
        from vigil.api_ocr import OcrApiMixin
        code, body = OcrApiMixin().ocr_install(None, None, {})
        self.assertEqual(code, 200)
        self.assertTrue(body["ok"])
        self.assertIn("就绪", body["message"])

    def test_route_registered(self):
        import inspect
        from vigil import api
        # routes 是实例属性，取源码里的字面路由表做契约检查
        self.assertIn("^/api/ocr/install$", inspect.getsource(api.Api.__init__))


if __name__ == "__main__":
    unittest.main()
