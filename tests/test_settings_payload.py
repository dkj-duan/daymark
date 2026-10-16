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
        parts = re.split(r"\n          (ssh|notes|novel|github|files|translate|auto): \{",
                         _ai_block())
        bodies = {parts[i]: parts[i + 1]
                  for i in range(1, len(parts) - 1, 2)}
        for scene in ("ssh", "notes", "novel", "github", "files", "translate", "auto"):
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
        parts = re.split(r"\n          (ssh|notes|novel|github|files|translate|auto): \{",
                         _ai_block())
        bodies = {parts[i]: parts[i + 1]
                  for i in range(1, len(parts) - 1, 2)}
        body = bodies["novel"]
        for key in ("tool_calls", "tool_turns", "max_actions",
                    "max_cheap_actions", "stage_per_turn"):
            with self.subTest(key=key):
                self.assertIn(f"{key}:", body)

    def test_auto_scene_limits_are_sent(self):
        """自动化 AI 的超时与几道上限同样要显式在 payload 里。"""
        parts = re.split(r"\n          (ssh|notes|novel|github|files|translate|auto): \{",
                         _ai_block())
        bodies = {parts[i]: parts[i + 1]
                  for i in range(1, len(parts) - 1, 2)}
        body = bodies["auto"]
        for key in ("timeout_sec", "tool_calls", "tool_turns",
                    "flow_turns", "max_repairs", "max_nodes", "max_edges"):
            with self.subTest(key=key):
                self.assertIn(f"{key}:", body)
        panel = (JS.parent / "settings" / "panels" / "AiScenePanel.jsx") \
            .read_text(encoding="utf-8")
        for key in ("timeout_sec", "flow_turns", "max_repairs"):
            self.assertIn(key, panel, f"自动化 AI 面板缺 {key} 的行")

    def test_github_token_payload_sent(self):
        """顶层 github.token（抓取提额）必须在 doSave 手写清单里，否则永远保存不上。"""
        src = JS.read_text(encoding="utf-8")
        self.assertIn("github: {", src, "payload 里找不到 github 段")
        self.assertIn("token: ghTokenClear", src,
                      "github.token 没进 payload（保存后不会生效）")
        # auto_fetch（每日自动落榜）同样得进那份手写清单——漏字段就是「拨了开关不生效」
        self.assertIn("auto_fetch: s.github?.auto_fetch !== false", src,
                      "github.auto_fetch 没进 payload")
        self.assertIn("fetch_time: s.github?.fetch_time || '09:00'", src,
                      "github.fetch_time 没进 payload")
        self.assertIn("setAutoFetch", src, "SettingsPage 没把 auto_fetch 写回接上面板")
        self.assertIn("setFetchTime", src, "SettingsPage 没把 fetch_time 写回接上面板")
        # 面板要接上输入态（输入框改动 + 显式清除两条线）+ 一键授权入口
        panel = (JS.parent / "settings" / "panels" / "AiScenePanel.jsx") \
            .read_text(encoding="utf-8")
        self.assertIn("onTokenChange", panel)
        self.assertIn("onTokenClear", panel)
        self.assertIn("/api/trending/github/device-code", panel)
        self.assertIn("/api/trending/github/device-token", panel)
        self.assertIn("autoFetch", panel, "GitHub 面板没有 auto_fetch 开关")

    def test_context_budget_payload_sent(self):
        """会话上下文预算（max_context / compress_at）要打通「面板 → payload → 保存」，
        少一环就是「填了 10000000 但不压缩」——这一段是手写字段清单，最容易漏。"""
        src = JS.read_text(encoding="utf-8")
        anchor = src.index("\n        llm: {\n          connections:")
        block = src[anchor:src.index("\n        report: {", anchor)]
        for key in ("max_context", "compress_at"):
            with self.subTest(key=key):
                self.assertIn(f"{key}:", block, f"llm payload 漏了 {key}")
                self.assertIn(key, DEFAULTS["llm"], f"DEFAULTS.llm 没有 {key}")
        panel = (JS.parent / "settings" / "panels" / "LlmPanel.jsx") \
            .read_text(encoding="utf-8")
        for key in ("max_context", "compress_at"):
            self.assertIn(key, panel, f"「AI 设置」面板没有 {key} 的输入行")
        api = (pathlib.Path(__file__).resolve().parent.parent
               / "vigil" / "api" / "settings.py").read_text(encoding="utf-8")
        self.assertIn('for key in ("max_context", "compress_at")', api,
                      "_save_llm_settings 没接这两个字段（保存即丢）")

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


    def test_translate_scene_panel_registered(self):
        """翻译 AI 面板必须同时挂在渲染表、左侧导航与 payload 里——
        漏 target_lang 就是「选了译成英文也不生效」。"""
        src = JS.read_text(encoding="utf-8")
        self.assertIn("TranslateAiPanel", src, "SettingsPage 没挂 TranslateAiPanel")
        self.assertIn("'ai-translate'", src, "渲染表里找不到 ai-translate")
        self.assertIn("target_lang: s.ai?.translate?.target_lang || 'auto'", src,
                      "translate.target_lang 没进 payload（保存后不会生效）")
        meta = (JS.parent / "settings" / "settingsMeta.js") \
            .read_text(encoding="utf-8")
        self.assertIn("'ai-translate'", meta, "settingsMeta 左侧导航没有 ai-translate 入口")
        panel = (JS.parent / "settings" / "panels" / "AiScenePanel.jsx") \
            .read_text(encoding="utf-8")
        self.assertIn("targetLang", panel, "翻译 AI 面板缺目标语种选择行")


if __name__ == "__main__":
    unittest.main()
