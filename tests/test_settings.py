"""设置保存契约：连接引用清理、SMTP 密码三态、场景默认值单源。

背景（2026-10 真实反馈）：删除被场景引用的模型连接后，保存设置会被
`_valid_conn_id` 整单 400 回滚——删了条连接就再也保存不了任何设置（死锁）。
这里锁住两层口径：前端删除时联动清引用（文本契约在 test_settings_payload），
后端对残留的旧引用回落默认连接而不是报错。
"""
import os
import sys
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil.api import Api
from vigil.notify import Notifier
from vigil.scheduler import Scheduler
from vigil.settings_contract import DEFAULTS, ai_view
from vigil.storage import Storage


class SettingsSaveTest(unittest.TestCase):
    def setUp(self):
        self.storage = Storage(":memory:")
        self.notifier = Notifier(self.storage)
        self.scheduler = Scheduler(self.storage, self.notifier, threading.Event())
        self.api = Api(self.storage, self.scheduler, self.notifier, self_port=8686)

    def tearDown(self):
        self.scheduler.stop()
        self.storage.close()

    def call(self, method, path, body=None):
        return self.api.handle(method, path, {}, body or {})

    def _one_conn(self):
        self.call("POST", "/api/settings", {"llm": {
            "default_id": "c1",
            "connections": [{"id": "c1", "name": "主写手", "provider": "deepseek",
                             "base_url": "https://a/v1", "model": "model-a",
                             "api_key": "key-a"}]}})

    # ---------- 连接引用（修复：删除连接后保存死锁） ----------

    def test_stale_connection_id_falls_back_not_400(self):
        """引用了已删除的连接：回落默认连接 + WARNING，同一单的其它改动照常落库。"""
        self._one_conn()
        self.call("POST", "/api/settings", {"ai": {"ssh": {"connection_id": "c1"}}})
        # 删连接（前端 removeConn 会联动清引用；后端仍要兜住没清干净的旧数据）
        self.call("POST", "/api/settings", {"llm": {"connections": [], "default_id": ""}})
        with self.assertLogs("vigil.api.settings", level="WARNING") as logs:
            status, _ = self.call("POST", "/api/settings", {
                "ai": {"ssh": {"connection_id": "c1"}},
                "report": {"llm": {"connection_id": "c1"}},
                "retention_days": 45})
        self.assertEqual(status, 200, "陈旧 connection_id 不许让保存整体失败")
        self.assertTrue(any("c1" in line for line in logs.output),
                        "回落必须留 WARNING 痕迹，不许静默")
        # 引用清成空串（空 = 默认连接），同一事务里的其它字段也落了库
        _, view = self.call("GET", "/api/settings")
        self.assertEqual(view["ai"]["ssh"]["connection_id"], "")
        self.assertEqual(view["report"]["llm"]["connection_id"], "")
        self.assertEqual(self.storage.get_setting("retention_days"), 45)

    def test_existing_connection_id_still_stored(self):
        """没被删的连接 id 照常保存（别把正常路径也清了）。"""
        self._one_conn()
        self.call("POST", "/api/settings", {
            "ai": {"novel": {"connection_id": "c1", "review_connection_id": "c1"}}})
        _, view = self.call("GET", "/api/settings")
        self.assertEqual(view["ai"]["novel"]["connection_id"], "c1")
        self.assertEqual(view["ai"]["novel"]["review_connection_id"], "c1")

    # ---------- SMTP 密码三态（修复：没有「清除」通道） ----------

    def test_mail_password_three_states(self):
        """密码掩码约定：不传 = 保持、null = 清除、非空 = 覆盖。"""
        self.call("POST", "/api/settings", {"notify": {"email": {
            "host": "smtp.example.com", "password": "s3cret"}}})
        _, view = self.call("GET", "/api/settings")
        self.assertTrue(view["notify"]["email"].get("has_password"))
        self.assertEqual(view["notify"]["email"].get("password"), "")  # 明文不回前端
        # 不传 = 保持已存
        self.call("POST", "/api/settings", {"notify": {"email": {"user": "u@x.com"}}})
        _, view = self.call("GET", "/api/settings")
        self.assertTrue(view["notify"]["email"].get("has_password"))
        # null = 清除
        self.call("POST", "/api/settings", {"notify": {"email": {"password": None}}})
        _, view = self.call("GET", "/api/settings")
        self.assertFalse(view["notify"]["email"].get("has_password"))
        # 清除后非空 = 重新覆盖
        self.call("POST", "/api/settings", {"notify": {"email": {"password": "new1"}}})
        _, view = self.call("GET", "/api/settings")
        self.assertTrue(view["notify"]["email"].get("has_password"))

    # ---------- 场景默认值单源（修复：ai.files.max_tokens 三处漂移） ----------

    def test_scene_max_tokens_defaults_match_contract(self):
        """各场景 max_tokens 未设时一律回落 DEFAULTS（files=2000）——
        ai_view 曾写死 4000，「没保存过 4000、保存一次变 2000」。"""
        view = ai_view({})
        for scene, cfg in DEFAULTS["ai"].items():
            with self.subTest(scene=scene):
                self.assertEqual(view[scene]["max_tokens"], cfg["max_tokens"])
        self.assertEqual(DEFAULTS["ai"]["files"]["max_tokens"], 2000)
        # 显式设置不被默认值顶掉
        view = ai_view({"files": {"max_tokens": 512}})
        self.assertEqual(view["files"]["max_tokens"], 512)


if __name__ == "__main__":
    unittest.main()
