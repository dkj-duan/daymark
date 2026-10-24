"""文件上传到 OSS：配置门禁、任务生命周期、HTTP 流式分支接线。"""
import http.client
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil import cloud
from vigil.api import Api, ApiError
from vigil.api import upload as vigil_api_upload
from vigil.api.upload import UPLOAD_MAX, upload_key
from vigil.app import VigilApp, VigilServer
from vigil.notify import Notifier
from vigil.scheduler import Scheduler
from vigil.storage import Storage

SYNC_OK = {"bucket": "test-bucket", "access_key_id": "ak", "access_key_secret": "sk"}


def make_api():
    storage = Storage(":memory:")
    notifier = Notifier(storage)
    scheduler = Scheduler(storage, notifier, threading.Event())
    api = Api(storage, scheduler, notifier, self_port=8686)
    return storage, scheduler, api


class FakeOssClient:
    """内存替身：等价 OssClient 的上传/删除接口，不联网。"""

    def __init__(self):
        self.uploaded = []
        self.deleted = []
        self.signed = []   # (key, expires, params) 审计：断言时效/参数透传

    def resumable_upload(self, path, key, progress=None, store_root=None):
        total = os.path.getsize(path)
        if progress:
            progress(total // 2, total)
            progress(total, total)
        self.uploaded.append((path, key))

    def sign_get_url(self, key, expires=86400, params=None):
        self.signed.append((key, expires, params))
        qs = "".join(f"&{k}={v}" for k, v in (params or {}).items())
        return f"https://bucket.example/{key}?sig=demo{qs}"

    def delete_object(self, key):
        self.deleted.append(key)


class UploadConfigTest(unittest.TestCase):
    def setUp(self):
        self.storage, self.scheduler, self.api = make_api()
        self.addCleanup(self.scheduler.stop)
        self.addCleanup(self.storage.close)

    def test_unconfigured_points_to_sync_settings(self):
        st, d = self.api.handle("GET", "/api/upload/config", {}, {})
        self.assertEqual(st, 200)
        self.assertFalse(d["configured"])
        self.assertIn("云同步", d["reason"])
        with self.assertRaises(ApiError):
            self.api.upload_precheck()

    def test_configured_but_sdk_missing_says_install(self):
        self.storage.set_setting("sync", dict(SYNC_OK))
        with patch("vigil.cloud.sdk_available", return_value=False):
            _, d = self.api.handle("GET", "/api/upload/config", {}, {})
        self.assertFalse(d["configured"])
        self.assertIn("oss2", d["reason"])

    def test_configured_ready(self):
        self.storage.set_setting("sync", dict(SYNC_OK))
        with patch("vigil.cloud.sdk_available", return_value=True):
            _, d = self.api.handle("GET", "/api/upload/config", {}, {})
            self.assertTrue(d["configured"])
            self.api.upload_precheck()   # 不抛即门禁通过
        self.assertEqual(d["bucket"], "test-bucket")
        self.assertEqual(d["max_bytes"], UPLOAD_MAX)


class UploadKeyTest(unittest.TestCase):
    def test_key_layout_and_name_safety(self):
        key = upload_key({"prefix": "daymark", "space_id": "default"},
                         "../../etc/evil<passwd>.txt")
        self.assertTrue(key.startswith("daymark/default/uploads/"))
        self.assertNotIn("..", key)
        base = key.rsplit("/", 1)[-1]
        self.assertIn("evil_passwd_.txt", base)   # 路径段被 basename 摘掉，非法字符已清洗


class UploadFlowTest(unittest.TestCase):
    def setUp(self):
        self.storage, self.scheduler, self.api = make_api()
        self.addCleanup(self.scheduler.stop)
        self.addCleanup(self.storage.close)
        self.storage.set_setting("sync", dict(SYNC_OK))

    def _tmp(self, content=b"hello oss"):
        fd, path = tempfile.mkstemp(suffix=".txt")
        os.write(fd, content)
        os.close(fd)
        self.addCleanup(lambda: os.path.exists(path) and os.remove(path))
        return path

    def _wait_done(self, job_id, timeout=3.0):
        deadline = time.time() + timeout
        last = None
        while time.time() < deadline:
            st, last = self.api.handle(
                "GET", "/api/upload/progress", {"job": [job_id]}, {})
            self.assertEqual(st, 200)
            if last["state"] in ("done", "error", "cancelled"):
                return last
            time.sleep(0.05)
        self.fail(f"上传任务未及时结束：{last}")

    def test_begin_progress_done(self):
        path = self._tmp()
        fake = FakeOssClient()
        with patch("vigil.cloud.sdk_available", return_value=True), \
                patch("vigil.cloud.build_client", return_value=fake):
            st, data = self.api.upload_begin({"name": ["测试 文件.txt"]}, path)
        self.assertEqual(st, 200)
        self.assertIn("/uploads/", data["key"])
        self.assertTrue(data["key"].startswith("daymark/default/uploads/"))
        self.assertIn("测试 文件.txt", data["key"])

        result = self._wait_done(data["job_id"])
        self.assertEqual(result["state"], "done")
        self.assertEqual(result["percent"], 100)
        self.assertIn("https://bucket.example/", result["url"])
        self.assertEqual(result["name"], "测试 文件.txt")
        # 临时文件随任务收尾清理（收尾在 done 落库后的 finally 里，等它一小会）
        deadline = time.time() + 2
        while time.time() < deadline and os.path.exists(path):
            time.sleep(0.02)
        self.assertFalse(os.path.exists(path))
        # 底层确实走了 resumable_upload
        self.assertEqual(len(fake.uploaded), 1)
        self.assertEqual(fake.uploaded[0][1], data["key"])

    def test_missing_temp_file_is_500(self):
        with patch("vigil.cloud.sdk_available", return_value=True), \
                patch("vigil.cloud.build_client", return_value=FakeOssClient()):
            with self.assertRaises(ApiError) as ctx:
                self.api.upload_begin({"name": ["x.txt"]},
                                      os.path.join(tempfile.gettempdir(),
                                                   "vigil-not-exist.tmp"))
        self.assertEqual(ctx.exception.status, 500)

    def test_progress_unknown_job_404(self):
        with self.assertRaises(ApiError) as ctx:
            self.api.handle("GET", "/api/upload/progress", {"job": ["nope"]}, {})
        self.assertEqual(ctx.exception.status, 404)

    def test_cancel_unknown_job_404(self):
        with self.assertRaises(ApiError) as ctx:
            self.api.handle("POST", "/api/upload/cancel", {}, {"job_id": "nope"})
        self.assertEqual(ctx.exception.status, 404)


class UploadLibraryTest(unittest.TestCase):
    """文件库：历史持久化、中断回收、删除（云端 + 本地记录）、跨设备同步。"""

    def setUp(self):
        self.storage, self.scheduler, self.api = make_api()
        self.addCleanup(self.scheduler.stop)
        self.addCleanup(self.storage.close)
        # 僵尸回收有 60s 节流（挂在上传秒级轮询上）：不复位的话，前面用例
        # 刚回收过一次，本用例的回收会被节流跳过
        vigil_api_upload._REAP_LAST = 0.0
        self.storage.set_setting("sync", dict(SYNC_OK))
        # 列表/编辑响应会给 done 行重签下载链接（本地签名）：统一走内存桩，
        # 断言不随真实 oss2 SDK 的签名结果漂移
        self.cloud = FakeOssClient()
        p1 = patch("vigil.cloud.sdk_available", return_value=True)
        p2 = patch("vigil.cloud.build_client", return_value=self.cloud)
        p1.start()
        p2.start()
        self.addCleanup(p1.stop)
        self.addCleanup(p2.stop)

    def _start_one(self, name, desc=""):
        fd, path = tempfile.mkstemp(suffix=".txt")
        os.write(fd, b"payload")
        os.close(fd)
        with patch("vigil.cloud.sdk_available", return_value=True), \
                patch("vigil.cloud.build_client", return_value=FakeOssClient()):
            _, data = self.api.upload_begin(
                {"name": [name], "desc": [desc]} if desc else {"name": [name]}, path)
        deadline = time.time() + 3
        while time.time() < deadline:
            _, row = self.api.handle(
                "GET", "/api/upload/progress", {"job": [data["job_id"]]}, {})
            if row["state"] in ("done", "error", "cancelled"):
                return data["job_id"], row
            time.sleep(0.05)
        self.fail("任务未结束")

    def test_history_survives_next_upload(self):
        """核心诉求：传完一个再传一个，上一条仍在列表里。"""
        id1, _ = self._start_one("第一份.txt")
        id2, _ = self._start_one("第二份.txt")
        _, d = self.api.handle("GET", "/api/uploads", {}, {})
        ids = [f["id"] for f in d["files"]]
        self.assertIn(id1, ids)
        self.assertIn(id2, ids)
        names = {f["name"] for f in d["files"]}
        self.assertIn("第一份.txt", names)
        for f in d["files"]:
            self.assertEqual(f["state"], "done")
            self.assertTrue(f["url"].startswith("https://bucket.example/"))
            self.assertNotIn("tmp", f)   # 内部字段不出后端

    def test_global_search_finds_upload_by_name_and_desc(self):
        """/api/search 聚合文件库：名称、描述都能命中。"""
        self._start_one("季度总结报告.txt", desc="面向全员的季度汇报")
        _, d = self.api.handle("GET", "/api/search", {"q": ["总结"]}, {})
        self.assertEqual([f["name"] for f in d["files"]], ["季度总结报告.txt"])
        self.assertEqual(d["files"][0]["state"], "done")
        _, d = self.api.handle("GET", "/api/search", {"q": ["季度 汇报"]}, {})
        self.assertEqual(len(d["files"]), 1)   # 词间 AND：两词都命中同一行
        _, d = self.api.handle("GET", "/api/search", {"q": ["绝对不存在的词"]}, {})
        self.assertEqual(d["files"], [])

    def test_global_search_empty_query_still_has_files_key(self):
        """/api/search 空查询回齐所有分组，前端按固定键渲染。"""
        _, d = self.api.handle("GET", "/api/search", {"q": [""]}, {})
        self.assertIn("files", d)
        self.assertEqual(d["files"], [])

    def test_reap_marks_interrupted_and_cleans_tmp(self):
        fd, path = tempfile.mkstemp(suffix=".part")
        os.close(fd)
        self.storage.add_upload("abcdef1234567890", "中断.txt", key="k",
                                size=1, tmp=path)
        _, d = self.api.handle("GET", "/api/uploads", {}, {})
        row = d["files"][0]
        self.assertEqual(row["state"], "error")
        self.assertIn("中断", row["error"])
        self.assertFalse(os.path.exists(path))   # 残留临时文件被清掉

    def test_remove_done_deletes_cloud_object_and_row(self):
        uid, row = self._start_one("要删的.txt")
        fake = FakeOssClient()
        with patch("vigil.cloud.sdk_available", return_value=True), \
                patch("vigil.cloud.build_client", return_value=fake):
            st, d = self.api.handle("DELETE", f"/api/uploads/{uid}", {}, {})
        self.assertEqual(st, 200, d)
        self.assertEqual(fake.deleted, [row["key"]])
        self.assertIsNone(self.storage.get_upload(uid))

    def test_remove_error_row_needs_no_cloud(self):
        self.storage.add_upload("abcdef1234567890", "失败.txt")
        self.storage.update_upload("abcdef1234567890", state="error",
                                   error="炸了")
        st, _ = self.api.handle("DELETE", "/api/uploads/abcdef1234567890",
                                {}, {})
        self.assertEqual(st, 200)
        self.assertIsNone(self.storage.get_upload("abcdef1234567890"))

    def test_remove_done_without_config_keeps_row(self):
        uid, _ = self._start_one("在的.txt")
        self.storage.set_setting("sync", {})   # 配置被清：删不掉云端就不撒谎
        with self.assertRaises(ApiError) as ctx:
            self.api.handle("DELETE", f"/api/uploads/{uid}", {}, {})
        self.assertEqual(ctx.exception.status, 400)
        self.assertIsNotNone(self.storage.get_upload(uid))

    def test_remove_unknown_404(self):
        with self.assertRaises(ApiError) as ctx:
            self.api.handle("DELETE", "/api/uploads/abcdef1234567890", {}, {})
        self.assertEqual(ctx.exception.status, 404)

    def test_delete_is_tombstone_hidden_from_queries(self):
        """删除 = 盖墓碑：业务查询（列表/搜索/单条）全部不可见，
        物理行保留——墓碑要参与跨设备同步的删除传播。"""
        uid, _ = self._start_one("墓碑.txt")
        st, _ = self.api.handle("DELETE", f"/api/uploads/{uid}", {}, {})
        self.assertEqual(st, 200)
        self.assertEqual(self.storage.list_uploads(), [])
        self.assertIsNone(self.storage.get_upload(uid))
        _, d = self.api.handle("GET", "/api/search", {"q": ["墓碑"]}, {})
        self.assertEqual(d["files"], [])
        raw = self.storage._fetch_one(
            "SELECT deleted_at FROM uploads WHERE id = ?", (uid,))
        self.assertGreater(raw["deleted_at"], 0)

    def test_list_resigns_fresh_download_url(self):
        """库里的签名链接 24h 过期（同步来的更是别机签的）：列表响应必须
        重签，过期链接不能漏给前端。"""
        uid, row = self._start_one("重签.txt")
        self.storage.update_upload(uid, url="https://expired.example/old?sig=x")
        _, d = self.api.handle("GET", "/api/uploads", {}, {})
        f = next(x for x in d["files"] if x["id"] == uid)
        self.assertEqual(f["url"], f"https://bucket.example/{row['key']}?sig=demo")

    def test_thumb_url_only_for_image_rows(self):
        """缩略图/下载链接：thumb_url 只给图片行且带图片处理参数；
        download_url 所有 done 行都有，签 response-content-disposition
        （文件名百分号编码，点链接即存盘）。"""
        img_id, _ = self._start_one("封面图.png")
        txt_id, _ = self._start_one("说明.txt")
        forced_id, _ = self._start_one("主视觉.jpg")   # type 显式存 img 的行
        _, d = self.api.handle("GET", "/api/uploads", {}, {})
        by_id = {f["id"]: f for f in d["files"]}
        self.assertIn("x-oss-process", by_id[img_id]["thumb_url"])
        self.assertIn("image/resize", by_id[img_id]["thumb_url"])
        self.assertIn("x-oss-process", by_id[forced_id]["thumb_url"])
        self.assertNotIn("thumb_url", by_id[txt_id])
        for uid in (img_id, txt_id, forced_id):
            dl = by_id[uid]["download_url"]
            self.assertIn("response-content-disposition", dl)
            self.assertIn("attachment", dl)
        # 文件名编码进 disposition（中文可见 % 编码），且无裸回车换行（头注入）
        self.assertNotIn("\r", by_id[img_id]["download_url"])
        self.assertNotIn("\n", by_id[img_id]["download_url"])

    def test_upload_done_triggers_auto_push(self):
        """开了自动同步：上传任务到终态后，后端事件触发一次 push
        （put 阶段在服务端跑，页面关了也要能推；触发失败不影响上传）。"""
        self.storage.set_setting("sync", dict(SYNC_OK, auto_sync=True))
        with patch.object(self.scheduler, "submit_sync", return_value=True) as spy:
            uid, _ = self._start_one("自动推送.txt")
            deadline = time.time() + 3
            while time.time() < deadline:
                if any(c.args and c.args[0] == "push" for c in spy.call_args_list):
                    break
                time.sleep(0.02)
            self.assertTrue(
                any(c.args and c.args[0] == "push" for c in spy.call_args_list),
                "上传完成后没有触发自动推送")
        # 行为不依赖开关：没开自动同步就不触发
        self.storage.set_setting("sync", dict(SYNC_OK, auto_sync=False))
        with patch.object(self.scheduler, "submit_sync", return_value=True) as spy:
            self._start_one("手动模式.txt")
            time.sleep(0.2)
            self.assertFalse(spy.called)

    def test_share_link_custom_expiry(self):
        """分享链接：expires 透传给签名客户端，缺省 24h，离谱值钳制。"""
        uid, row = self._start_one("分享.txt")
        st, d = self.api.handle(
            "POST", f"/api/uploads/{uid}/share", {}, {"expires": 3600})
        self.assertEqual(st, 200)
        self.assertTrue(d["url"].startswith("https://bucket.example/"))
        self.assertEqual(d["expires"], 3600)
        self.assertAlmostEqual(d["expire_at"], time.time() * 1000 + 3600 * 1000,
                               delta=5000)
        self.assertEqual(self.cloud.signed[-1], (row["key"], 3600, None))
        # 缺省 24h；离谱值（5 秒）钳到下限 60s
        _, d = self.api.handle("POST", f"/api/uploads/{uid}/share", {}, {})
        self.assertEqual(d["expires"], 86400)
        _, d = self.api.handle("POST", f"/api/uploads/{uid}/share", {},
                               {"expires": 5})
        self.assertEqual(d["expires"], 60)

    def test_share_rejects_non_done_and_unknown(self):
        """只有 done 行能分享；未知 id 404。"""
        self.storage.add_upload("abcdef1234567890", "进行中.txt")
        with self.assertRaises(ApiError) as ctx:
            self.api.handle("POST", "/api/uploads/abcdef1234567890/share", {},
                            {"expires": 3600})
        self.assertEqual(ctx.exception.status, 400)
        with self.assertRaises(ApiError) as ctx:
            self.api.handle("POST", "/api/uploads/zzzzzzzz12345678/share", {}, {})
        self.assertEqual(ctx.exception.status, 404)

    def test_merge_same_ms_tombstone_wins(self):
        """同步合并同毫秒平局墓碑优先：删除不能被同时戳的旧写"复活"。"""
        from vigil.storage.util import now_ms
        t = now_ms()
        self.storage.add_upload("abcdef1234567890", "平局.txt", key="k", size=1)
        self.storage._execute(
            "UPDATE uploads SET state = 'done', progress = 100, tmp = '',"
            " updated_at = ? WHERE id = ?", (t, "abcdef1234567890"))
        # 同戳的非墓碑远端写（别机改名）：平局不覆盖
        n = self.storage.merge_remote_uploads(
            [{"id": "abcdef1234567890", "name": "别机改名.txt", "state": "done",
              "updated_at": t}])
        self.assertEqual(n, 0)
        self.assertEqual(self.storage.get_upload("abcdef1234567890")["name"],
                         "平局.txt")
        # 同戳的墓碑远端写：胜出
        n = self.storage.merge_remote_uploads(
            [{"id": "abcdef1234567890", "name": "平局.txt", "state": "done",
              "updated_at": t, "deleted_at": t}])
        self.assertEqual(n, 1)
        self.assertIsNone(self.storage.get_upload("abcdef1234567890"))

    def test_update_name_and_desc(self):
        uid, _ = self._start_one("原名.txt")
        st, d = self.api.handle(
            "PUT", f"/api/uploads/{uid}", {},
            {"name": "季度报告.txt", "desc": "给管理层的汇总版"})
        self.assertEqual(st, 200)
        self.assertEqual(d["file"]["name"], "季度报告.txt")
        self.assertEqual(d["file"]["desc"], "给管理层的汇总版")
        row = self.storage.get_upload(uid)
        self.assertEqual(row["name"], "季度报告.txt")
        self.assertEqual(row["desc"], "给管理层的汇总版")
        # 只改描述：名字保持
        _, d2 = self.api.handle("PUT", f"/api/uploads/{uid}", {},
                                {"desc": "更新过"})
        self.assertEqual(d2["file"]["name"], "季度报告.txt")
        self.assertEqual(d2["file"]["desc"], "更新过")

    def test_update_validation(self):
        uid, _ = self._start_one("验名.txt")
        cases = [
            ({"name": "   "}, 400),                       # 空名
            ({"desc": "x" * 301}, 400),                   # 描述超长
            ({"name": "x" * 201}, 400),                   # 名字超长
            ({"type": "hack"}, 400),                      # 非法类型
            ({}, 400),                                    # 无字段
        ]
        for body, want in cases:
            with self.assertRaises(ApiError) as ctx:
                self.api.handle("PUT", f"/api/uploads/{uid}", {}, body)
            self.assertEqual(ctx.exception.status, want, body)
        with self.assertRaises(ApiError) as ctx:
            self.api.handle("PUT", "/api/uploads/abcdef1234567890", {},
                            {"name": "x"})
        self.assertEqual(ctx.exception.status, 404)

    def test_update_type(self):
        uid, _ = self._start_one("改类型.png")
        _, d = self.api.handle("PUT", f"/api/uploads/{uid}", {},
                               {"type": "img", "desc": "产品图"})
        self.assertEqual(d["file"]["type"], "img")
        self.assertEqual(d["file"]["desc"], "产品图")
        self.assertEqual(self.storage.get_upload(uid)["type"], "img")

    def test_metadata_set_at_upload_time(self):
        """上传前弹窗带来的 name/desc/type 随任务落库，key 用的是起的名。"""
        fd, path = tempfile.mkstemp(suffix=".bin")
        os.write(fd, b"meta")
        os.close(fd)
        with patch("vigil.cloud.sdk_available", return_value=True), \
                patch("vigil.cloud.build_client", return_value=FakeOssClient()):
            _, data = self.api.upload_begin(
                {"name": ["年度总结.docx"], "desc": ["给管理层的汇总版"],
                 "type": ["doc"]}, path)
        deadline = time.time() + 3
        while time.time() < deadline:
            row = self.storage.get_upload(data["job_id"])
            if row["state"] in ("done", "error", "cancelled"):
                break
            time.sleep(0.05)
        row = self.storage.get_upload(data["job_id"])
        self.assertEqual(row["state"], "done")
        self.assertEqual(row["name"], "年度总结.docx")
        self.assertEqual(row["desc"], "给管理层的汇总版")
        self.assertEqual(row["type"], "doc")
        self.assertIn("年度总结.docx", row["key"])   # 对象名 = 用户起的名
        # 非法类型在 begin 阶段拒绝
        with patch("vigil.cloud.sdk_available", return_value=True), \
                patch("vigil.cloud.build_client", return_value=FakeOssClient()):
            with self.assertRaises(ApiError) as ctx:
                self.api.upload_begin({"name": ["x.txt"], "type": ["bad"]}, path)
        self.assertEqual(ctx.exception.status, 400)


class UploadStreamHttpTest(unittest.TestCase):
    """真实 HTTP：app.py 的 /api/upload/file 前置分支接线与两阶段全链路。"""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="vigil-upload-")
        cls.storage = Storage(os.path.join(cls.tmp, "t.db"))
        cls.notifier = Notifier(cls.storage)
        cls.scheduler = Scheduler(cls.storage, cls.notifier, threading.Event())
        cls.app = VigilApp(cls.storage, cls.scheduler, cls.notifier, self_port=0)
        cls.server = VigilServer(("127.0.0.1", 0), cls.app)
        cls.port = cls.server.server_address[1]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.scheduler.stop()
        cls.storage.close()

    def _post_file(self, name, content, timeout=10):
        from urllib.parse import quote
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=timeout)
        try:
            conn.request("POST", f"/api/upload/file?name={quote(name)}",
                         body=content,
                         headers={"Content-Length": str(len(content)),
                                  "Content-Type": "application/octet-stream"})
            resp = conn.getresponse()
            return resp.status, json.loads(resp.read().decode("utf-8") or "{}")
        finally:
            conn.close()

    def _poll(self, job_id, timeout=5.0):
        deadline = time.time() + timeout
        while time.time() < deadline:
            conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
            try:
                conn.request("GET", f"/api/upload/progress?job={job_id}")
                resp = conn.getresponse()
                data = json.loads(resp.read().decode("utf-8"))
            finally:
                conn.close()
            if data.get("state") not in ("uploading",):
                return data
            time.sleep(0.05)
        self.fail("HTTP 上传任务超时")

    def test_gate_rejects_before_config(self):
        self.storage.set_setting("sync", {})
        status, data = self._post_file("a.txt", b"x" * 16)
        self.assertEqual(status, 400)
        self.assertIn("云同步", data.get("error", ""))

    def test_full_flow_small_file(self):
        self.storage.set_setting("sync", dict(SYNC_OK))
        fake = FakeOssClient()
        with patch("vigil.cloud.sdk_available", return_value=True), \
                patch("vigil.cloud.build_client", return_value=fake):
            status, data = self._post_file(
                "报告.txt", "内容 with spaces".encode("utf-8"))
            self.assertEqual(status, 200, data)
            self.assertIn("job_id", data)
            result = self._poll(data["job_id"])
        self.assertEqual(result["state"], "done", result)
        self.assertEqual(result["percent"], 100)
        self.assertTrue(result["url"].startswith("https://bucket.example/"))
        self.assertEqual(len(fake.uploaded), 1)


if __name__ == "__main__":
    unittest.main()
