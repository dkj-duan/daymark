"""Exercise the disk workbench through its HTTP routes and shared job runner."""
from concurrent.futures import ThreadPoolExecutor
import http.client
import io
import json
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
import uuid
import zipfile

from PIL import Image

from vigil.app import VigilApp, VigilServer
from vigil.notify import Notifier
from vigil.scheduler import Scheduler
from vigil.storage import Storage
from vigil.tools import image_workspace


class ImageWorkspaceHttpTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.storage = Storage(str(Path(self.temp.name) / "vigil.db"))
        self.addCleanup(self.storage.close)
        notifier = Notifier(self.storage)
        self.scheduler = Scheduler(self.storage, notifier, threading.Event())
        self.addCleanup(self.scheduler.stop)
        self.app = VigilApp(self.storage, self.scheduler, notifier)
        self.addCleanup(self.app.api._media_tasks.shutdown)
        self.server = VigilServer(("127.0.0.1", 0), self.app)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.session = uuid.uuid4().hex

    def request(self, method, route, body=None):
        content_type = "application/octet-stream"
        if isinstance(body, dict):
            body = json.dumps(body)
            content_type = "application/json"
        conn = http.client.HTTPConnection(*self.server.server_address, timeout=10)
        try:
            conn.request(method, route, body, {"Content-Type": content_type})
            response = conn.getresponse()
            data = response.read()
            if "application/json" in response.getheader("Content-Type", ""):
                data = json.loads(data)
            return response.status, data
        finally:
            conn.close()

    def draft(self, action, **fields):
        return self.request("POST", f"/api/images/draft/{action}", {"session": self.session, **fields})

    def upload(self, size=(2400, 800)):
        blob = io.BytesIO()
        with Image.new("RGB", size, "#a04080") as image:
            image.save(blob, "PNG")
        status, result = self.request("POST", f"/api/images/draft-upload?session={self.session}&name=sample.png",
                                      blob.getvalue())
        self.assertEqual(status, 200, result)
        return result

    def wait_job(self, task):
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            status, state = self.request("GET", f"/api/images/draft/progress?job_id={task['job_id']}")
            self.assertEqual(status, 200, state)
            if state["status"] not in ("running", "queued"):
                self.assertEqual(state["status"], "done", state)
                return state["result"]
            time.sleep(0.03)
        self.fail("任务未结束")

    def test_preview_cache_can_rebuild_and_zip_uses_full_resolution(self):
        original = self.upload()
        status, thumbnail = self.request("GET", original["thumbUrl"])
        self.assertEqual(status, 200)
        with Image.open(io.BytesIO(thumbnail)) as image:
            self.assertEqual(max(image.size), image_workspace.THUMB_EDGE)

        files = [{"ref": original["ref"], "name": original["name"]}]
        options = {"crop": {"x": 40, "y": 30, "w": 2280, "h": 730}, "rotate": 90,
                   "adjust": {"invert": True}}
        status, edit = self.draft("edit", files=files, options=options, basis=[2400, 800])
        self.assertEqual(status, 200, edit)
        version = edit["results"][0]
        self.assertEqual((version["width"], version["height"]), (730, 2280))
        self.assertNotIn("data", version)
        status, cached = self.draft("edit", files=files, options=options, basis=[2400, 800])
        self.assertEqual((status, cached["results"][0]["ref"]), (200, version["ref"]))
        folder = self.app.api.image_workspace_root() / self.session
        (folder / f"preview-{version['ref']}.png").unlink()
        status, proxy = self.request("GET", version["url"])
        self.assertEqual(status, 200)
        with Image.open(io.BytesIO(proxy)) as image:
            self.assertLessEqual(max(image.size), image_workspace.PREVIEW_EDGE)

        status, task = self.draft("export", delivery="zip", files=[version])
        self.assertEqual(status, 200, task)
        exported = self.wait_job(task)
        status, archive = self.request("GET", exported["url"])
        self.assertEqual(status, 200)
        with zipfile.ZipFile(io.BytesIO(archive)) as zipped:
            with Image.open(io.BytesIO(zipped.read(version["name"]))) as image:
                self.assertEqual(image.size, (730, 2280))
                self.assertEqual(image.getpixel((0, 0)), (95, 191, 127))

        status, _ = self.draft("clear")
        self.assertEqual(status, 200)
        self.assertFalse(folder.exists())
        self.assertEqual(self.request("GET", version["url"])[0], 410)

    def test_expired_draft_reports_gone_and_invalid_input_is_rejected(self):
        original = self.upload((80, 40))
        status, err = self.draft("edit", files=[original], options={"crop": {"x": 20, "y": 0, "w": 80, "h": 35}})
        self.assertEqual(status, 400, err)
        folder = self.app.api.image_workspace_root() / self.session
        expired = time.time() - image_workspace.TTL - 1
        os.utime(folder, (expired, expired))
        self.assertEqual(self.draft("touch")[0], 410)
        image_workspace.cleanup(folder.parent)
        self.assertFalse(folder.exists())

    def test_first_preview_and_thumbnails_share_one_cache_write(self):
        original = self.upload()
        routes = [original["url"], original["thumbUrl"], original["thumbUrl"]]
        start = threading.Barrier(len(routes))
        overlapping = threading.Event()
        renders = []
        render_preview = image_workspace._render_preview
        replace_file = os.replace

        def render(folder, key, edge=image_workspace.PREVIEW_EDGE):
            renders.append((key, edge))
            if len(renders) > 1:
                overlapping.set()
            overlapping.wait(timeout=0.5)
            return render_preview(folder, key, edge)

        def replace(source, destination):
            if destination.name.startswith(("preview-", "thumb-")) and destination.exists():
                err = PermissionError("cache file already open for reading")
                err.winerror = 5
                raise err
            return replace_file(source, destination)

        def load(route):
            start.wait(timeout=5)
            return self.request("GET", route)

        with patch.object(image_workspace, "_render_preview", side_effect=render), \
             patch.object(image_workspace.os, "replace", side_effect=replace), \
             ThreadPoolExecutor(max_workers=len(routes)) as pool:
            results = list(pool.map(load, routes))

        self.assertEqual([status for status, _ in results], [200, 200, 200])
        self.assertEqual(renders.count((original["ref"], image_workspace.PREVIEW_EDGE)), 1)
        self.assertLessEqual(renders.count((original["ref"], image_workspace.THUMB_EDGE)), 1)
        for (_, data), size in zip(results, (image_workspace.PREVIEW_EDGE,
                                             image_workspace.THUMB_EDGE, image_workspace.THUMB_EDGE)):
            with Image.open(io.BytesIO(data)) as image:
                image.load()
                self.assertEqual(max(image.size), size)

    def test_thumbnail_does_not_generate_a_main_preview(self):
        original = self.upload()
        status, data = self.request("GET", original["thumbUrl"])
        self.assertEqual(status, 200)
        folder = self.app.api.image_workspace_root() / self.session
        self.assertFalse((folder / f"preview-{original['ref']}.png").exists())
        with Image.open(io.BytesIO(data)) as image:
            self.assertEqual(max(image.size), image_workspace.THUMB_EDGE)

    def test_merge_reports_combined_input_and_output_size(self):
        first, second = self.upload((80, 40)), self.upload((70, 35))
        status, task = self.draft("export", files=[first, second], tool="merge_image",
                                  options={"tool": "merge_image", "format": "png"})
        self.assertEqual(status, 200, task)
        result = self.wait_job(task)
        self.assertEqual(result["items"][0]["inputBytes"], first["size"] + second["size"])
        self.assertEqual(result["items"][0]["outputBytes"], os.path.getsize(result["results"][0]["path"]))

    def test_direct_export_keeps_submission_version_and_retries_only_failed_refs(self):
        from vigil.api import image_workspace as facade

        first, second = self.upload((800, 400)), self.upload((400, 200))
        files = [first, second]
        folder = self.app.api.image_workspace_root() / self.session
        publish = facade.save_output_file
        rendering = threading.Event()
        allow_save = threading.Event()
        calls = []

        def save(source, target, name):
            calls.append(name)
            if len(calls) == 1:
                rendering.set()
                allow_save.wait(timeout=5)
            if len(calls) == 2:
                raise OSError("test failed file")
            return publish(source, target, name)

        compress = {"tool": "compress", "format": "webp", "quality": 75}
        with patch.object(facade, "save_output_file", side_effect=save):
            status, task = self.draft("export", files=files, tool="compress", options=compress, apply_options=True)
            self.assertEqual(status, 200, task)
            try:
                self.assertTrue(rendering.wait(timeout=5))
                status, _ = self.draft("edit", files=[first],
                                       options={"resize": {"mode": "longest", "value": 100}},
                                       preview_refs=[])
                self.assertEqual(status, 200)
                self.assertEqual(list(folder.glob("preview-*.png")), [])
            finally:
                allow_save.set()
            result = self.wait_job(task)
            self.assertEqual(result["failed"][0]["inputRef"], second["ref"])
            self.assertEqual(result["exported"], [first["ref"]])
            self.assertEqual(result["items"][0]["inputBytes"], first["size"])
            actual = result["results"][0]["path"]
            self.assertEqual(result["items"][0]["outputBytes"], os.path.getsize(actual))
            with Image.open(actual) as image:
                self.assertEqual((image.size, image.format), ((800, 400), "WEBP"))

            status, replay = self.request("POST", f"/api/media-tasks/{task['job_id']}/retry", {"failed_only": True})
            self.assertEqual(status, 200, replay)
            retried = self.wait_job(replay)
        self.assertEqual(retried["exported"], [second["ref"]])
        self.assertEqual(len(calls), 3)

    def test_path_source_remains_read_only_and_external_changes_are_reported(self):
        source = Path(self.temp.name) / "source.png"
        with Image.new("RGB", (130, 70), "#123456") as image:
            image.save(source)
        status, original = self.draft("import", path=str(source))
        self.assertEqual(status, 200, original)
        folder = self.app.api.image_workspace_root() / self.session
        self.assertEqual(list(folder.glob("*.source")), [])
        with Image.new("RGB", (180, 70), "red") as image:
            image.save(source)
        status, error = self.request("GET", original["url"])
        self.assertEqual(status, 409, error)

    def test_resize_preview_keeps_target_resolution_instead_of_double_scaling(self):
        original = self.upload((3200, 2400))
        status, edit = self.draft("edit", files=[original],
                                  options={"resize": {"mode": "longest", "value": 1200, "no_upscale": True}})
        self.assertEqual(status, 200, edit)
        version = edit["results"][0]
        self.assertEqual((version["width"], version["height"]), (1200, 900))
        status, preview_bytes = self.request("GET", version["url"])
        self.assertEqual(status, 200)
        with Image.open(io.BytesIO(preview_bytes)) as image:
            self.assertEqual(image.size, (1200, 900))
        status, thumb_bytes = self.request("GET", version["thumbUrl"])
        self.assertEqual(status, 200)
        with Image.open(io.BytesIO(thumb_bytes)) as image:
            self.assertEqual(image.size, (224, 168))

    def test_cleanup_removes_orphaned_part_files_without_touching_active_workspace(self):
        self.upload((120, 80))
        folder = self.app.api.image_workspace_root() / self.session
        orphan = folder / "abandoned.part"
        orphan.write_bytes(b"stale partial data")
        old = time.time() - image_workspace.ORPHAN_PART_TTL - 10
        os.utime(orphan, (old, old))
        with image_workspace.workspace(folder.parent, self.session):
            image_workspace.cleanup(folder.parent)
            self.assertTrue(orphan.exists())
        image_workspace.cleanup(folder.parent)
        self.assertFalse(orphan.exists())

    def test_parallel_batch_export_preserves_input_order_and_supports_cancel(self):
        from vigil.api import image_workspace as facade

        uploaded = [self.upload((600 + i * 100, 400)) for i in range(4)]
        status, task = self.draft("export", files=uploaded, tool="compress",
                                  options={"tool": "compress", "format": "jpeg", "quality": 80},
                                  apply_options=True)
        self.assertEqual(status, 200, task)
        result = self.wait_job(task)
        self.assertEqual(result["exported"], [item["ref"] for item in uploaded])
        self.assertEqual([item["inputRef"] for item in result["items"]], [item["ref"] for item in uploaded])

        # Verify cooperative cancellation mid-batch returns partial results cleanly.
        publish = facade.save_output_file
        first_saving = threading.Event()
        release_first = threading.Event()
        seen = 0

        def slow_save(source, target, name):
            nonlocal seen
            seen += 1
            if seen == 1:
                first_saving.set()
                release_first.wait(timeout=5)
            return publish(source, target, name)

        with patch.object(facade, "save_output_file", side_effect=slow_save):
            status, cancel_task = self.draft("export", files=uploaded, tool="compress",
                                             options={"tool": "compress", "format": "webp", "quality": 75},
                                             apply_options=True)
            self.assertEqual(status, 200, cancel_task)
            try:
                self.assertTrue(first_saving.wait(timeout=5))
                cancel_status, _ = self.request("POST", f"/api/media-tasks/{cancel_task['job_id']}/cancel", {})
                self.assertEqual(cancel_status, 200)
            finally:
                release_first.set()
            deadline = time.monotonic() + 10
            state = None
            while time.monotonic() < deadline:
                _, state = self.request("GET", f"/api/images/draft/progress?job_id={cancel_task['job_id']}")
                if state["status"] not in ("queued", "running"):
                    break
                time.sleep(0.03)
            self.assertIsNotNone(state)
            self.assertEqual(state["status"], "cancelled")
            self.assertLess(state["result"]["count"], len(uploaded))
            self.assertGreaterEqual(state["result"]["count"], 1)
