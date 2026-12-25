"""密码库：加密边界、解锁会话、API 契约与「库里没有明文」回归锁。

主密码/明文只在本进程内存中出现；测试只断言行为与密文，不打印任何秘密。
"""
import json
import os
import time
import unittest
from unittest import mock

from vigil import passwords as pw
from vigil.api import Api, ApiError
from vigil.storage import Storage

MASTER = "correct horse battery staple"
NEW_MASTER = "another long master phrase"


def _entry(**kwargs):
    data = {
        "title": "GitHub",
        "username": "rookie@example.com",
        "password": "s3cret-密码-42",
        "url": "https://github.com/login",
        "notes": "两步验证恢复码在抽屉里",
        "tags": ["开发", "账号"],
    }
    data.update(kwargs)
    return data


@unittest.skipUnless(pw.crypto_available(), "缺少 cryptography")
class PasswordVaultTest(unittest.TestCase):
    def setUp(self):
        pw.lock()
        self.storage = Storage(":memory:")

    def tearDown(self):
        pw.lock()
        self.storage.close()

    def test_setup_unlock_lock(self):
        self.assertFalse(pw.status(self.storage)["has_vault"])
        st = pw.setup(self.storage, MASTER)
        self.assertTrue(st["has_vault"])
        self.assertFalse(st["locked"])
        pw.lock()
        self.assertTrue(pw.status(self.storage)["locked"])
        with self.assertRaises(pw.PasswordError) as ctx:
            pw.unlock(self.storage, "wrong master")
        self.assertEqual(ctx.exception.status, 401)
        st = pw.unlock(self.storage, MASTER)
        self.assertFalse(st["locked"])

    def test_master_policy(self):
        with self.assertRaises(pw.PasswordError) as ctx:
            pw.setup(self.storage, "short")
        self.assertEqual(ctx.exception.status, 400)
        pw.setup(self.storage, MASTER)
        with self.assertRaises(pw.PasswordError) as ctx:
            pw.setup(self.storage, MASTER)
        self.assertEqual(ctx.exception.status, 409)

    def test_entry_is_encrypted_at_rest(self):
        pw.setup(self.storage, MASTER)
        item = pw.save_entry(self.storage, _entry())
        row = self.storage.password_entry_get(item["id"])
        self.assertNotIn("s3cret", row["blob"])
        self.assertNotIn("GitHub", row["blob"])
        self.assertNotIn("rookie", row["blob"])
        self.assertNotIn("抽屉", row["blob"])
        # 列表不回密码 / 备注；查看与编辑才解出秘密
        listed = pw.list_entries(self.storage)["items"][0]
        self.assertTrue(listed["has_password"])
        self.assertTrue(listed["has_notes"])
        self.assertNotIn("password", listed)
        self.assertNotIn("notes", listed)
        full = pw.get_entry(self.storage, item["id"])
        self.assertEqual(full["password"], _entry()["password"])
        self.assertEqual(full["notes"], _entry()["notes"])
        self.assertEqual(pw.reveal_entry(self.storage, item["id"])["password"],
                         _entry()["password"])

    def test_update_delete_and_locked_guard(self):
        pw.setup(self.storage, MASTER)
        item = pw.save_entry(self.storage, _entry())
        updated = pw.save_entry(self.storage, _entry(password="new-pass"), entry_id=item["id"])
        self.assertEqual(updated["id"], item["id"])
        self.assertEqual(pw.get_entry(self.storage, item["id"])["password"], "new-pass")
        pw.lock()
        for fn in (lambda: pw.list_entries(self.storage),
                   lambda: pw.get_entry(self.storage, item["id"]),
                   lambda: pw.reveal_entry(self.storage, item["id"]),
                   lambda: pw.save_entry(self.storage, _entry()),
                   lambda: pw.delete_entry(self.storage, item["id"])):
            with self.assertRaises(pw.PasswordError) as ctx:
                fn()
            self.assertEqual(ctx.exception.status, 423)
        pw.unlock(self.storage, MASTER)
        self.assertTrue(pw.delete_entry(self.storage, item["id"])["deleted"])
        self.assertEqual(pw.list_entries(self.storage)["items"], [])

    def test_change_master_reencrypts(self):
        pw.setup(self.storage, MASTER)
        a = pw.save_entry(self.storage, _entry(title="A"))
        b = pw.save_entry(self.storage, _entry(title="B"))
        blob_a = self.storage.password_entry_get(a["id"])["blob"]
        pw.change_master(self.storage, MASTER, NEW_MASTER)
        self.assertNotEqual(self.storage.password_entry_get(a["id"])["blob"], blob_a)
        pw.lock()
        with self.assertRaises(pw.PasswordError):
            pw.unlock(self.storage, MASTER)
        pw.unlock(self.storage, NEW_MASTER)
        titles = {x["title"] for x in pw.list_entries(self.storage)["items"]}
        self.assertEqual(titles, {"A", "B"})
        self.assertEqual(pw.get_entry(self.storage, b["id"])["password"], _entry()["password"])

    def test_idle_lock_expires_session(self):
        pw.setup(self.storage, MASTER)
        with mock.patch.object(pw, "IDLE_SEC", -1):
            with self.assertRaises(pw.PasswordError) as ctx:
                pw.list_entries(self.storage)
        self.assertEqual(ctx.exception.status, 423)
        self.assertTrue(pw.status(self.storage)["locked"])

    def test_missing_crypto_degrades_explicitly(self):
        with mock.patch.object(pw, "_CRYPTO_OK", False):
            st = pw.status(self.storage)
            self.assertFalse(st["crypto"])
            with self.assertRaises(pw.PasswordError) as ctx:
                pw.setup(self.storage, MASTER)
        self.assertEqual(ctx.exception.status, 503)

    def test_totp_favorite_fields_and_encrypted_restore(self):
        pw.setup(self.storage, MASTER)
        # RFC 6238 测试向量（Base32("12345678901234567890") = GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ）
        totp_rfc = pw._generate_totp("GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ", at_time=59)
        self.assertEqual(totp_rfc["code"], "287082")
        self.assertEqual(totp_rfc["period"], 30)

        saved = pw.save_entry(self.storage, _entry(
            favorite=True,
            totp="otpauth://totp/GitHub:rookie?secret=JBSWY3DPEHPK3PXP&issuer=GitHub",
            fields=[{"label": "SSH 端口", "value": "2222", "secret": False},
                    {"label": "恢复码", "value": "ABCD-EFGH", "secret": True}],
        ))
        self.assertTrue(saved["favorite"])
        self.assertTrue(saved["has_totp"])
        self.assertEqual(saved["field_count"], 2)
        self.assertIn(saved["strength"], ("weak", "fair", "good", "strong"))
        # 列表接口绝不回传 totp 种子或 fields 明文
        listed = pw.list_entries(self.storage)["items"][0]
        self.assertNotIn("totp", listed)
        self.assertNotIn("fields", listed)

        # 按需计算 TOTP 6 位动态码
        otp = pw.totp_entry(self.storage, saved["id"])
        self.assertEqual(len(otp["code"]), 6)
        self.assertTrue(otp["code"].isdigit())

        # 切换收藏无需回传密码
        unfav = pw.toggle_favorite(self.storage, saved["id"], False)
        self.assertFalse(unfav["favorite"])

        # 导出加密备份并恢复到另一个主密码的库
        backup = pw.export_encrypted(self.storage)
        other = Storage(":memory:")
        try:
            pw.lock()
            pw.setup(other, NEW_MASTER)
            res = pw.import_encrypted(other, backup, MASTER)
            self.assertEqual(res["imported"], 1)
            self.assertEqual(res["skipped"], 0)
            # 重复导入自动去重
            res2 = pw.import_encrypted(other, backup, MASTER)
            self.assertEqual(res2["imported"], 0)
            self.assertEqual(res2["skipped"], 1)
            restored = pw.list_entries(other)["items"][0]
            full = pw.get_entry(other, restored["id"])
            self.assertEqual(full["password"], _entry()["password"])
            self.assertEqual(len(full["fields"]), 2)
        finally:
            other.close()

    def test_secret_clipboard_copy_and_auto_clear(self):
        from vigil import clipboard as clip_mod
        pw.setup(self.storage, MASTER)
        saved = pw.save_entry(self.storage, _entry())
        cleared_calls = []

        with mock.patch.object(clip_mod, "write_secret_text", return_value=(True, 42)) as m_write, \
             mock.patch.object(clip_mod, "clear_clipboard", side_effect=lambda expected_seq=0: (cleared_calls.append(expected_seq) or (True, False))):
            res = pw.copy_secret_to_clipboard(self.storage, entry_id=saved["id"], clear_sec=60)
            self.assertTrue(res["copied"])
            self.assertEqual(res["clear_sec"], 60)
            m_write.assert_called_once_with(_entry()["password"])

            # 立即清空会取消定时器并调用原生清空
            clr = pw.clear_secret_clipboard(force=True)
            self.assertTrue(clr["cleared"])
            self.assertEqual(cleared_calls, [0])

            # 取消定时清空
            pw.copy_secret_to_clipboard(self.storage, text="temp-secret", clear_sec=60)
            self.assertTrue(pw.cancel_secret_clipboard_clear()["cancelled"])


@unittest.skipUnless(pw.crypto_available(), "缺少 cryptography")
class PasswordApiTest(unittest.TestCase):
    def setUp(self):
        pw.lock()
        self.storage = Storage(":memory:")
        self.api = Api(self.storage, None, None)

    def tearDown(self):
        pw.lock()
        self.storage.close()

    def call(self, method, path, body=None):
        return self.api.handle(method, path, {}, body or {})

    def test_api_crud(self):
        status, d = self.call("GET", "/api/passwords/status")
        self.assertEqual(status, 200)
        self.assertFalse(d["has_vault"])
        status, d = self.call("POST", "/api/passwords/setup", {"master": MASTER})
        self.assertEqual(status, 200)
        self.assertFalse(d["locked"])
        status, d = self.call("POST", "/api/passwords/items", _entry())
        self.assertEqual(status, 200)
        entry_id = d["item"]["id"]
        status, d = self.call("GET", "/api/passwords/items")
        self.assertEqual(len(d["items"]), 1)
        status, d = self.call("GET", f"/api/passwords/items/{entry_id}")
        self.assertEqual(d["item"]["password"], _entry()["password"])
        status, d = self.call("POST", f"/api/passwords/items/{entry_id}/reveal")
        self.assertEqual(d["password"], _entry()["password"])
        status, d = self.call("PUT", f"/api/passwords/items/{entry_id}",
                              _entry(username="new@example.com", password="p2"))
        self.assertEqual(d["item"]["username"], "new@example.com")
        status, d = self.call("POST", "/api/passwords/lock")
        self.assertTrue(d["locked"])
        with self.assertRaises(ApiError) as ctx:
            self.call("GET", "/api/passwords/items")
        self.assertEqual(ctx.exception.status, 423)
        self.call("POST", "/api/passwords/unlock", {"master": MASTER})
        status, d = self.call("DELETE", f"/api/passwords/items/{entry_id}")
        self.assertTrue(d["deleted"])

    def test_api_rejects_bad_master(self):
        self.call("POST", "/api/passwords/setup", {"master": MASTER})
        self.call("POST", "/api/passwords/lock")
        with self.assertRaises(ApiError) as ctx:
            self.call("POST", "/api/passwords/unlock", {"master": "nope"})
        self.assertEqual(ctx.exception.status, 401)
        with self.assertRaises(ApiError) as ctx:
            self.call("POST", "/api/passwords/setup", {"master": MASTER})
        self.assertEqual(ctx.exception.status, 409)

    def test_api_master_change(self):
        self.call("POST", "/api/passwords/setup", {"master": MASTER})
        status, d = self.call("POST", "/api/passwords/master",
                              {"current": MASTER, "new": NEW_MASTER})
        self.assertEqual(status, 200)
        self.call("POST", "/api/passwords/lock")
        with self.assertRaises(ApiError):
            self.call("POST", "/api/passwords/unlock", {"master": MASTER})
        self.call("POST", "/api/passwords/unlock", {"master": NEW_MASTER})


class PasswordsFrontendContractTest(unittest.TestCase):
    """新页面的注册清单是手写清单（routes / App / 工具箱 / 启动器 / 命令面板 / 关于），
    漏一处就搜不到或直达 404；同时锁住密码库的本机回环守卫。"""

    def _read(self, *parts):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(root, *parts), encoding="utf-8") as f:
            return f.read()

    def test_page_registered_everywhere(self):
        routes = self._read("frontend", "src", "lib", "routes.js")
        self.assertIn("passwords: { hash: '#/passwords'", routes)
        self.assertIn("'passwords'", routes)
        self.assertIn("if (h.startsWith('#/passwords'))", routes)
        self.assertIn("PasswordsPage", self._read("frontend", "src", "App.jsx"))
        self.assertIn("page === 'passwords'", self._read("frontend", "src", "App.jsx"))
        self.assertIn("key: 'passwords'", routes)
        self.assertIn("TOOLBOX_GROUPS",
                      self._read("frontend", "src", "pages", "ToolboxPage.jsx"))
        self.assertIn("act-passwords", self._read("vigil", "launcher.py"))
        self.assertIn("go-passwords",
                      self._read("frontend", "src", "components", "CommandPalette.jsx"))
        self.assertIn("密码管理", self._read("frontend", "src", "pages", "AboutPage.jsx"))
        self.assertIn("#/passwords", self._read("README.md"))

    def test_loopback_guard(self):
        from vigil.app import Handler
        self.assertTrue(Handler._is_loopback("127.0.0.1"))
        self.assertTrue(Handler._is_loopback("127.8.9.10"))
        self.assertTrue(Handler._is_loopback("::1"))
        self.assertFalse(Handler._is_loopback("192.168.1.8"))
        src = self._read("vigil", "app.py")
        self.assertIn('path.startswith("/api/passwords")', src)

    def test_list_api_never_carries_password(self):
        src = self._read("vigil", "passwords.py")
        block = src.split("def _public_entry", 1)[1].split("def _read_entry", 1)[0]
        self.assertIn("has_password", block)
        self.assertIn("has_notes", block)
        self.assertIn("include_secret", block)
        # 列表默认不带 password；只有编辑路径显式打开 include_secret
        listed = src.split("def list_entries", 1)[1].split("def get_entry", 1)[0]
        self.assertNotIn("include_secret=True", listed)

    def test_vault_split_view_and_on_demand_notes(self):
        """保险库 = 左条目 + 右详情；备注只在显式点击后才 GET 整条。"""
        page = self._read("frontend", "src", "pages", "PasswordsPage.jsx")
        self.assertIn("pw-vault", page)
        self.assertIn("PasswordRailItem", page)
        self.assertIn("PasswordDetail", page)
        self.assertIn("openNotes", page)
        self.assertIn("/api/passwords/items/${item.id}", page)
        detail = self._read("frontend", "src", "features", "passwords", "PasswordDetail.jsx")
        self.assertIn("onLoadNotes", detail)
        self.assertIn("••••••••", detail)
        self.assertNotIn("item.password", detail)


if __name__ == "__main__":
    unittest.main()
