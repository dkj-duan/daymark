"""Front-end settings contracts that are cheaper to guard from source than a browser.

These checks lock the manual SettingsPage payload and component routing. Running them
as browser tests would require a desktop WebView and configured provider credentials;
they only assert the contract tokens that prevent stale scene settings from being
written over page-owned settings.
"""
import os
import pathlib
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

ROOT = pathlib.Path(__file__).resolve().parent.parent
FRONTEND = ROOT / "frontend" / "src"
SETTINGS = FRONTEND / "pages" / "SettingsPage.jsx"


class SettingsPayloadContractTest(unittest.TestCase):
    def test_settings_has_one_ai_model_management_entry(self):
        meta = (FRONTEND / "pages" / "settings" / "settingsMeta.js").read_text(encoding="utf-8")
        self.assertIn("key: 'llm', label: 'AI 设置'", meta)
        for removed in ("ai-ssh", "ai-notes", "ai-github", "ai-translate", "ai-auto"):
            with self.subTest(removed=removed):
                self.assertNotIn(removed, meta)
        panel = (FRONTEND / "pages" / "settings" / "panels" / "LlmPanel.jsx").read_text(encoding="utf-8")
        for field in ("模型目录", "context_tokens", "max_output_tokens", "input_types", "reasoning_levels"):
            with self.subTest(field=field):
                self.assertIn(field, panel)
        self.assertNotIn('title="全局调用参数"', panel)

    def test_settings_save_keeps_page_owned_ai_fields_out_of_payload(self):
        src = SETTINGS.read_text(encoding="utf-8")
        save = src.split("const doSave = async () => {", 1)[1].split("const clearPassword", 1)[0]
        self.assertIn("models: c.models || []", save)
        self.assertIn("default_id: llmReg.default_id || ''", save)
        global_ai = re.search(r"(?ms)^([ \t]+)ai:\s*\{(.*?)^\1\},", save)
        self.assertIsNotNone(global_ai, "全局 AI 调用限制应随设置表单保存")
        self.assertNotIn("...", global_ai[2], "仅保存全局 AI 设置拥有的字段")
        self.assertNotRegex(
            global_ai[2],
            r"\b(?:connection_id|model|reasoning_effort|thinking|temperature|max_tokens|system_extra)\s*:",
        )
        self.assertNotIn("llm_by_kind: report.llm_by_kind", save)
        self.assertNotIn("llm: devlog.llm", save)

    def test_page_model_control_covers_each_ai_scene(self):
        component = (FRONTEND / "components" / "AiModelControl.jsx").read_text(encoding="utf-8")
        for field in ("reasoning_effort", "thinking", "temperature", "max_tokens", "system_extra"):
            with self.subTest(field=field):
                self.assertIn(field, component)

    def test_scene_controls_are_attached_to_feature_pages(self):
        placements = {
            "pages/SshAiPanel.jsx": 'scene="ssh"',
            "pages/NotesTab.jsx": 'scene="notes"',
            "pages/TrendingPage.jsx": 'scene="github"',
            "pages/ScreenshotPage.jsx": 'scene="translate"',
            "pages/InboxPage.jsx": 'scene="inbox"',
            "features/auto/ChatDock.jsx": 'scene="auto"',
            "features/reports/ReportWorkbench.jsx": 'scene="report"',
            "pages/DevlogPage.jsx": 'scene="devlog"',
        }
        for relative, token in placements.items():
            with self.subTest(page=relative):
                source = (FRONTEND / relative).read_text(encoding="utf-8")
                self.assertIn("AiModelControl", source)
                self.assertIn(token, source)

    def test_page_owned_advanced_fields_are_saved(self):
        component = (FRONTEND / "components" / "AiModelControl.jsx").read_text(encoding="utf-8")
        for field in ("timeout_sec", "flow_turns", "tool_calls", "tool_turns", "max_repairs",
                      "max_nodes", "max_edges", "compress_at", "target_lang", "ocr_format"):
            with self.subTest(field=field):
                self.assertIn(field, component)
        self.assertIn("/api/settings", component)
        self.assertIn("updateBody(scene, kind, patch)", component)

    def test_non_ai_github_settings_keep_their_own_panel(self):
        src = SETTINGS.read_text(encoding="utf-8")
        panel = (FRONTEND / "pages" / "settings" / "panels" / "GithubSettingsPanel.jsx").read_text(encoding="utf-8")
        self.assertIn("key: 'github'", (FRONTEND / "pages" / "settings" / "settingsMeta.js").read_text(encoding="utf-8"))
        self.assertIn("GithubSettingsPanel", src)
        self.assertIn("/api/trending/github/device-code", panel)
        self.assertIn("/api/trending/github/device-token", panel)
        self.assertIn("autoFetch", panel)
        self.assertIn("fetchTime", panel)

    def test_period_report_and_devlog_non_ai_settings_are_preserved(self):
        src = SETTINGS.read_text(encoding="utf-8")
        for token in ("weekly_enabled:", "monthly_enabled:", "quarterly_enabled:",
                      "annual_enabled:", "monthly_template:", "quarterly_template:",
                      "annual_template:", "draft_template:"):
            with self.subTest(token=token):
                self.assertIn(token, src)
        self.assertNotIn("llm_by_kind: report.llm_by_kind", src)

    def test_connection_removal_clears_scene_refs(self):
        panel = (FRONTEND / "pages" / "settings" / "panels" / "LlmPanel.jsx").read_text(encoding="utf-8")
        src = SETTINGS.read_text(encoding="utf-8")
        api = (ROOT / "vigil" / "api" / "settings.py").read_text(encoding="utf-8")
        self.assertIn("onConnRemoved", panel)
        self.assertIn("clearConnRefs", src)
        self.assertIn("onConnRemoved={clearConnRefs}", src)
        self.assertNotIn('raise ApiError(400, "所选的模型连接不存在', api)

    def test_hotkey_save_backfill_is_field_scoped(self):
        src = SETTINGS.read_text(encoding="utf-8")
        self.assertIn("HOTKEY_FIELDS", src)
        self.assertIn("mergeHotkeyFields", src)
        self.assertNotIn("report: d.report ?? old.report", src)
        self.assertNotIn("clipboard: d.clipboard ?? old.clipboard", src)
