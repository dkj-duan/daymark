"""llm 域契约：多厂商多 key 连接注册表、迁移、场景解析与脱敏。

防止前后端形状漂移：connections 列表、api_key 掩码约定（不传=保持 /
null=清除 / 非空=覆盖）、场景 connection_id 校验。
"""
import os
import sys
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests.fixture_http import Fixture
from vigil.api import Api, ApiError
from vigil.notify import Notifier
from vigil.scheduler import Scheduler
from vigil.settings_contract import (
    ai_scene_settings,
    has_any_key,
    llm_config,
    llm_registry,
)
from vigil.storage import Storage


class LlmRegistryTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fx = Fixture()
        cls.fx.start()

    @classmethod
    def tearDownClass(cls):
        cls.fx.stop()

    def setUp(self):
        self.storage = Storage(":memory:")
        self.notifier = Notifier(self.storage)
        self.scheduler = Scheduler(self.storage, self.notifier, threading.Event())
        self.api = Api(self.storage, self.scheduler, self.notifier, self_port=8686)

    def tearDown(self):
        self.scheduler.stop()
        self.storage.close()

    def call(self, method, path, body=None, query=None):
        return self.api.handle(method, path, query or {}, body or {})

    # ---------- 迁移 ----------

    def test_legacy_single_connection_migrates(self):
        """旧 report.llm 单连接 → 注册表首条 + 默认连接；旧字段原样保留。"""
        self.storage.set_setting("report", {"llm": {
            "provider": "deepseek", "base_url": "https://api.deepseek.com",
            "model": "deepseek-chat", "api_key": "sk-old",
            "temperature": 0.45, "max_tokens": 131072}})
        reg = llm_registry(self.storage)
        self.assertEqual(len(reg["connections"]), 1)
        conn = reg["connections"][0]
        self.assertEqual(conn["provider"], "deepseek")
        self.assertEqual(conn["api_key"], "sk-old")
        self.assertEqual(reg["default_id"], conn["id"])
        # 显式设过的调用参数跟着搬家，旧值不丢
        self.assertEqual(reg["temperature"], 0.45)
        self.assertEqual(reg["max_tokens"], 131072)
        # 旧字段保留（回滚兼容）
        legacy = self.storage.get_setting("report", {})["llm"]
        self.assertEqual(legacy["api_key"], "sk-old")
        # 迁移结果落库，第二次读同一条
        self.assertEqual(llm_registry(self.storage)["connections"][0]["id"], conn["id"])
        self.assertTrue(has_any_key(self.storage))

    def test_migration_does_not_bake_in_default_params(self):
        """没显式设过的调用参数不落库——否则会被当成用户设置去抬高场景值。"""
        self.storage.set_setting("report", {"llm": {
            "api_key": "sk-old", "base_url": "https://x/v1", "model": "m"}})
        llm_registry(self.storage)
        raw = self.storage.get_setting("llm", {})
        self.assertNotIn("max_tokens", raw)
        self.assertNotIn("temperature", raw)
        # 场景值不被全局默认 4096 顶掉（旧语义：未设 = 不抬）
        self.storage.set_setting("ai", {"ssh": {"max_tokens": 2048}})
        self.assertEqual(ai_scene_settings(self.storage, "ssh")["max_tokens"], 2048)

    def test_no_key_no_migration(self):
        """没配过连接就保持空注册表，不写脏数据。"""
        reg = llm_registry(self.storage)
        self.assertEqual(reg["connections"], [])
        self.assertFalse(has_any_key(self.storage))
        self.assertIsNone(self.storage.get_setting("llm"))

    # ---------- 场景解析 ----------

    def _two_conns(self):
        self.call("POST", "/api/settings", {"llm": {
            "default_id": "c1",
            "connections": [
                {"id": "c1", "name": "主写手", "provider": "deepseek",
                 "base_url": "https://a/v1", "model": "model-a", "api_key": "key-a"},
                {"id": "c2", "name": "评审", "provider": "zhipu",
                 "base_url": "https://b/v1", "model": "model-b", "api_key": "key-b"},
            ]}})

    def test_scene_picks_its_connection(self):
        self._two_conns()
        self.call("POST", "/api/settings", {"ai": {"ssh": {"connection_id": "c2"}}})
        cfg = llm_config(self.storage, "ssh")
        self.assertEqual(cfg["base_url"], "https://b/v1")
        self.assertEqual(cfg["api_key"], "key-b")
        self.assertEqual(cfg["model"], "model-b")
        # 默认场景走默认连接
        cfg = llm_config(self.storage, "notes")
        self.assertEqual(cfg["api_key"], "key-a")
        self.assertEqual(cfg["model"], "model-a")

    def test_scene_model_override_and_review(self):
        self._two_conns()
        self.call("POST", "/api/settings", {"ai": {"novel": {
            "connection_id": "c1", "model": "writer-x",
            "review_connection_id": "c2", "review_model": "review-y"}}})
        self.assertEqual(llm_config(self.storage, "novel")["model"], "writer-x")
        rev = llm_config(self.storage, "novel_review")
        self.assertEqual(rev["api_key"], "key-b")      # 评审整条连接异源
        self.assertEqual(rev["model"], "review-y")     # review_model 优先
        # 评审只换连接不填模型 → 用评审连接自己的模型
        self.call("POST", "/api/settings", {"ai": {"novel": {"review_model": ""}}})
        self.assertEqual(llm_config(self.storage, "novel_review")["model"], "model-b")
        # 评审连接也留空 → 同写手（场景 model 优先于连接默认）
        self.call("POST", "/api/settings", {"ai": {"novel": {"review_connection_id": ""}}})
        self.assertEqual(llm_config(self.storage, "novel_review")["model"], "writer-x")

    def test_report_scene_prompt_side(self):
        self._two_conns()
        self.call("POST", "/api/settings", {"report": {"llm": {
            "enabled": True, "connection_id": "c2",
            "persona_role": "后端", "examples": "样例A"}}})
        cfg = llm_config(self.storage, "devlog")
        self.assertEqual(cfg["api_key"], "key-b")
        self.assertTrue(cfg["enabled"])
        self.assertEqual(cfg["persona_role"], "后端")
        self.assertEqual(cfg["examples"], "样例A")

    def test_explicit_global_max_tokens_raises_scene(self):
        self._two_conns()
        self.call("POST", "/api/settings", {"llm": {"max_tokens": 131072}})
        self.storage.set_setting("ai", {"novel": {"max_tokens": 16000}})
        self.assertEqual(ai_scene_settings(self.storage, "novel")["max_tokens"], 131072)

    # ---------- 思考开关（连接默认 + 小说写手/评审覆盖） ----------

    def _thinking_conns(self):
        self.call("POST", "/api/settings", {"llm": {
            "default_id": "c1",
            "connections": [
                {"id": "c1", "name": "推理", "provider": "mimo",
                 "base_url": "https://a/v1", "model": "think", "api_key": "k1",
                 "thinking": "off"},
                {"id": "c2", "name": "快模型", "provider": "deepseek",
                 "base_url": "https://b/v1", "model": "fast", "api_key": "k2",
                 "thinking": "on"},
            ]}})

    def test_thinking_follows_connection_then_scene(self):
        """off→False / on→True / auto 不注入；场景覆盖连接，评审只看评审链。"""
        self._thinking_conns()
        self.assertIs(llm_config(self.storage, "notes")["thinking"], False)
        self.call("POST", "/api/settings", {"ai": {"notes": {"connection_id": "c2"}}})
        self.assertIs(llm_config(self.storage, "notes")["thinking"], True)
        # 小说写手显式开、评审 auto：评审跟随评审连接（c1=off），不吃写手设置
        self.call("POST", "/api/settings", {"ai": {"novel": {
            "connection_id": "c1", "thinking": "on",
            "review_connection_id": "c2", "review_thinking": "auto"}}})
        self.assertIs(llm_config(self.storage, "novel")["thinking"], True)
        self.assertIs(llm_config(self.storage, "novel_review")["thinking"], True)
        self.call("POST", "/api/settings", {"ai": {"novel": {"review_connection_id": ""}}})
        self.assertIs(llm_config(self.storage, "novel_review")["thinking"], False)
        # 评审显式强制关闭
        self.call("POST", "/api/settings", {"ai": {"novel": {"review_thinking": "off"}}})
        self.assertIs(llm_config(self.storage, "novel_review")["thinking"], False)
        # 全 auto 时不动 cfg 的 thinking（留给动作内置值/模型默认）
        self.call("POST", "/api/settings", {"llm": {"connections": [
            {"id": "c1", "provider": "mimo", "api_key": "k1", "thinking": "auto"}]}})
        self.call("POST", "/api/settings", {"ai": {"novel": {
            "thinking": "auto", "review_thinking": "auto"}}})
        self.assertIsNone(llm_config(self.storage, "novel")["thinking"])

    def test_thinking_save_normalization(self):
        """布尔/脏值都归一：True→on、False→off、其余→auto。"""
        self._two_conns()
        self.call("POST", "/api/settings", {"llm": {"connections": [
            {"id": "c1", "provider": "deepseek", "api_key": "k", "thinking": False},
            {"id": "c2", "provider": "zhipu", "api_key": "k", "thinking": "bogus"},
        ]}})
        _, data = self.call("GET", "/api/settings")
        by_id = {c["id"]: c for c in data["llm"]["connections"]}
        self.assertEqual(by_id["c1"]["thinking"], "off")
        self.assertEqual(by_id["c2"]["thinking"], "auto")

    def test_user_thinking_wins_over_action_flag(self):
        """用户显式配置优先于动作内置思考开关；auto 时动作内置值仍兜底。"""
        from vigil import novels as nm
        nm._ACTIONS["gen_chapter"]["thinking"] = False
        try:
            self.assertIs(nm.llm_cfg({"thinking": True}, "gen_chapter")["thinking"], True)
            self.assertIs(nm.llm_cfg({"thinking": None}, "gen_chapter")["thinking"], False)
        finally:
            nm._ACTIONS["gen_chapter"].pop("thinking", None)

    def test_review_role_thinking_recalc_in_flow(self):
        """novels_flow 按评审角色重算连接与思考（写手的显式开关不带进评审）。"""
        from vigil.novels import flow as novels_flow
        self._thinking_conns()
        self.call("POST", "/api/settings", {"ai": {"novel": {
            "connection_id": "c2", "thinking": "on", "review_thinking": "auto"}}})
        scene = ai_scene_settings(self.storage, "novel")
        cfg = llm_config(self.storage, "novel")
        self.assertIs(cfg["thinking"], True)
        acfg = novels_flow.resolve_cfg(cfg, "review", scene, self.storage)
        self.assertEqual(acfg["api_key"], "k2")        # 评审连接同写手（c2）
        self.assertIs(acfg["thinking"], True)          # c2 思考=on
        self.call("POST", "/api/settings", {"ai": {"novel": {
            "review_connection_id": "c1", "review_thinking": "auto"}}})
        scene = ai_scene_settings(self.storage, "novel")
        acfg = novels_flow.resolve_cfg(cfg, "verify_chapter", scene, self.storage)
        self.assertEqual(acfg["api_key"], "k1")        # 评审换异源连接
        self.assertIs(acfg["thinking"], False)         # 跟随 c1 的 off，不继承写手的 on

    # ---------- API 契约：脱敏与保存 ----------

    def test_settings_view_masks_keys(self):
        self._two_conns()
        _, data = self.call("GET", "/api/settings")
        conns = data["llm"]["connections"]
        self.assertEqual([c["has_key"] for c in conns], [True, True])
        for c in conns:
            self.assertEqual(c["api_key"], "")
        self.assertEqual(data["llm"]["default_id"], "c1")
        self.assertNotIn("sk-", repr(data["llm"]))

    def test_ai_status_gate_reads_registry_not_legacy(self):
        """AI 门禁只看连接注册表：只配连接、没碰旧版字段，也算「已配置」。

        开发日志 / 周报页的 AI 开关读 /api/ai/status.has_key；若退回读旧版
        report.llm.has_key（新版安装下恒为 false），配好 Key 也会一直提示
        「未配置模型或密钥」——本测试把这个契约钉死。
        """
        self.call("POST", "/api/settings", {"llm": {"connections": [
            {"id": "c1", "provider": "deepseek", "api_key": "sk-new"}]}})
        _, data = self.call("GET", "/api/settings")
        self.assertFalse(data["report"]["llm"]["has_key"])   # 旧版字段：没配过就是 false
        _, status = self.call("GET", "/api/ai/status")
        self.assertTrue(status["has_key"])                   # 门禁：认注册表里的连接

    def test_save_connection_key_semantics(self):
        """api_key：不传 = 保持，null = 清除，非空 = 覆盖。"""
        self._two_conns()
        self.call("POST", "/api/settings", {"llm": {"connections": [
            {"id": "c1", "provider": "deepseek", "base_url": "https://a/v1",
             "model": "model-a"},                                  # 不传 key
            {"id": "c2", "provider": "zhipu", "base_url": "https://b/v1",
             "model": "model-b", "api_key": None},                 # 清除
        ]}})
        reg = llm_registry(self.storage)
        by_id = {c["id"]: c for c in reg["connections"]}
        self.assertEqual(by_id["c1"]["api_key"], "key-a")
        self.assertEqual(by_id["c2"]["api_key"], "")
        # 覆盖
        self.call("POST", "/api/settings", {"llm": {"connections": [
            {"id": "c1", "provider": "deepseek", "api_key": "key-a2"}]}})
        reg = llm_registry(self.storage)
        self.assertEqual(reg["connections"][0]["api_key"], "key-a2")

    def test_save_rejects_unknown_provider(self):
        with self.assertRaises(ApiError):
            self.call("POST", "/api/settings", {"llm": {"connections": [
                {"id": "c1", "provider": "not-a-vendor", "api_key": "k"}]}})

    def test_scene_connection_id_validated(self):
        """未知连接 id 归一成空串（= 默认连接），不再 raise——连接被删后
        残留的旧引用会把保存整体拦回滚，用户改什么设置都存不上（死锁）。"""
        self._two_conns()
        self.call("POST", "/api/settings", {"ai": {"ssh": {"connection_id": "nope"}}})
        self.call("POST", "/api/settings",
                  {"report": {"llm": {"connection_id": "nope"}}})
        _, view = self.call("GET", "/api/settings")
        self.assertEqual(view["ai"]["ssh"]["connection_id"], "")
        self.assertEqual(view["report"]["llm"]["connection_id"], "")
        # 空 = 默认连接，合法
        self.call("POST", "/api/settings", {"ai": {"ssh": {"connection_id": ""}}})

    def test_llm_test_endpoint_uses_connection(self):
        self._two_conns()
        seen = {}

        def fake_test(cfg, **kw):
            seen.update(cfg)
            return ("成功", None)

        from vigil import reports
        orig = reports.llm_test
        reports.llm_test = fake_test
        try:
            _, data = self.call("POST", "/api/report/llm/test",
                                {"connection_id": "c2"})
        finally:
            reports.llm_test = orig
        self.assertTrue(data["ok"])
        self.assertEqual(seen["api_key"], "key-b")
        self.assertEqual(seen["model"], "model-b")

    def test_llm_models_endpoint(self):
        """拉取模型列表：走所选连接的 Key/接口；厂商预设随 providers 下发。"""
        from vigil import reports
        self._two_conns()
        seen = {}
        orig = reports.llm_models
        reports.llm_models = lambda cfg: (
            seen.update(cfg) or (["m1", "m2"], None))
        try:
            _, data = self.call("POST", "/api/report/llm/models",
                                {"connection_id": "c2"})
        finally:
            reports.llm_models = orig
        self.assertTrue(data["ok"])
        self.assertEqual(data["models"], ["m1", "m2"])
        self.assertEqual(seen["api_key"], "key-b")
        self.assertEqual(seen["base_url"], "https://b/v1")
        # 拉不到时返回人话错误（不抛栈）
        reports.llm_models = lambda cfg: ([], "请先填写 API Key")
        try:
            _, data = self.call("POST", "/api/report/llm/models", {})
        finally:
            reports.llm_models = orig
        self.assertFalse(data["ok"])
        self.assertIn("API Key", data["error"])
        # 厂商预设模型列表随 providers 下发（模型下拉的候选来源）
        _, data = self.call("GET", "/api/report/llm/providers")
        by_id = {p["id"]: p for p in data["providers"]}
        self.assertIn("deepseek-chat", by_id["deepseek"]["models"])
        self.assertIn("deepseek-reasoner", by_id["deepseek"]["models"])


if __name__ == "__main__":
    unittest.main()
