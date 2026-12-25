"""第三批平台增强回归测试：存储审计/清理、本地模型管理、全站 AI 用量统计与 Prompt 片段库。"""
import os
import tempfile
import unittest
from pathlib import Path

from vigil import reports, storage_audit
from vigil.api import Api
from vigil.api.common import ApiError
from vigil.notify import Notifier
from vigil.storage import Storage


class Batch3PlatformTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.storage = Storage(str(self.root / "vigil.db"))
        self.addCleanup(self.storage.close)
        self.api = Api(self.storage, None, Notifier(self.storage))
        self.addCleanup(self.api._media_tasks.shutdown)

    def test_storage_audit_and_cleanup_tmp_and_vacuum(self):
        tmp_dir = self.root / "tmp"
        tmp_dir.mkdir(parents=True, exist_ok=True)
        (tmp_dir / "scratch.bin").write_bytes(b"x" * 2048)
        blobs_dir = self.root / "blobs"
        blobs_dir.mkdir(parents=True, exist_ok=True)
        (blobs_dir / "sample.dat").write_bytes(b"y" * 1024)

        status, audit = self.api.handle("GET", "/api/data-dir/audit", {}, {})
        self.assertEqual(status, 200)
        cats = {c["key"]: c for c in audit["categories"]}
        self.assertGreaterEqual(cats["tmp"]["bytes"], 2048)
        self.assertGreaterEqual(cats["blobs"]["bytes"], 1024)
        self.assertGreater(audit["total_bytes"], 3072)

        status, cleaned = self.api.handle("POST", "/api/data-dir/cleanup", {}, {"action": "tmp"})
        self.assertEqual(status, 200)
        self.assertTrue(cleaned["ok"])
        self.assertGreaterEqual(cleaned["freed_bytes"], 2048)
        self.assertFalse((tmp_dir / "scratch.bin").exists())
        # blobs 必须完好无损
        self.assertTrue((blobs_dir / "sample.dat").exists())

        status, vac = self.api.handle("POST", "/api/data-dir/cleanup", {}, {"action": "vacuum"})
        self.assertEqual(status, 200)
        self.assertTrue(vac["ok"])
        self.assertGreater(vac["after_bytes"], 0)

        with self.assertRaises(ApiError) as cm:
            self.api.handle("POST", "/api/data-dir/cleanup", {}, {"action": "unknown"})
        self.assertEqual(cm.exception.status, 400)

    def test_models_overview_and_delete_user_bin_model(self):
        bin_dir = self.root / "bin"
        bin_dir.mkdir(parents=True, exist_ok=True)
        fake_model = bin_dir / "realesrgan_x4.onnx"
        fake_model.write_bytes(b"onnx-fixture" * 100)

        status, ov = self.api.handle("GET", "/api/models/overview", {}, {})
        self.assertEqual(status, 200)
        by_key = {m["key"]: m for m in ov["items"]}
        self.assertEqual(set(by_key.keys()), {"lama", "cutout", "enhance", "colorize", "htdemucs"})
        self.assertTrue(by_key["enhance"]["installed"])
        self.assertTrue(by_key["enhance"]["can_delete"])
        self.assertEqual(by_key["enhance"]["actual_bytes"], 1200)

        # 删除用户 bin 下的模型文件
        status, res = self.api.handle("POST", "/api/models/delete", {}, {"key": "enhance"})
        self.assertEqual(status, 200)
        self.assertEqual(res["freed_bytes"], 1200)
        self.assertFalse(fake_model.exists())

        # 删除非法 key 返回 400
        with self.assertRaises(ApiError) as cm:
            self.api.handle("POST", "/api/models/delete", {}, {"key": "../../etc"})
        self.assertEqual(cm.exception.status, 400)

    def test_ai_usage_recording_summary_and_clear(self):
        reports.bind_usage_storage(self.storage)
        reports._record_ai_usage(
            {"_scene": "inbox", "model": "deepseek-chat"},
            [{"role": "user", "content": "整理这段内容"}],
            "建议归类到待办",
            ok=True,
            elapsed_s=0.45,
            usage={"prompt_tokens": 120, "completion_tokens": 45, "total_tokens": 165},
        )
        reports._record_ai_usage(
            {"_scene": "ssh", "model": "deepseek-chat"},
            [{"role": "user", "content": "排查 502"}],
            "",
            ok=False,
            elapsed_s=1.2,
            error="timeout",
        )

        status, summary = self.api.handle("GET", "/api/ai/usage", {"days": ["30"]}, {})
        self.assertEqual(status, 200)
        self.assertEqual(summary["total_calls"], 2)
        self.assertEqual(summary["ok_calls"], 1)
        self.assertEqual(summary["fail_calls"], 1)
        self.assertEqual(summary["success_rate"], 50.0)
        self.assertGreaterEqual(summary["total_tokens"], 165)
        scenes = {s["scene"] for s in summary["by_scene"]}
        self.assertEqual(scenes, {"inbox", "ssh"})

        status, cleared = self.api.handle("POST", "/api/ai/usage/clear", {}, {})
        self.assertEqual(status, 200)
        self.assertEqual(cleared["removed"], 2)

        _, empty = self.api.handle("GET", "/api/ai/usage", {}, {})
        self.assertEqual(empty["total_calls"], 0)

    def test_prompt_snippets_crud_and_presets(self):
        status, init = self.api.handle("GET", "/api/ai/prompts", {}, {})
        self.assertEqual(status, 200)
        self.assertEqual(init["items"], [])
        self.assertGreaterEqual(len(init["presets"]), 5)

        # 导入预设
        status, imp = self.api.handle("POST", "/api/ai/prompts", {}, {"import_presets": True})
        self.assertEqual(status, 200)
        self.assertGreaterEqual(imp["added"], 5)

        # 新建自定义片段
        status, created = self.api.handle("POST", "/api/ai/prompts", {}, {
            "title": "接口排障模板",
            "category": "运维",
            "content": "按状态码、响应头、上游耗时三步定位接口问题",
        })
        self.assertEqual(status, 200)
        sid = created["item"]["id"]

        # 更新片段
        status, updated = self.api.handle("POST", "/api/ai/prompts", {}, {
            "id": sid,
            "title": "接口排障模板 v2",
            "category": "运维",
            "content": "补充日志关键词检查",
        })
        self.assertEqual(status, 200)
        self.assertEqual(updated["item"]["title"], "接口排障模板 v2")

        # 删除片段
        status, deleted = self.api.handle("DELETE", f"/api/ai/prompts/{sid}", {}, {})
        self.assertEqual(status, 200)
        self.assertEqual(deleted["removed"], 1)

        # 空标题校验
        with self.assertRaises(ApiError) as cm:
            self.api.handle("POST", "/api/ai/prompts", {}, {"title": "", "content": "abc"})
        self.assertEqual(cm.exception.status, 400)

    def test_clipboard_compare_pair_text_image_and_validation(self):
        id1 = self.storage.add_clipboard_item("text", "第一版文案", "")
        id2 = self.storage.add_clipboard_item("text", "第二版文案", "")
        status, res = self.api.handle("GET", "/api/clipboard/compare-pair", {"a": [str(id1)], "b": [str(id2)]}, {})
        self.assertEqual(status, 200)
        self.assertEqual(res["mode"], "text")
        self.assertEqual(res["left"]["text"], "第一版文案")
        self.assertEqual(res["right"]["text"], "第二版文案")

        # 两张图片
        clip_dir = self.root / "clipboard"
        clip_dir.mkdir(parents=True, exist_ok=True)
        (clip_dir / "a.png").write_bytes(b"\x89PNG\r\n\x1a\na")
        (clip_dir / "b.png").write_bytes(b"\x89PNG\r\n\x1a\nb")
        img1 = self.storage.add_clipboard_item("image", "", "clipboard/a.png")
        img2 = self.storage.add_clipboard_item("image", "", "clipboard/b.png")
        status, img_res = self.api.handle(
            "GET", "/api/clipboard/compare-pair", {"a": [str(img1)], "b": [str(img2)]}, {},
        )
        self.assertEqual(status, 200)
        self.assertEqual(img_res["mode"], "image")
        self.assertTrue(os.path.isfile(img_res["left"]["path"]))
        self.assertTrue(os.path.isfile(img_res["right"]["path"]))

        # 图文混选返回 400
        with self.assertRaises(ApiError) as cm:
            self.api.handle("GET", "/api/clipboard/compare-pair", {"a": [str(id1)], "b": [str(img1)]}, {})
        self.assertEqual(cm.exception.status, 400)

    def test_toolbox_deps_status_shape(self):
        status, payload = self.api.handle("GET", "/api/toolbox/deps", {}, {})
        self.assertEqual(status, 200)
        self.assertIn("deps", payload)
        self.assertIn("tools", payload)
        for key in ("images", "videos", "audio", "record", "screenshot", "proxy", "pdftools", "pdf2cad"):
            self.assertIn(key, payload["tools"])
            self.assertIn(payload["tools"][key]["level"], ("ready", "partial", "missing"))
            self.assertTrue(payload["tools"][key]["label"])


if __name__ == "__main__":
    unittest.main()
