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

    def test_period_report_settings_are_sent(self):
        """月/季/年开关、时刻与模板不在手写 payload 里就保存不生效。"""
        src = JS.read_text(encoding="utf-8")
        for token in ("weekly_enabled:", "monthly_enabled:", "quarterly_enabled:",
                      "annual_enabled:", "monthly_time:", "quarterly_time:",
                      "annual_time:", "monthly_template:", "quarterly_template:",
                      "annual_template:", "llm_by_kind:"):
            self.assertIn(token, src, f"report payload 漏了 {token}")
        # 开发日志自己的 AI 连接/模型/文风也必须进 devlog payload
        self.assertIn("llm: devlog.llm || {}", src,
                      "devlog payload 漏了 llm（日志独立 AI 配置不会保存）")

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

    def test_remove_conn_clears_scene_refs(self):
        """删除模型连接必须联动清空场景引用（ai.<scene>.connection_id /
        review_connection_id 与 report.llm.connection_id）——不清的话后端
        保存时按「连接不存在」整单回滚，设置再也保存不了（死锁）。"""
        panel = (JS.parent / "settings" / "panels" / "LlmPanel.jsx") \
            .read_text(encoding="utf-8")
        self.assertIn("onConnRemoved", panel, "removeConn 没有回调清场景引用")
        src = JS.read_text(encoding="utf-8")
        self.assertIn("clearConnRefs", src, "SettingsPage 没接删除连接的引用清理")
        self.assertIn("onConnRemoved={clearConnRefs}", src, "LlmPanel 没接上 clearConnRefs")
        api = (pathlib.Path(__file__).resolve().parent.parent
               / "vigil" / "api" / "settings.py").read_text(encoding="utf-8")
        self.assertNotIn('raise ApiError(400, "所选的模型连接不存在', api,
                         "_valid_conn_id 还在 raise：陈旧引用会把保存整体拦下")

    def test_hotkey_save_backfill_is_field_scoped(self):
        """热键保存的回填只合热键相关字段：整域替换会把用户在其它面板
        未保存的修改无声回滚，「有未保存修改」标记也跟着消失（真实反馈）。"""
        src = JS.read_text(encoding="utf-8")
        self.assertIn("HOTKEY_FIELDS", src, "热键回填缺字段清单")
        self.assertIn("mergeHotkeyFields", src, "热键回填没有走字段级合并")
        # 踩过的坑：setS 整域替换 + baseline 整体重置
        self.assertNotIn("report: d.report ?? old.report", src,
                         "热键回填又在整域替换 report（会回滚未保存的修改）")
        self.assertNotIn("clipboard: d.clipboard ?? old.clipboard", src,
                         "热键回填又在整域替换 clipboard")
        self.assertNotIn("JSON.stringify({\n            ...d,", src,
                         "热键回填又把 baseline 整体重置（脏标记会凭空消失）")

    def test_mail_password_clear_channel(self):
        """SMTP 密码要有「清除」通道（password: null），与 LLM Key / GitHub
        Token 同一掩码约定：不传 = 保持、null = 清除、非空 = 覆盖。"""
        src = JS.read_text(encoding="utf-8")
        self.assertIn("password: null", src,
                      "doSave 没有发 password:null（旧密码永远删不掉）")
        self.assertIn("mailPassClear", src, "SettingsPage 没有清除标记（分不出「保持/清除」）")
        panel = (JS.parent / "settings" / "panels" / "MailPanel.jsx") \
            .read_text(encoding="utf-8")
        self.assertIn("onPassClear", panel, "MailPanel 没有「清除」按钮")

    def test_notify_test_uses_page_draft(self):
        """测试通知要把页面草稿（含未保存的 SMTP 密码）一起发出去：
        只读已存配置会让「刚填完点测试」走旧服务器，首次配置必然测不通。"""
        src = JS.read_text(encoding="utf-8")
        self.assertIn("mailPass={mailPass}", src, "SettingsPage 没把密码草稿传给通知面板")
        self.assertIn("passClear={mailPassClear}", src,
                      "SettingsPage 没把「清除密码」标记传给通知面板")
        panel = (JS.parent / "settings" / "panels" / "NotifyPanel.jsx") \
            .read_text(encoding="utf-8")
        self.assertIn("/api/notify/test", panel, "通知面板没有调用测试接口")
        self.assertIn("buildTestDraft", panel, "测试通知没有带页面草稿")
        self.assertIn("mailPass", panel, "测试通知没带未保存的 SMTP 密码")
        self.assertIn("email.password = null", panel,
                      "测试通知没表达「草稿里已清除密码」")

    def test_beforeunload_guard_registered_once(self):
        """beforeunload 守卫只挂一份（曾复制粘贴连排两个相同 effect）。"""
        src = JS.read_text(encoding="utf-8")
        self.assertEqual(src.count("beforeunload"), 2,
                         "beforeunload 应恰好一对 add/remove，别重复注册")

    def test_files_scene_max_tokens_default_is_2000(self):
        """files 场景的 max_tokens 回落必须与 DEFAULTS 同值（2000）——
        三处默认值漂移过：没保存过显示 4000、保存一次变 2000。"""
        self.assertEqual(DEFAULTS["ai"]["files"]["max_tokens"], 2000)
        src = JS.read_text(encoding="utf-8")
        self.assertIn("max_tokens: s.ai?.files?.max_tokens ?? 2000", src,
                      "files 的 payload 回落不是 2000（与 DEFAULTS 漂移）")


if __name__ == "__main__":
    unittest.main()
