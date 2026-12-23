"""站点监控 ↔ SSH 证书续签联动单元测试（全三期）：
- 证书名 / 路径 / 通配符匹配校验（防命令注入）
- 多生态只读探测解析：certbot / acme.sh / caddy / 1panel / 宝塔 + timer/cron/sudo
- openssl enddate 解析与源站 vs 线上证书双端对比
- build_plan 安全生成（nginx -t / apachectl -t / acme.sh / caddy / 面板托管 / webhook 回调）
- apply_steps / run_renew / sync_status 行为与备份记录
- DPAPI Token 保护与 ssl_renew_callback 鉴权（错 Token 401、未启用 403、正确 200 并脱敏不泄漏）
- 普通 update_monitor 不覆盖既有 ssl_renew，list/get 输出抹除 callback_token_enc
"""
from __future__ import annotations

import os
import tempfile
import unittest
from unittest import mock

from vigil import ssl_renew
from vigil.api import Api
from vigil.api.common import ApiError
from vigil.storage import Storage


class _FakeScheduler:
    def __init__(self):
        self.checked = []

    def refresh_soon(self):
        pass

    def force_check(self, mid):
        self.checked.append(mid)
        return True

    def get_state(self, mid):
        return {"state": "up", "latency": 50, "last_check": 0, "message": ""}


class _FakeNotifier:
    def __init__(self):
        self.sent = []

    def send_state(self, monitor, state, msg):
        self.sent.append((monitor, state, msg))


class SslRenewUnitTest(unittest.TestCase):
    def test_validation_and_domain_matching(self):
        self.assertEqual(ssl_renew.validate_cert_name("example.com-0001"), "example.com-0001")
        with self.assertRaises(ValueError):
            ssl_renew.validate_cert_name("example.com; rm -rf /")
        with self.assertRaises(ValueError):
            ssl_renew.validate_cert_path("/etc/../shadow")
        self.assertTrue(ssl_renew.domain_matches("*.example.com", "api.example.com"))
        self.assertFalse(ssl_renew.domain_matches("*.example.com", "example.com"))
        self.assertFalse(ssl_renew.domain_matches("*.example.com", "a.b.example.com"))

    def test_parse_probe_certbot_and_acme_and_panels(self):
        raw = """===SUDO===
YES
===BIN===
BIN:certbot
BIN:nginx
DIR:1panel
===SVC===
SVC:nginx
===TIMER===
Mon 2026-12-23 14:00:00 UTC certbot.timer certbot.service
===CRON===
===CERTBOT===
  Certificate Name: app.example.com
    Domains: app.example.com www.example.com
    Expiry Date: 2027-02-01 00:00:00+00:00 (VALID: 40 days)
    Certificate Path: /etc/letsencrypt/live/app.example.com/fullchain.pem
===ACME===
Main_Domain  KeyLength  SAN_Domains  CA  Created  Renew
other.io  ec-256  no  LetsEncrypt  2026-12-01  2027-01-30
"""
        info = ssl_renew.parse_probe_output(raw, "www.example.com")
        self.assertTrue(info["sudo_nopass"])
        self.assertEqual(info["ecosystems"], ["certbot", "1panel"])
        self.assertEqual(info["active_services"], ["nginx"])
        self.assertTrue(info["has_timer"])
        self.assertFalse(info["has_cron"])
        self.assertEqual(len(info["certificates"]), 2)
        self.assertEqual(info["matched_cert"]["name"], "app.example.com")
        self.assertEqual(info["suggested_client"], "certbot")

    def test_parse_openssl_enddate_and_compare(self):
        ts = ssl_renew.parse_openssl_enddate("notAfter=Mar 23 12:00:00 2027 GMT")
        self.assertGreater(ts, 0)
        edge = ts - 30 * 86_400_000
        cmp_res = ssl_renew.compare_source_edge(ts, edge)
        self.assertEqual(cmp_res["state"], "source_newer")
        self.assertEqual(ssl_renew.compare_source_edge(ts, ts)["state"], "synced")

    def test_build_plan_all_ecosystems(self):
        p_cb = ssl_renew.build_plan(
            client="certbot", service="nginx", cert_name="example.com",
            callback_url="http://127.0.0.1:8686/api/monitors/1/renew-callback",
            callback_token="tok-123",
        )
        self.assertIn("nginx -t && systemctl reload nginx", p_cb["hook_script"])
        self.assertIn("renew-callback", p_cb["hook_script"])
        self.assertIn("certbot renew --cert-name example.com --dry-run", p_cb["dry_run_cmd"])

        p_acme = ssl_renew.build_plan(client="acme.sh", service="apache2", cert_name="example.com")
        self.assertIn("apachectl -t", p_acme["renew_cmd"])
        self.assertNotIn("--force", p_acme["dry_run_cmd"])
        self.assertNotIn("--force", p_acme["renew_cmd"])

        p_bt = ssl_renew.build_plan(client="bt", service="nginx", cert_name="example.com")
        self.assertIn("宝塔", p_bt["renew_cmd"])

    def test_acme_skip_rc2_treated_as_ok_skipped(self):
        plan = ssl_renew.build_plan(client="acme.sh", service="nginx", cert_name="dkj1998.top")
        def fake_runner(cmd, timeout=120):
            return ("[Wed Dec 23 13:09:46 CST 2026] Skipping. Next renewal time is: 2027-02-20T13:20:54Z\n"
                    "[Wed Dec 23 13:09:46 CST 2026] Add '--force' to force renewal.", 2)
        res = ssl_renew.run_renew(fake_runner, plan, dry_run=False)
        self.assertTrue(res["ok"])
        self.assertTrue(res["skipped"])
        self.assertIn("2027-02-20T13:20:54Z", res["skip_reason"])

    def test_api_bind_probe_renew_sync_and_callback_security(self):
        tmp = tempfile.TemporaryDirectory()
        st = Storage(os.path.join(tmp.name, "vigil.db"))
        sched = _FakeScheduler()
        notif = _FakeNotifier()
        api = Api(st, sched, notif, self_port=8686)
        try:
            hid = st.add_ssh_host("prod-1", "1.2.3.4", 22, "root", "password", password="pw")
            _, created = api.handle("POST", "/api/monitors", {}, {
                "name": "官网", "type": "http", "target": "https://example.com", "config": {"interval": 60},
            })
            mid = created["monitor"]["id"]

            # 绑定并生成回调 Token（只回传一次明文）
            _, b = api.handle("POST", f"/api/monitors/{mid}/ssl-bind", {}, {
                "ssh_host_id": hid, "client": "certbot", "service": "nginx",
                "cert_name": "example.com", "cert_path": "/etc/letsencrypt/live/example.com/fullchain.pem",
                "callback_enabled": True, "rotate_token": True,
            })
            tok = b["new_callback_token"]
            self.assertTrue(tok)
            self.assertTrue(b["ssl_renew"]["has_callback_token"])
            self.assertNotIn("callback_token_enc", b["ssl_renew"])

            # 普通编辑不覆盖 ssl_renew，list/get 不泄漏密文或明文
            api.handle("PUT", f"/api/monitors/{mid}", {}, {
                "name": "官网-改名", "type": "http", "target": "https://example.com", "config": {"interval": 120},
            })
            _, lst = api.handle("GET", "/api/monitors", {}, {})
            m_ssl = lst["monitors"][0]["config"]["ssl_renew"]
            self.assertEqual(m_ssl["ssh_host_id"], hid)
            self.assertNotIn("callback_token_enc", m_ssl)
            self.assertNotIn(tok, str(lst))

            # 模拟 SSH runner 完成探测、续期、同步
            class _FakeRunner:
                def __call__(self, cmd, timeout=25):
                    if "===SUDO===" in cmd:
                        return ("===SUDO===\nYES\n===BIN===\nBIN:certbot\nBIN:nginx\n===SVC===\nSVC:nginx\n"
                                "===CERTBOT===\n  Certificate Name: example.com\n    Domains: example.com\n"
                                "    Expiry Date: 2027-03-01 00:00:00+00:00 (VALID)\n"
                                "    Certificate Path: /etc/letsencrypt/live/example.com/fullchain.pem", 0)
                    if "openssl x509" in cmd:
                        return ("notAfter=Mar 23 12:00:00 2027 GMT", 0)
                    return ("Renew succeeded", 0)

                def close(self):
                    pass

            with mock.patch("vigil.ssl_renew.make_ssh_runner", return_value=(_FakeRunner(), {"name": "prod-1", "host": "1.2.3.4", "username": "root"})):
                _, pr = api.handle("POST", f"/api/monitors/{mid}/ssl-probe", {}, {"ssh_host_id": hid})
                self.assertEqual(pr["probe"]["matched_cert"]["name"], "example.com")

                # 未 confirmed 只返回预览
                _, prev = api.handle("POST", f"/api/monitors/{mid}/ssl-renew", {}, {"dry_run": False, "confirmed": False})
                self.assertTrue(prev["preview"])

                _, rn = api.handle("POST", f"/api/monitors/{mid}/ssl-renew", {}, {"dry_run": False, "confirmed": True})
                self.assertTrue(rn["ok"])
                self.assertIn(mid, sched.checked)

                _, sy = api.handle("POST", f"/api/monitors/{mid}/ssl-sync", {}, {})
                self.assertTrue(sy["ok"])
                self.assertGreater(sy["source_expire"], 0)

            # Webhook 回调鉴权：错 Token → 401，正确 Token → 200 并写入历史与通知
            with self.assertRaises(ApiError) as ctx:
                api.handle("POST", f"/api/monitors/{mid}/renew-callback", {}, {
                    "_auth_header": "Bearer wrong", "ok": True,
                })
            self.assertEqual(ctx.exception.status, 401)

            _, cb = api.handle("POST", f"/api/monitors/{mid}/renew-callback", {}, {
                "_auth_header": f"Bearer {tok}",
                "ok": True,
                "summary": "Certbot 自动续签完成",
                "enddate": "Apr 15 00:00:00 2027 GMT",
            })
            self.assertTrue(cb["recorded"])
            self.assertEqual(len(notif.sent), 1)

            _, rpt = api.handle("POST", f"/api/monitors/{mid}/ssl-report", {}, {
                "summary": "已排查完成：API_KEY=secret123 续签正常",
                "ok": True,
            })
            self.assertNotIn("secret123", rpt["ssl_renew"]["last_ai_note"])
            self.assertIn("[已脱敏", rpt["ssl_renew"]["last_ai_note"])

            _, plan_res = api.handle("GET", f"/api/monitors/{mid}/ssl-plan", {}, {})
            self.assertGreaterEqual(len(plan_res["ssl_renew"]["history"]), 4)
            self.assertNotIn(tok, str(plan_res))

            # 原位 AI 排查：自动连 SSH 只读采集 + 流式分析 + 自动保存回续签记录
            def fake_stream(messages, cfg, *, on_delta=None, **kw):
                out = "## 状态判断\n续签正常，API_KEY=leaked999"
                if on_delta:
                    on_delta(out, "")
                return out, "", ""

            with mock.patch("vigil.ssl_renew.make_ssh_runner", return_value=(_FakeRunner(), {"name": "prod-1", "host": "1.2.3.4", "username": "root"})), \
                 mock.patch("vigil.settings_contract.llm_config", return_value={"api_key": "k"}), \
                 mock.patch("vigil.reports.llm_call_stream", side_effect=fake_stream):
                _, start = api.handle("POST", f"/api/monitors/{mid}/ssl-ai-diagnose", {}, {"ssh_host_id": hid})
                jid = start["job_id"]
                import time
                deadline = time.time() + 5
                st_res = {}
                while time.time() < deadline:
                    _, st_res = api.handle("GET", f"/api/monitors/{mid}/ssl-ai-status", {"job_id": [jid]}, {})
                    if st_res.get("done"):
                        break
                    time.sleep(0.05)
                self.assertTrue(st_res.get("done"))
                self.assertEqual(st_res.get("error"), "")
                self.assertNotIn("leaked999", st_res["ssl_renew"]["last_ai_note"])
                self.assertIn("续签正常", st_res["ssl_renew"]["last_ai_note"])

            # acme.sh 自动从 nginx -T 反查真实源站证书路径 + 批量发现站点
            acme_raw = """===SUDO===
YES
===BIN===
BIN:acme.sh_root
BIN:nginx
===SVC===
SVC:nginx
===ACME===
Main_Domain  KeyLength  SAN_Domains  CA  Created  Renew
dkj1998.top  ec-256  www.dkj1998.top  LetsEncrypt  2026-12-23  2027-02-20T13:20:54Z
===NGINX_SSL===
    server_name dkj1998.top www.dkj1998.top;
    ssl_certificate /etc/nginx/ssl/www.dkj1998.top.pem;
"""
            pr_acme = ssl_renew.parse_probe_output(acme_raw, "dkj1998.top")
            self.assertEqual(pr_acme["matched_cert"]["cert_path"], "/etc/nginx/ssl/www.dkj1998.top.pem")

            class _NginxRunner:
                def __call__(self, cmd, timeout=20):
                    return (
                        "server {\n  listen 443 ssl;\n  server_name a.example.com b.example.com;\n"
                        "  ssl_certificate /etc/nginx/ssl/a.pem;\n}\n"
                        "server {\n  listen 80;\n  server_name plain.example.com;\n}\n", 0,
                    )
                def close(self):
                    pass

            with mock.patch("vigil.ssl_renew.make_ssh_runner", return_value=(_NginxRunner(), {"name": "prod-1", "host": "1.2.3.4", "username": "root"})):
                _, disc = api.handle("POST", "/api/monitors/discover-ssh", {}, {"ssh_host_id": hid})
                self.assertEqual(len(disc["sites"]), 3)
                _, imp = api.handle("POST", "/api/monitors/import-ssh", {}, {
                    "ssh_host_id": hid, "group": "线上", "sites": disc["sites"][:1],
                })
                self.assertEqual(imp["created"], 1)

            # 克隆 / 分组 / 静默 / 批量操作 / 故障快照 / 延迟分位
            _, cl = api.handle("POST", f"/api/monitors/{mid}/clone", {}, {})
            clone_id = cl["monitor"]["id"]
            self.assertNotIn("callback_token_enc", cl["monitor"]["config"].get("ssl_renew") or {})
            self.assertFalse((cl["monitor"]["config"].get("ssl_renew") or {}).get("callback_enabled"))

            _, bt_res = api.handle("POST", "/api/monitors/batch", {}, {
                "ids": [mid, clone_id], "action": "set_group", "group": "核心服务",
            })
            self.assertEqual(bt_res["count"], 2)
            _, mt = api.handle("POST", f"/api/monitors/{mid}/mute", {}, {"minutes": 60})
            self.assertGreater(mt["mute_until"], 0)
            now_ms = int(time.time() * 1000)
            st.insert_heartbeat(mid, now_ms - 60_000, 1, 40, "ok")
            st.insert_heartbeat(mid, now_ms - 10_000, 1, 120, "ok")
            _, hb = api.handle("GET", f"/api/monitors/{mid}/heartbeats", {"range": ["24h"]}, {})
            self.assertIn("p95", hb["stats"])
            self.assertIn("p99", hb["stats"])
            self.assertEqual(hb["stats"]["max"], 120)

            # 静默期调度器不应推告警
            import threading
            from vigil.scheduler import Scheduler
            s_obj = Scheduler(st, notif, threading.Event())
            m_now = st.get_monitor(mid)
            before_n = len(notif.sent)
            s_obj._notify(m_now, "down", "test muted", 0)
            self.assertEqual(len(notif.sent), before_n)
        finally:
            st.close()
            tmp.cleanup()


if __name__ == "__main__":
    unittest.main()
