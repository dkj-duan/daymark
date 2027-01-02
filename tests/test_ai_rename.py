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

    def test_vision_dynamic_chunking_splits_over_8_images(self):
        from unittest.mock import patch
        paths = [self._write(f"img_{i:02d}.png", "fake") for i in range(11)]
        seen_image_counts = []

        def fake_llm(messages, cfg, **kw):
            content = messages[1]["content"]
            self.assertIsInstance(content, list)
            img_parts = [p for p in content if p.get("type") == "image_url"]
            seen_image_counts.append(len(img_parts))
            text_part = content[0]["text"]
            payload = json.loads(text_part.split("清单（JSON）：\n", 1)[1])
            return json.dumps({
                "items": [{"id": x["id"], "name": f"图_{x['old_name'].split('.')[0]}", "reason": "视觉"}
                          for x in payload]
            }, ensure_ascii=False), None

        with patch.object(ai_rename, "_encode_vision_thumb", return_value="data:image/jpeg;base64,AA=="):
            res = ai_rename.plan_ai_renames(
                paths, "看图命名", {"use_vision": True},
                {"model": "gpt-4o", "api_key": "k"}, llm_fn=fake_llm,
            )
        self.assertEqual(seen_image_counts, [8, 3])
        self.assertEqual(sum(seen_image_counts), 11)
        self.assertEqual(len(res["rows"]), 11)
        self.assertTrue(all(r["source"] == "vision" for r in res["rows"]))

    def test_exif_taken_date_overrides_mtime_for_template(self):
        jpg = os.path.join(self.dir, "IMG_9999.jpg")
        # 构造最小 JPEG 头 + EXIF 拍摄日期，mtime 设为 2026 年
        with open(jpg, "wb") as f:
            f.write(b"\xff\xd8\xff\xe1\x00\x30Exif\x00\x002023:07:19 14:30:00\x00\xff\xd9")
        ts_2026 = 1767225600  # 2026-01-01
        os.utime(jpg, (ts_2026, ts_2026))

        ctx = ai_rename._gather_context(jpg, read_content=True, read_image_ocr=False)
        self.assertEqual(ctx["date"], "2023-07-19")
        self.assertEqual(ctx["source"], "exif")

        def fake_llm(messages, cfg, **kw):
            return json.dumps({"items": [{"id": 0, "name": "海边日落", "reason": "EXIF日期"}]}), None

        res = ai_rename.plan_ai_renames(
            [jpg], "按日期命名", {"template": "{date}_{ai}", "read_content": True},
            {"model": "m", "api_key": "k"}, llm_fn=fake_llm,
        )
        self.assertEqual(res["rows"][0]["new"], "2023-07-19_海边日落.jpg")

    def test_chained_and_swap_renames_no_false_dedup(self):
        a = self._write("a.txt", "alpha")
        b = self._write("b.txt", "beta")

        # 互换 A ↔ B：不应误加 (2)
        def fake_swap(messages, cfg, **kw):
            return json.dumps({
                "items": [
                    {"id": 0, "name": "b", "reason": "互换"},
                    {"id": 1, "name": "a", "reason": "互换"},
                ]
            }, ensure_ascii=False), None

        swap_res = ai_rename.plan_ai_renames(
            [a, b], "互换", {"read_content": False},
            {"model": "m", "api_key": "k"}, llm_fn=fake_swap,
        )
        self.assertEqual([r["new"] for r in swap_res["rows"]], ["b.txt", "a.txt"])
        self.assertFalse(any(r["adjusted"] for r in swap_res["rows"]))

        # 链式 A → B, B → C：不应误加 (2)
        def fake_chain(messages, cfg, **kw):
            return json.dumps({
                "items": [
                    {"id": 0, "name": "b", "reason": "顺移"},
                    {"id": 1, "name": "c", "reason": "顺移"},
                ]
            }, ensure_ascii=False), None

        chain_res = ai_rename.plan_ai_renames(
            [a, b], "顺移", {"read_content": False},
            {"model": "m", "api_key": "k"}, llm_fn=fake_chain,
        )
        self.assertEqual([r["new"] for r in chain_res["rows"]], ["b.txt", "c.txt"])
        self.assertFalse(any(r["adjusted"] for r in chain_res["rows"]))

        # 若 B 保持不动（b→b），则 A→b 必须正确去重为 b (2).txt
        def fake_stay(messages, cfg, **kw):
            return json.dumps({
                "items": [
                    {"id": 0, "name": "b", "reason": "冲突"},
                    {"id": 1, "name": "b", "reason": "不变"},
                ]
            }, ensure_ascii=False), None

        stay_res = ai_rename.plan_ai_renames(
            [a, b], "冲突", {"read_content": False},
            {"model": "m", "api_key": "k"}, llm_fn=fake_stay,
        )
        self.assertEqual(stay_res["rows"][0]["new"], "b (2).txt")
        self.assertTrue(stay_res["rows"][0]["adjusted"])
        self.assertEqual(stay_res["rows"][1]["new"], "b.txt")

    def test_json_parse_failure_auto_retries_once(self):
        p = self._write("doc.txt", "项目周报")
        calls = []

        def flaky_llm(messages, cfg, **kw):
            calls.append(len(messages))
            if len(calls) == 1:
                return "好的，建议改为 项目周报（这里故意不是JSON）", None
            return json.dumps({"items": [{"id": 0, "name": "项目周报", "reason": "正文"}]}), None

        res = ai_rename.plan_ai_renames(
            [p], "整理", {}, {"model": "m", "api_key": "k"}, llm_fn=flaky_llm,
        )
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[1], 4)  # 原 2 条 + assistant + 纠错 user
        self.assertEqual(res["rows"][0]["new"], "项目周报.txt")
        self.assertEqual(res["warnings"], [])

    def test_seq_map_and_existing_names_for_partial_regen(self):
        p = self._write("item.txt", "测试内容")
        other = os.path.join(self.dir, "other.txt")

        def fake_llm(messages, cfg, **kw):
            return json.dumps({"items": [{"id": 0, "name": "报告", "reason": "单行"}]}), None

        res1 = ai_rename.plan_ai_renames(
            [p], "整理",
            {"template": "{ai}_{n:02d}", "seq_map": {p: 5}},
            {"model": "m", "api_key": "k"}, llm_fn=fake_llm,
        )
        self.assertEqual(res1["rows"][0]["new"], "报告_05.txt")

        # 若兄弟行已经占用了 报告_05.txt，则自动避让为 报告_05 (2).txt
        res2 = ai_rename.plan_ai_renames(
            [p], "整理",
            {
                "template": "{ai}_{n:02d}",
                "seq_map": {p: 5},
                "existing_names": [{"path": other, "name": "报告_05.txt"}],
            },
            {"model": "m", "api_key": "k"}, llm_fn=fake_llm,
        )
        self.assertEqual(res2["rows"][0]["new"], "报告_05 (2).txt")
        self.assertTrue(res2["rows"][0]["adjusted"])

    def test_parallel_gather_order_and_cancel(self):
        import threading
        paths = [self._write(f"f_{i:02d}.vue", f"<template>页面{i}</template>") for i in range(10)]
        ctxs = ai_rename._gather_contexts_parallel(paths, read_content=True, read_image_ocr=False)
        self.assertEqual([c["path"] for c in ctxs], paths)
        self.assertTrue(all(c["source"] == "content" for c in ctxs))

        ev = threading.Event()
        ev.set()
        called = []
        res = ai_rename.plan_ai_renames(
            paths, "整理", {}, {"model": "m", "api_key": "k"},
            llm_fn=lambda *a, **k: (called.append(1), None),
            cancel_event=ev,
        )
        self.assertTrue(res["cancelled"])
        self.assertEqual(called, [])

    def test_ffprobe_lookup_prefers_app_ffmpeg_sibling(self):
        from unittest.mock import patch
        from vigil.tools import video_tools
        bin_dir = os.path.join(self.dir, "bin")
        os.makedirs(bin_dir, exist_ok=True)
        fake_ffmpeg = os.path.join(bin_dir, "ffmpeg.exe" if os.name == "nt" else "ffmpeg")
        fake_ffprobe = os.path.join(bin_dir, "ffprobe.exe" if os.name == "nt" else "ffprobe")
        for fp in (fake_ffmpeg, fake_ffprobe):
            with open(fp, "wb") as f:
                f.write(b"stub")
        with patch.object(video_tools, "find_ffmpeg", return_value=fake_ffmpeg):
            self.assertEqual(ai_rename._find_ffprobe(), fake_ffprobe)


if __name__ == "__main__":
    unittest.main()
