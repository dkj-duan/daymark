"""凭据加密：DPAPI 落盘、透明读取、老库迁移、SSH 凭据与导出/导入。

断言口径分两套：Windows 上验证"库里确实是密文"，其它平台验证"行为不变"
（加密不可用时必须是恒等变换，CI 才能照常跑）。
"""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil import secrets
from vigil.storage import Storage

ENCRYPTED = secrets.available()


class SettingsSecretTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.path = os.path.join(self.dir, "vigil.db")
        self.storage = Storage(self.path)

    def tearDown(self):
        self.storage.close()

    def _raw(self, key):
        row = self.storage._db.execute(
            "SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else None

    def test_secret_is_encrypted_at_rest_and_readable(self):
        payload = {"connections": [{"id": "a", "api_key": "sk-live-123",
                                    "max_tokens": 4096}],
                   "max_tokens": 8192}
        self.storage.set_setting("llm", payload)
        got = self.storage.get_setting("llm")
        self.assertEqual(got["connections"][0]["api_key"], "sk-live-123")
        # 非敏感字段不能被误伤（键名里也含 token）
        self.assertEqual(got["max_tokens"], 8192)
        self.assertEqual(got["connections"][0]["max_tokens"], 4096)
        raw = self._raw("llm")
        if ENCRYPTED:
            self.assertIn(secrets.PREFIX, raw)
            self.assertNotIn("sk-live-123", raw)
        else:
            self.assertNotIn(secrets.PREFIX, raw)

    def test_oss_keys_are_covered_but_bucket_is_not(self):
        """云同步的 AccessKey 在 `sync` 域，字段名不含 password/token，必须单独覆盖。"""
        payload = {"enabled": True, "provider": "oss", "bucket": "my-bucket",
                   "region": "oss-cn-hangzhou", "access_key_id": "LTAI-test",
                   "access_key_secret": "sk-oss-test"}
        self.storage.set_setting("sync", payload)
        got = self.storage.get_setting("sync")
        self.assertEqual(got["access_key_id"], "LTAI-test")
        self.assertEqual(got["access_key_secret"], "sk-oss-test")
        self.assertEqual(got["bucket"], "my-bucket")      # 非密钥字段保持可读
        raw = self._raw("sync")
        if ENCRYPTED:
            self.assertNotIn("LTAI-test", raw)
            self.assertIn("my-bucket", raw)               # 桶名不加密，便于排查

    def test_plaintext_legacy_row_is_migrated_on_open(self):
        self.storage._db.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?)",
            ("github", json.dumps({"token": "gh-legacy", "auto_fetch": True})))
        self.storage._db.commit()
        self.storage.close()

        self.storage = Storage(self.path)          # 重新打开 → 启动迁移
        self.assertEqual(self.storage.get_setting("github")["token"], "gh-legacy")
        raw = self._raw("github")
        if ENCRYPTED:
            self.assertIn(secrets.PREFIX, raw)
            self.assertNotIn("gh-legacy", raw)

    def test_migration_is_idempotent(self):
        self.storage.set_setting("github", {"token": "gh-1"})
        first = self._raw("github")
        self.storage.close()
        self.storage = Storage(self.path)
        self.assertEqual(self._raw("github"), first)   # 不重复加密

    def test_undecryptable_value_degrades_to_empty(self):
        if not ENCRYPTED:
            self.skipTest("仅 Windows DPAPI 场景")
        self.storage.set_setting("github", {"token": "gh-2"})
        # 伪造一段"换了机器就解不开"的密文
        self.storage._db.execute(
            "UPDATE settings SET value = ? WHERE key = 'github'",
            (json.dumps({"token": secrets.PREFIX + "AAAA"}),))
        self.storage._db.commit()
        with self.assertLogs("vigil.secrets", level="WARNING") as logs:
            self.assertEqual(self.storage.get_setting("github")["token"], "")
        self.assertIn("凭据解密失败", "\n".join(logs.output))


class SshSecretTest(unittest.TestCase):
    def setUp(self):
        self.storage = Storage(os.path.join(tempfile.mkdtemp(), "vigil.db"))

    def tearDown(self):
        self.storage.close()

    def test_credentials_roundtrip_and_masked_in_list(self):
        hid = self.storage.add_ssh_host(
            "prod", "10.0.0.1", 22, "root", "password",
            password="pw-123", key_passphrase="kp-456")
        full = self.storage.get_ssh_host(hid)
        self.assertEqual(full["password"], "pw-123")
        self.assertEqual(full["key_passphrase"], "kp-456")
        listed = self.storage.list_ssh_hosts()[0]
        self.assertTrue(listed["has_password"])
        self.assertTrue(listed["has_key_passphrase"])
        raw = self.storage._db.execute(
            "SELECT password, key_passphrase FROM ssh_hosts WHERE id = ?",
            (hid,)).fetchone()
        if ENCRYPTED:
            self.assertTrue(raw["password"].startswith(secrets.PREFIX))
            self.assertTrue(raw["key_passphrase"].startswith(secrets.PREFIX))

    def test_empty_update_clears_secret(self):
        hid = self.storage.add_ssh_host(
            "tmp", "10.0.0.2", 22, "root", "password", password="pw")
        self.storage.update_ssh_host(hid, {"password": ""})
        self.assertEqual(self.storage.get_ssh_host(hid)["password"], "")


class ExportImportTest(unittest.TestCase):
    def setUp(self):
        try:
            import cryptography  # noqa: F401
        except ImportError:
            self.skipTest("未安装 cryptography，导出备份不可用")
        self.dir = tempfile.mkdtemp()
        self.storage = Storage(os.path.join(self.dir, "vigil.db"))
        self.bundle = os.path.join(self.dir, "secrets.json")

    def tearDown(self):
        self.storage.close()

    def test_export_then_import_restores_settings_and_ssh(self):
        self.storage.set_setting("llm", {"connections": [{"id": "c1",
                                                          "api_key": "sk-export"}]})
        self.storage.set_setting("github", {"token": "gh-export"})
        hid = self.storage.add_ssh_host("box", "10.0.0.3", 22, "dev",
                                        "password", password="ssh-pw")
        out = secrets.export_bundle(self.storage, self.bundle, "passphrase-123")
        self.assertEqual(out["domains"], 2)
        # 文件里不能出现明文
        with open(self.bundle, encoding="utf-8") as f:
            blob = f.read()
        self.assertNotIn("sk-export", blob)
        self.assertNotIn("ssh-pw", blob)

        self.storage.set_setting("llm", {"connections": []})
        self.storage.set_setting("github", {"token": ""})
        self.storage.update_ssh_host(hid, {"password": ""})

        result = secrets.import_bundle(self.storage, self.bundle, "passphrase-123")
        self.assertEqual(result["domains"], 2)
        self.assertEqual(
            self.storage.get_setting("llm")["connections"][0]["api_key"], "sk-export")
        self.assertEqual(self.storage.get_setting("github")["token"], "gh-export")
        self.assertEqual(self.storage.get_ssh_host(hid)["password"], "ssh-pw")

    def test_wrong_passphrase_is_rejected(self):
        secrets.export_bundle(self.storage, self.bundle, "passphrase-123")
        with self.assertRaises(ValueError):
            secrets.import_bundle(self.storage, self.bundle, "wrong-passphrase")


if __name__ == "__main__":
    unittest.main()
