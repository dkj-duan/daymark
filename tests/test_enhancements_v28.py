"""v2.8 增强项后端单测：密码库↔SSH 联动、安全体检联动标注、自动化失败 AI 根因诊断。"""
from __future__ import annotations

import os
import tempfile
import unittest
from unittest import mock

from vigil import passwords, scheduler_auto
from vigil.api import Api, ApiError
from vigil.storage import Storage


class TestEnhancementsV28(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.storage = Storage(os.path.join(self.tmp.name, "vigil.db"))
        passwords.lock()

    def tearDown(self):
        passwords.lock()
        self.storage.close()
        self.tmp.cleanup()

    def test_ssh_vault_linkage_and_health_check(self):
        passwords.setup(self.storage, "MasterPass#2026!")
        item = passwords.save_entry(self.storage, {
            "title": "线上跳板机密码",
            "username": "ops",
            "password": "123",  # 故意设弱口令用于验证安全体检标注
        })
        vid = item["id"]

        api = Api(self.storage, None, None)
        status, saved = api.handle("POST", "/api/ssh/host/save", {}, {
            "name": "生产应用机",
            "host": "10.0.0.8",
            "port": 22,
            "username": "ops",
            "auth_type": "password",
            "vault_item_id": vid,
            "env_tag": "prod",
        })
        self.assertEqual(status, 200)
        hid = saved["id"]
        host_row = self.storage.get_ssh_host(hid)
        # 引用密码库时不拷贝明文密码进 ssh_hosts
        self.assertEqual(host_row["vault_item_id"], vid)
        self.assertEqual(host_row["password"], "")

        # 密码库安全体检应标注 SSH 联动条目与弱密码风险
        health = passwords.health_check(self.storage)
        self.assertEqual(health["ssh_linked_count"], 1)
        linked = health["ssh_linked"][0]
        self.assertEqual(linked["id"], vid)
        self.assertTrue(linked["weak"])
        self.assertEqual(linked["hosts"][0]["name"], "生产应用机")

        # 锁定密码库后尝试连接该 SSH 主机应返回清晰 423 提示
        passwords.lock()
        with mock.patch("vigil.ssh_tools.paramiko_available", return_value=True):
            with self.assertRaises(ApiError) as ctx:
                api.handle("POST", "/api/ssh/connect", {}, {"host_id": hid})
            self.assertEqual(ctx.exception.status, 423)
            self.assertIn("解锁", ctx.exception.message)

    def test_auto_run_diagnose_api_and_deliver_flag(self):
        api = Api(self.storage, None, None)
        tid = self.storage.add_auto_task(
            "定时拨测任务", "检查接口", {"kind": "daily", "time": "09:00"},
            {"notify": "failure", "ai_diagnose": True},
            {"nodes": [], "edges": []},
        )
        run_id = self.storage.start_auto_run(tid, "manual")
        self.storage.finish_auto_run(
            run_id, "failed",
            steps=[{"id": "n1", "title": "请求接口", "status": "failed", "error": "502 Bad Gateway"}],
            error="HTTP 502 Bad Gateway",
        )
        with mock.patch.object(
            scheduler_auto, "diagnose_auto_failure",
            return_value={"ok": True, "diagnosis": "上游网关返回 502，建议检查后端进程与 Nginx upstream。", "error": ""},
        ):
            status, data = api.handle("POST", f"/api/auto/runs/{run_id}/diagnose", {}, {})
            self.assertEqual(status, 200)
            self.assertTrue(data["ok"])
            self.assertIn("502", data["diagnosis"])

        with mock.patch.object(
            scheduler_auto, "diagnose_auto_failure",
            return_value={"ok": False, "diagnosis": "", "error": "未配置可用的 AI 模型 Key"},
        ):
            with self.assertRaises(ApiError) as ctx:
                api.handle("POST", f"/api/auto/runs/{run_id}/diagnose", {}, {})
            self.assertEqual(ctx.exception.status, 400)


if __name__ == "__main__":
    unittest.main()
