"""SSH 10 项增强回归测试：ssh_config / ssh_transcript / api/ssh_ext / env_tag & jump_host_id。"""
from __future__ import annotations

import os
import tempfile
import unittest
from unittest.mock import patch

from vigil import ssh_config, ssh_transcript
from vigil.api import Api
from vigil.storage import Storage


class _FakeSession:
    def __init__(self, sid: str, label: str, env_tag: str = "", raw: bytes = b""):
        import threading
        self.id = sid
        self.label = label
        self.env_tag = env_tag
        self.cwd = "/etc/nginx"
        self.buffer = bytearray(raw)
        self.cond = threading.Condition()
        self.transcript_recorder = None
        self.client = object()


class _FakeManager:
    def __init__(self, sessions: dict[str, _FakeSession]):
        self.sessions = sessions

    def get(self, sid: str):
        return self.sessions[sid]

    def get_transcript(self, sid: str, max_chars: int = 200_000):
        s = self.sessions[sid]
        return {
            "text": ssh_transcript.sanitize_transcript(bytes(s.buffer), max_chars=max_chars),
            "cwd": s.cwd,
            "label": s.label,
            "recording": {"recording": bool(s.transcript_recorder), "path": "", "bytes": 0},
        }

    def start_transcript(self, sid: str, log_dir: str):
        s = self.sessions[sid]
        rec = ssh_transcript.SessionTranscriptRecorder(log_dir, s.label)
        s.transcript_recorder = rec
        return rec.info()

    def stop_transcript(self, sid: str):
        s = self.sessions[sid]
        rec = s.transcript_recorder
        s.transcript_recorder = None
        return rec.close() if rec else {"recording": False, "path": "", "bytes": 0}

    def sftp_read_file(self, sid: str, path: str):
        return {"content": f"from:{sid}:{path}\nline=1\n"}

    def sftp_transfer_between(self, src_sid: str, src_path: str, dst_sid: str, dst_dir: str):
        return {"ok": True, "src_path": src_path, "dst_path": f"{dst_dir}/a.conf", "size": 42}


class SshConfigTests(unittest.TestCase):
    def test_parse_ssh_config_and_env_infer(self):
        with tempfile.TemporaryDirectory() as td:
            cfg = os.path.join(td, "config")
            with open(cfg, "w", encoding="utf-8") as fh:
                fh.write(
                    "Host *\n"
                    "  ServerAliveInterval 60\n\n"
                    "Host bastion\n"
                    "  HostName 1.2.3.4\n"
                    "  User ops\n"
                    "  Port 2222\n\n"
                    "Host prod-app-01\n"
                    "  HostName 10.0.0.5\n"
                    "  User deploy\n"
                    "  ProxyJump bastion\n"
                    "  IdentityFile ~/.ssh/id_ed25519\n"
                )
            entries = ssh_config.parse_ssh_config(cfg, existing_hosts=[])
            self.assertEqual(len(entries), 2)
            by_alias = {e["alias"]: e for e in entries}
            self.assertEqual(by_alias["bastion"]["port"], 2222)
            self.assertEqual(by_alias["prod-app-01"]["proxy_jump"], "bastion")
            self.assertEqual(by_alias["prod-app-01"]["env_tag"], "prod")
            self.assertEqual(by_alias["prod-app-01"]["auth_type"], "key")

    def test_resolve_jump_chain_cycle_guard(self):
        with tempfile.TemporaryDirectory() as td:
            st = Storage(os.path.join(td, "test.db"))
            try:
                id1 = st.add_ssh_host("j1", "10.0.0.1", 22, "root", "password", "pw1")
                id2 = st.add_ssh_host("j2", "10.0.0.2", 22, "root", "password", "pw2", jump_host_id=id1)
                chain = ssh_config.resolve_jump_chain(st, st.get_ssh_host(id2))
                self.assertEqual(len(chain), 1)
                self.assertEqual(chain[0]["id"], id1)
                # 构造环路
                st.update_ssh_host(id1, {"jump_host_id": id2})
                with self.assertRaises(ValueError):
                    ssh_config.resolve_jump_chain(st, st.get_ssh_host(id2))
            finally:
                st.close()


class SshTranscriptTests(unittest.TestCase):
    def test_extract_cwd_osc7_and_prompt(self):
        self.assertEqual(
            ssh_transcript.extract_cwd_from_bytes(b"\x1b]7;file://srv/etc/nginx/conf.d\x07$ "),
            "/etc/nginx/conf.d",
        )
        self.assertEqual(
            ssh_transcript.extract_cwd_from_bytes(b"output\r\nroot@web01:/var/log/nginx# "),
            "/var/log/nginx",
        )
        self.assertEqual(
            ssh_transcript.extract_cwd_from_bytes(b"weida@weida-virtual-machine:~$ "),
            "~",
        )
        self.assertEqual(
            ssh_transcript.extract_cwd_from_bytes(b"weida@weida-virtual-machine:~/frontend-gateway$ "),
            "~/frontend-gateway",
        )
        self.assertEqual(
            ssh_transcript.extract_cwd_from_bytes(b"\x1b[?2004h\x1b[01;32mweida@vm\x1b[00m:\x1b[01;34m~/app/\x1b[00m$ "),
            "~/app",
        )
        # CentOS / Conda 短目录名提示符 + 回显 cd 命令（含退格/CSI 光标擦除/Tab 响铃 \x07）
        for raw_cd in (
            b"cd /home/j\x08\x1b[Kl\x07og/",
            b"cd /home/j\x1b[1D\x1b[Kl\x07og/",
            b"cd /home/j\x08\x1b[1Pl\x07og/",
            b"cd /home/j\x08 \x08l\x07og/",
        ):
            buf_t = b"(base) [root@VM-12-9-centos ~]# " + raw_cd + b"\r\n(base) [root@VM-12-9-centos log]# "
            got, _ = ssh_transcript.extract_cwd_stateful(buf_t, current_cwd="~", total_len=len(buf_t), last_cd_pos=-1)
            self.assertEqual(got, "/home/log")

        buf = b"Last login: Wed Dec 30 16:16:36 2026\r\n(base) [root@VM-12-9-centos ~]# cd /home/loog\x08 \x08\x08 \x08g/\r\n(base) [root@VM-12-9-centos log]# "
        cwd1, pos1 = ssh_transcript.extract_cwd_stateful(buf, current_cwd="~", total_len=len(buf), last_cd_pos=-1)
        self.assertEqual(cwd1, "/home/log")
        # 后续按键或重复扫描不应重复触发同一条 cd
        buf_typing = buf + b"l"
        cwd_dup, pos_dup = ssh_transcript.extract_cwd_stateful(buf_typing, current_cwd=cwd1, total_len=len(buf_typing), last_cd_pos=pos1)
        self.assertIsNone(cwd_dup)
        self.assertEqual(pos_dup, pos1)
        # 相对 cd .. 正确返回上级且仅执行一次
        buf2 = buf + b"cd ..\r\n(base) [root@VM-12-9-centos home]# "
        cwd2, pos2 = ssh_transcript.extract_cwd_stateful(buf2, current_cwd=cwd1, prev_cwd="~", total_len=len(buf2), last_cd_pos=pos1)
        self.assertEqual(cwd2, "/home")
        # cd 失败（中间有报错行）不应改动 cwd
        buf_err = buf2 + b"cd /nope\r\n-bash: cd: /nope: No such file or directory\r\n(base) [root@VM-12-9-centos home]# "
        cwd_err, _ = ssh_transcript.extract_cwd_stateful(buf_err, current_cwd=cwd2, total_len=len(buf_err), last_cd_pos=pos2)
        self.assertIsNone(cwd_err)

    def test_track_cwd_from_input(self):
        self.assertEqual(ssh_transcript.track_cwd_from_input("/var/log", "cd nginx"), "/var/log/nginx")
        self.assertEqual(ssh_transcript.track_cwd_from_input("/var/log", "cd /etc/ssh"), "/etc/ssh")
        self.assertEqual(ssh_transcript.track_cwd_from_input("/home/weida", "cd"), "~")
        self.assertEqual(ssh_transcript.track_cwd_from_input("~", "cd frontend-gateway"), "~/frontend-gateway")
        self.assertEqual(ssh_transcript.track_cwd_from_input("~/frontend-gateway", "cd .."), "~")
        self.assertEqual(ssh_transcript.track_cwd_from_input("/var/log", "cd ~/logs/"), "~/logs")
        self.assertIsNone(ssh_transcript.track_cwd_from_input("/var/log", "cd /tmp && ls"))

    def test_sanitize_and_recorder(self):
        raw = b"\x1b[31mERROR\x1b[0m password=mysecret123\r\n"
        clean = ssh_transcript.sanitize_transcript(raw)
        self.assertIn("ERROR", clean)
        self.assertNotIn("mysecret123", clean)
        self.assertNotIn("\x1b[", clean)
        with tempfile.TemporaryDirectory() as td:
            rec = ssh_transcript.SessionTranscriptRecorder(td, "web/prod:01")
            rec.write(raw)
            info = rec.close()
            self.assertFalse(info["recording"])
            self.assertTrue(os.path.isfile(info["path"]))
            with open(info["path"], encoding="utf-8") as fh:
                content = fh.read()
            self.assertNotIn("mysecret123", content)


class SshExtApiTests(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.storage = Storage(os.path.join(self._td.name, "vigil.db"))
        self.api = Api(self.storage, None, None)
        self.fake_mgr = _FakeManager({
            "s1": _FakeSession("s1", "prod-1", "prod", b"\x1b[32mok\x1b[0m token=sk-1234567890abcdef"),
            "s2": _FakeSession("s2", "test-1", "test", b"hello"),
        })

    def tearDown(self):
        self.storage.close()
        self._td.cleanup()

    def test_host_env_and_jump_save(self):
        st, d1 = self.api.handle("POST", "/api/ssh/host/save", {}, {
            "name": "bastion", "host": "1.1.1.1", "port": 22, "username": "ops",
            "auth_type": "password", "password": "pw", "env_tag": "prod",
        })
        self.assertEqual(st, 200)
        jid = d1["id"]
        st, d2 = self.api.handle("POST", "/api/ssh/host/save", {}, {
            "name": "app", "host": "10.0.0.2", "port": 22, "username": "root",
            "auth_type": "password", "password": "pw", "env_tag": "staging",
            "jump_host_id": jid,
        })
        self.assertEqual(st, 200)
        app_row = [h for h in d2["hosts"] if h["id"] == d2["id"]][0]
        self.assertEqual(app_row["env_tag"], "staging")
        self.assertEqual(app_row["jump_host_id"], jid)
        # 不能把自己设为跳板机
        from vigil.api.common import ApiError
        with self.assertRaises(ApiError) as ctx:
            self.api.handle("POST", "/api/ssh/host/save", {}, {
                "id": jid, "name": "bastion", "host": "1.1.1.1", "port": 22,
                "username": "ops", "auth_type": "password", "jump_host_id": jid,
            })
        self.assertEqual(ctx.exception.status, 400)
        self.assertIn("自身", str(ctx.exception))

    def test_transcript_save_note_and_inbox(self):
        with patch.object(self.api, "_ssh_manager", return_value=self.fake_mgr):
            st, res_note = self.api.handle("POST", "/api/ssh/transcript/save", {}, {
                "id": "s1", "target": "note",
            })
            self.assertEqual(st, 200)
            self.assertEqual(res_note["target"], "note")
            self.assertNotIn("sk-1234567890abcdef", res_note["note"]["body"])

            st, res_inbox = self.api.handle("POST", "/api/ssh/transcript/save", {}, {
                "id": "s1", "target": "inbox",
            })
            self.assertEqual(st, 200)
            self.assertEqual(res_inbox["target"], "inbox")
            self.assertIn("SSH 排障日志", res_inbox["item"]["title"])

    def test_dispatch_danger_guard_and_exec(self):
        from vigil.api.common import ApiError
        with patch.object(self.api, "_ssh_manager", return_value=self.fake_mgr):
            with self.assertRaises(ApiError) as ctx:
                self.api.handle("POST", "/api/ssh/dispatch", {}, {
                    "session_ids": ["s1"], "command": "rm -rf /etc/demo",
                })
            self.assertEqual(ctx.exception.status, 400)
            self.assertIn("高危命令", str(ctx.exception))

            with patch("vigil.ssh_ops._exec_client", return_value={
                "exit_code": 0, "timed_out": False, "output": "up 10 days",
            }):
                st, ok = self.api.handle("POST", "/api/ssh/dispatch", {}, {
                    "session_ids": ["s1", "s2"], "command": "uptime",
                })
            self.assertEqual(st, 200)
            self.assertEqual(len(ok["results"]), 2)
            self.assertTrue(all(r["ok"] for r in ok["results"]))

    def test_cross_host_compare_and_transfer(self):
        with patch.object(self.api, "_ssh_manager", return_value=self.fake_mgr):
            st, cmp_res = self.api.handle("POST", "/api/ssh/sftp/compare-pair", {}, {
                "left_session_id": "s1", "left_path": "/etc/a.conf",
                "right_session_id": "s2", "right_path": "/etc/a.conf",
            })
            self.assertEqual(st, 200)
            self.assertIn("from:s1:/etc/a.conf", cmp_res["left"]["content"])
            self.assertIn("from:s2:/etc/a.conf", cmp_res["right"]["content"])

            st, tr_res = self.api.handle("POST", "/api/ssh/sftp/transfer-between", {}, {
                "src_session_id": "s1", "src_path": "/etc/a.conf",
                "dst_session_id": "s2", "dst_dir": "/tmp",
            })
            self.assertEqual(st, 200)
            self.assertEqual(tr_res["dst_path"], "/tmp/a.conf")


if __name__ == "__main__":
    unittest.main()
