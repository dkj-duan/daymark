"""录制页「屏幕预览」版式契约：比例必须真实、画面必须完整。

背景（2026-10-14）：用户报「预览被拉伸、显示不完整」。
真因不是 CSS 没写对，而是 **flex-shrink 覆盖了 aspect-ratio**：
.rec-mon-list 是定高（flex:1）的纵向 flex 容器，.rec-mon 默认 flex-shrink:1，
于是每张卡片被压扁，.rec-mon-shot 从 16:9 被压成约 4:1，object-fit:cover
再一裁就成了「显示不完整」；而且内容永远不溢出，.rec-mon-list 的
overflow-y:auto 也永远不会滚动。单屏 / 窗口够高时看不出来。

这组测试盯住三件事：卡片不收缩、比例按屏幕真实宽高、图片不裁切。
"""
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_CSS = os.path.join(_ROOT, "frontend", "src", "styles", "record.css")
_JSX = os.path.join(_ROOT, "frontend", "src", "pages", "RecordPage.jsx")
_ASSETS = os.path.join(_ROOT, "vigil", "static", "assets")


def _rule(text: str, selector: str) -> str:
    """取 CSS 中某个选择器的声明体（不做级联，只看字面）。"""
    m = re.search(re.escape(selector) + r"\s*\{([^}]*)\}", text)
    if not m:
        raise AssertionError(f"找不到选择器 {selector}")
    return m.group(1)


def _decls(body: str) -> str:
    """压掉空白，便于子串断言。"""
    return re.sub(r"\s+", " ", body).strip()


class MonitorPreviewCssTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(_CSS, encoding="utf-8") as f:
            cls.css = f.read()

    def test_monitor_card_never_shrinks(self):
        """.rec-mon 必须 flex:none——否则定高的列表会把它压扁。"""
        body = _decls(_rule(self.css, ".rec-mon"))
        self.assertIn("flex: none", body)

    def test_shot_never_shrinks(self):
        body = _decls(_rule(self.css, ".rec-mon-shot"))
        self.assertIn("flex: none", body)

    def test_shot_keeps_fallback_aspect_ratio(self):
        """内联比例拿不到时（老数据 / 异常）仍要有兜底比例。"""
        body = _decls(_rule(self.css, ".rec-mon-shot"))
        self.assertIn("aspect-ratio: 16 / 9", body)

    def test_preview_image_is_contained_not_cropped(self):
        """contain：宁可留边也不裁画面。cover 会切掉上下。"""
        body = _decls(_rule(self.css, ".rec-mon-shot img"))
        self.assertIn("object-fit: contain", body)
        self.assertNotIn("object-fit: cover", body)

    def test_list_can_scroll(self):
        """卡片不收缩后，内容会真的溢出——列表必须能滚。"""
        body = _decls(_rule(self.css, ".rec-mon-list"))
        self.assertIn("overflow-y: auto", body)
        self.assertIn("min-height: 0", body)


class MonitorPreviewJsxTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(_JSX, encoding="utf-8") as f:
            cls.jsx = f.read()

    def test_shot_ratio_comes_from_real_monitor_size(self):
        """预览框比例必须来自 m.w / m.h，不能写死 16:9。"""
        self.assertIn("aspectRatio", self.jsx)
        self.assertRegex(self.jsx, r"aspectRatio:\s*`\$\{m\.w\}\s*/\s*\$\{m\.h\}`")

    def test_shot_has_no_hardcoded_ratio(self):
        self.assertNotRegex(self.jsx, r"aspectRatio:\s*['\"]16\s*/\s*9")


class BuiltAssetTest(unittest.TestCase):
    """构建产物必须跟上源码，否则改了半天页面还是旧的。"""

    def _record_css(self):
        if not os.path.isdir(_ASSETS):
            self.skipTest("未构建（vigil/static/assets 不存在）")
        hits = [f for f in os.listdir(_ASSETS)
                if f.startswith("RecordPage-") and f.endswith(".css")]
        if not hits:
            self.skipTest("未构建出 RecordPage css")
        # 同名多份说明构建产物有残留，取最新的一份
        hits.sort(key=lambda f: os.path.getmtime(os.path.join(_ASSETS, f)))
        with open(os.path.join(_ASSETS, hits[-1]), encoding="utf-8") as f:
            return f.read()

    def test_built_css_has_the_fix(self):
        css = self._record_css()
        self.assertIn("flex:none", _decls(_rule(css, ".rec-mon")))
        self.assertIn("object-fit:contain", _decls(_rule(css, ".rec-mon-shot img")))


if __name__ == "__main__":
    unittest.main()
