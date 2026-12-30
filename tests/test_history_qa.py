"""全站「向你的历史提问」本地检索增强与 API 测试。"""
import os
import tempfile
import time
import unittest
from unittest.mock import patch

from vigil import history_qa
from vigil.api import Api
from vigil.storage import Storage


class HistoryQaEngineTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self._tmp.name, "vigil.db")
        self.storage = Storage(self.db_path)
        self._seed()

    def tearDown(self):
        self.storage.close()
        self._tmp.cleanup()

    def _seed(self):
        now_ms = int(time.time() * 1000)
        old_ms = now_ms - 120 * 86400 * 1000
        with self.storage._lock:
            db = self.storage._db
            db.execute(
                "INSERT INTO notes (uid, title, body, tags, folder, day, word_count, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    "note-nginx-502",
                    "Nginx 502 Bad Gateway 排查记录",
                    "现象：网关返回 502。\n定位：upstream php-fpm 与 Redis 连接池耗尽。\n"
                    "解决：调大 proxy_read_timeout 120s，并把 token=sk-1234567890abcdefghijklmnop 替换掉。",
                    "nginx,redis,运维",
                    "工作问题记录",
                    "2026-12-20",
                    90,
                    now_ms,
                    now_ms,
                ),
            )
            db.execute(
                "INSERT INTO notes (uid, title, body, tags, folder, day, word_count, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    "note-old-docker",
                    "早期 Docker 镜像加速备忘",
                    "配置 daemon.json registry-mirrors 后重启 dockerd。",
                    "docker",
                    "运维",
                    "2026-06-01",
                    40,
                    old_ms,
                    old_ms,
                ),
            )
            db.execute(
                "INSERT INTO devlogs (day, title, content, source, word_count, created_at, updated_at) "
                "VALUES (?, ?, ?, 'manual', ?, ?, ?)",
                (
                    "2026-12-27",
                    "Redis 缓存击穿与 Nginx 重载验证",
                    "今天修复了 Redis 热点 key 击穿问题，并执行 nginx -s reload 验证 502 恢复。",
                    60,
                    now_ms,
                    now_ms,
                ),
            )
            db.execute(
                "INSERT INTO reports (kind, period, content_md, meta, created_at) "
                "VALUES (?, ?, ?, '{}', ?)",
                (
                    "weekly",
                    "2026-W52",
                    "## 本周完成\n- 解决线上 Nginx 502 与 Redis 超时故障\n- 发布 v2.6.0 稳定版",
                    now_ms,
                ),
            )
            db.execute(
                "INSERT INTO inbox_items (id, source, title, body, state, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    "a" * 32,
                    "quick",
                    "待整理：Nginx 上游超时参数清单",
                    "需要把 proxy_connect_timeout 与 keepalive 整理进运维手册。",
                    "pending",
                    now_ms,
                    now_ms,
                ),
            )
            db.commit()

    def test_live_source_refresh_and_no_filler(self):
        def lookup():
            return history_qa.retrieve_history(
                self.storage, "最近 probe9842 出现故障", scopes=["notes"],
            )["citations"]
        self.assertEqual(lookup(), [])
        with self.storage._lock:
            db = self.storage._db
            db.execute("UPDATE notes SET title='probe9842 v1', body='第一版说明' WHERE uid='note-old-docker'")
            db.commit()
        self.assertEqual([c["title"] for c in lookup()], ["probe9842 v1"])
        with self.storage._lock:
            db.execute("UPDATE notes SET title='probe9842 v2', body='第二版说明' WHERE uid='note-old-docker'")
            db.commit()
        self.assertEqual(lookup()[0]["title"], "probe9842 v2")
        self.assertIn("第二版说明", lookup()[0]["snippet"])
        with self.storage._lock:
            db.execute("UPDATE notes SET deleted_at=1 WHERE uid='note-old-docker'")
            db.commit()
        self.assertEqual(lookup(), [])

    def test_only_answer_refs_and_budgeted_context(self):
        candidates = [{"index": i} for i in range(1, 7)]
        tick = chr(96)
        answer = ("证据[3][1][3][47] " + tick + "[2]" + tick +
                  " arr[4] [5](https://example.org)\n" + tick * 3 + "js\n[6]\n" + tick * 3)
        self.assertEqual(history_qa.answer_citations(answer, candidates), [{"index": 1}, {"index": 3}])
        self.assertEqual(history_qa.answer_citations("没有引用", candidates), [])
        with self.storage._lock:
            self.storage._db.execute("UPDATE notes SET body=?", ("needle77 " * 500,))
            self.storage._db.commit()
        result = history_qa.retrieve_history(self.storage, "needle77", scopes=["notes"], budget_chars=2000)
        self.assertEqual(result["total_matched"], 2)
        self.assertLessEqual(len(result["context"]), 2000)
        self.assertEqual([c["index"] for c in result["citations"]], [1])

    def test_secondary_search_keeps_ids_and_filters(self):
        from vigil import global_copilot
        pool = [{"index": 1, "href": "#/memory", "source": "memory", "title": "A", "snippet": "旧记录"}]
        result = {"citations": [
            dict(pool[0], source_label="记忆", date="", snippet="新记录"),
            dict(pool[0], source_label="记忆", date=""),
        ], "context": "[1] 错误编号"}
        filters = dict(enabled=True, scopes=["memory"], project_id=7, days=5)
        with patch.object(history_qa, "retrieve_history", return_value=result) as call:
            def run():
                return global_copilot.execute_tool_call(
                    self.storage, "search_local_knowledge", {"query": "新记录", "days": 30}, [], pool,
                    history_filter=filters,
                )
            first = run()
            self.assertEqual([x["ref"] for x in first["items"]], ["[2]", "[1]"])
            self.assertNotIn("context", first)
            self.assertEqual(first, run())
            self.assertEqual(len(pool), 2)
            self.assertEqual(call.call_args.kwargs["scopes"], ["memory"])
            self.assertEqual(call.call_args.kwargs["project_id"], 7)
            self.assertEqual(call.call_args.kwargs["days"], 5)
            filters["enabled"] = False
            self.assertFalse(run()["ok"])
            self.assertEqual(call.call_count, 2)

    def test_extract_terms_bilingual(self):
        terms = history_qa.extract_terms("上次排查 Redis / Nginx 502 是怎么解决的？")
        self.assertIn("redis", terms)
        self.assertIn("nginx", terms)
        self.assertIn("502", terms)
        self.assertNotIn("上次", terms)
        self.assertNotIn("怎么", terms)

    def test_redact_secrets(self):
        raw = "API=sk-1234567890abcdefghijklmnop password=SuperSecret999 ghp_abcdefghijklmnopqrstuvwxyz1234"
        safe = history_qa.redact_secrets(raw)
        self.assertNotIn("sk-1234567890abcdefghijklmnop", safe)
        self.assertNotIn("SuperSecret999", safe)
        self.assertNotIn("ghp_abcdefghijklmnopqrstuvwxyz1234", safe)
        self.assertIn("[API-Key已脱敏]", safe)

    def test_retrieve_multi_source_and_citations(self):
        res = history_qa.retrieve_history(self.storage, "上次排查 Redis 和 Nginx 502 是怎么解决的？")
        cits = res["citations"]
        self.assertGreaterEqual(len(cits), 3)
        sources = {c["source"] for c in cits}
        self.assertTrue({"notes", "devlog", "report"}.issubset(sources))
        # 验证原文跳转 href 规范 & 上下文自动脱敏
        hrefs = {c["source"]: c["href"] for c in cits}
        self.assertEqual(hrefs["notes"], "#/notes/note-nginx-502")
        self.assertEqual(hrefs["devlog"], "#/records?tab=devlog&day=2026-12-27")
        self.assertEqual(hrefs["report"], "#/reports?kind=weekly&period=2026-W52")
        self.assertNotIn("sk-1234567890abcdefghijklmnop", res["context"])

    def test_retrieve_scope_and_days_filter(self):
        only_inbox = history_qa.retrieve_history(
            self.storage, "Nginx 超时参数", scopes=["inbox"],
        )
        self.assertEqual(len(only_inbox["citations"]), 1)
        self.assertEqual(only_inbox["citations"][0]["source"], "inbox")
        self.assertEqual(only_inbox["citations"][0]["href"], f"#/inbox/{'a' * 32}")

        recent_only = history_qa.retrieve_history(
            self.storage, "Docker 镜像加速", scopes=["notes"], days=30,
        )
        self.assertEqual(recent_only["citations"], [])

    def test_api_retrieve_and_ask_endpoints(self):
        api = Api(self.storage, None, None)

        # 1. 纯本地检索接口
        st, data = api.handle("POST", "/api/ai/history-qa/retrieve", {}, {
            "question": "Nginx 502",
        })
        self.assertEqual(st, 200)
        self.assertTrue(data["ok"])
        self.assertGreaterEqual(len(data["citations"]), 2)

        # 2. 未配置 AI Key 时优雅降级返回本地引用
        st2, data2 = api.handle("POST", "/api/ai/history-qa/ask", {}, {
            "question": "Nginx 502 怎么解决的",
        })
        self.assertEqual(st2, 200)
        self.assertTrue(data2["ok"])
        self.assertTrue(data2.get("no_ai_key"))
        self.assertGreaterEqual(len(data2["citations"]), 2)

        # 3. 模拟已配 AI Key 的流式问答 + /api/ai/chat/result 轮询
        fake_cfg = {"api_key": "test-key", "base_url": "https://example.invalid", "model": "mock-model"}

        def fake_stream(messages, cfg, temperature=0.25, max_tokens=None, on_delta=None, **kwargs):
            if on_delta:
                on_delta("排查结论：调大 `proxy_read_timeout` [1] 并修复 Redis 连接池 [2]。", "检索到 2 份关键记录")
            return ("排查结论：调大 `proxy_read_timeout` [1] 并修复 Redis 连接池 [2]。", "检索到 2 份关键记录", None)

        with patch("vigil.settings_contract.llm_config", return_value=fake_cfg), \
             patch("vigil.reports.llm_call_stream", side_effect=fake_stream):
            st3, data3 = api.handle("POST", "/api/ai/history-qa/ask", {}, {
                "question": "Nginx 502 和 Redis 怎么解决的？",
                "enable_tools": False,
            })
            self.assertEqual(st3, 200)
            self.assertTrue(data3["ok"])
            job_id = data3["job_id"]
            self.assertTrue(job_id)

            final = None
            for _ in range(40):
                _, res = api.handle("GET", "/api/ai/chat/result", {"job_id": [job_id]}, {})
                if res.get("done"):
                    final = res
                    break
                time.sleep(0.05)
            self.assertIsNotNone(final)
            self.assertIn("[1]", final["text"])
            self.assertTrue(final["meta"]["source_checked"])
            self.assertEqual([c["index"] for c in final["meta"]["citations"]], [1, 2])
            self.assertEqual(data3["citations"], [])
            self.assertIn("proxy_read_timeout", final["text"])

            # 4. 纯全局对话模式（use_history=False）不扫库、正常流式返回
            st4, data4 = api.handle("POST", "/api/ai/history-qa/ask", {}, {
                "question": "帮我写一个 Nginx gzip 配置片段",
                "use_history": False,
                "page_context": "SSH 终端",
            })
            self.assertEqual(st4, 200)
            self.assertTrue(data4["ok"])
            self.assertEqual(data4["citations"], [])
            self.assertEqual(data4["total_scanned"], 0)

    def test_extended_scopes_and_project_filter(self):
        now_ms = int(time.time() * 1000)
        with self.storage._lock:
            db = self.storage._db
            db.execute(
                "INSERT INTO report_projects (id, name, path, active, created_at, updated_at) "
                "VALUES (7, '灵藤元境', 'F:/repo/lt', 1, ?, ?)", (now_ms, now_ms),
            )
            db.execute(
                "INSERT INTO project_note_links (project_id, note_uid) VALUES (7, 'note-nginx-502')"
            )
            db.execute(
                "INSERT INTO todos (id, title, notes, subtasks, done, priority, tags, created_at, updated_at) "
                "VALUES (11, '优化 Redis 连接池超时', '压测确认 max_connections', "
                "'[{\"id\":\"s1\",\"title\":\"检查 Nginx 502 日志\",\"done\":false}]', 0, 2, '运维', ?, ?)",
                (now_ms, now_ms),
            )
            db.execute("INSERT INTO project_todo_links (project_id, todo_id) VALUES (7, 11)")
            db.execute(
                "INSERT INTO report_entries (day, project_id, source, title, content, created_at) "
                "VALUES ('2026-12-28', 7, 'git', 'fix(gateway): 修复 502 重试', '调整 upstream keepalive', ?)",
                (now_ms,),
            )
            db.execute(
                "INSERT INTO gh_favs (repo, name, desc, stars, lang, ai, created_at, updated_at) "
                "VALUES ('caddyserver/caddy', 'caddy', '自动 HTTPS 反向代理网关', 58000, 'Go', '适合替代 Nginx 做自动证书', ?, ?)",
                (now_ms, now_ms),
            )
            db.execute(
                "INSERT INTO ssh_snips (name, command, sort) VALUES ('重启 Nginx', 'nginx -t && systemctl reload nginx', 1)"
            )
            db.execute(
                "INSERT INTO ssh_inspect_runs (source, preset_label, total, ok_count, warn_count, summary, created_at) "
                "VALUES ('schedule', '磁盘体检', 3, 2, 1, 'prod-01 磁盘 88% 预警', ?)", (now_ms,),
            )
            db.execute(
                "INSERT INTO clipboard_items (kind, content, created_at) VALUES ('text', 'nginx -s reload 验证通过', ?)",
                (now_ms,),
            )
            db.execute(
                "INSERT INTO clipboard_items (kind, content, created_at) VALUES ('text', 'password=TopSecret123456 nginx', ?)",
                (now_ms,),
            )
            db.execute(
                "INSERT INTO monitors (id, name, type, target, active, created_at, updated_at) "
                "VALUES (5, '生产网关', 'http', 'https://api.example.com', 1, ?, ?)", (now_ms, now_ms),
            )
            db.execute(
                "INSERT INTO incidents (monitor_id, start_time, message) VALUES (5, ?, 'HTTP 502 Bad Gateway')",
                (now_ms,),
            )
            db.execute(
                "INSERT INTO screen_frames (ts, day, app, title, ocr_state, text, created_at) "
                "VALUES (?, '2026-12-28', 'chrome', 'Grafana 监控', 'done', 'Upstream 502 错误率飙升', ?)",
                (now_ms, now_ms),
            )
            db.execute(
                "INSERT INTO screen_frames (ts, day, app, title, ocr_state, text, created_at) "
                "VALUES (?, '2026-12-28', 'chrome', 'Grafana 监控', 'done', 'Upstream 502 错误率飙升 重复帧', ?)",
                (now_ms + 1000, now_ms + 1000),
            )
            db.commit()

        # 全 12 源召回校验（剪贴板含 password 行必须被跳过，屏幕记忆同窗应去重）
        all_res = history_qa.retrieve_history(
            self.storage,
            "Nginx 502",
            scopes=list(history_qa.VALID_SCOPES),
            limit=20,
        )
        srcs = {c["source"] for c in all_res["citations"]}
        self.assertTrue({"notes", "todo", "git", "github_favs", "ssh_ops", "clipboard", "monitors", "memory"}.issubset(srcs))
        self.assertNotIn("TopSecret123456", all_res["context"])
        memory_hits = [c for c in all_res["citations"] if c["source"] == "memory"]
        self.assertEqual(len(memory_hits), 1)

        # 按项目过滤（project_id=7）：仅返回该项目关联的笔记/待办/Git，不含未关联的 note-old-docker
        proj_res = history_qa.retrieve_history(
            self.storage,
            "Nginx 502 Docker",
            scopes=["notes", "todo", "git"],
            project_id=7,
            limit=10,
        )
        self.assertEqual(proj_res["project_name"], "灵藤元境")
        titles = [c["title"] for c in proj_res["citations"]]
        self.assertFalse(any("Docker" in t for t in titles))
        self.assertTrue(any("502" in t or "Redis" in t for t in titles))

    def test_rich_doc_env_block_synonym_memory_and_page_context(self):
        import base64
        import io
        import zipfile

        # 1. 同义词扩展：问「服务挂了」也能召回写着「502」的运维笔记
        syn_res = history_qa.retrieve_history(self.storage, "线上服务挂了怎么办", scopes=["notes"])
        self.assertTrue(any("502" in c["title"] for c in syn_res["citations"]))

        # 2. .env / .pem 文件绝不被自动采样
        env_path = os.path.join(self._tmp.name, ".env")
        with open(env_path, "w", encoding="utf-8") as f:
            f.write("DB_PASS=should_never_read")
        self.assertEqual(history_qa._read_local_text_sample(env_path), "")

        # 3. 零依赖 DOCX 正文抽取 + /api/ai/history-qa/extract-file 接口
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr(
                "word/document.xml",
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                '<w:body><w:p><w:r><w:t>接口鉴权方案：采用 JWT + Refresh Token，密码=Secret999999。</w:t></w:r></w:p></w:body>'
                '</w:document>',
            )
        docx_bytes = buf.getvalue()
        api = Api(self.storage, None, None)
        st, ext_res = api.handle("POST", "/api/ai/history-qa/extract-file", {}, {
            "name": "auth-spec.docx",
            "data_base64": base64.b64encode(docx_bytes).decode("ascii"),
        })
        self.assertEqual(st, 200)
        self.assertIn("JWT", ext_res["text"])

        # 4. 当前页感知（active_page = notes）
        page_doc = history_qa.build_page_context(self.storage, {"page": "notes", "uid": "note-nginx-502"})
        self.assertIsNotNone(page_doc)
        self.assertIn("Nginx 502", page_doc["label"])
        self.assertNotIn("sk-1234567890abcdefghijklmnop", page_doc["content"])

        # 5. 个人长期记忆 CRUD + 注入系统提示词
        st_add, m_add = api.handle("POST", "/api/ai/global-memory", {}, {"text": "优先用 Python 和 React，先给结论"})
        self.assertEqual(st_add, 200)
        mid = m_add["item"]["id"]
        st_list, m_list = api.handle("GET", "/api/ai/global-memory", {}, {})
        self.assertEqual(st_list, 200)
        self.assertEqual(len(m_list["items"]), 1)

        msgs = history_qa.build_qa_messages(
            "总结这篇", {"citations": [], "context": ""},
            page_doc=page_doc,
            attachments=[{"name": "spec.docx", "text": ext_res["text"]}],
            memories=m_list["items"],
        )
        self.assertIn("优先用 Python 和 React", msgs[0]["content"])
        self.assertIn("当前正在查看的页面内容", msgs[-1]["content"])
        self.assertIn("spec.docx", msgs[-1]["content"])

        st_del, m_del = api.handle("DELETE", f"/api/ai/global-memory/{mid}", {}, {})
        self.assertEqual(st_del, 200)
        self.assertEqual(m_del["items"], [])

    def test_image_attachment_multimodal_and_text_only_fallback(self):
        import base64
        import io
        import json
        import urllib.error
        from unittest import mock
        from PIL import Image
        from vigil import llm_usage, reports as reports_mod

        # 生成一张测试 PNG 图片
        buf = io.BytesIO()
        Image.new("RGB", (320, 180), (30, 80, 160)).save(buf, format="PNG")
        png_bytes = buf.getvalue()

        api = Api(self.storage, None, None)
        with mock.patch(
            "vigil.tools.ocr_tools.ocr_image",
            return_value={"ok": True, "text": "Nginx 502 error sk-1234567890abcdefghijklmnop", "engine": "mock"},
        ):
            st, res = api.handle("POST", "/api/ai/history-qa/extract-file", {}, {
                "name": "截图-170900.png",
                "data_base64": base64.b64encode(png_bytes).decode("ascii"),
            })
        self.assertEqual(st, 200)
        self.assertEqual(res["kind"], "image")
        self.assertEqual(res["width"], 320)
        self.assertEqual(res["height"], 180)
        self.assertTrue(res["data_url"].startswith("data:image/"))
        self.assertIn("Nginx 502 error", res["ocr_text"])
        self.assertNotIn("sk-1234567890abcdefghijklmnop", res["ocr_text"])

        # 多模态消息构建 + token 估算不计 base64 长度
        msgs = history_qa.build_qa_messages(
            "帮我看看这张报错截图",
            {"citations": [], "context": ""},
            use_history=False,
            attachments=[res],
        )
        last_content = msgs[-1]["content"]
        self.assertIsInstance(last_content, list)
        self.assertEqual(last_content[0]["type"], "text")
        self.assertEqual(last_content[1]["type"], "image_url")
        self.assertIn("+1图", reports_mod._msgs_brief(msgs))
        self.assertLess(llm_usage.estimate_tokens(last_content), 500)

        # 纯文本模型拒绝 image_url（HTTP 400）时，_open_chat 自动降级为纯文本并重试成功
        reports_mod._VISION_REJECTED.discard(("https://mock.local/v1", "deepseek-text-only"))
        captured = []

        class _FakeResp:
            def read(self):
                return b'{"choices":[{"message":{"content":"ok"}}]}'
            def __enter__(self):
                return self
            def __exit__(self, *a):
                return False

        def _fake_urlopen(req, timeout=30):
            payload = json.loads(req.data.decode("utf-8"))
            captured.append(payload)
            if len(captured) == 1:
                raise urllib.error.HTTPError(
                    req.full_url, 400, "Bad Request", {},
                    io.BytesIO(b'{"error":{"message":"unknown variant `image_url`, expected `text`"}}'),
                )
            return _FakeResp()

        with mock.patch("urllib.request.urlopen", side_effect=_fake_urlopen):
            resp = reports_mod._open_chat(
                "https://mock.local/v1",
                {"api_key": "k", "model": "deepseek-text-only"},
                {"model": "deepseek-text-only", "messages": msgs},
                30,
            )
            self.assertIsInstance(resp, _FakeResp)
        self.assertEqual(len(captured), 2)
        self.assertIsInstance(captured[0]["messages"][-1]["content"], list)
        self.assertIsInstance(captured[1]["messages"][-1]["content"], str)
        self.assertIn("Nginx 502 error", captured[1]["messages"][-1]["content"])
        self.assertIn(("https://mock.local/v1", "deepseek-text-only"), reports_mod._VISION_REJECTED)
        reports_mod._VISION_REJECTED.discard(("https://mock.local/v1", "deepseek-text-only"))

        # Kimi 等模型限制 temperature=1（HTTP 400）时，_open_chat 自动调整温度重试并缓存
        kimi_key = ("https://api.moonshot.cn/v1", "kimi-k2.5")
        reports_mod._TEMP_OVERRIDES.pop(kimi_key, None)
        kimi_seen = []

        def _fake_kimi_urlopen(req, timeout=30):
            payload = json.loads(req.data.decode("utf-8"))
            kimi_seen.append(payload)
            if payload.get("temperature") != 1.0:
                raise urllib.error.HTTPError(
                    req.full_url, 400, "Bad Request", {},
                    io.BytesIO(b'{"error":{"message":"invalid temperature: only 1 is allowed for this model","type":"invalid_request_error"}}'),
                )
            return _FakeResp()

        with mock.patch("urllib.request.urlopen", side_effect=_fake_kimi_urlopen):
            resp_k = reports_mod._open_chat(
                "https://api.moonshot.cn/v1",
                {"api_key": "k", "model": "kimi-k2.5"},
                {"model": "kimi-k2.5", "messages": [{"role": "user", "content": "hi"}], "temperature": 0.0},
                30,
            )
            self.assertIsInstance(resp_k, _FakeResp)
            # 第二次直接带 temperature=1.0 一次过，不再先撞 400
            reports_mod._open_chat(
                "https://api.moonshot.cn/v1",
                {"api_key": "k", "model": "kimi-k2.5"},
                {"model": "kimi-k2.5", "messages": [{"role": "user", "content": "hi2"}], "temperature": 0.3},
                30,
            )
        self.assertEqual([p.get("temperature") for p in kimi_seen], [0.0, 1.0, 1.0])
        self.assertEqual(reports_mod._TEMP_OVERRIDES.get(kimi_key), 1.0)
        reports_mod._TEMP_OVERRIDES.pop(kimi_key, None)

        # SSH AI 端点支持图片 + 文档附件（无手打文字也可自动补默认提问）
        seen_ssh_msgs = []
        def _fake_ssh_stream(messages, cfg, **kwargs):
            seen_ssh_msgs.extend(messages)
            if kwargs.get("on_delta"):
                kwargs["on_delta"]("已查看截图，定位为 502 超时。", "")
            return "已查看截图，定位为 502 超时。", "", None

        with mock.patch("vigil.settings_contract.llm_config", return_value={"api_key": "k", "model": "m"}), \
             mock.patch("vigil.reports.llm_call_stream", side_effect=_fake_ssh_stream):
            st_ssh, d_ssh = api.handle("POST", "/api/ssh/ai", {}, {
                "prompt": "",
                "mode": "advisor",
                "attachments": [
                    res,
                    {"kind": "file", "name": "nginx.conf", "text": "proxy_read_timeout 60s;"},
                ],
            })
            self.assertEqual(st_ssh, 200)
            self.assertTrue(d_ssh["ok"])
            jid = d_ssh["job_id"]
            for _ in range(40):
                _, r_ssh = api.handle("GET", "/api/ssh/ai/result", {"job_id": [jid]}, {})
                if r_ssh["done"]:
                    break
                time.sleep(0.02)
            self.assertTrue(r_ssh["done"])
            self.assertIn("502 超时", r_ssh["text"])
            self.assertTrue(seen_ssh_msgs)
            self.assertIsInstance(seen_ssh_msgs[-1]["content"], list)
            self.assertIn("nginx.conf", seen_ssh_msgs[-1]["content"][0]["text"])
            self.assertEqual(seen_ssh_msgs[-1]["content"][1]["type"], "image_url")


if __name__ == "__main__":
    unittest.main()
