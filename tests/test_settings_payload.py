"""设置保存的前端 payload 契约：新增场景字段必须真的发给后端。

背景：`SettingsPage.doSave` 是**手写字段清单**，不在清单里的字段前端根本不发
——后端测试全绿也照样出现「保存后还是 0」（`ai.novel.tool_calls` 就这么丢过一次）。
所以这里用文本契约锁住：每个场景要么整体 `...spread` 已加载设置，
要么字段必须逐个列出来。
"""
import os
import pathlib
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil.settings_contract import DEFAULTS

JS = (pathlib.Path(__file__).resolve().parent.parent
      / "frontend" / "src" / "pages" / "SettingsPage.jsx")


def _ai_block() -> str:
    src = JS.read_text(encoding="utf-8")
    assert "ai: {" in src, "SettingsPage 里找不到 ai 设置 payload"
    return src.split("ai: {", 1)[1].split("...(uiPass", 1)[0]


class SettingsPayloadContractTest(unittest.TestCase):
    def test_scene_payload_covers_all_contract_fields(self):
        # 按场景切段：\n          ssh: { ... \n          },
        parts = re.split(r"\n          (ssh|notes|novel|github|auto): \{", _ai_block())
        bodies = {parts[i]: parts[i + 1]
                  for i in range(1, len(parts) - 1, 2)}
        for scene in ("ssh", "notes", "novel", "github", "auto"):
            with self.subTest(scene=scene):
                self.assertIn(scene, bodies, f"payload 里找不到 {scene} 段")
                body = bodies[scene]
                spread = f"...(s.ai?.{scene} ?? {{}})" in body
                missing = [k for k in DEFAULTS["ai"][scene]
                           if f"{k}:" not in body]
                self.assertTrue(
                    spread or not missing,
                    f"{scene} 的 payload 既没有 ...spread 又漏了字段 {missing}"
                    "（漏了就会「保存后还是旧值」）")

    def test_new_agent_limits_are_sent(self):
        """四个智能体上限必须显式在 payload 里（这次踩过的坑）。"""
        parts = re.split(r"\n          (ssh|notes|novel|github|auto): \{", _ai_block())
        bodies = {parts[i]: parts[i + 1]
                  for i in range(1, len(parts) - 1, 2)}
        body = bodies["novel"]
        for key in ("tool_calls", "tool_turns", "max_actions",
                    "max_cheap_actions", "stage_per_turn"):
            with self.subTest(key=key):
                self.assertIn(f"{key}:", body)

    def test_github_token_payload_sent(self):
        """顶层 github.token（抓取提额）必须在 doSave 手写清单里，否则永远保存不上。"""
        src = JS.read_text(encoding="utf-8")
        self.assertIn("github: {", src, "payload 里找不到 github 段")
        self.assertIn("token: ghTokenClear", src,
                      "github.token 没进 payload（保存后不会生效）")
        # 面板要接上输入态（输入框改动 + 显式清除两条线）+ 一键授权入口
        panel = (JS.parent / "settings" / "panels" / "AiScenePanel.jsx") \
            .read_text(encoding="utf-8")
        self.assertIn("onTokenChange", panel)
        self.assertIn("onTokenClear", panel)
        self.assertIn("/api/trending/github/device-code", panel)
        self.assertIn("/api/trending/github/device-token", panel)

    def test_auto_scene_panel_registered(self):
        """自动化 AI 面板必须同时挂在设置页渲染表与左侧导航里——
        只写 payload 不挂面板（或只挂面板不进 settingsMeta）都会让
        这一格在界面上根本出现不了。"""
        src = JS.read_text(encoding="utf-8")
        self.assertIn("AutoAiPanel", src, "SettingsPage 没挂 AutoAiPanel")
        self.assertIn("'ai-auto'", src, "渲染表里找不到 ai-auto")
        meta = (JS.parent / "settings" / "settingsMeta.js") \
            .read_text(encoding="utf-8")
        self.assertIn("'ai-auto'", meta, "settingsMeta 左侧导航没有 ai-auto 入口")


if __name__ == "__main__":
    unittest.main()
