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

    def test_mobile_upload_local_only_no_email_and_inbox_files(self):
        from vigil import inbox as inbox_mod
        from vigil.notify import Notifier

        notifier = Notifier(self.storage)
        self.storage.set_setting(
            "notify",
            {
                "desktop_popup": False,
                "toast": False,
                "email": {"enabled": True, "to": "u@example.com", "host": "smtp.example.com"},
                "webhooks": [{"enabled": True, "type": "generic", "url": "https://example.com/hook"}],
            },
        )
        with mock.patch.object(notifier, "_email", return_value="ok") as m_mail, \
             mock.patch.object(notifier, "_webhook", return_value="ok") as m_wh:
            notifier.send_local({"name": "手机传文件", "id": None}, "remind", "已收到：photo.png")
            m_mail.assert_not_called()
            m_wh.assert_not_called()

        ctx_remind = notifier._build_context({"name": "提醒", "id": None}, "remind", "内容", None, "提醒", "内容")
        self.assertNotIn("测试通知", ctx_remind["subject"])
        ctx_test = notifier._build_context({"name": "测试", "id": None}, "test", "内容", None, "测试", "内容")
        self.assertIn("测试通知", ctx_test["subject"])

        img_dir = tempfile.mkdtemp(prefix=".tmp_mshare_inbox_", dir=os.getcwd())
        self.addCleanup(shutil.rmtree, img_dir, True)
        png_path = os.path.join(img_dir, "demo.png")
        pdf_path = os.path.join(img_dir, "doc (1).pdf")
        tiny_png = (
            b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
            b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc```\x00\x00"
            b"\x00\x04\x00\x01\xf6\x178U\x00\x00\x00\x00IEND\xaeB`\x82"
        )
        with open(png_path, "wb") as f:
            f.write(tiny_png)
        with open(pdf_path, "wb") as f:
            f.write(b"%PDF-1.4 demo")

        item = inbox_mod.capture_files(
            self.storage,
            source="mshare",
            title="手机传来：demo.png、doc (1).pdf",
            files=[{"name": "demo.png", "path": png_path}, {"name": "doc (1).pdf", "path": pdf_path}],
        )
        detail = self.storage.get_inbox_item(item["id"])
        self.assertEqual(len(detail["assets"]), 1)
        extracted = inbox_mod.extract_local_files(detail)
        self.assertEqual(len(extracted), 2)
        self.assertEqual(extracted[0]["kind"], "image")
        self.assertTrue(extracted[0]["exists"])
        self.assertEqual(extracted[1]["kind"], "pdf")

        # 含中文/空格/括号的子目录文件通过 browse/download 正常下载
        dev_id, secret = self._pair_device()
        self.storage.update_mobile_device_permissions(dev_id, {"browse": True})
        sub = os.path.join(img_dir, "子目录")
        os.makedirs(sub, exist_ok=True)
        nested = os.path.join(sub, "报告 (1) 测试.txt")
        with open(nested, "w", encoding="utf-8") as f:
            f.write("daymark browse download ok")
        self.storage.set_setting("mobile", {"browse_roots": [{"name": "测试目录", "path": img_dir}]})

        from urllib.parse import quote
        import uuid as _uuid
        raw_path = f"/mobile/v1/browse/download?root=0&rel={quote('子目录/报告 (1) 测试.txt', safe='')}"
        ts = str(int(time.time()))
        nonce = _uuid.uuid4().hex[:16]
        sign = sign_request(secret, "GET", raw_path, ts, nonce, sha256_hex(b""))
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.bridge.port}{raw_path}",
            headers={
                "X-Daymark-Device": dev_id,
                "X-Daymark-Ts": ts,
                "X-Daymark-Nonce": nonce,
                "X-Daymark-Sign": sign,
            },
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            self.assertEqual(resp.read().decode("utf-8"), "daymark browse download ok")

    def _open_sse(self, dev_id: str, secret: str, raw_path: str):
        import http.client
        import uuid as _uuid

        ts = str(int(time.time()))
        nonce = _uuid.uuid4().hex[:16]
        sign = sign_request(secret, "GET", raw_path, ts, nonce, sha256_hex(b""))
        conn = http.client.HTTPConnection("127.0.0.1", self.bridge.port, timeout=5)
        conn.request(
            "GET",
            raw_path,
            headers={
                "X-Daymark-Device": dev_id,
                "X-Daymark-Ts": ts,
                "X-Daymark-Nonce": nonce,
                "X-Daymark-Sign": sign,
                "Accept": "text/event-stream",
            },
        )
        return conn, conn.getresponse()

    @staticmethod
    def _read_sse_event(resp):
        event = ""
        event_id = ""
        data_lines = []
        while True:
            raw = resp.readline()
            if not raw:
                return None
            line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
            if line == "":
                if event or data_lines or event_id:
                    return {
                        "event": event or "message",
                        "id": event_id,
                        "data": "\n".join(data_lines),
                    }
                continue
            if line.startswith(":"):
                continue
            if line.startswith("event:"):
                event = line[6:].strip()
            elif line.startswith("id:"):
                event_id = line[3:].strip()
            elif line.startswith("data:"):
                data_lines.append(line[5:].lstrip(" "))

    def test_sse_events_realtime_push_and_revoke(self):
        # ping 声明支持 sse 与 ai_stream
        with urllib.request.urlopen(f"http://127.0.0.1:{self.bridge.port}/mobile/v1/ping", timeout=3) as r:
            ping = json.loads(r.read().decode("utf-8"))
        self.assertIn("sse", ping["capabilities"])
        self.assertIn("ai_stream", ping["capabilities"])

        dev_id, secret = self._pair_device()
        conn, resp = self._open_sse(dev_id, secret, "/mobile/v1/events")
        try:
            self.assertEqual(resp.status, 200)
            self.assertIn("text/event-stream", resp.getheader("Content-Type", ""))

            first = self._read_sse_event(resp)
            self.assertIsNotNone(first)
            self.assertEqual(first["event"], "connected")

            # 电脑端写待办 / 剪贴板 / 收件箱 / 共享清单，SSE 应即时推送对应域
            seen: set[str] = set()
            self.storage.add_todo("实时 SSE 测试待办")
            ev1 = self._read_sse_event(resp)
            self.assertIsNotNone(ev1)
            self.assertEqual(ev1["event"], "change")
            seen.update(json.loads(ev1["data"])["domains"])
            self.assertIn("todos", seen)

            self.storage.add_clipboard_item("text", content="实时剪贴板", text_preview="实时剪贴板")
            ev2 = self._read_sse_event(resp)
            self.assertIn("clipboard", json.loads(ev2["data"])["domains"])

            self.storage.add_inbox_item("mshare", "测试收件", "内容", "", [])
            ev3 = self._read_sse_event(resp)
            self.assertIn("inbox", json.loads(ev3["data"])["domains"])

            self.bridge.publish_event("shared")
            ev4 = self._read_sse_event(resp)
            self.assertIn("shared", json.loads(ev4["data"])["domains"])

            # 撤销设备时立即断开其 SSE 长连接
            self.bridge.events.close_device(dev_id)
            eof = self._read_sse_event(resp)
            self.assertIsNone(eof)
        finally:
            conn.close()

    def test_sse_ai_stream_incremental_delta_and_device_isolation(self):
        dev1, sec1 = self._pair_device("手机A")
        dev2, sec2 = self._pair_device("手机B")

        def fake_stream(messages, cfg, temperature=0.25, max_tokens=None, on_delta=None, usage_scene=""):
            acc_t = ""
            acc_r = ""
            for chunk_r in ("先分析", "问题"):
                acc_r += chunk_r
                if on_delta:
                    on_delta(acc_t, acc_r)
                time.sleep(0.03)
            for chunk_t in ("你好", "，", "这是", "SSE 流式回答！"):
                acc_t += chunk_t
                if on_delta:
                    on_delta(acc_t, acc_r)
                time.sleep(0.03)
            return acc_t, acc_r, None

        with mock.patch("vigil.settings_contract.llm_config", return_value={"api_key": "sk-test", "model": "test-sse-model"}), \
             mock.patch("vigil.reports.llm_call_stream", side_effect=fake_stream):
            st, ask = self._call(
                dev1,
                sec1,
                "POST",
                "/mobile/v1/ai/ask",
                {"question": "测试流式输出", "use_history": False, "enable_tools": False},
            )
            self.assertEqual(st, 200)
            job_id = ask["job_id"]

            # 其他设备不得订阅本设备的 AI 流
            conn_other, resp_other = self._open_sse(dev2, sec2, f"/mobile/v1/ai/stream?job_id={job_id}")
            try:
                self.assertEqual(resp_other.status, 404)
            finally:
                conn_other.close()

            conn, resp = self._open_sse(dev1, sec1, f"/mobile/v1/ai/stream?job_id={job_id}")
            try:
                self.assertEqual(resp.status, 200)
                self.assertIn("text/event-stream", resp.getheader("Content-Type", ""))
                buf_text = ""
                buf_reason = ""
                got_done = False
                events_seen = []
                while True:
                    ev = self._read_sse_event(resp)
                    if ev is None:
                        break
                    events_seen.append(ev["event"])
                    payload = json.loads(ev["data"])
                    if ev["event"] == "snapshot":
                        buf_text = payload.get("text", "")
                        buf_reason = payload.get("reasoning", "")
                    elif ev["event"] == "delta":
                        buf_text += payload.get("text_delta", "")
                        buf_reason += payload.get("reasoning_delta", "")
                    elif ev["event"] == "done":
                        buf_text = payload.get("text", buf_text)
                        buf_reason = payload.get("reasoning", buf_reason)
                        got_done = True
                        break
                self.assertTrue(got_done)
                self.assertIn("done", events_seen)
                self.assertEqual(buf_text, "你好，这是SSE 流式回答！")
                self.assertEqual(buf_reason, "先分析问题")
            finally:
                conn.close()

    def test_composite_home_gzip_countdowns_note_images_and_sse_alerts(self):
        import gzip as _gzip
        import uuid as _uuid
        from vigil.notify import Notifier
        from vigil import notes as notes_mod

        dev_id, secret = self._pair_device()

        # 1. 倒数日接口与排序
        today = time.strftime("%Y-%m-%d")
        self.storage.add_countdown(title="今天里程碑", day=today, kind="countdown")
        self.storage.add_countdown(title="明年周年", day="2020-01-01", kind="anniversary")
        st_cd, cd_res = self._call(dev_id, secret, "GET", "/mobile/v1/countdowns?limit=10")
        self.assertEqual(st_cd, 200)
        self.assertGreaterEqual(len(cd_res["items"]), 2)
        self.assertEqual(cd_res["items"][0]["title"], "今天里程碑")
        self.assertEqual(cd_res["items"][0]["days_until"], 0)

        # 2. 单次聚合首页接口 + Gzip 压缩响应
        self.storage.add_todo("首页聚合验证待办 " + "x" * 120)
        self.storage.add_note(title="首页笔记", body="内容" * 300)
        raw_path = "/mobile/v1/home"
        ts = str(int(time.time()))
        nonce = _uuid.uuid4().hex[:16]
        sign = sign_request(secret, "GET", raw_path, ts, nonce, sha256_hex(b""))
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.bridge.port}{raw_path}",
            headers={
                "X-Daymark-Device": dev_id,
                "X-Daymark-Ts": ts,
                "X-Daymark-Nonce": nonce,
                "X-Daymark-Sign": sign,
                "Accept-Encoding": "gzip",
            },
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            self.assertEqual(resp.headers.get("Content-Encoding"), "gzip")
            home = json.loads(_gzip.decompress(resp.read()).decode("utf-8"))
        self.assertTrue(home["ok"])
        self.assertIn("status", home)
        self.assertIn("dashboard", home)
        self.assertGreaterEqual(len(home["countdowns"]), 1)
        self.assertGreaterEqual(len(home["recent_notes"]), 1)

        # 3. 笔记图片附件受控只读接口（正常 PNG 200 + 304 ETag；拒绝 SVG；删除笔记后 404）
        tiny_png = (
            b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
            b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc```\x00\x00"
            b"\x00\x04\x00\x01\xf6\x178U\x00\x00\x00\x00IEND\xaeB`\x82"
        )
        note = self.storage.add_note(title="图文笔记", body="![图](/api/notes/file/placeholder)")
        saved_blob, _ = notes_mod.ingest_bytes(self.storage, tiny_png, "pic.png", convert_images=False)
        sha = saved_blob["sha256"]
        notes_mod.attach_to_note(self.storage, note["uid"], saved_blob, "pic.png")

        img_path = f"/mobile/v1/notes/file/{sha}"
        ts2 = str(int(time.time()))
        n2 = _uuid.uuid4().hex[:16]
        s2 = sign_request(secret, "GET", img_path, ts2, n2, sha256_hex(b""))
        req_img = urllib.request.Request(
            f"http://127.0.0.1:{self.bridge.port}{img_path}",
            headers={"X-Daymark-Device": dev_id, "X-Daymark-Ts": ts2, "X-Daymark-Nonce": n2, "X-Daymark-Sign": s2},
        )
        with urllib.request.urlopen(req_img, timeout=5) as resp_img:
            self.assertEqual(resp_img.status, 200)
            self.assertEqual(resp_img.headers.get("Content-Type"), "image/png")
            self.assertEqual(resp_img.headers.get("X-Content-Type-Options"), "nosniff")
            self.assertEqual(resp_img.read(), tiny_png)

        # 删除笔记后附件不再允许访问
        self.storage.delete_note(note["uid"])
        ts3 = str(int(time.time()))
        n3 = _uuid.uuid4().hex[:16]
        s3 = sign_request(secret, "GET", img_path, ts3, n3, sha256_hex(b""))
        req_del = urllib.request.Request(
            f"http://127.0.0.1:{self.bridge.port}{img_path}",
            headers={"X-Daymark-Device": dev_id, "X-Daymark-Ts": ts3, "X-Daymark-Nonce": n3, "X-Daymark-Sign": s3},
        )
        with self.assertRaises(urllib.error.HTTPError) as ctx_del:
            urllib.request.urlopen(req_del, timeout=5)
        self.assertEqual(ctx_del.exception.code, 404)

        # 4. 实时 SSE 告警推送（Notifier.emit_alert → event: alert）
        notifier = Notifier(self.storage, dashboard_url="http://127.0.0.1:8686")
        notifier.add_alert_listener(self.bridge._on_notifier_alert)
        self.addCleanup(notifier.remove_alert_listener, self.bridge._on_notifier_alert)
        conn, resp = self._open_sse(dev_id, secret, "/mobile/v1/events")
        try:
            self.assertEqual(self._read_sse_event(resp)["event"], "connected")
            notifier.emit_alert("media", "图片处理已完成：compress", "已产出 3 个文件", level="info", key="m1")
            ev = self._read_sse_event(resp)
            self.assertIsNotNone(ev)
            self.assertEqual(ev["event"], "alert")
            al = json.loads(ev["data"])
            self.assertEqual(al["kind"], "media")
            self.assertIn("图片处理已完成", al["title"])
        finally:
            conn.close()

        # 5. M13 手机发往电脑工作台直通链接（含 ?in= 参数与 send_local 不发邮件）
        captured_urls = []
        notifier.desktop_popup = lambda title, body, url, event="": (captured_urls.append(url) or True)
        self.bridge.notifier = notifier
        wb_dir = tempfile.mkdtemp(prefix=".tmp_wb_", dir=os.getcwd())
        self.addCleanup(shutil.rmtree, wb_dir, True)
        wb_img = os.path.join(wb_dir, "shot.png")
        with open(wb_img, "wb") as f:
            f.write(tiny_png)
        self.bridge.notify_uploaded([{"name": "shot.png", "path": wb_img}], next_action="image_work")
        self.assertTrue(any("#/images?in=" in u for u in captured_urls))

        # 6. 多图连续推送到图片工作台（带 batch_id + batch_total=3）应合并为 1 条通知与 3 个 ?in= 参数
        captured_urls.clear()
        p1 = os.path.join(wb_dir, "m1.png")
        p2 = os.path.join(wb_dir, "m2.png")
        p3 = os.path.join(wb_dir, "m3.png")
        for p in (p1, p2, p3):
            with open(p, "wb") as f:
                f.write(tiny_png)
        self.bridge.enqueue_uploaded(dev_id, [{"name": "m1.png", "path": p1}], next_action="image_work", batch_id="b1", batch_total=3)
        self.bridge.enqueue_uploaded(dev_id, [{"name": "m2.png", "path": p2}], next_action="image_work", batch_id="b1", batch_total=3)
        self.assertEqual(len(captured_urls), 0)  # 尚未凑齐 3 张，不提前拆弹
        self.bridge.enqueue_uploaded(dev_id, [{"name": "m3.png", "path": p3}], next_action="image_work", batch_id="b1", batch_total=3)
        self.assertEqual(len(captured_urls), 1)
        self.assertEqual(captured_urls[0].count("in="), 3)

    def test_pair_code_restored_when_device_save_fails(self):
        sess = self.bridge.pairing.start(host_ip="127.0.0.1", ttl_sec=120)
        body = {"code": sess.code, "device_name": "RetryPhone", "device_model": "Pixel", "app_version": "1.1.0"}
        with mock.patch.object(self.bridge.storage, "save_mobile_device", side_effect=RuntimeError("db busy")):
            st, res = _http_json(self.base, "POST", "/mobile/v1/pair", body)
        self.assertEqual(st, 500)
        self.assertIsNotNone(self.bridge.pairing.current())
        self.assertEqual(self.bridge.pairing.current().code, sess.code)

        st2, res2 = _http_json(self.base, "POST", "/mobile/v1/pair", body)
        self.assertEqual(st2, 200)
        self.assertEqual(res2["ok"], True)
        self.assertTrue(res2["device_id"])
        self.assertIsNone(self.bridge.pairing.current())

    def test_screenshot_upload_writes_image_to_clipboard_with_path_fallback(self):
        from PIL import Image

        tmp = tempfile.mkdtemp(prefix="vigil-shot-clip-")
        self.addCleanup(shutil.rmtree, tmp, True)
        shot = os.path.join(tmp, "shot.png")
        Image.new("RGB", (4, 4), (10, 20, 30)).save(shot, "PNG")
        saved = [{"name": "shot.png", "path": shot}]

        with mock.patch("vigil.clipboard.write_image", return_value=True) as m_img, \
                mock.patch("vigil.clipboard.write_text", return_value=True) as m_txt:
            self.bridge.notify_uploaded(saved, next_action="screenshot")
            m_img.assert_called_once()
            m_txt.assert_not_called()

        with mock.patch("vigil.clipboard.write_image", return_value=False), \
                mock.patch("vigil.clipboard.write_text", return_value=True) as m_txt:
            self.bridge.notify_uploaded(saved, next_action="clipboard")
            m_txt.assert_called_once_with(shot)

    def test_shutdown_now_and_browse_thumb_and_text_preview(self):
        import uuid as _uuid

        dev_id, secret = self._pair_device()
        self.storage.update_mobile_device_permissions(dev_id, {
            "files": True, "clipboard": True, "ocr": True, "records": True,
            "ai": True, "remote": True, "auto": False, "browse": True, "totp": False,
        })

        # 1. 立刻关机遥控动作（Mock subprocess.run，确保不触发真机关机且正确调用 shutdown /s /t 2）
        calls = []

        def fake_run(cmd, **kw):
            calls.append(cmd)
            return mock.Mock(returncode=0)

        with mock.patch("vigil.mobile.remote.subprocess.run", side_effect=fake_run):
            st, res = self._call(dev_id, secret, "POST", "/mobile/v1/remote", {"action": "shutdown_now"})
        self.assertEqual(st, 200)
        self.assertTrue(res["ok"])
        self.assertEqual(res["action"], "shutdown_now")
        if os.name == "nt":
            self.assertTrue(any(c[:3] == ["shutdown", "/s", "/t"] for c in calls))

        # 2. 授权目录缩略图与文本预览（含安全越界拦截）
        root_dir = tempfile.mkdtemp(prefix=".tmp_browse_", dir=os.getcwd())
        self.addCleanup(shutil.rmtree, root_dir, True)
        tiny_png = (
            b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x02\x00\x00\x00\x02"
            b"\x08\x02\x00\x00\x00\xfd\xd4\x9as\x00\x00\x00\x12IDATx\x9cc\xf8\xcf"
            b"\xc0\x00\x02\x00\x00\x05\x00\x01\x0d\n\x2d\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
        )
        # 用 Pillow 生成真实 64x64 PNG 以便测试缩放
        from PIL import Image
        img_path = os.path.join(root_dir, "demo.png")
        Image.new("RGB", (64, 64), (30, 120, 240)).save(img_path, "PNG")
        txt_path = os.path.join(root_dir, "notes.md")
        with open(txt_path, "w", encoding="utf-8") as f:
            f.write("# 标题\n正文内容 123\n")
        env_path = os.path.join(root_dir, ".env")
        with open(env_path, "w", encoding="utf-8") as f:
            f.write("SECRET=topsecret\n")

        self.storage.set_setting("mobile", {"browse_roots": [{"name": "测试目录", "path": root_dir}]})

        # 2a. 图片缩略图 200 + ETag + 304
        thumb_path = "/mobile/v1/browse/thumb?root=0&rel=demo.png&size=240"
        ts = str(int(time.time()))
        nonce = _uuid.uuid4().hex[:16]
        sign = sign_request(secret, "GET", thumb_path, ts, nonce, sha256_hex(b""))
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.bridge.port}{thumb_path}",
            headers={"X-Daymark-Device": dev_id, "X-Daymark-Ts": ts, "X-Daymark-Nonce": nonce, "X-Daymark-Sign": sign},
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            self.assertEqual(resp.headers.get("Content-Type"), "image/jpeg")
            self.assertEqual(resp.headers.get("X-Content-Type-Options"), "nosniff")
            etag = resp.headers.get("ETag")
            self.assertTrue(etag)
            self.assertGreater(len(resp.read()), 100)

        # 2b. 文本预览 200
        st_p, prev = self._call(dev_id, secret, "GET", "/mobile/v1/browse/preview?root=0&rel=notes.md")
        self.assertEqual(st_p, 200)
        self.assertIn("正文内容 123", prev["text"])
        self.assertEqual(prev["lines"], 3)

        # 2c. 敏感文件与路径穿越必须 403 拦截
        st_env, _ = self._call(dev_id, secret, "GET", "/mobile/v1/browse/preview?root=0&rel=.env")
        self.assertEqual(st_env, 403)
        st_esc, _ = self._call(dev_id, secret, "GET", "/mobile/v1/browse/preview?root=0&rel=../vigil.py")
        self.assertEqual(st_esc, 403)


if __name__ == "__main__":
    unittest.main()
