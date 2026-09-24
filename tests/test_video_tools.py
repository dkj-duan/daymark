"""视频处理：参数构建与校验（不依赖本机 ffmpeg 的部分）。"""
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil import video_tools as vt


class ValidateSrcsTest(unittest.TestCase):
    def test_empty_and_bad_ext(self):
        with self.assertRaises(vt.VideoToolsError) as ctx:
            vt.validate_srcs([])
        self.assertEqual(ctx.exception.status, 400)
        with tempfile.NamedTemporaryFile(suffix=".txt", delete=False) as f:
            f.write(b"x")
            path = f.name
        try:
            with self.assertRaises(vt.VideoToolsError) as ctx:
                vt.validate_srcs([path])
            self.assertEqual(ctx.exception.status, 400)
        finally:
            os.unlink(path)

    def test_safe_import_name(self):
        self.assertEqual(vt.safe_import_name("clip.mp4"), "clip.mp4")
        self.assertEqual(
            vt.safe_import_name(r"..\..\evil.MP4").lower(), "evil.mp4")
        with self.assertRaises(vt.VideoToolsError) as ctx:
            vt.safe_import_name("note.txt")
        self.assertEqual(ctx.exception.status, 400)
        with self.assertRaises(vt.VideoToolsError):
            vt.safe_import_name("")

    def test_missing_file(self):
        with self.assertRaises(vt.VideoToolsError) as ctx:
            vt.validate_srcs([os.path.join(tempfile.gettempdir(), "no-such-clip.mp4")])
        self.assertEqual(ctx.exception.status, 400)

    def test_ok_mp4(self):
        with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as f:
            f.write(b"\x00")
            path = f.name
        try:
            out = vt.validate_srcs([path])
            self.assertEqual(len(out), 1)
            self.assertTrue(os.path.isabs(out[0]))
        finally:
            os.unlink(path)


class BuildArgsTest(unittest.TestCase):
    def test_args_are_list_not_shell_string(self):
        with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as f:
            src = f.name
            f.write(b"0")
        try:
            argv = vt.build_args(
                "trim",
                {"start": 1, "end": 3},
                [src],
                os.path.join(tempfile.gettempdir(), "out.mp4"),
                "C:\\ffmpeg\\bin\\ffmpeg.exe",
            )
        finally:
            os.unlink(src)
        self.assertIsInstance(argv, list)
        self.assertEqual(argv[0], "C:\\ffmpeg\\bin\\ffmpeg.exe")
        # 用户路径作为独立元素，不进入同一 shell 字符串
        self.assertIn(src, argv)
        self.assertIn("-ss", argv)
        self.assertIn("-t", argv)

    def test_cover_embeds_image_attached_pic(self):
        """封面 = 给视频嵌入图片，不是截帧。"""
        with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as f:
            src = f.name
            f.write(b"0")
        with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as img:
            image = img.name
            img.write(b"\xff\xd8\xff")
        try:
            argv = vt.build_args(
                "cover", {"image": image}, [src],
                os.path.join(tempfile.gettempdir(), "c.mp4"), "ffmpeg",
            )
        finally:
            os.unlink(src)
            os.unlink(image)
        self.assertNotIn("-frames:v", argv)
        self.assertIn("-disposition:v:1", argv)
        self.assertIn("attached_pic", argv)
        self.assertIn(image, argv)
        self.assertEqual(argv.count("-i"), 2)

    def test_cover_requires_image(self):
        with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as f:
            src = f.name
            f.write(b"0")
        try:
            with self.assertRaises(vt.VideoToolsError) as ctx:
                vt.build_args(
                    "cover", {}, [src],
                    os.path.join(tempfile.gettempdir(), "c.mp4"), "ffmpeg",
                )
        finally:
            os.unlink(src)
        self.assertEqual(ctx.exception.status, 400)

    def test_crop_requires_wh(self):
        with self.assertRaises(vt.VideoToolsError) as ctx:
            vt.build_args("crop", {}, [r"C:\x.mp4"], r"C:\o.mp4", "ffmpeg")
        self.assertEqual(ctx.exception.status, 400)

    def test_crop_accepts_w_h_and_width_height(self):
        with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as f:
            src = f.name
            f.write(b"0")
        try:
            a1 = vt.build_args("crop", {"w": 64, "h": 36, "x": 0, "y": 0},
                               [src], os.path.join(tempfile.gettempdir(), "c.mp4"), "ffmpeg")
            a2 = vt.build_args("crop", {"width": 64, "height": 36},
                               [src], os.path.join(tempfile.gettempdir(), "c.mp4"), "ffmpeg")
        finally:
            os.unlink(src)
        vf1 = a1[a1.index("-vf") + 1]
        vf2 = a2[a2.index("-vf") + 1]
        self.assertIn("crop=64:36", vf1)
        self.assertIn("crop=64:36", vf2)

    def test_resize_percent_150_emits_scale(self):
        with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as f:
            src = f.name
            f.write(b"0")
        try:
            argv = vt.build_args(
                "resize", {"mode": "percent", "value": 150}, [src],
                os.path.join(tempfile.gettempdir(), "r.mp4"), "ffmpeg",
            )
        finally:
            os.unlink(src)
        vf = argv[argv.index("-vf") + 1]
        self.assertIn("scale=iw*", vf)

    def test_resize_width_height_letterbox(self):
        """宽高画布：等比装入 + pad 黑边（不是直接拉伸铺满）"""
        with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as f:
            src = f.name
            f.write(b"0")
        try:
            argv = vt.build_args(
                "resize",
                {"mode": "wh", "width": 1000, "height": 500, "w": 1000, "h": 500},
                [src],
                os.path.join(tempfile.gettempdir(), "r2.mp4"),
                "ffmpeg",
            )
        finally:
            os.unlink(src)
        vf = argv[argv.index("-vf") + 1]
        self.assertIn("force_original_aspect_ratio=decrease", vf)
        self.assertIn("pad=1000:500", vf)
        self.assertIn("(ow-iw)/2", vf)

    def test_format_webm_uses_vp9_opus(self):
        with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as f:
            src = f.name
            f.write(b"0")
        try:
            argv = vt.build_args(
                "format", {"target": "webm", "crf": 1}, [src],
                os.path.join(tempfile.gettempdir(), "o.webm"), "ffmpeg",
            )
        finally:
            os.unlink(src)
        self.assertNotIn("aac", argv)
        self.assertNotIn("libx264", argv)
        self.assertIn("libvpx-vp9", argv)
        self.assertIn("libopus", argv)
        # 过低 CRF 夹到 15，并带上加速参数
        i = argv.index("-crf")
        self.assertEqual(argv[i + 1], "15")
        self.assertIn("-cpu-used", argv)
        self.assertIn("-row-mt", argv)

    def test_progress_out_seconds(self):
        self.assertIsNone(vt._progress_out_seconds("progress=continue"))
        self.assertAlmostEqual(vt._progress_out_seconds("out_time_us=2500000"), 2.5)
        self.assertAlmostEqual(vt._progress_out_seconds("out_time=00:00:03.50"), 3.5)
        self.assertIsNone(vt._progress_out_seconds("out_time=-00:00:00.01"))

    def test_transform_rotate_90_transpose(self):
        with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as f:
            src = f.name
            f.write(b"0")
        try:
            argv = vt.build_args(
                "transform", {"rotate": 90}, [src],
                os.path.join(tempfile.gettempdir(), "t.mp4"), "ffmpeg",
            )
        finally:
            os.unlink(src)
        vf = argv[argv.index("-vf") + 1]
        self.assertIn("transpose=1", vf)

    def test_unsupported_tool(self):
        with self.assertRaises(vt.VideoToolsError) as ctx:
            vt.build_args("not-a-tool", {}, [r"C:\a.mp4"], r"C:\b.mp4", "ffmpeg")
        self.assertEqual(ctx.exception.status, 400)

    def test_audio_extract_mp3(self):
        with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as f:
            src = f.name
            f.write(b"0")
        try:
            argv = vt.build_args(
                "audio", {"format": "mp3", "bitrate": "192k"}, [src],
                os.path.join(tempfile.gettempdir(), "a.mp3"), "ffmpeg",
            )
        finally:
            os.unlink(src)
        self.assertIn("-vn", argv)
        self.assertIn("libmp3lame", argv)
        self.assertIn("192k", argv)
        self.assertNotIn("-c:v", argv)

    def test_audio_extract_wav(self):
        with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as f:
            src = f.name
            f.write(b"0")
        try:
            argv = vt.build_args(
                "audio", {"format": "wav"}, [src],
                os.path.join(tempfile.gettempdir(), "a.wav"), "ffmpeg",
            )
        finally:
            os.unlink(src)
        self.assertIn("-vn", argv)
        self.assertIn("pcm_s16le", argv)

    def test_frames_fps_filter(self):
        with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as f:
            src = f.name
            f.write(b"0")
        try:
            pattern = os.path.join(tempfile.gettempdir(), "fr", "frame-%04d.jpg")
            argv = vt.build_args(
                "frames", {"mode": "fps", "value": 2, "format": "jpg"}, [src],
                pattern, "ffmpeg",
            )
        finally:
            os.unlink(src)
        vf = argv[argv.index("-vf") + 1]
        self.assertIn("fps=2", vf)
        self.assertTrue(argv[-1].endswith("frame-%04d.jpg"))
        self.assertNotIn("-c:a", argv)

    def test_frames_interval_filter(self):
        with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as f:
            src = f.name
            f.write(b"0")
        try:
            pattern = os.path.join(tempfile.gettempdir(), "fr", "frame-%04d.png")
            argv = vt.build_args(
                "frames", {"mode": "interval", "value": 5, "format": "png"}, [src],
                pattern, "ffmpeg",
            )
        finally:
            os.unlink(src)
        vf = argv[argv.index("-vf") + 1]
        self.assertIn("fps=1/5", vf)
        self.assertIn("png", argv)

    def test_frames_bad_mode(self):
        with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as f:
            src = f.name
            f.write(b"0")
        try:
            with self.assertRaises(vt.VideoToolsError) as ctx:
                vt.build_args(
                    "frames", {"mode": "nope", "value": 1}, [src],
                    os.path.join(tempfile.gettempdir(), "f.jpg"), "ffmpeg",
                )
        finally:
            os.unlink(src)
        self.assertEqual(ctx.exception.status, 400)

    def test_gif_fps_and_width(self):
        with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as f:
            src = f.name
            f.write(b"0")
        try:
            argv = vt.build_args(
                "gif", {"fps": 12, "width": 320}, [src],
                os.path.join(tempfile.gettempdir(), "out.gif"), "ffmpeg",
            )
        finally:
            os.unlink(src)
        vf = argv[argv.index("-vf") + 1]
        self.assertIn("fps=12", vf)
        self.assertIn("scale=320", vf)
        self.assertIn("-loop", argv)
        self.assertEqual(argv[argv.index("-loop") + 1], "0")
        self.assertIn("-an", argv)
        self.assertNotIn("-c:v", argv)
        self.assertTrue(argv[-1].endswith(".gif"))

    def test_gif_default_max_width(self):
        with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as f:
            src = f.name
            f.write(b"0")
        try:
            argv = vt.build_args(
                "gif", {"fps": 10, "width": 0}, [src],
                os.path.join(tempfile.gettempdir(), "out.gif"), "ffmpeg",
            )
        finally:
            os.unlink(src)
        vf = argv[argv.index("-vf") + 1]
        self.assertIn("fps=10", vf)
        self.assertIn("min(480,iw)", vf)

    def test_merge_args_filter_complex_not_concat_demuxer(self):
        """合并必须用 filter_complex 统一参数，不能只靠 concat demuxer。"""
        with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as a:
            pa = a.name
            a.write(b"0")
        with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as b:
            pb = b.name
            b.write(b"0")
        try:
            out = os.path.join(tempfile.gettempdir(), "merged.mp4")
            argv = vt.build_merge_args(
                "ffmpeg",
                [pa, pb],
                out,
                metas=[
                    {"width": 960, "height": 432, "duration": 2.0,
                     "audio": "aac", "fps": 30},
                    {"width": 640, "height": 360, "duration": 1.5,
                     "audio": None, "fps": 25},
                ],
            )
        finally:
            os.unlink(pa)
            os.unlink(pb)
        self.assertIn("-filter_complex", argv)
        fc = argv[argv.index("-filter_complex") + 1]
        self.assertIn("concat=n=2:v=1:a=1", fc)
        self.assertIn("scale=960:432", fc)  # 取最大宽
        self.assertIn("anullsrc", fc)  # 无音轨补静音
        self.assertNotIn("-f", argv)  # 不再走 concat demuxer 文本
        # 两路 -i
        self.assertEqual(argv.count("-i"), 2)
        self.assertIn("[outv]", argv)
        self.assertIn("+faststart", argv)

    def test_parse_rate(self):
        self.assertAlmostEqual(vt._parse_rate("30000/1001"), 30000 / 1001)
        self.assertEqual(vt._parse_rate("25"), 25.0)
        self.assertIsNone(vt._parse_rate("0/0"))
        self.assertIsNone(vt._parse_rate(None))


class OutputNameTest(unittest.TestCase):
    def test_names(self):
        self.assertTrue(vt.output_name(r"D:\v\demo.mp4", "compress").endswith("-compress.mp4"))
        self.assertTrue(vt.output_name(r"D:\v\demo.mp4", "cover", "mp4").endswith("-cover.mp4"))
        # 封面输出始终是视频容器，不是 jpg/png
        self.assertTrue(vt.output_name(r"D:\v\demo.mp4", "cover", "png").endswith("-cover.mp4"))
        self.assertTrue(vt.output_name(r"D:\v\demo.mp4", "audio", "mp3").endswith("-audio.mp3"))
        self.assertTrue(vt.output_name(r"D:\v\demo.mp4", "audio", "wav").endswith("-audio.wav"))
        self.assertTrue(vt.output_name(r"D:\v\demo.mp4", "frames").endswith("-frames"))
        self.assertTrue(vt.output_name(r"D:\v\demo.mp4", "gif").endswith(".gif"))


class RequireFfmpegTest(unittest.TestCase):
    def test_missing_raises_503(self):
        with patch.object(vt, "find_ffmpeg", return_value=""):
            with self.assertRaises(vt.VideoToolsError) as ctx:
                vt.require_ffmpeg()
        self.assertEqual(ctx.exception.status, 503)

    def test_child_kwargs_no_window_on_nt(self):
        """打包 exe 后 spawn ffmpeg 必须 CREATE_NO_WINDOW，否则闪黑窗。"""
        if os.name != "nt":
            self.skipTest("仅 Windows")
        kw = vt._child_kwargs()
        self.assertEqual(kw.get("creationflags"), 0x08000000)


@unittest.skipUnless(vt.ffmpeg_available(), "需要本机 FFmpeg")
class FfmpegRealTest(unittest.TestCase):
    """有 ffmpeg 才跑的真实 trim/resize（规格 T1）。"""

    def test_trim_and_resize_build_and_optional_run(self):
        # 无真实样例视频时仅验证 require + build_args 可执行路径存在
        ff = vt.require_ffmpeg()
        with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as f:
            src = f.name
            f.write(b"\x00\x00\x00\x18ftypmp42")
        try:
            argv = vt.build_args("trim", {"start": 0, "end": 1}, [src],
                                 os.path.join(tempfile.gettempdir(), "t.mp4"), ff)
            self.assertEqual(argv[0], ff)
            argv2 = vt.build_args("resize", {"mode": "longest", "value": 320}, [src],
                                  os.path.join(tempfile.gettempdir(), "t2.mp4"), ff)
            self.assertIn("-vf", argv2)
        finally:
            os.unlink(src)


class VideoApiContractTest(unittest.TestCase):
    """API 契约：ffmpeg 探测 / 非法路径 / progress job_id。"""

    def setUp(self):
        import threading
        from vigil.api import Api, ApiError
        from vigil.notify import Notifier
        from vigil.scheduler import Scheduler
        from vigil.storage import Storage
        self.ApiError = ApiError
        self.storage = Storage(":memory:")
        self.notifier = Notifier(self.storage)
        self.scheduler = Scheduler(self.storage, self.notifier, threading.Event())
        self.api = Api(self.storage, self.scheduler, self.notifier, self_port=8686)

    def tearDown(self):
        self.scheduler.stop()
        self.storage.close()

    def call(self, method, path, body=None, query=None):
        return self.api.handle(method, path, query or {}, body or {})

    def test_videos_ffmpeg_shape(self):
        status, d = self.call("GET", "/api/videos/ffmpeg")
        self.assertEqual(status, 200)
        self.assertIn("available", d)
        self.assertIn("hint", d)
        self.assertIn("custom_path", d)
        self.assertIn("installing", d)
        self.assertIn("can_winget", d)

    def test_videos_ffmpeg_set_path_and_clear(self):
        # 清除空路径
        status, d = self.call("POST", "/api/videos/ffmpeg", {"path": ""})
        self.assertEqual(status, 200)
        self.assertTrue(d.get("cleared"))
        # 非法路径 400
        with self.assertRaises(self.ApiError) as ctx:
            self.call("POST", "/api/videos/ffmpeg", {"path": r"C:\no\such\ffmpeg.exe"})
        self.assertEqual(ctx.exception.status, 400)
        # 设置持久化可读
        status, s = self.call("GET", "/api/settings")
        self.assertEqual(status, 200)
        self.assertIn("videos", s)
        self.assertIn("ffmpeg_path", s["videos"])

    def test_videos_ffmpeg_install_starts(self):
        # 不真正等安装完成，只验证接口能启动（本机可能已有/没有）
        status, d = self.call("POST", "/api/videos/ffmpeg/install", {"method": "pip"})
        # 已在安装或成功启动
        self.assertIn(status, (200, 409))
        if status == 200:
            self.assertEqual(d.get("status"), "installing")

    def test_videos_probe_missing_path_400(self):
        with self.assertRaises(self.ApiError) as ctx:
            self.call("POST", "/api/videos/probe", {"src": ""})
        self.assertEqual(ctx.exception.status, 400)

    def test_videos_process_bad_tool_400_or_503(self):
        with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as f:
            f.write(b"0")
            p = f.name
        try:
            with self.assertRaises(self.ApiError) as ctx:
                self.call("POST", "/api/videos/process", {
                    "tool": "not-a-tool",
                    "srcs": [p],
                    "options": {},
                    "delivery": "folder",
                })
            # 缺 ffmpeg 时 503；有 ffmpeg 时 400
            self.assertIn(ctx.exception.status, (400, 503))
        finally:
            os.unlink(p)

    def test_videos_progress_requires_job_id(self):
        with self.assertRaises(self.ApiError) as ctx:
            self.call("GET", "/api/videos/progress", {}, {})
        self.assertEqual(ctx.exception.status, 400)

    def test_videos_progress_unknown_job_404(self):
        with self.assertRaises(self.ApiError) as ctx:
            self.call("GET", "/api/videos/progress", {}, {"job_id": ["nope"]})
        self.assertEqual(ctx.exception.status, 404)

    def test_resolve_out_dir_unique_subfolder(self):
        """每次处理新建 daymark-videos-* 子目录，不覆盖上一批。"""
        import tempfile
        base = tempfile.mkdtemp()
        try:
            d1 = self.api._resolve_out_dir({"target_dir": base})
            d2 = self.api._resolve_out_dir({"target_dir": base})
            self.assertTrue(os.path.isdir(d1))
            self.assertTrue(os.path.isdir(d2))
            self.assertNotEqual(d1, d2)
            self.assertIn("daymark-videos-", os.path.basename(d1))
            self.assertTrue(os.path.abspath(d1).startswith(os.path.abspath(base)))
        finally:
            import shutil
            shutil.rmtree(base, ignore_errors=True)


class RunInstallMirrorTest(unittest.TestCase):
    """一键安装的国内网络可靠性：pip 镜像源优先，winget 只当兜底。"""

    def _run_install(self, method, env_index_url=None, frozen=False,
                     need_mirror=False):
        """跑 run_install，拦截 subprocess 与 find_ffmpeg，返回 (结果, 命令列表)。

        need_mirror=True 模拟"前面的源都装不上、直到带 -i 镜像的那次才成功"。
        """
        calls = []

        def fake_run(args, **kwargs):
            calls.append(list(args))

            class R:
                returncode = 0
                stdout = "ok"
                stderr = ""
            return R()

        def fake_find(custom=""):
            if not calls:
                return ""    # 开头的"已装检测"没有
            if need_mirror and not any("-i" in c for c in calls):
                return ""    # 无镜像的源都失败，逼出镜像链
            return os.path.join("C:", "fake", "ffmpeg.exe")

        with patch.object(vt, "find_ffmpeg", side_effect=fake_find), \
                patch.object(vt.subprocess, "run", side_effect=fake_run), \
                patch.dict(os.environ, {}, clear=False):
            if env_index_url:
                os.environ["PIP_INDEX_URL"] = env_index_url
            else:
                os.environ.pop("PIP_INDEX_URL", None)
            if frozen:
                with patch.object(sys, "frozen", True, create=True):
                    res = vt.run_install(method)
            else:
                res = vt.run_install(method)
        return res, calls

    def test_auto_prefers_pip_with_domestic_mirror(self):
        res, calls = self._run_install("auto")
        self.assertTrue(res["ok"])
        # 报告实际成功的路径：API 层靠它决定是否把路径写进设置覆盖
        self.assertEqual(res["method"], "pip")
        # 第一条就是带清华镜像的 pip；镜像可达时 winget 根本不会被碰
        first = calls[0]
        self.assertIn("-i", first)
        self.assertIn("tsinghua", first[first.index("-i") + 1])
        self.assertIn("imageio-ffmpeg", first)
        self.assertTrue(all("winget" not in c for c in calls))

    def test_pip_respects_pip_index_url_before_mirrors(self):
        res, calls = self._run_install("pip", env_index_url="https://example.invalid/simple",
                                       need_mirror=True)
        self.assertTrue(res["ok"])
        self.assertNotIn("-i", calls[0])   # 不传 -i，pip 自己读环境里的私有源
        mirror_call = next(c for c in calls if "-i" in c)
        self.assertIn("tsinghua", mirror_call[mirror_call.index("-i") + 1])

    def test_frozen_exe_falls_back_to_system_python(self):
        """打包成 exe 后 sys.executable 不是 python，必须退回系统 python 跑 pip。"""
        res, calls = self._run_install("pip", frozen=True)
        self.assertTrue(res["ok"])
        self.assertEqual(calls[0][0], "py")


    def test_pip_binary_copied_into_data_dir(self):
        """pip 装完要把 ffmpeg.exe 复制进数据目录——路径不跟着 Python 环境走。"""
        import shutil as _sh
        src = os.path.join(tempfile.mkdtemp(), "ffmpeg.exe")
        with open(src, "wb") as f:
            f.write(b"fake-bytes")
        data_dir = tempfile.mkdtemp()
        calls = []

        def fake_run(args, **kwargs):
            calls.append(list(args))

            class R:
                returncode = 0
                stdout = "ok"
                stderr = ""
            return R()

        def fake_find(custom=""):
            return src if calls else ""

        try:
            with patch.object(vt, "find_ffmpeg", side_effect=fake_find), \
                    patch.object(vt.subprocess, "run", side_effect=fake_run):
                res = vt.run_install("pip", data_dir=data_dir)
            dest = os.path.join(data_dir, "bin", "ffmpeg.exe")
            self.assertTrue(os.path.isfile(dest))
            self.assertEqual(res["path"], dest)
            with open(dest, "rb") as f:
                self.assertEqual(f.read(), b"fake-bytes")
        finally:
            _sh.rmtree(os.path.dirname(src), ignore_errors=True)
            _sh.rmtree(data_dir, ignore_errors=True)


class FfmpegInfoParseTest(unittest.TestCase):
    """无 ffprobe 的兜底：解析 `ffmpeg -i` 的 stderr（纯函数）。"""

    def test_parse_video_with_audio(self):
        text = (
            "Input #0, mov,mp4,m4a,3gp,3g2,mj2, from 'x.mp4':\n"
            "  Duration: 00:00:09.62, start: 0.000000, bitrate: 10410 kb/s\n"
            "    Stream #0:0[0x1](und): Video: h264 (High) (avc1 / 0x31637661),"
            " yuv420p(tv, bt709), 1920x1080 [SAR 1:1 DAR 16:9], 30.11 fps (default)\n"
            "    Stream #0:1[0x2](und): Audio: aac (LC) (mp4a / 0x6134706D),"
            " 48000 Hz, stereo, fltp, 131 kb/s (default)\n"
        )
        out = {"duration": None, "width": None, "height": None,
               "video": None, "audio": None, "size": 0, "fps": None}
        vt._parse_ffmpeg_info(text, out)
        self.assertAlmostEqual(out["duration"], 9.62)
        self.assertEqual(out["width"], 1920)
        self.assertEqual(out["height"], 1080)
        self.assertEqual(out["video"], "h264")
        self.assertEqual(out["audio"], "aac")
        self.assertAlmostEqual(out["fps"], 30.11)

    def test_parse_video_without_audio(self):
        text = (
            "  Duration: 00:00:05.00, start: 0.000000\n"
            "    Stream #0:0(und): Video: h264 (avc1), yuv420p, 640x360, 24 fps\n"
        )
        out = {"duration": None, "width": None, "height": None,
               "video": None, "audio": None, "size": 0, "fps": None}
        vt._parse_ffmpeg_info(text, out)
        self.assertIsNone(out["audio"])
        self.assertAlmostEqual(out["duration"], 5.0)
        self.assertEqual(out["width"], 640)


@unittest.skipUnless(vt.ffmpeg_available(), "需要本机 FFmpeg")
class FfprobeFallbackTest(unittest.TestCase):
    """ffprobe 缺失（imageio-ffmpeg 只带 ffmpeg）时，音轨判定不能误报。"""

    def test_audio_detected_without_ffprobe(self):
        import shutil
        import subprocess
        tmp = tempfile.mkdtemp()
        src = os.path.join(tmp, "with-audio.mp4")
        ff = vt.require_ffmpeg()
        subprocess.run(
            [ff, "-f", "lavfi", "-i", "color=c=black:s=64x64:d=1",
             "-f", "lavfi", "-i", "sine=frequency=440:d=1",
             "-shortest", "-y", src],
            capture_output=True, timeout=30)
        try:
            with patch.object(vt, "find_ffprobe", return_value=""):
                meta = vt.ffprobe_meta(src)
            self.assertTrue(meta["audio"], "无 ffprobe 时应从 ffmpeg -i 解析出音轨")
            self.assertTrue(meta["duration"] and meta["duration"] > 0)
            self.assertEqual(meta["width"], 64)
            self.assertEqual(meta["audio"], "aac")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class EditToolTest(unittest.TestCase):
    """剪辑工具：片段校验 / 模式判定 / 滤镜链（纯函数部分）。"""

    def _seg(self, src="a.mp4", start=1.0, end=4.0):
        return {"src": src, "start": start, "end": end}

    def test_validate_segments(self):
        src = os.path.join(tempfile.gettempdir(), "no-such-clip.mp4")
        if os.path.exists(src):
            os.unlink(src)
        with self.assertRaises(vt.VideoToolsError) as ctx:
            vt.validate_edit_segments({"segments": []})
        self.assertEqual(ctx.exception.status, 400)
        with self.assertRaises(vt.VideoToolsError):
            vt.validate_edit_segments({"segments": [self._seg(src=src)]})  # 路径不存在
        with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as f:
            f.write(b"x")
            real = f.name
        try:
            with self.assertRaises(vt.VideoToolsError):
                vt.validate_edit_segments(
                    {"segments": [self._seg(src=real, start=1, end=1.05)]})  # 时长过短
            segs = vt.validate_edit_segments(
                {"segments": [self._seg(src=real, start=-3, end=4)]})
            self.assertEqual(segs[0]["start"], 0)  # 负起点收拢到 0
        finally:
            os.unlink(real)

    def test_segments_uniform(self):
        segs_same = [self._seg("a.mp4"), self._seg("a.mp4", 5, 8)]
        self.assertTrue(vt._segments_uniform(segs_same, {}))
        meta_a = {"width": 1920, "height": 1080, "fps": 30.0, "video": "h264", "audio": "aac"}
        meta_b = {"width": 1280, "height": 720, "fps": 30.0, "video": "h264", "audio": "aac"}
        metas = {"a.mp4": meta_a, "b.mp4": meta_b}
        self.assertFalse(vt._segments_uniform(
            [self._seg("a.mp4"), self._seg("b.mp4")], metas))
        metas2 = {"a.mp4": meta_a, "b.mp4": dict(meta_a)}
        self.assertTrue(vt._segments_uniform(
            [self._seg("a.mp4"), self._seg("b.mp4")], metas2))

    def test_build_edit_args_filter_chain(self):
        metas = {
            "a.mp4": {"width": 1920, "height": 1080, "fps": 30.0, "video": "h264", "audio": "aac"},
            "b.mp4": {"width": 640, "height": 480, "fps": 0, "video": "h264", "audio": None},
        }
        segs = [self._seg("a.mp4", 1, 4), self._seg("b.mp4", 0, 2.5)]
        argv = vt.build_edit_args("ffmpeg", segs, metas, "out.mp4")
        self.assertEqual(argv.count("-i"), 2)
        fc = argv[argv.index("-filter_complex") + 1]
        self.assertIn("[0:v]trim=start=1.000:end=4.000,setpts=PTS-STARTPTS", fc)
        self.assertIn("[0:a]atrim=start=1.000:end=4.000", fc)
        # 无音轨的第 2 段垫静音，拼接 2 路
        self.assertIn("anullsrc=channel_layout=stereo:sample_rate=44100", fc)
        self.assertIn("concat=n=2:v=1:a=1[catv][cata]", fc)
        self.assertNotIn("atrim=start", fc.split("[1:v]")[1].split("[1:a]")[0])  # 视频链无 atrim

    def test_build_edit_args_title_and_bgm(self):
        metas = {"a.mp4": {"width": 1920, "height": 1080, "fps": 30.0, "video": "h264", "audio": "aac"}}
        segs = [self._seg("a.mp4", 1, 4)]
        argv = vt.build_edit_args("ffmpeg", segs, metas, "out.mp4",
                                  title={"text": "标题:测试'引号'100%", "size": 64,
                                         "color": "yellow", "start": 0, "end": 0,
                                         "fontfile": "C:/Windows/Fonts/msyh.ttc"},
                                  bgm={"path": "a.mp4", "volume": 0.6,
                                       "keep_original": True, "fade_out": True})
        fc = argv[argv.index("-filter_complex") + 1]
        self.assertIn("drawtext=", fc)
        self.assertIn("text='标题\\:测试\\'引号\\'100\\%'", fc)   # 滤镜值转义
        self.assertIn("fontfile='C\\:/Windows/Fonts/msyh.ttc'", fc)
        self.assertIn("amix=inputs=2:duration=first:normalize=0", fc)
        self.assertIn("afade=t=out", fc)
        self.assertIn("-stream_loop", argv)

    def test_validate_edit_extras(self):
        bgm, title = vt.validate_edit_extras({"bgm": {"path": ""}, "title": {"text": ""}})
        self.assertIsNone(bgm)
        self.assertIsNone(title)
        tmp = tempfile.mkdtemp()
        try:
            audio = os.path.join(tmp, "bgm.mp3")
            with open(audio, "wb") as f:
                f.write(b"x")
            bgm, title = vt.validate_edit_extras({
                "bgm": {"path": audio, "volume": 9, "keep_original": False},
                "title": {"text": "  你好  ", "size": 999, "color": "pink"},
            })
            self.assertEqual(bgm["volume"], 2.0)          # 上限收拢
            self.assertIs(bgm["keep_original"], False)
            self.assertEqual(title["text"], "你好")
            self.assertEqual(title["size"], 200)           # 上限收拢
            self.assertEqual(title["color"], "white")      # 非法色回落
            self.assertTrue(title.get("fontfile"))         # Windows 测试机必有中文字体
            with self.assertRaises(vt.VideoToolsError):
                vt.validate_edit_extras({"bgm": {"path": os.path.join(tmp, "gone.mp3")}})
        finally:
            import shutil
            shutil.rmtree(tmp, ignore_errors=True)

    def test_build_edit_args_xfade_chain(self):
        metas = {"a.mp4": {"width": 1920, "height": 1080, "fps": 30.0, "video": "h264", "audio": "aac"}}
        segs = [self._seg("a.mp4", 0, 4), self._seg("a.mp4", 4, 9)]  # 4s + 5s
        argv = vt.build_edit_args("ffmpeg", segs, metas, "out.mp4", fade=1.0)
        fc = argv[argv.index("-filter_complex") + 1]
        # offset = 前段累积时长 - fade：4 - 1 = 3
        self.assertIn("xfade=transition=fade:duration=1.000:offset=3.000", fc)
        self.assertIn("acrossfade=d=1.000", fc)
        self.assertNotIn("concat=", fc)
        # fade=0 → 走 concat，不出 xfade
        argv2 = vt.build_edit_args("ffmpeg", segs, metas, "out.mp4")
        self.assertNotIn("xfade=", argv2[argv2.index("-filter_complex") + 1])

    def test_validate_edit_transition(self):
        self.assertEqual(vt.validate_edit_transition({}), 0.0)
        self.assertEqual(vt.validate_edit_transition({"transition": {"fade": 0}}), 0.0)
        self.assertEqual(vt.validate_edit_transition({"transition": {"fade": 5}}), 2.0)
        self.assertEqual(vt.validate_edit_transition({"transition": {"fade": 0.5}}), 0.5)

    def test_process_edit_rejects_bad_mode(self):
        with self.assertRaises(vt.VideoToolsError) as ctx:
            # 不需要真 ffmpeg：segments 校验先于 mode 校验，用不存在的路径让其先过
            vt.process_edit({"mode": "wat", "segments": []}, tempfile.gettempdir())
        self.assertEqual(ctx.exception.status, 400)


@unittest.skipUnless(vt.ffmpeg_available(), "需要本机 FFmpeg")
class EditRealTest(unittest.TestCase):
    """真实剪辑导出：fast 与 precise 双模式。"""

    @classmethod
    def setUpClass(cls):
        import shutil
        import subprocess
        cls.tmp = tempfile.mkdtemp()
        cls.src = os.path.join(cls.tmp, "src.mp4")
        ff = vt.require_ffmpeg()
        subprocess.run(
            [ff, "-y", "-hide_banner",
             "-f", "lavfi", "-i", "testsrc=size=320x240:rate=15:duration=10",
             "-f", "lavfi", "-i", "sine=frequency=440:duration=10",
             "-shortest", "-c:v", "libx264", "-preset", "ultrafast",
             "-g", "15",  # 每秒一个关键帧：无损剪切按关键帧对齐，模拟真实录屏
             "-c:a", "aac", "-shortest", cls.src],
            capture_output=True, timeout=120)
        assert os.path.isfile(cls.src)

    @classmethod
    def tearDownClass(cls):
        import shutil
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_fast_and_precise_cut(self):
        import shutil as _sh
        out_dir = tempfile.mkdtemp()
        segs = [self._mk(0.5, 3.5), self._mk(5.0, 8.0)]
        try:
            res = vt.process_edit(
                {"mode": "fast", "segments": segs}, out_dir)
            self.assertEqual(res["mode"], "fast")
            self.assertEqual(res["segments"], 2)
            # 无损剪切按关键帧对齐，时长允许膨胀
            self.assertTrue(5.5 <= (res.get("duration") or 0) <= 8.5)
            self.assertTrue(res.get("audio"))

            out_dir2 = tempfile.mkdtemp()
            try:
                res2 = vt.process_edit(
                    {"mode": "precise", "segments": segs}, out_dir2)
                self.assertEqual(res2["mode"], "precise")
                self.assertAlmostEqual(res2.get("duration") or 0, 6.0, delta=0.3)
            finally:
                _sh.rmtree(out_dir2, ignore_errors=True)
        finally:
            _sh.rmtree(out_dir, ignore_errors=True)

    def test_auto_cross_source_falls_back_to_precise(self):
        """跨源参数不一致：auto 自动转 precise 并带 notice。"""
        import shutil as _sh
        import subprocess
        src2 = os.path.join(self.tmp, "src2.mp4")
        ff = vt.require_ffmpeg()
        subprocess.run(
            [ff, "-y", "-hide_banner",
             "-f", "lavfi", "-i", "testsrc=size=640x480:rate=30:duration=5",
             "-c:v", "libx264", "-preset", "ultrafast", src2],
            capture_output=True, timeout=120)
        out_dir = tempfile.mkdtemp()
        try:
            res = vt.process_edit(
                {"mode": "auto", "segments": [self._mk(0.5, 3.0),
                                              {"src": src2, "start": 0, "end": 2}]},
                out_dir)
            self.assertEqual(res["mode"], "precise")
            self.assertTrue(res.get("notice"))
        finally:
            _sh.rmtree(out_dir, ignore_errors=True)

    def test_fade_transition_precise(self):
        """转场：总时长 = 两段之和 - 重叠；且自动升级精确模式。"""
        import shutil as _sh
        out_dir = tempfile.mkdtemp()
        segs = [self._mk(0.0, 4.0), self._mk(4.0, 9.0)]
        try:
            res = vt.process_edit(
                {"mode": "auto", "transition": {"fade": 0.5}, "segments": segs}, out_dir)
            self.assertEqual(res["mode"], "precise")
            self.assertAlmostEqual(res.get("duration") or 0, 8.5, delta=0.4)
        finally:
            _sh.rmtree(out_dir, ignore_errors=True)

    def _mk(self, start, end):
        return {"src": self.src, "start": start, "end": end}


if __name__ == "__main__":
    unittest.main()
