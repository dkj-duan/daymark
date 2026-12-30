"""堡垒机 / 外部 SSH 客户端与 L1/L2/L3 自适应通道复用单测。"""
from __future__ import annotations

import os
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from vigil import ssh_handoff, ssh_tools, ssh_uri
from vigil.api import Api
from vigil.api.common import ApiError
from vigil.storage import Storage


class SshUriParserTests(unittest.TestCase):
    def test_putty_template_with_bastion_user(self):
        parsed = ssh_uri.parse_ssh_launch_args([
            "-ssh", "-P", "2222", "-l", "admin#root#10.0.0.5", "-pw", "secret-tok", "127.0.0.1",
        ])
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed["source_format"], "putty")
        self.assertEqual(parsed["host"], "127.0.0.1")
        self.assertEqual(parsed["port"], 2222)
        self.assertEqual(parsed["username"], "admin#root#10.0.0.5")
        self.assertEqual(parsed["password"], "secret-tok")
        self.assertTrue(parsed["ephemeral"])

    def test_xshell_url_with_raw_hash_in_userinfo(self):
        parsed = ssh_uri.parse_ssh_command_line(
            "Xshell.exe -url ssh://ops#root#10.0.0.9:my%20pass@127.0.0.1:22022"
        )
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed["source_format"], "xshell")
        self.assertEqual(parsed["host"], "127.0.0.1")
        self.assertEqual(parsed["port"], 22022)
        self.assertEqual(parsed["username"], "ops#root#10.0.0.9")
        self.assertEqual(parsed["password"], "my pass")

    def test_openssh_and_mobaxterm_templates(self):
        o = ssh_uri.parse_ssh_command_line("ssh -p 2222 -i C:\\keys\\id_ed25519 deploy@10.0.0.8")
        self.assertEqual(o["source_format"], "openssh")
        self.assertEqual(o["auth_type"], "key")
        self.assertEqual(o["username"], "deploy")
        self.assertEqual(o["port"], 2222)

        m = ssh_uri.parse_ssh_command_line('MobaXterm.exe -newtab "ssh -p 3322 alice@127.0.0.1"')
        self.assertEqual(m["source_format"], "mobaxterm")
        self.assertEqual(m["host"], "127.0.0.1")
        self.assertEqual(m["port"], 3322)
        self.assertEqual(m["username"], "alice")

    def test_plain_app_args_ignored_and_redact(self):
        self.assertIsNone(ssh_uri.parse_ssh_launch_args(["--tray"]))
        self.assertIsNone(ssh_uri.parse_ssh_launch_args(["--desktop"]))
        quoted = ssh_uri.parse_ssh_launch_args(["-ssh -P 2222 -l ops -pw tok 127.0.0.1"])
        self.assertIsNotNone(quoted)
        self.assertEqual(quoted["source_format"], "putty")
        self.assertEqual(quoted["port"], 2222)
        red = ssh_uri.redact_launch_args(["-ssh", "-pw", "supersecret", "127.0.0.1"])
        self.assertNotIn("supersecret", red)
        self.assertIn("***", red)
        red_uri = ssh_uri.redact_launch_args(["ssh://alice:mysecret@10.0.0.1:22"])
        self.assertNotIn("mysecret", red_uri)
        self.assertIn("alice:***@10.0.0.1:22", red_uri)


class SshHandoffAndMuxTests(unittest.TestCase):
    def tearDown(self):
        ssh_handoff.clear_all()

    def test_queue_never_exposes_plaintext_and_pops_once(self):
        req_id = ssh_handoff.enqueue({
            "host": "127.0.0.1", "port": 2222, "username": "u", "password": "pw!", "source_format": "putty",
        }, notify=False)
        pub = ssh_handoff.list_pending_public()
        self.assertEqual(len(pub), 1)
        self.assertNotIn("password", pub[0])
        self.assertTrue(pub[0]["has_password"])
        popped = ssh_handoff.pop_pending(req_id)
        self.assertEqual(popped["password"], "pw!")
        self.assertIsNone(ssh_handoff.pop_pending(req_id))

    def test_l2_mux_skips_second_dial_and_l3_fallback(self):
        mgr = ssh_tools.SshSessionManager()
        client = MagicMock()
        client.open_sftp.side_effect = RuntimeError("subsystem request failed")
        chan = MagicMock()
        sess = ssh_tools.SshSession(client, chan, "bastion-demo")
        sess.ephemeral = True
        sess.channel_mode = "mux"
        sess._browse_dial = MagicMock()

        # L2 模式下绝不触发 _browse_dial 二次拨号
        self.assertIsNone(mgr._browse_client(sess))
        sess._browse_dial.assert_not_called()

        # SFTP 被拒后自动记录 caps["sftp"] = False 并抛出友好 403
        with self.assertRaises(ssh_tools.SshError) as ctx:
            mgr._sftp(sess)
        self.assertEqual(ctx.exception.status, 403)
        self.assertIn("堡垒机", str(ctx.exception))
        self.assertIs(sess.caps["sftp"], False)

        # 若 exec 也被拒，自动进入 L3 纯单 Shell 模式
        mgr._record_cap(sess, "exec", False)
        self.assertEqual(sess.channel_mode, "shell")

    def test_external_api_ipc_auth_and_parse(self):
        with tempfile.TemporaryDirectory() as td:
            st = Storage(os.path.join(td, "vigil.db"))
            try:
                api = Api(st, None, None)
                ssh_handoff.write_ipc_info(td, 19999)
                with patch.object(ssh_handoff, "_IPC_TOKEN", "good-tok"):
                    with self.assertRaises(ApiError) as ctx:
                        api.handle("POST", "/api/ssh/external/enqueue", {}, {
                            "host": "127.0.0.1", "port": 22, "_ipc_header": "bad",
                        })
                    self.assertEqual(ctx.exception.status, 403)

                    code, res = api.handle("POST", "/api/ssh/external/enqueue", {}, {
                        "host": "127.0.0.1", "port": 2222, "username": "ops",
                        "password": "otp-password", "_ipc_header": "good-tok",
                    })
                    self.assertEqual(code, 200)
                    req_id = res["id"]

                    code, pend = api.handle("GET", "/api/ssh/external/pending", {}, {})
                    self.assertEqual(code, 200)
                    self.assertEqual(pend["items"][0]["id"], req_id)
                    self.assertNotIn("password", pend["items"][0])

                code, parsed = api.handle("POST", "/api/ssh/external/parse", {}, {
                    "text": "-ssh -P 22 -l admin -pw topsecret 127.0.0.1",
                })
                self.assertEqual(code, 200)
                self.assertEqual(parsed["parsed"]["source_format"], "putty")
                self.assertNotIn("password", parsed["parsed"])
                self.assertTrue(parsed["parsed"]["has_password"])

                code, cinfo = api.handle("GET", "/api/ssh/external/client-info", {}, {})
                self.assertEqual(code, 200)
                self.assertTrue(cinfo["launch"]["executable"])
                self.assertEqual(len(cinfo["templates"]), 4)
            finally:
                ssh_handoff.remove_ipc_info(td)
                st.close()


if __name__ == "__main__":
    unittest.main()
