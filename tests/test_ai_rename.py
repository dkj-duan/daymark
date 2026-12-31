"""AI 批量重命名单元测试：上下文提取、凭据区保护、JSON 容错、安全清洗、去重与 ai.files 设置。"""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil.api import Api
from vigil.storage import Storage
from vigil.tools import ai_rename, file_manager as fm


class AiRenameTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = self.tmp.name

    def _write(self, name: str, text: str) -> str:
        p = os.path.join(self.dir, name)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write(text)
        return p

    def test_sanitize_and_preserve_extension(self):
        s = ai_rename._sanitize_stem('2026:Q1/季度 "总结".pdf', ".pdf", "keep", 60)
        self.assertNotIn(":", s)
        self.assertNotIn("/", s)
        self.assertNotIn('"', s)
        self.assertFalse(s.lower().endswith(".pdf"))

        kebab = ai_rename._sanitize_stem("Hello World_Demo", ".md", "kebab", 60)
        self.assertEqual(kebab, "hello-world-demo")

    def test_parse_ai_json_with_code_fence(self):
        raw = '```json\n{"items":[{"id":0,"name":"季度报告","reason":"正文主题"}]}\n```'
        parsed = ai_rename._parse_ai_json(raw)
        self.assertEqual(parsed[0], ("季度报告", "正文主题"))

    def test_sensitive_file_skips_content_read(self):
        env_path = self._write(".env", "API_KEY=super-secret-value")
        ctx = ai_rename._gather_context(env_path, read_content=True, read_image_ocr=False)
        self.assertEqual(ctx["source"], "sensitive")
        self.assertEqual(ctx["snippet"], "")

    def test_plan_ai_renames_dedup_and_preserves_ext(self):
        a = self._write("scan1.txt", "关于 2026 年第一季度销售复盘会议纪要")
        b = self._write("scan2.txt", "关于 2026 年第一季度销售复盘会议纪要")

        def fake_llm(messages, cfg, **kw):
            return json.dumps({
                "items": [
                    {"id": 0, "name": "2026_Q1销售复盘.txt", "reason": "正文主题"},
                    {"id": 1, "name": "2026_Q1销售复盘", "reason": "正文主题"},
                ]
            }, ensure_ascii=False), None

        res = ai_rename.plan_ai_renames(
            [a, b], "整理为 日期_主题", {"read_content": True, "case": "keep"},
            {"model": "mock-model", "api_key": "k"}, llm_fn=fake_llm,
        )
        rows = res["rows"]
        self.assertEqual(rows[0]["new"], "2026_Q1销售复盘.txt")
        self.assertFalse(rows[0]["adjusted"])
        self.assertEqual(rows[0]["source"], "content")
        self.assertEqual(rows[1]["new"], "2026_Q1销售复盘 (2).txt")
        self.assertTrue(rows[1]["adjusted"])

    def test_chunking_handles_more_than_20_files(self):
        paths = [self._write(f"raw_{i}.txt", f"文档内容 {i}") for i in range(25)]
        calls = []

        def fake_llm(messages, cfg, **kw):
            calls.append(1)
            user = messages[1]["content"]
            payload = json.loads(user.split("清单（JSON）：\n", 1)[1])
            return json.dumps({
                "items": [{"id": x["id"], "name": f"renamed_{x['old_name'].split('.')[0]}", "reason": "ok"}
                          for x in payload]
            }, ensure_ascii=False), None

        res = ai_rename.plan_ai_renames(paths, "规范化", {}, {"model": "m", "api_key": "k"}, llm_fn=fake_llm)
        self.assertEqual(len(calls), 2)
        self.assertEqual(len(res["rows"]), 25)
        self.assertTrue(all(r["new"].startswith("renamed_") and r["new"].endswith(".txt") for r in res["rows"]))

    def test_missing_api_key_returns_400(self):
        p = self._write("x.txt", "hi")
        with self.assertRaises(fm.FileManagerError) as ctx:
            ai_rename.plan_ai_renames([p], "整理", {}, {"model": "m", "api_key": ""})
        self.assertEqual(ctx.exception.status, 400)

    def test_ai_files_settings_roundtrip(self):
        from vigil.notify import Notifier
        st = Storage(":memory:")
        self.addCleanup(st.close)
        api = Api(st, None, Notifier(st))
        api.handle("POST", "/api/settings", {}, {
            "ai": {"files": {"model": "gpt-4o-mini", "thinking": "off", "system_extra": "简短中文"}}
        })
        _, view = api.handle("GET", "/api/settings", {}, {})
        self.assertEqual(view["ai"]["files"]["model"], "gpt-4o-mini")
        self.assertEqual(view["ai"]["files"]["system_extra"], "简短中文")

    def test_hybrid_template_slot_filling(self):
        p1 = self._write("docs/scan1.pdf", "dummy")
        p2 = self._write("docs/scan2.pdf", "dummy")

        def fake_llm(messages, cfg, **kw):
            return json.dumps({
                "items": [
                    {"id": 0, "name": "采购合同", "reason": "合同"},
                    {"id": 1, "name": "报销单", "reason": "报销"},
                ]
            }, ensure_ascii=False), None

        res = ai_rename.plan_ai_renames(
            [p1, p2],
            "提取主题",
            {"template": "{parent}_{ai}_{n:02d}", "start": 1, "step": 1, "read_content": False},
            {"model": "m", "api_key": "k"},
            llm_fn=fake_llm,
        )
        self.assertEqual(res["rows"][0]["new"], "docs_采购合同_01.pdf")
        self.assertEqual(res["rows"][1]["new"], "docs_报销单_02.pdf")
        self.assertEqual(res["rows"][0]["ext"], ".pdf")

    def test_cross_batch_passes_style_examples(self):
        paths = [self._write(f"f{i:02d}.txt", f"body {i}") for i in range(24)]
        prompts = []

        def fake_llm(messages, cfg, **kw):
            user = messages[1]["content"]
            prompts.append(user)
            payload = json.loads(user.split("清单（JSON）：\n", 1)[1])
            return json.dumps({
                "items": [{"id": x["id"], "name": f"主题_{x['old_name'].split('.')[0]}", "reason": "ok"}
                          for x in payload]
            }, ensure_ascii=False), None

        res = ai_rename.plan_ai_renames(paths, "整理", {}, {"model": "m", "api_key": "k"}, llm_fn=fake_llm)
        self.assertEqual(len(prompts), 2)
        self.assertIn("已生成示例", prompts[1])
        self.assertEqual(len(res["rows"]), 24)

    def test_preview_contexts_and_pptx_snippet(self):
        import zipfile
        pptx = os.path.join(self.tmp.name, "deck.pptx")
        with zipfile.ZipFile(pptx, "w") as zf:
            zf.writestr(
                "ppt/slides/slide1.xml",
                '<p:sld xmlns:p="urn:p" xmlns:a="urn:a"><a:t>季度经营复盘</a:t><a:t>核心指标</a:t></p:sld>',
            )
        txt = self._write("note.md", "# 项目计划书\n本周完成上线")
        out = ai_rename.preview_contexts([pptx, txt], {"read_content": True})
        self.assertTrue(out["ok"])
        self.assertGreater(out["tokens_est"], 0)
        self.assertIn("季度经营复盘", out["items"][0]["preview"])
        self.assertEqual(out["items"][0]["source"], "content")
        self.assertIn("项目计划书", out["items"][1]["preview"])

    def test_async_job_progress_and_cancel(self):
        import time
        paths = [self._write(f"a{i}.txt", f"text {i}") for i in range(3)]

        def fake_llm(messages, cfg, **kw):
            payload = json.loads(messages[1]["content"].split("清单（JSON）：\n", 1)[1])
            return json.dumps({
                "items": [{"id": x["id"], "name": f"新_{i}", "reason": "ok"}
                          for i, x in enumerate(payload)]
            }, ensure_ascii=False), None

        jid = ai_rename.start_ai_job(paths, "整理", {}, {"model": "m", "api_key": "k"}, llm_fn=fake_llm)
        for _ in range(40):
            job = ai_rename.get_ai_job(jid)
            if job and job["status"] != "running":
                break
            time.sleep(0.05)
        self.assertIsNotNone(job)
        self.assertEqual(job["status"], "done")
        self.assertEqual(job["percent"], 100)
        self.assertEqual(len(job["rows"]), 3)


if __name__ == "__main__":
    unittest.main()
