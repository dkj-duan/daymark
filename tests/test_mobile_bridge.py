"""手机伴侣（vigil.mobile）端到端协议、鉴权、防重放、权限门禁与业务单元测试。"""
from __future__ import annotations

import base64
import json
import os
import shutil
import socket
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from unittest import mock

from vigil.mobile import MobileBridge, PROTOCOL_VERSION, sign_request
from vigil.mobile.auth import NonceCache, PairingManager, sha256_hex
from vigil.mobile.remote import validate_http_url
from vigil.storage import Storage


def _http_json(base_url: str, method: str, path: str, body=None, headers=None):
    raw = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else b""
    req = urllib.request.Request(
        f"{base_url}{path}",
        data=raw if method == "POST" else None,
        method=method,
        headers={
            **({"Content-Type": "application/json; charset=utf-8"} if body is not None else {}),
            **(headers or {}),
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode("utf-8"))


def _signed_headers(device_id: str, secret: str, method: str, path: str, body_bytes: bytes = b"",
                    ts: int | None = None, nonce: str | None = None) -> dict:
    t = str(int(time.time()) if ts is None else int(ts))
    n = nonce or f"nonce_{int(time.time() * 1e6)}_{os.urandom(4).hex()}"
    sign = sign_request(secret, method, path, t, n, sha256_hex(body_bytes))
    return {
        "X-Daymark-Device": device_id,
        "X-Daymark-Ts": t,
        "X-Daymark-Nonce": n,
        "X-Daymark-Sign": sign,
        "X-Daymark-App-Ver": "1.0.0",
    }


class TestMobileAuthPrimitives(unittest.TestCase):
    def test_nonce_replay_blocked(self):
        cache = NonceCache(ttl_sec=60, max_size=512)
        self.assertTrue(cache.check_and_store("dev1", "abcdefgh1234"))
        self.assertFalse(cache.check_and_store("dev1", "abcdefgh1234"))
        self.assertTrue(cache.check_and_store("dev2", "abcdefgh1234"))
        self.assertFalse(cache.check_and_store("dev1", "short"))

    def test_pairing_bruteforce_lock(self):
        pm = PairingManager()
        sess = pm.start(host_ip="192.168.1.84", ttl_sec=180)
        for _ in range(7):
            ok, code, _ = pm.consume("000000")
            self.assertFalse(ok)
            self.assertEqual(code, "PAIR_INVALID")
        ok, code, _ = pm.consume("000000")
        self.assertFalse(ok)
        self.assertEqual(code, "PAIR_LOCKED")
        # 锁定后即使正确配对码也作废
        ok, code, _ = pm.consume(sess.code)
        self.assertFalse(ok)
        self.assertEqual(code, "PAIR_NOT_ACTIVE")

    def test_validate_http_url_rejects_dangerous_schemes(self):
        self.assertEqual(validate_http_url("https://example.com/a?b=1"), "https://example.com/a?b=1")
        for bad in ("file:///C:/Windows/win.ini", "javascript:alert(1)", "cmd://calc", "ftp://a.com"):
            with self.assertRaises(ValueError):
                validate_http_url(bad)


class TestMobileBridgeEndToEnd(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="vigil-mobile-test-")
        self.storage = Storage(os.path.join(self.tmp, "vigil.db"))
        self.shared_file = os.path.join(self.tmp, "sample-中文.bin")
        with open(self.shared_file, "wb") as f:
            f.write(b"0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ")
        self.shared_list = [{"path": self.shared_file, "name": "sample-中文.bin", "size": 36}]
        self.uploaded_events = []

        self.bridge = MobileBridge(
            self.storage,
            os.path.join(self.tmp, "mobile-inbox"),
            get_shared=lambda: list(self.shared_list),
            get_clips=lambda: [{"text": "hello clip", "preview": "hello clip"}],
            on_uploaded=lambda saved: self.uploaded_events.append(saved),
        )
        # 端口 0 让系统分配随机可用端口，避免测试冲突
        self.bridge.start(port=0, discovery_port=0)
        self.base = f"http://127.0.0.1:{self.bridge.port}"

    def tearDown(self):
        self.bridge.stop()
        self.storage.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _pair_device(self, name="Pixel 9"):
        sess = self.bridge.pairing.start(host_ip="127.0.0.1", ttl_sec=120)
        st, res = _http_json(
            self.base,
            "POST",
            "/mobile/v1/pair",
            {"code": sess.code, "device_name": name, "device_model": "Pixel", "app_version": "1.0.0"},
        )
        self.assertEqual(st, 200)
        self.assertTrue(res["ok"])
        return res["device_id"], res["device_secret"]

    def _call(self, device_id: str, secret: str, method: str, path: str, body=None, **sig_kw):
        raw = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else b""
        hdrs = _signed_headers(device_id, secret, method, path, raw, **sig_kw)
        return _http_json(self.base, method, path, body=body, headers=hdrs)

    def test_ping_and_pairing_and_secret_encrypted(self):
        st, ping = _http_json(self.base, "GET", "/mobile/v1/ping")
        self.assertEqual(st, 200)
        self.assertEqual(ping["v"], PROTOCOL_VERSION)
        self.assertIn("files.range", ping["capabilities"])

        dev_id, secret = self._pair_device()
        # 视图层绝不暴露明文 secret
        devices = self.storage.list_mobile_devices()
        self.assertEqual(len(devices), 1)
        self.assertNotIn("secret", devices[0])
        self.assertNotIn("secret_enc", devices[0])
        # 存储层原文已加密（非明文）
        row = self.storage._fetch_one("SELECT secret_enc FROM mobile_devices WHERE device_id = ?", (dev_id,))
        self.assertNotEqual(row["secret_enc"], secret)

        # 鉴权状态查询正常
        st, status_data = self._call(dev_id, secret, "GET", "/mobile/v1/status")
        self.assertEqual(st, 200)
        self.assertEqual(status_data["stats"]["shared_count"], 1)

    def test_hmac_security_guards_and_revoke(self):
        dev_id, secret = self._pair_device()

        # 1. 缺签名头 -> 401
        st, err = _http_json(self.base, "GET", "/mobile/v1/status")
        self.assertEqual(st, 401)
        self.assertEqual(err["code"], "AUTH_MISSING")

        # 2. 时间戳超偏差 -> 401
        st, err = self._call(dev_id, secret, "GET", "/mobile/v1/status", ts=int(time.time()) - 500)
        self.assertEqual(st, 401)
        self.assertEqual(err["code"], "AUTH_TS_SKEW")

        # 3. 篡改密钥 -> 401
        st, err = self._call(dev_id, "wrong_secret", "GET", "/mobile/v1/status")
        self.assertEqual(st, 401)
        self.assertEqual(err["code"], "AUTH_BAD_SIGN")

        # 4. Nonce 重放 -> 第二次 401
        fixed_nonce = "fixed_nonce_123456"
        st1, _ = self._call(dev_id, secret, "GET", "/mobile/v1/status", nonce=fixed_nonce)
        self.assertEqual(st1, 200)
        st2, err2 = self._call(dev_id, secret, "GET", "/mobile/v1/status", nonce=fixed_nonce)
        self.assertEqual(st2, 401)
        self.assertEqual(err2["code"], "AUTH_REPLAY")

        # 5. 撤销设备后立即 401
        self.assertTrue(self.storage.delete_mobile_device(dev_id))
        st3, err3 = self._call(dev_id, secret, "GET", "/mobile/v1/status")
        self.assertEqual(st3, 401)
        self.assertEqual(err3["code"], "AUTH_REVOKED")

    def test_streaming_upload_and_range_download(self):
        dev_id, secret = self._pair_device()

        # 获取一次性上传票据
        st, t_res = self._call(dev_id, secret, "POST", "/mobile/v1/files/upload-ticket", {"next_action": "inbox"})
        self.assertEqual(st, 200)
        ticket = t_res["ticket"]

        # 流式 multipart 上传
        boundary = "----DaymarkTestBoundary"
        payload = (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="file"; filename="photo-测试.txt"\r\n'
            f"Content-Type: text/plain\r\n\r\n"
            f"hello from android\r\n"
            f"--{boundary}--\r\n"
        ).encode("utf-8")
        req = urllib.request.Request(
            f"{self.base}/mobile/v1/files/upload",
            data=payload,
            method="POST",
            headers={
                "Content-Type": f"multipart/form-data; boundary={boundary}",
                "Content-Length": str(len(payload)),
                "X-Daymark-Ticket": ticket,
            },
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            up_res = json.loads(resp.read().decode("utf-8"))
        self.assertTrue(up_res["ok"])
        self.assertEqual(len(up_res["saved"]), 1)
        self.assertTrue(os.path.isfile(up_res["saved"][0]["path"]))
        self.assertEqual(len(self.uploaded_events), 1)

        # 票据用后即焚：再次使用 401
        req2 = urllib.request.Request(
            f"{self.base}/mobile/v1/files/upload",
            data=payload,
            method="POST",
            headers={
                "Content-Type": f"multipart/form-data; boundary={boundary}",
                "Content-Length": str(len(payload)),
                "X-Daymark-Ticket": ticket,
            },
        )
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(req2, timeout=5)
        self.assertEqual(ctx.exception.code, 401)

        # Range 206 断点下载共享文件
        dl_path = "/mobile/v1/files/download/0"
        hdrs = _signed_headers(dev_id, secret, "GET", dl_path)
        hdrs["Range"] = "bytes=10-19"
        dl_req = urllib.request.Request(f"{self.base}{dl_path}", method="GET", headers=hdrs)
        with urllib.request.urlopen(dl_req, timeout=5) as resp:
            self.assertEqual(resp.status, 206)
            self.assertEqual(resp.headers.get("Content-Range"), "bytes 10-19/36")
            self.assertEqual(resp.read(), b"ABCDEFGHIJ")

    def test_todos_inbox_daily_idempotency_and_quick_syntax(self):
        dev_id, secret = self._pair_device()

        # 待办快捷语法 + client_id 幂等去重
        body = {"title": "提交周报 #工作 !高", "client_id": "cli-todo-001"}
        st1, r1 = self._call(dev_id, secret, "POST", "/mobile/v1/todos", body)
        self.assertEqual(st1, 200)
        self.assertEqual(r1["item"]["title"], "提交周报")
        self.assertEqual(r1["item"]["priority"], 2)
        self.assertIn("工作", r1["item"]["tags"])

        st2, r2 = self._call(dev_id, secret, "POST", "/mobile/v1/todos", body)
        self.assertEqual(st2, 200)
        self.assertTrue(r2.get("deduplicated"))
        self.assertEqual(r2["item"]["id"], r1["item"]["id"])

        # 打卡
        tid = r1["item"]["id"]
        st3, r3 = self._call(dev_id, secret, "POST", f"/mobile/v1/todos/{tid}/toggle", {})
        self.assertEqual(st3, 200)
        self.assertEqual(r3["item"]["done"], 1)

        # 收件箱新建 + 幂等 + 转待办
        ib = {"title": "灵感记录", "text": "重构伴侣架构", "client_id": "cli-inbox-001"}
        st4, ir1 = self._call(dev_id, secret, "POST", "/mobile/v1/inbox", ib)
        self.assertEqual(st4, 200)
        st5, ir2 = self._call(dev_id, secret, "POST", "/mobile/v1/inbox", ib)
        self.assertEqual(st5, 200)
        self.assertEqual(ir2["item"]["id"], ir1["item"]["id"])

        iid = ir1["item"]["id"]
        st6, act = self._call(dev_id, secret, "POST", f"/mobile/v1/inbox/{iid}/action", {"action": "archive"})
        self.assertEqual(st6, 200)
        self.assertEqual(act["action"], "archive")

        # 日报速记 + 幂等 + 读取今日日报列表
        db = {"content": "完成了手机伴侣底座开发", "client_id": "cli-daily-001"}
        st7, dr1 = self._call(dev_id, secret, "POST", "/mobile/v1/daily", db)
        self.assertEqual(st7, 200)
        st8, dr2 = self._call(dev_id, secret, "POST", "/mobile/v1/daily", db)
        self.assertEqual(st8, 200)
        self.assertEqual(dr2["entry"]["id"], dr1["entry"]["id"])

        st9, dl = self._call(dev_id, secret, "GET", "/mobile/v1/daily")
        self.assertEqual(st9, 200)
        self.assertGreaterEqual(len(dl["entries"]), 1)
        self.assertEqual(dl["entries"][0]["content"], "完成了手机伴侣底座开发")

    def test_devlog_list_excerpt_and_detail(self):
        dev_id, secret = self._pair_device()
        self.storage.save_devlog(
            "2027-01-02",
            title="伴侣开发日志",
            content="## 今日进展\n\n- 完成收件箱去重与滑动操作\n- 修复开发日志摘要与全文读取",
            source="manual",
        )
        st_list, res_list = self._call(dev_id, secret, "GET", "/mobile/v1/devlog")
        self.assertEqual(st_list, 200)
        self.assertEqual(len(res_list["entries"]), 1)
        row = res_list["entries"][0]
        self.assertEqual(row["day"], "2027-01-02")
        self.assertIn("完成收件箱去重", row.get("excerpt", ""))
        self.assertGreater(row.get("word_count", 0), 0)

        st_det, res_det = self._call(dev_id, secret, "GET", "/mobile/v1/devlog/2027-01-02")
        self.assertEqual(st_det, 200)
        self.assertIn("## 今日进展", res_det["entry"]["content"])

        st_404, res_404 = self._call(dev_id, secret, "GET", "/mobile/v1/devlog/2099-12-31")
        self.assertEqual(st_404, 404)
        self.assertEqual(res_404["code"], "NOT_FOUND")

    def test_notes_list_search_folder_and_detail(self):
        dev_id, secret = self._pair_device()
        n1 = self.storage.add_note(
            title="架构复盘笔记",
            body="## 核心结论\n\n采用离线队列与 HMAC 鉴权方案。",
            tags="架构,Android",
            folder="技术",
        )
        n2 = self.storage.add_note(
            title="周会纪要",
            body="下周跟进站点证书自动续签。",
            tags="会议",
            folder="工作",
        )
        n_del = self.storage.add_note(title="已删除笔记", body="应不可见")
        self.storage.delete_note(n_del["uid"])

        st, res = self._call(dev_id, secret, "GET", "/mobile/v1/notes?page=1&page_size=10")
        self.assertEqual(st, 200)
        self.assertEqual(res["total"], 2)
        self.assertEqual(len(res["items"]), 2)
        self.assertTrue(any(f["name"] == "技术" for f in res["folders"]))

        # 按关键词与分组过滤
        st_q, res_q = self._call(dev_id, secret, "GET", "/mobile/v1/notes?q=HMAC")
        self.assertEqual(st_q, 200)
        self.assertEqual(len(res_q["items"]), 1)
        self.assertEqual(res_q["items"][0]["uid"], n1["uid"])

        from urllib.parse import quote
        st_f, res_f = self._call(dev_id, secret, "GET", f"/mobile/v1/notes?folder={quote('工作')}")
        self.assertEqual(st_f, 200)
        self.assertEqual(len(res_f["items"]), 1)
        self.assertEqual(res_f["items"][0]["uid"], n2["uid"])

        # 详情接口返回完整 Markdown 正文，已删除笔记返回 404
        st_d, res_d = self._call(dev_id, secret, "GET", f"/mobile/v1/notes/{n1['uid']}")
        self.assertEqual(st_d, 200)
        self.assertIn("HMAC 鉴权方案", res_d["note"]["body"])
        self.assertEqual(res_d["note"]["tags"], ["架构", "Android"])

        st_miss, _ = self._call(dev_id, secret, "GET", f"/mobile/v1/notes/{n_del['uid']}")
        self.assertEqual(st_miss, 404)

    def test_dashboard_monitors_media_tasks_and_alerts(self):
        dev_id, secret = self._pair_device()
        now_ms = int(time.time() * 1000)
        m_up = self.storage.add_monitor("主站 API", "http", "https://api.example.com", {"warn_days": 30})
        m_down = self.storage.add_monitor("支付网关", "http", "https://pay.example.com", {"warn_days": 30})
        self.storage.insert_heartbeat(m_up, now_ms - 5000, 1, 42.5, "200 OK")
        self.storage.insert_heartbeat(m_down, now_ms - 3000, 0, 0.0, "Connection timeout")
        self.storage.observe_expiry(
            self.storage.get_monitor(m_up),
            now_ms,
            {"cert": {"host": "api.example.com", "port": 443, "name": "api.example.com", "expire_at": now_ms + 5 * 86_400_000}},
        )
        self.storage.add_media_task("task-img-1", "image", "compress", {"secret": "should-not-leak"}, "C:\\secret\\dir")
        self.storage.claim_media_task("task-img-1")
        self.storage.update_media_task_progress("task-img-1", 60)

        st, res = self._call(dev_id, secret, "GET", "/mobile/v1/dashboard")
        self.assertEqual(st, 200)
        self.assertEqual(res["monitors"]["total"], 2)
        self.assertEqual(res["monitors"]["up"], 1)
        self.assertEqual(res["monitors"]["down"], 1)
        self.assertEqual(res["monitors"]["expiring_soon"], 1)
        self.assertEqual(res["media_tasks"]["active_count"], 1)
        self.assertNotIn("path", res["media_tasks"]["items"][0])
        self.assertNotIn("request", res["media_tasks"]["items"][0])
        self.assertTrue(any(a["kind"] == "monitor" for a in res["alerts"]))
        self.assertTrue(any(a["kind"] == "cert" for a in res["alerts"]))
        self.assertTrue(bool(res["alert_digest"]))

    def test_ai_copilot_permission_fallback_and_device_isolation(self):
        dev1, sec1 = self._pair_device("Pixel-A")
        dev2, sec2 = self._pair_device("Pixel-B")
        self.storage.add_note(title="部署指南", body="Docker Compose 端口 18689 说明", tags="运维")

        # 关闭 ai 权限后应返回 403
        self.storage.update_mobile_device_permissions(dev1, {"ai": False})
        st_deny, err_deny = self._call(dev1, sec1, "POST", "/mobile/v1/ai/ask", {"question": "端口是多少"})
        self.assertEqual(st_deny, 403)
        self.assertEqual(err_deny["code"], "PERMISSION_DENIED")

        # 重新开启 ai 权限：无 AI Key 时优雅降级返回本地命中引用
        self.storage.update_mobile_device_permissions(dev1, {"ai": True})
        st_nk, res_nk = self._call(dev1, sec1, "POST", "/mobile/v1/ai/ask", {"question": "18689"})
        self.assertEqual(st_nk, 200)
        self.assertTrue(res_nk.get("no_ai_key"))
        self.assertIn("citations", res_nk)

        # 配置模拟 AI Key 后走流式问答任务，且其他设备无法越权轮询或停止该任务
        def _fake_copilot(_storage, _reports, job, _messages, _cfg, **_kw):
            with job["lock"]:
                job["text"] = "端口为 18689。"
                job["events"] = [{"label": "深度检索本机知识库", "status": "done", "summary": "命中 1 条"}]
                job["done"] = True

        with mock.patch("vigil.settings_contract.llm_config", return_value={"api_key": "sk-test", "model": "mock-llm", "enabled": True}), \
             mock.patch("vigil.global_copilot.run_copilot_job", side_effect=_fake_copilot):
            st_ask, res_ask = self._call(dev1, sec1, "POST", "/mobile/v1/ai/ask", {"question": "18689"})
            self.assertEqual(st_ask, 200)
            jid = res_ask["job_id"]
            self.assertTrue(bool(jid))

            # 等待后台线程写完
            time.sleep(0.08)
            st_poll, res_poll = self._call(dev1, sec1, "GET", f"/mobile/v1/ai/result?job_id={jid}")
            self.assertEqual(st_poll, 200)
            self.assertTrue(res_poll["done"])
            self.assertIn("18689", res_poll["text"])

            # dev2 越权查 dev1 的 job -> 404
            st_iso, _ = self._call(dev2, sec2, "GET", f"/mobile/v1/ai/result?job_id={jid}")
            self.assertEqual(st_iso, 404)
            st_iso_stop, _ = self._call(dev2, sec2, "POST", "/mobile/v1/ai/stop", {"job_id": jid})
            self.assertEqual(st_iso_stop, 404)

    def test_ai_proposal_execute_and_session_persistence(self):
        dev_id, secret = self._pair_device("Pixel-Copilot")

        # 1. AI 返回写操作提案卡片，用户确认后经 /mobile/v1/ai/execute 落库成真实笔记
        fake_proposal = {
            "id": "act_note_1",
            "kind": "create_note",
            "label": "新建笔记",
            "title": "AI 总结复盘",
            "body": "## 总结\n\n- 完成移动端会话同步与确认执行",
            "folder": "工作",
            "tags": "AI,复盘",
        }

        def _fake_propose(_storage, _reports, job, _messages, _cfg, **_kw):
            with job["lock"]:
                job["text"] = "已为你起草总结笔记，请点击下方卡片确认写入。"
                job["meta"]["proposals"] = [fake_proposal]
                job["done"] = True

        with mock.patch("vigil.settings_contract.llm_config", return_value={"api_key": "sk-test", "model": "mock-llm", "enabled": True}), \
             mock.patch("vigil.global_copilot.run_copilot_job", side_effect=_fake_propose):
            st_ask, res_ask = self._call(dev_id, secret, "POST", "/mobile/v1/ai/ask", {"question": "帮我总结并记入笔记"})
            self.assertEqual(st_ask, 200)
            time.sleep(0.08)
            st_poll, res_poll = self._call(dev_id, secret, "GET", f"/mobile/v1/ai/result?job_id={res_ask['job_id']}")
            self.assertEqual(st_poll, 200)
            self.assertEqual(len(res_poll["proposals"]), 1)
            self.assertEqual(res_poll["proposals"][0]["kind"], "create_note")

        # 确认执行写入笔记
        st_exec, res_exec = self._call(
            dev_id,
            secret,
            "POST",
            "/mobile/v1/ai/execute",
            {"actions": [fake_proposal]},
        )
        self.assertEqual(st_exec, 200)
        self.assertEqual(res_exec["executed"], 1)
        self.assertTrue(res_exec["results"][0]["ok"])

        # 验证笔记真的已经落库
        st_notes, res_notes = self._call(dev_id, secret, "GET", "/mobile/v1/notes?q=AI")
        self.assertEqual(st_notes, 200)
        self.assertTrue(any(n["title"] == "AI 总结复盘" for n in res_notes["items"]))

        # 关闭 records 权限后禁止执行写操作
        self.storage.update_mobile_device_permissions(dev_id, {"records": False})
        st_deny, _ = self._call(dev_id, secret, "POST", "/mobile/v1/ai/execute", {"actions": [fake_proposal]})
        self.assertEqual(st_deny, 403)
        self.storage.update_mobile_device_permissions(dev_id, {"records": True})

        # 2. 会话历史持久化与删除（与电脑端 global_chat_sessions 共享）
        sess_payload = {
            "session": {
                "id": "m_sess_001",
                "title": "帮我总结并记入笔记",
                "turns": [
                    {
                        "id": "t1",
                        "question": "帮我总结并记入笔记",
                        "answer": "已为你起草总结笔记",
                        "proposals": [fake_proposal],
                        "proposalState": {"status": "done", "executed": 1, "total": 1, "results": res_exec["results"]},
                    }
                ],
            }
        }
        st_save, _ = self._call(dev_id, secret, "POST", "/mobile/v1/ai/sessions", sess_payload)
        self.assertEqual(st_save, 200)

        st_list, res_list = self._call(dev_id, secret, "GET", "/mobile/v1/ai/sessions")
        self.assertEqual(st_list, 200)
        self.assertEqual(len(res_list["sessions"]), 1)
        self.assertEqual(res_list["sessions"][0]["id"], "m_sess_001")
        self.assertEqual(len(res_list["sessions"][0]["turns"]), 1)

        st_del, res_del = self._call(dev_id, secret, "DELETE", "/mobile/v1/ai/sessions/m_sess_001")
        self.assertEqual(st_del, 200)
        self.assertTrue(res_del["removed"])

    def test_m13_m14_m18_m19_m20_end_to_end_and_security_gates(self):
        dev_id, secret = self._pair_device("Pixel-Full")

        # --- M13: 文件直通工作台 ticket ---
        st_tk, res_tk = self._call(
            dev_id, secret, "POST", "/mobile/v1/files/upload-ticket",
            {"next_action": "image_work", "source": "app"},
        )
        self.assertEqual(st_tk, 200)
        self.assertTrue(bool(res_tk.get("ticket")))

        # --- M14: 语音速记智能分流（预览 + 幂等落库） ---
        st_vp, res_vp = self._call(
            dev_id, secret, "POST", "/mobile/v1/voice/triage",
            {"text": "提醒我明天下午三点检查服务器证书 !高 #运维", "mode": "auto", "use_ai": False, "preview": True},
        )
        self.assertEqual(st_vp, 200)
        self.assertEqual(res_vp["target"], "todo")
        self.assertEqual(res_vp["priority"], 2)

        st_vc1, res_vc1 = self._call(
            dev_id, secret, "POST", "/mobile/v1/voice/triage",
            {"text": "今天完成了语音速记智能分流联调", "mode": "auto", "use_ai": False, "client_id": "voice-dedup-1"},
        )
        self.assertEqual(st_vc1, 200)
        self.assertEqual(res_vc1["target"], "daily")
        st_vc2, res_vc2 = self._call(
            dev_id, secret, "POST", "/mobile/v1/voice/triage",
            {"text": "今天完成了语音速记智能分流联调", "mode": "auto", "use_ai": False, "client_id": "voice-dedup-1"},
        )
        self.assertEqual(st_vc2, 200)
        self.assertTrue(res_vc2.get("deduplicated"))

        # --- M18: 自动化任务遥控（默认关闭 -> 403；授权后可列表与触发） ---
        tid = self.storage.add_auto_task("每日巡检早报", goal="巡检站点与证书", enabled=True)
        st_a403, _ = self._call(dev_id, secret, "GET", "/mobile/v1/auto/tasks")
        self.assertEqual(st_a403, 403)
        self.storage.update_mobile_device_permissions(dev_id, {"auto": True})

        submitted = []
        class _FakeSched:
            def submit_auto_run(self, task_id, run_id, trigger):
                submitted.append((task_id, run_id, trigger))

        self.bridge.scheduler = _FakeSched()
        st_al, res_al = self._call(dev_id, secret, "GET", "/mobile/v1/auto/tasks")
        self.assertEqual(st_al, 200)
        self.assertEqual(len(res_al["tasks"]), 1)
        st_ar, res_ar = self._call(dev_id, secret, "POST", f"/mobile/v1/auto/tasks/{tid}/run", {})
        self.assertEqual(st_ar, 200)
        self.assertEqual(len(submitted), 1)
        self.assertEqual(submitted[0][0], tid)

        # --- M19: 授权目录只读浏览（白名单 + 敏感文件过滤 + 防路径穿越） ---
        st_b403, _ = self._call(dev_id, secret, "GET", "/mobile/v1/browse/roots")
        self.assertEqual(st_b403, 403)
        self.storage.update_mobile_device_permissions(dev_id, {"browse": True})

        # 创建一个独立于 data_dir 且不在 AppData 下的安全目录测试白名单浏览
        safe_parent = tempfile.mkdtemp(prefix=".tmp_browse_", dir=os.getcwd())
        self.addCleanup(shutil.rmtree, safe_parent, True)
        safe_dir = os.path.join(safe_parent, "shared_docs")
        os.makedirs(safe_dir, exist_ok=True)
        # 日迹数据目录本身必须被硬拦截
        from vigil.mobile import browse as browse_mod
        blocked_data, _ = browse_mod.is_sensitive_root(self.tmp, data_dir=self.bridge.data_dir)
        self.assertTrue(blocked_data)
        with open(os.path.join(safe_dir, "report.txt"), "w", encoding="utf-8") as f:
            f.write("hello daymark browse")
        with open(os.path.join(safe_dir, ".env"), "w", encoding="utf-8") as f:
            f.write("SECRET=should_never_show")
        with open(os.path.join(safe_dir, "id_rsa"), "w", encoding="utf-8") as f:
            f.write("PRIVATE KEY")

        self.storage.set_setting("mobile", {"browse_roots": [{"name": "测试文档", "path": safe_dir}]})
        st_br, res_br = self._call(dev_id, secret, "GET", "/mobile/v1/browse/roots")
        self.assertEqual(st_br, 200)
        self.assertEqual(len(res_br["roots"]), 1)

        st_bl, res_bl = self._call(dev_id, secret, "GET", "/mobile/v1/browse/list?root=0")
        self.assertEqual(st_bl, 200)
        names = [it["name"] for it in res_bl["items"]]
        self.assertIn("report.txt", names)
        self.assertNotIn(".env", names)
        self.assertNotIn("id_rsa", names)

        # 路径穿越与敏感文件直连下载均必须被 403 硬拦截
        st_trav, _ = self._call(dev_id, secret, "GET", "/mobile/v1/browse/list?root=0&rel=../..")
        self.assertEqual(st_trav, 403)
        st_env_dl, _ = self._call(dev_id, secret, "GET", "/mobile/v1/browse/download?root=0&rel=.env")
        self.assertEqual(st_env_dl, 403)
        # 系统目录拦截校验
        from vigil.mobile import browse as browse_mod
        blocked_win, _ = browse_mod.is_sensitive_root(r"C:\Windows")
        self.assertTrue(blocked_win)

        # --- M20: 指纹查 2FA 动态码（双闸门：权限 + 密码库解锁，零密码明文泄露） ---
        st_t403, _ = self._call(dev_id, secret, "GET", "/mobile/v1/totp/items")
        self.assertEqual(st_t403, 403)
        self.storage.update_mobile_device_permissions(dev_id, {"totp": True})

        with mock.patch("vigil.passwords.status", return_value={"has_vault": True, "locked": True}):
            st_locked, res_locked = self._call(dev_id, secret, "GET", "/mobile/v1/totp/items")
            self.assertEqual(st_locked, 200)
            self.assertTrue(res_locked["locked"])
            st_code_locked, _ = self._call(dev_id, secret, "GET", "/mobile/v1/totp/items/ent_1234/code")
            self.assertEqual(st_code_locked, 423)

        fake_entries = {
            "items": [
                {"id": "ent_1234", "title": "GitHub", "username": "alice@example.com", "has_totp": True, "favorite": True, "tags": ["开发"]},
                {"id": "ent_9999", "title": "No2FA", "username": "bob", "has_totp": False, "favorite": False, "tags": []},
            ]
        }
        with mock.patch("vigil.passwords.status", return_value={"has_vault": True, "locked": False}), \
             mock.patch("vigil.passwords.list_entries", return_value=fake_entries), \
             mock.patch("vigil.passwords.totp_entry", return_value={"id": "ent_1234", "code": "654321", "period": 30, "remaining": 18}):
            st_ti, res_ti = self._call(dev_id, secret, "GET", "/mobile/v1/totp/items")
            self.assertEqual(st_ti, 200)
            self.assertEqual(len(res_ti["items"]), 1)
            self.assertEqual(res_ti["items"][0]["username_masked"], "al***@example.com")
            self.assertNotIn("password", res_ti["items"][0])

            st_tc, res_tc = self._call(dev_id, secret, "GET", "/mobile/v1/totp/items/ent_1234/code")
            self.assertEqual(st_tc, 200)
            self.assertEqual(res_tc["code"], "654321")
            self.assertEqual(res_tc["remaining"], 18)

    def test_pagination_todos_inbox_and_devlog(self):
        dev_id, secret = self._pair_device()
        for i in range(5):
            self._call(dev_id, secret, "POST", "/mobile/v1/todos", {"title": f"分页待办 {i}"})
            self._call(dev_id, secret, "POST", "/mobile/v1/inbox", {"title": f"分页收件 {i}", "text": f"正文 {i}"})
            self.storage.save_devlog(f"2026-12-{10 + i:02d}", title=f"日志 {i}", content=f"第 {i} 天进展", source="manual")

        st1, t1 = self._call(dev_id, secret, "GET", "/mobile/v1/todos?view=all&limit=2&offset=0")
        self.assertEqual(st1, 200)
        self.assertEqual(len(t1["items"]), 2)
        self.assertTrue(t1["has_more"])
        st2, t2 = self._call(dev_id, secret, "GET", "/mobile/v1/todos?view=all&limit=2&offset=4")
        self.assertEqual(st2, 200)
        self.assertEqual(len(t2["items"]), 1)
        self.assertFalse(t2["has_more"])

        si1, i1 = self._call(dev_id, secret, "GET", "/mobile/v1/inbox?state=pending&limit=2&offset=0")
        self.assertEqual(si1, 200)
        self.assertEqual(len(i1["items"]), 2)
        self.assertTrue(i1["has_more"])
        self.assertEqual(i1["total"], 5)

        sd1, d1 = self._call(dev_id, secret, "GET", "/mobile/v1/devlog?page=1&page_size=2")
        self.assertEqual(sd1, 200)
        self.assertEqual(len(d1["entries"]), 2)
        self.assertTrue(d1["has_more"])
        sd3, d3 = self._call(dev_id, secret, "GET", "/mobile/v1/devlog?page=3&page_size=2")
        self.assertEqual(sd3, 200)
        self.assertEqual(len(d3["entries"]), 1)
        self.assertFalse(d3["has_more"])

    def test_remote_permission_gate_and_open_url_guard(self):
        dev_id, secret = self._pair_device()

        # 默认关闭 remote 权限 -> 403
        st, err = self._call(dev_id, secret, "POST", "/mobile/v1/remote", {"action": "vol_mute"})
        self.assertEqual(st, 403)
        self.assertEqual(err["code"], "PERMISSION_DENIED")

        # 电脑端显式开启 remote 权限后放行（mock 真实系统调用）
        self.storage.update_mobile_device_permissions(dev_id, {"remote": True})
        with mock.patch("vigil.mobile.handlers.execute_remote_action", return_value={"action": "vol_mute", "message": "已切换静音"}):
            st2, res2 = self._call(dev_id, secret, "POST", "/mobile/v1/remote", {"action": "vol_mute"})
            self.assertEqual(st2, 200)
            self.assertTrue(res2["ok"])

        # 新增遥控动作（如显示桌面 / 定时关机）与 sysinfo / 屏幕预览接口均受 remote 权限保护
        with mock.patch("vigil.mobile.handlers.execute_remote_action", return_value={"action": "shutdown_delay", "minutes": 30, "message": "已设置 30 分钟后自动关机"}) as mock_exec:
            st_sd, res_sd = self._call(dev_id, secret, "POST", "/mobile/v1/remote", {"action": "shutdown_delay", "minutes": 30})
            self.assertEqual(st_sd, 200)
            self.assertEqual(res_sd["minutes"], 30)
            mock_exec.assert_called_once_with("shutdown_delay", minutes=30)

        st_sys, res_sys = self._call(dev_id, secret, "GET", "/mobile/v1/remote/sysinfo")
        self.assertEqual(st_sys, 200)
        self.assertIn("disk_free_gb", res_sys)

        with mock.patch("vigil.mobile.handlers.capture_screen_preview", return_value={"image_b64": "QUJD", "mime": "image/jpeg", "width": 640, "height": 360, "bytes": 3, "ts": 1}):
            st_scr, res_scr = self._call(dev_id, secret, "GET", "/mobile/v1/remote/screen")
            self.assertEqual(st_scr, 200)
            self.assertEqual(res_scr["image_b64"], "QUJD")

        # 非法定时关机时长与未在白名单的动作必须被拦截（防越权/命令注入）
        st_bad_min, _ = self._call(dev_id, secret, "POST", "/mobile/v1/remote", {"action": "shutdown_delay", "minutes": 9999})
        self.assertEqual(st_bad_min, 400)
        st_bad_act, _ = self._call(dev_id, secret, "POST", "/mobile/v1/remote", {"action": "rm -rf /"})
        self.assertEqual(st_bad_act, 400)

        # MAC 校验工具验证
        from vigil.mobile.remote import normalize_mac
        self.assertEqual(normalize_mac("aa-bb-cc-dd-ee-ff"), "AA:BB:CC:DD:EE:FF")
        self.assertEqual(normalize_mac("00:00:00:00:00:00"), "")
        self.assertEqual(normalize_mac("FF:FF:FF:FF:FF:FF"), "")
        self.assertEqual(normalize_mac("invalid"), "")

        # open-url 严禁非 http/https 协议
        st3, err3 = self._call(dev_id, secret, "POST", "/mobile/v1/open-url", {"url": "file:///C:/Windows/win.ini"})
        self.assertEqual(st3, 400)
        self.assertEqual(err3["code"], "INVALID_URL")

    def test_ocr_endpoint_with_mock_engine(self):
        dev_id, secret = self._pair_device()
        fake_png = base64.b64encode(b"\x89PNG\r\n\x1a\nFAKE").decode("ascii")
        with mock.patch("vigil.tools.ocr_tools.base64_to_bytes", return_value=b"PNG"), \
             mock.patch("vigil.tools.ocr_tools.ocr_image", return_value={"text": "识别测试文本", "engine": "rapidocr"}), \
             mock.patch("vigil.clipboard.write_text", return_value=True) as mock_clip:
            st, res = self._call(
                dev_id,
                secret,
                "POST",
                "/mobile/v1/ocr",
                {"image": fake_png, "target": "clipboard"},
            )
        self.assertEqual(st, 200)
        self.assertEqual(res["text"], "识别测试文本")
        self.assertEqual(res["saved_target"], "clipboard")
        mock_clip.assert_called_once_with("识别测试文本")

    def test_udp_discovery_responder(self):
        from vigil.mobile.discovery import UdpDiscoveryResponder

        # 绑定一个临时高端口测试 UDP 探测与回复
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        probe.bind(("127.0.0.1", 0))
        disc_port = probe.getsockname()[1]
        probe.close()

        resp_svc = UdpDiscoveryResponder(
            disc_port,
            lambda: {"pc_id": "abc123", "pc_name": "测试主机", "ip": "192.168.1.84", "port": 18689, "version": "2.7.1"},
        )
        self.assertTrue(resp_svc.start())
        try:
            cli = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            cli.settimeout(2.0)
            cli.sendto(json.dumps({"type": "daymark_discover"}).encode("utf-8"), ("127.0.0.1", disc_port))
            data, _ = cli.recvfrom(2048)
            cli.close()
            obj = json.loads(data.decode("utf-8"))
            self.assertEqual(obj["type"], "daymark_pc")
            self.assertEqual(obj["ip"], "192.168.1.84")
            self.assertEqual(obj["port"], 18689)
        finally:
            resp_svc.stop()


if __name__ == "__main__":
    unittest.main()
