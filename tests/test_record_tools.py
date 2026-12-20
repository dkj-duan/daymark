"""屏幕录制：参数组装纯函数 / 区域校验 / 存储与路由契约（不起真录制）。"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil import record_tools as rt


def _package_source() -> str:
    """record_tools 拆包后的全包源码（源码文本契约用）。

    这些断言锁的是实现结构（收尾契约/防护在场），不锁文件布局——
    拆包前 inspect.getsource(rt) 读单文件，现在把包内全部模块拼起来。"""
    import inspect
    return "\n".join(
        inspect.getsource(mod) for mod in (
            rt._base, rt.windows, rt.capture, rt.picker,
            rt.recorder, rt.overlay))


class PackageImportDepthContractTest(unittest.TestCase):
    """包内相对导入的层级契约：所有 from ./.. 目标必须真实可解析。

    为什么静态扫描而不是只靠跑测试：函数内的懒导入只在执行到才解析，
    拆包把「.」的语义从 vigil 换成 vigil.record_tools——层级差一的
    from .xxx 在 pyflakes（不解析导入目标）与全量测试（未覆盖该函数）
    下都是绿的，2026-10-25 真实翻车：F10 呼出录制窗时才
    ModuleNotFoundError（vigil.record_tools.settings_contract 不存在）。"""

    def test_all_relative_imports_resolve(self):
        import ast
        import importlib
        import importlib.util
        import pathlib
        pkg_name = rt.__name__                 # vigil.record_tools
        parent = pkg_name.rsplit(".", 1)[0]    # vigil
        checked = 0
        for py in sorted(pathlib.Path(rt.__file__).parent.glob("*.py")):
            for node in ast.walk(ast.parse(py.read_text(encoding="utf-8"))):
                if not isinstance(node, ast.ImportFrom) or not node.level:
                    continue
                base = pkg_name if node.level == 1 else parent
                if node.module:
                    targets = [f"{base}.{node.module}"]
                    strict = True
                else:
                    targets = [f"{base}.{a.name}" for a in node.names]
                    strict = False   # from . import X：子模块或包属性再导出都合法
                for full in targets:
                    ok = importlib.util.find_spec(full) is not None
                    if not ok and not strict:
                        try:
                            ok = hasattr(importlib.import_module(base),
                                         full.rsplit(".", 1)[-1])
                        except Exception:
                            ok = False
                    self.assertTrue(
                        ok, f"{py.name}:{node.lineno} 相对导入目标不存在：{full}")
                    checked += 1
        # 防扫描空转：包内相对导入（兄弟模块 + 上层依赖）至少这个量级
        self.assertGreaterEqual(checked, 12)


class EncoderProbeRaceTest(unittest.TestCase):
    """开录竞态（2026-10-25 真实翻车）：探测缓存把画质编进 key，换档即
    冷缓存，开录先落 libx264、探测一秒后才完成——N 卡全程没用上。
    修复口径：画质退出缓存键；冷缓存 + wait>0 时等在途探测出结论。"""

    def setUp(self):
        rt.capture._probe_cache["encoders"].clear()
        rt.capture._PROBE_EVENTS.clear()
        self.addCleanup(rt.capture._probe_cache["encoders"].clear)
        self.addCleanup(rt.capture._PROBE_EVENTS.clear)

    def test_quality_not_in_cache_key(self):
        src = rt.capture.gdigrab_stub()
        rt.capture._probe_cache["encoders"][("auto", "gdigrab", 30)] = "h264_nvenc"
        for quality in ("fast", "balanced", "high", "ultra"):
            self.assertEqual(
                rt.capture._pick_encoder("ffmpeg", src, "auto", 30, quality),
                "h264_nvenc", quality)

    def test_wait_returns_inflight_probe_result(self):
        import time as _time
        import unittest.mock as mock
        src = rt.capture.gdigrab_stub()
        def slow_probe(*a, **kw):
            _time.sleep(0.3)
            return "h264_nvenc"

        with mock.patch.object(rt.capture.cap, "pick_encoder", slow_probe):
            got = rt.capture._pick_encoder("ffmpeg", src, "auto", 30,
                                           "balanced", block=False, wait=2.0)
        self.assertEqual(got, "h264_nvenc")
        # 探测结论进缓存：下一次直接命中
        self.assertEqual(
            rt.capture._probe_cache["encoders"].get(("auto", "gdigrab", 30)),
            "h264_nvenc")

    def test_no_wait_falls_back_immediately(self):
        import time as _time
        import unittest.mock as mock
        src = rt.capture.gdigrab_stub()

        def slow_probe(*a, **kw):
            _time.sleep(0.3)
            return "h264_nvenc"

        with mock.patch.object(rt.capture.cap, "pick_encoder", slow_probe):
            got = rt.capture._pick_encoder("ffmpeg", src, "auto", 30,
                                           "balanced", block=False)
        self.assertEqual(got, "libx264")   # 老口径：不等，先软压


class ClickRingFrameTest(unittest.TestCase):
    """点击涟漪帧（纯函数）的形状与节奏契约。

    旧的实现是 canvas.create_oval 画高饱和黄环：Tk 无抗锯齿 + 硬边 +
    三帧大步跳变，成片里是「教学盗版录像」的既视感。新实现锁三件事：
    RGBA 帧带真实 alpha、中心微光单调淡出（末帧为 0）、每帧都有内容。"""

    def test_frames_shape_and_fade(self):
        from vigil.record_tools import overlay
        frames = [overlay._click_ring_frame(i, overlay._FX_STEPS)
                  for i in range(overlay._FX_STEPS)]
        for f in frames:
            self.assertEqual(f.mode, "RGBA")
            self.assertEqual(f.size, (overlay._FX_SIZE, overlay._FX_SIZE))
            self.assertIsNotNone(f.getbbox())     # 没有空帧（含末帧的环尾巴）
        c = overlay._FX_SIZE // 2
        center = [f.getpixel((c, c))[3] for f in frames]
        self.assertGreater(center[0], center[len(center) // 2])
        self.assertEqual(center[-1], 0)           # 中心微光在末帧前淡完


class BuildCmdTest(unittest.TestCase):
    def test_screen_only(self):
        cmd = rt.build_ffmpeg_cmd("ffmpeg", r"C:\x\a.mp4",
                                  x=0, y=0, w=1920, h=1080, fps=30)
        self.assertIn("gdigrab", cmd)
        self.assertIn("-video_size", cmd)
        self.assertIn("1920x1080", cmd)
        self.assertNotIn("-f dshow", cmd)
        self.assertIn("libx264", cmd)
        self.assertIn("yuv420p", cmd)
        self.assertEqual(cmd[-1], r"C:\x\a.mp4")

    def test_video_only_and_crop(self):
        """音频由 WAV+混流承接：cmd 是纯视频 + 偶数化 crop + 恒定帧率。"""
        cmd = rt.build_ffmpeg_cmd("ffmpeg", r"C:\x\c.mp4", x=0, y=0, w=800, h=600,
                                  fps=30, window_hwnd=None)
        joined = " ".join(cmd)
        self.assertNotIn("s16le", joined)
        self.assertNotIn("dshow", joined)
        self.assertIn("fps_mode", joined)
        self.assertIn("crop=trunc(iw/2)*2:trunc(ih/2)*2", joined)
        self.assertIn("faststart", joined)        # 标准封装：'q' 优雅收尾

    def test_speaker_loopback_shape(self):
        """装了 pyaudiowpatch 的机器返回 (rate, ch)，未装返回 None——都是合法态。"""
        result = rt.speaker_loopback()
        if result is not None:
            self.assertEqual(len(result), 2)
            self.assertGreater(result[0], 8000)
            self.assertGreaterEqual(result[1], 1)

    def test_window_mode(self):
        """窗口模式带采集尺寸：PrintWindow 管道（GPU 窗口黑屏修复）。
        gdigrab hwnd 抓 GPU 合成窗口全黑，主路径必须是 rawvideo 管道。"""
        cmd = rt.build_ffmpeg_cmd("ffmpeg", "w.mp4", x=0, y=0, w=0, h=0,
                                  fps=30, window_hwnd=198558,
                                  capture_size=(1280, 721))
        joined = " ".join(cmd)
        self.assertIn("rawvideo", joined)
        self.assertIn("bgra", joined)
        self.assertIn("1280x721", joined)          # 奇数高交给 crop 滤镜
        self.assertIn("pipe:0", joined)
        self.assertNotIn("hwnd=", joined)
        self.assertNotIn("offset_x", joined)       # 窗口模式无偏移

    def test_window_mode_fallback_gdigrab(self):
        """取不到窗口尺寸（capture_size=None）：回落旧 gdigrab hwnd。"""
        cmd = rt.build_ffmpeg_cmd("ffmpeg", "w.mp4", x=0, y=0, w=0, h=0,
                                  fps=30, window_hwnd=198558)
        joined = " ".join(cmd)
        self.assertIn("hwnd=198558", joined)
        self.assertNotIn("rawvideo", joined)

    def test_fps_int(self):
        cmd = rt.build_ffmpeg_cmd("ffmpeg", "x.mp4", x=0, y=0, w=640, h=480, fps="30")
        self.assertIn("30", cmd)


class ValidateRectTest(unittest.TestCase):
    def test_clamp_and_min(self):
        with self.assertRaises(rt.RecordError):
            rt._validate_rect({"x": 0, "y": 0, "w": 10, "h": 10})   # 太小
        d = rt.desktop_rect()
        x, y, w, h = rt._validate_rect({"x": -50, "y": -50,
                                        "w": d["w"] + 999, "h": d["h"]})
        self.assertGreaterEqual(x, d["x"])
        self.assertLessEqual(x + w, d["x"] + d["w"] + 1)
        self.assertGreaterEqual(w, 32)

    def test_incomplete(self):
        with self.assertRaises(rt.RecordError):
            rt._validate_rect({"x": 0, "y": 0})


class ResolveRectTest(unittest.TestCase):
    def test_whole_desktop(self):
        d = rt.desktop_rect()
        x, y, w, h = rt._resolve_rect({"mode": "screen", "monitor": -1})
        self.assertEqual((x, y, w, h), (d["x"], d["y"], d["w"], d["h"]))

    def test_monitor_out_of_range(self):
        with self.assertRaises(rt.RecordError):
            rt._resolve_rect({"mode": "screen", "monitor": 99})

    def test_region_missing(self):
        with self.assertRaises(rt.RecordError):
            rt._resolve_rect({"mode": "region", "region": None})


class OverlayGeometryTest(unittest.TestCase):
    """悬浮层几何：rect 是屏幕坐标，Toplevel 的 geometry 也吃屏幕坐标。

    回归：曾经在算红框/控制条位置时又减了一次虚拟原点 vx/vy。单屏（vx=0）
    看不出问题；双屏且副屏在主屏左/上时（vx=-1920）整层被推到虚拟桌面之外——
    窗口 IsWindowVisible 仍是 True，屏幕上却什么都看不见（用户反馈
    "录屏时没有红框、没有计时和停止按钮"，2026-10）。
    """

    def test_border_uses_screen_coords_verbatim(self):
        # 主屏 (0,0)：红框就该落在 (0,0)，不能被 vx 推走
        self.assertEqual(rt._border_geometry((0, 0, 1920, 1080)),
                         "1920x1080+0+0")

    def test_border_keeps_negative_screen_coords(self):
        # 副屏在主屏左侧：rect 为负，红框跟着为负（不是 0，也不是 +1920）
        self.assertEqual(rt._border_geometry((-1920, 0, 1920, 1080)),
                         "1920x1080+-1920+0")

    def test_bar_lands_inside_virtual_desktop(self):
        """控制条必须落在虚拟桌面内——这是本条 bug 的判据。"""
        d = rt.desktop_rect()
        for rect in ((0, 0, 1920, 1080),          # 主屏整屏
                     (-1920, 0, 1920, 1080),      # 左副屏整屏
                     (d["x"], d["y"], d["w"], d["h"]),   # 整个虚拟桌面
                     (d["x"], d["y"], 200, 200)):        # 贴左上角的小区域
            with self.subTest(rect=rect):
                bx, by = rt._bar_screen_pos(rect, 190, 40)
                self.assertGreaterEqual(bx, d["x"])
                self.assertLessEqual(bx + 190, d["x"] + d["w"])
                self.assertGreaterEqual(by, d["y"])
                self.assertLessEqual(by + 40, d["y"] + d["h"])

    def test_bar_sits_at_top_right_of_region(self):
        """常规情形：贴在录制区域右上角外侧（而不是被 vx 平移出去）。"""
        bx, by = rt._bar_screen_pos((0, 0, 1920, 1080), 190, 40)
        self.assertEqual(bx, 1920 - 190 - 14)
        self.assertEqual(by, 8)

    def test_bar_never_offsets_by_virtual_origin(self):
        """显式钉住：结果里不许出现 rect[0]-vx 那种平移。"""
        d = rt.desktop_rect()
        if d["x"] == 0:
            self.skipTest("本机虚拟原点为 0，复现不出该回归")
        bx, _ = rt._bar_screen_pos((0, 0, 1920, 1080), 190, 40)
        self.assertNotEqual(bx, 0 - d["x"] + 1920 - 190 - 14)


class PickRegionContractTest(unittest.TestCase):
    def test_pick_region_defined(self):
        self.assertTrue(callable(rt.pick_region))
        self.assertTrue(callable(rt._pick_region_overlay))

    def test_pick_region_flow_handles_cancel(self):
        """框选取消/失败 → 状态回 idle，不拉起录制。

        拆包后 pick_region 由 picker 模块全局解析、_begin_countdown 由
        recorder 模块属性解析，monkeypatch 要打到定义处（不是门面）。"""
        import threading
        rt._st["state"] = "selecting"
        rt._st["abort"] = threading.Event()
        rt._st["meta"] = {"delay": 0}
        orig = rt.picker.pick_region
        rt.picker.pick_region = lambda **kw: None
        try:
            rt._pick_region_flow()
        finally:
            rt.picker.pick_region = orig
            rt._st["state"] = "idle"
            rt._st["abort"] = None
        self.assertEqual(rt._st["state"], "idle")

    def test_pick_region_flow_starts_countdown(self):
        import threading
        rt._st["state"] = "selecting"
        rt._st["abort"] = threading.Event()
        rt._st["meta"] = {"delay": 0, "fps": 30}
        orig = rt.picker.pick_region
        orig_begin = rt.recorder._begin_countdown
        captured = {}

        def fake_pick(**kw):
            return (10, 20, 200, 100)

        def fake_begin(rect, delay):
            captured["rect"] = rect
            captured["delay"] = delay
            rt._st["state"] = "countdown"
            return {"ok": True}

        rt.picker.pick_region = fake_pick
        rt.recorder._begin_countdown = fake_begin
        try:
            rt._pick_region_flow()
        finally:
            rt.picker.pick_region = orig
            rt.recorder._begin_countdown = orig_begin
            rt._st["state"] = "idle"
            rt._st["abort"] = None
        self.assertEqual(captured.get("rect"), (10, 20, 200, 100))
        self.assertEqual(captured.get("delay"), 0)

    def test_region_mode_needs_pick_without_coords(self):
        """mode=region 且未给 region 时走框选，状态 selecting。"""
        import threading
        started = threading.Event()

        class _T(threading.Thread):
            def start(self):
                started.set()
                # 不真跑框选

        orig_thread = threading.Thread
        try:
            rt._st["state"] = "idle"
            threading.Thread = _T
            # 需要 ffmpeg 占位
            r = rt.start_record(
                {"mode": "region", "fps": 30, "delay": 0}, "ffmpeg")
            self.assertEqual(r.get("state"), "selecting")
            self.assertTrue(started.is_set())
        except rt.RecordError:
            self.skipTest("环境无法启动 start_record 前置校验")
        finally:
            threading.Thread = orig_thread
            rt._st["state"] = "idle"
            rt._st["abort"] = None
            rt._st["meta"] = {}


class ExcludeCaptureTest(unittest.TestCase):
    def test_exclude_from_capture_callable(self):
        self.assertTrue(callable(rt._exclude_from_capture))
        self.assertEqual(rt.WDA_EXCLUDEFROMCAPTURE, 0x00000011)

    def test_errlog_not_in_records_dir(self):
        import tempfile
        d = tempfile.mkdtemp()
        out = os.path.join(d, "daymark-rec-x.mp4")
        p = rt._ffmpeg_errlog_path(out)
        self.assertNotIn("daymark-rec-x.mp4", os.path.dirname(p))
        self.assertTrue(p.endswith(".ffmpeg.log"))
        # 不应落在录像目录
        self.assertNotEqual(os.path.dirname(p), d)
        self.assertNotEqual(os.path.dirname(os.path.dirname(p)), d)

    def test_cleanup_includes_errlog_path(self):
        import tempfile
        d = tempfile.mkdtemp()
        out = os.path.join(d, "a.mp4")
        elog = os.path.join(d, "a.ffmpeg.log")
        for p in (out, elog):
            with open(p, "wb") as f:
                f.write(b"x")
        rt._cleanup_temp_files(out, None, elog)
        self.assertFalse(os.path.exists(out))
        self.assertFalse(os.path.exists(elog))


class StopCleanupTest(unittest.TestCase):
    def test_cleanup_temp_files(self):
        import tempfile
        d = tempfile.mkdtemp()
        out = os.path.join(d, "a.mp4")
        for p in (out, out + ".mux", out + ".ffmpeg.log",
                  os.path.join(d, "a.wav")):
            with open(p, "wb") as f:
                f.write(b"x" * 10)
        rt._cleanup_temp_files(out, [{"path": os.path.join(d, "a.wav")}])
        for p in (out, out + ".mux", out + ".ffmpeg.log",
                  os.path.join(d, "a.wav")):
            self.assertFalse(os.path.exists(p), p)

    def test_stop_countdown_discards_temps(self):
        import tempfile
        d = tempfile.mkdtemp()
        out = os.path.join(d, "b.mp4")
        wav = os.path.join(d, "b.wav")
        for p in (out, wav):
            with open(p, "wb") as f:
                f.write(b"x" * 10)
        rt._st["state"] = "countdown"
        rt._st["out_path"] = out
        rt._st["wav_specs"] = [{"path": wav}]
        rt._st["abort"] = None
        rt._st["ui_q"] = None
        try:
            r = rt.stop_record(discard=True)
            self.assertEqual(r["state"], "idle")
            self.assertFalse(os.path.exists(out))
            self.assertFalse(os.path.exists(wav))
        finally:
            rt._st.update({"state": "idle", "out_path": "", "wav_specs": None})

    def test_stop_recording_keep_goes_finalizing(self):
        rt._st["state"] = "recording"
        rt._st["out_path"] = r"C:\not\exist\x.mp4"
        rt._st["wav_specs"] = None
        rt._st["abort"] = None
        rt._st["ui_q"] = None
        rt._st["proc"] = None
        try:
            r = rt.stop_record(discard=False)
            self.assertEqual(r["state"], "finalizing")
            self.assertEqual(rt._st["state"], "finalizing")
            # 再次停止不得删文件/改状态
            r2 = rt.stop_record(discard=True)
            self.assertEqual(r2["state"], "finalizing")
        finally:
            rt._st.update({"state": "idle", "out_path": "", "wav_specs": None})

    def test_hotkey_cancel_when_not_recording(self):
        self.assertNotEqual("recording", rt._st["state"])


class RevealTest(unittest.TestCase):
    """录制成功保存后自动打开所在目录（reveal_in_explorer）。"""

    def test_missing_path_returns_false(self):
        """路径不存在（或为空）→ 不起进程，返回 False。"""
        import tempfile
        d = tempfile.mkdtemp()
        self.assertFalse(rt.reveal_in_explorer(""))
        self.assertFalse(rt.reveal_in_explorer(os.path.join(d, "nope.mp4")))

    def test_existing_file_spawns_explorer_select(self):
        """文件存在 → explorer /select, 定位到该文件；异常只记日志不外抛。"""
        import tempfile
        d = tempfile.mkdtemp()
        p = os.path.join(d, "daymark-rec-x.mp4")
        with open(p, "wb") as f:
            f.write(b"x")
        calls = []
        # reveal_in_explorer 拆包后在 recorder 子模块，subprocess 也是它的
        # 模块全局——patch 要打在定义处
        orig = rt.recorder.subprocess.Popen

        def fake_popen(cmd, **kw):
            calls.append(list(cmd))
            raise RuntimeError("boom")     # 打开失败也不许抛给录制收尾

        rt.recorder.subprocess.Popen = fake_popen
        try:
            self.assertFalse(rt.reveal_in_explorer(p))
        finally:
            rt.recorder.subprocess.Popen = orig
        self.assertEqual(calls[0][0], "explorer")
        self.assertEqual(calls[0][1], "/select,")
        self.assertEqual(calls[0][2], os.path.normpath(p))

    def test_worker_opens_folder_after_successful_save(self):
        """收尾契约：成功保存（ok 且未丢弃）必须调用 reveal_in_explorer。"""
        src = _package_source()
        self.assertIn("reveal_in_explorer(out_path)", src)
        # 调用点在 discard 判定之内：取消/丢弃不许弹目录
        i = src.index("reveal_in_explorer(out_path)")
        self.assertIn("if ok and not discard:", src[:i][-400:])


class RecordRevealApiTest(unittest.TestCase):
    """/api/record/reveal 复用同一实现（不再各写一份 explorer 调用）。"""

    def test_api_reveal_delegates_to_helper(self):
        from vigil.api.record import RecordApiMixin
        import inspect
        src = inspect.getsource(RecordApiMixin.record_reveal)
        self.assertIn("reveal_in_explorer", src)


class OutputPathTest(unittest.TestCase):
    def test_under_dir_and_named(self):
        import tempfile
        d = tempfile.mkdtemp()
        p1 = rt._output_path(d)
        self.assertTrue(p1.startswith(d))
        self.assertTrue(p1.endswith(".mp4"))
        self.assertIn("daymark-rec-", os.path.basename(p1))
        # 已存在同名文件时追加序号，不覆盖
        with open(p1, "wb") as f:
            f.write(b"x")
        p2 = rt._output_path(d)
        self.assertNotEqual(os.path.basename(p1), os.path.basename(p2))


class CaptureStorageTest(unittest.TestCase):
    def test_add_list_delete(self):
        import tempfile
        from vigil.storage import Storage
        st = Storage(os.path.join(tempfile.mkdtemp(), "vigil.db"))
        st.add_capture("a.mp4", r"C:\x\a.mp4", 1024, 5000, "screen")
        rows = st.list_captures()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["name"], "a.mp4")
        self.assertIn("exists", rows[0])
        st.add_capture("a.mp4", r"C:\x\a.mp4", 2048, 6000, "region")   # 覆盖同 id
        self.assertEqual(len(st.list_captures()), 1)
        self.assertEqual(st.list_captures()[0]["size"], 2048)
        # 总量按全表算（列表只取最近 100 条，页头不能用列表长度代替）
        st.add_capture("b.mp4", r"C:\x\b.mp4", 4096, 1000, "window")
        self.assertEqual(st.capture_stats(), {"total": 2, "total_bytes": 6144})
        self.assertTrue(st.delete_capture("a.mp4"))
        self.assertEqual(st.capture_stats(), {"total": 1, "total_bytes": 4096})
        st.delete_capture("b.mp4")
        self.assertEqual(st.list_captures(), [])
        st.close()


class RecordLibraryApiTest(unittest.TestCase):
    """录制文件库：删除默认回收站、blocked 时保留记录等用户确认，open 只认 id。"""

    def setUp(self):
        import tempfile
        from vigil.api import Api
        from vigil.storage import Storage
        self.storage = Storage(os.path.join(tempfile.mkdtemp(), "vigil.db"))
        self.api = Api(self.storage, None, None)
        d = tempfile.mkdtemp()
        self.path = os.path.join(d, "rec.mp4")
        with open(self.path, "wb") as f:
            f.write(b"x")
        self.storage.add_capture("rec.mp4", self.path, 1, 1000, "screen")

    def tearDown(self):
        self.storage.close()

    def _delete(self, **body):
        status, data = self.api.handle(
            "POST", "/api/record/delete", {}, {"id": "rec.mp4", "file": True, **body})
        return status, data

    def test_delete_file_goes_to_recycle_bin(self):
        import unittest.mock as mock
        from vigil.tools import file_manager as fm
        out = {"deleted": [self.path], "failed": [], "blocked": []}
        with mock.patch.object(fm, "delete_items", return_value=out) as called:
            status, data = self._delete()
        self.assertEqual(status, 200)
        self.assertTrue(data["file_removed"])
        self.assertEqual(data["blocked"], [])
        called.assert_called_once_with([self.path], permanent=False)
        self.assertIsNone(self.storage.get_capture("rec.mp4"))

    def test_blocked_file_keeps_record(self):
        import unittest.mock as mock
        from vigil.tools import file_manager as fm
        blocked = [{"path": self.path, "reason": "网络位置不支持回收站"}]
        out = {"deleted": [], "failed": [], "blocked": blocked}
        with mock.patch.object(fm, "delete_items", return_value=out):
            status, data = self._delete()
        self.assertEqual(status, 200)
        self.assertFalse(data["ok"])
        self.assertEqual(data["blocked"], blocked)
        self.assertIsNotNone(self.storage.get_capture("rec.mp4"))

    def test_open_only_accepts_capture_id(self):
        import unittest.mock as mock
        from vigil.api.common import ApiError
        from vigil.tools import file_manager as fm
        with mock.patch.object(fm, "open_default") as opened:
            status, data = self.api.handle(
                "POST", "/api/record/open", {}, {"id": "rec.mp4"})
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        opened.assert_called_once_with(self.path)
        with self.assertRaises(ApiError):
            self.api.handle("POST", "/api/record/open", {}, {"path": self.path})


class RecordRouteTest(unittest.TestCase):
    def test_routes_registered(self):
        import inspect
        from vigil import api
        src = inspect.getsource(api.Api.__init__)
        for path in ("/api/record/config", "/api/record/monitors",
                     "/api/record/start", "/api/record/stop",
                     "/api/record/status", "/api/record/list",
                     "/api/record/open", "/api/record/delete",
                     "/api/record/reveal",
                     "/api/record/install-speaker", "/api/record/monitors",
                     "/api/record/windows"):
            self.assertIn(path, src, path)


class CapturePipelineTest(unittest.TestCase):
    """采集链选择：能用桌面复制就用，探测不过一律降级，不许录不了。"""

    def _pipeline(self, meta, rect, capture_size=None, dda=None):
        import unittest.mock as mock
        # 拆包后这些名字定义在 capture 子模块，patch 门面影响不到实现
        with mock.patch.object(rt.capture, "_dda_map", lambda ff: dda or {}), \
                mock.patch.object(rt.capture, "_pick_encoder",
                                  lambda *a, **k: "libx264"):
            return rt.capture._pipeline_for("ffmpeg", meta, rect, capture_size)

    def test_region_inside_mapped_monitor_uses_ddagrab(self):
        p = self._pipeline({"mode": "region", "fps": 30}, (0, 0, 800, 600),
                           dda={0: 1})
        self.assertEqual(p["src"]["kind"], "ddagrab")
        self.assertEqual(p["info"]["source"], "ddagrab")

    def test_unmapped_monitor_falls_back_to_gdigrab(self):
        p = self._pipeline({"mode": "screen", "fps": 30}, (0, 0, 1920, 1080),
                           dda={})
        self.assertEqual(p["src"]["kind"], "gdigrab")

    def test_window_mode_keeps_pipe_and_hwnd_fallback(self):
        p = self._pipeline({"mode": "window", "fps": 30, "window_hwnd": 7},
                           (0, 0, 0, 0), capture_size=(1280, 720))
        self.assertEqual(p["src"]["kind"], "pipe")
        p2 = self._pipeline({"mode": "window", "fps": 30, "window_hwnd": 7},
                            (0, 0, 0, 0), capture_size=None)
        self.assertEqual(p2["src"]["kind"], "hwnd")

    def test_segment_floor_and_default(self):
        from vigil.tools import record_capture as cap
        p = self._pipeline({"mode": "screen", "fps": 30, "segment_sec": 1},
                           (0, 0, 1920, 1080))
        self.assertEqual(p["segment_sec"], cap.MIN_SEGMENT_SEC)
        p2 = self._pipeline({"mode": "screen", "fps": 30}, (0, 0, 1920, 1080))
        self.assertEqual(p2["segment_sec"], cap.DEFAULT_SEGMENT_SEC)

    def test_encoder_probe_is_cached(self):
        import unittest.mock as mock
        from vigil.tools import record_capture as cap
        src = cap.gdigrab_source(0, 0, 640, 360)
        with mock.patch.object(cap, "pick_encoder",
                               side_effect=lambda *a, **k: "libx264") as pe:
            rt._probe_cache["encoders"].clear()
            first = rt._pick_encoder("ffmpeg", src, "auto", 30, "balanced")
            second = rt._pick_encoder("ffmpeg", src, "auto", 30, "balanced")
        self.assertEqual((first, second), ("libx264", "libx264"))
        self.assertEqual(pe.call_count, 1)     # 每次探测要 1 秒，不能重复付

    def test_auto_encoder_never_blocks_the_start(self):
        """自动档没探测过时：本次先用 x264 开录，探测放后台——不能把用户
        开头几秒等掉（三个硬件候选各要 1 秒）。"""
        import unittest.mock as mock
        from vigil.tools import record_capture as cap
        src = cap.gdigrab_source(0, 0, 640, 360)
        rt._probe_cache["encoders"].clear()
        with mock.patch.object(cap, "pick_encoder",
                               side_effect=lambda *a, **k: "h264_nvenc") as pe, \
                mock.patch.object(rt.capture, "_PROBE_EVENTS", {}), \
                mock.patch.object(rt.capture.threading, "Thread") as th:
            got = rt._pick_encoder("ffmpeg", src, "auto", 30, "balanced",
                                   block=False)
        self.assertEqual(got, "libx264")
        self.assertEqual(th.return_value.start.call_count, 1)
        self.assertEqual(pe.call_count, 0)     # 没在调用线程里等探测

    def test_explicit_encoder_does_wait(self):
        """用户点名硬件编码器时同步探测：这是他显式选的，等也要照办。"""
        import unittest.mock as mock
        from vigil.tools import record_capture as cap
        src = cap.gdigrab_source(0, 0, 640, 360)
        rt._probe_cache["encoders"].clear()
        with mock.patch.object(cap, "pick_encoder",
                               return_value="h264_nvenc") as pe:
            got = rt._pick_encoder("ffmpeg", src, "nvenc", 30, "balanced",
                                   block=True)
        self.assertEqual(got, "h264_nvenc")
        self.assertEqual(pe.call_count, 1)


class LongRecordContractTest(unittest.TestCase):
    """长录制三件事的防回归：分段、自动续录、收尾不重编码。"""

    def _src(self):
        return _package_source()

    def test_finalize_copies_video_stream(self):
        from vigil.tools import record_capture as cap
        cmd = cap.build_finalize_cmd("ffmpeg", "list.txt", "out.mp4",
                                     [{"path": "a.wav", "offset": 0, "tempo": 1}])
        joined = " ".join(cmd)
        self.assertIn("-c:v copy", joined)
        self.assertNotIn("libx264", joined)

    def test_post_render_click_fx_is_gone(self):
        src = self._src()
        # 收尾贴光斑要整条重编码（长录像等几分钟），已改成录制时实时画环
        self.assertNotIn("_click_overlay_filter", src)
        self.assertNotIn("_render_fx_pngs", src)
        self.assertIn("_show_click_ring", src)

    def test_restart_guard_and_disk_guard_present(self):
        src = self._src()
        self.assertIn("_MAX_RESTARTS", src)
        self.assertIn("_disk_watch", src)
        self.assertIn("st[\"stopping\"] = True", src)   # 用户停止不许被当成抽风重启

    def test_segments_are_fragmented_mp4(self):
        from vigil.tools import record_capture as cap
        args = cap.segment_args("s-%03d.mp4", 300)
        self.assertIn("frag_keyframe+empty_moov+default_base_moof", " ".join(args))

    def test_status_reports_pipeline_and_note(self):
        st = rt.status()
        for key in ("pipeline", "segments", "restarts", "note"):
            self.assertIn(key, st)


class SettingsContractTest(unittest.TestCase):
    def test_record_view_defaults(self):
        from vigil.settings_contract import record_view
        v = record_view(None)
        self.assertEqual(v["mode"], "screen")
        self.assertEqual(v["monitor"], -1)
        self.assertEqual(v["delay"], 3)
        self.assertFalse(v["mic"])
        v2 = record_view({"mode": "bogus", "delay": 999, "fps": "x"})
        self.assertEqual(v2["mode"], "screen")       # 非法回落
        self.assertEqual(v2["delay"], 30)            # 夹取
        v3 = record_view({"mode": "window", "window_hwnd": 123})
        self.assertEqual(v3["mode"], "window")
        self.assertEqual(v3["window_hwnd"], 123)
        self.assertTrue(v2["show_cursor"])           # 操作录制默认开
        self.assertTrue(v2["show_click"])
        self.assertTrue(v2["show_keys"])
        self.assertFalse(v2["speaker"])
        self.assertEqual(v2["record_hotkey"], "ctrl+alt+r")

    def test_capture_chain_fields_are_clamped(self):
        """采集链四项走五步契约：默认值、非法值回落、范围夹取都收在 view 里。"""
        from vigil.settings_contract import record_view
        v = record_view(None)
        self.assertEqual(v["engine"], "auto")
        self.assertEqual(v["encoder"], "auto")
        self.assertEqual(v["quality"], "balanced")
        self.assertEqual(v["segment_sec"], 300)
        bad = record_view({"engine": "bogus", "quality": "max",
                           "segment_sec": -5})
        self.assertEqual(bad["engine"], "auto")          # 非法回落
        self.assertEqual(bad["quality"], "balanced")
        # ultra 是 2026-10 新增的合法档（N 卡显存直达 + 恒定质量）
        self.assertEqual(record_view({"quality": "ultra"})["quality"], "ultra")
        self.assertEqual(bad["segment_sec"], 0)          # 夹到下限（0=单文件）
        big = record_view({"encoder": "nvenc", "segment_sec": 99999})
        self.assertEqual(big["encoder"], "nvenc")
        self.assertEqual(big["segment_sec"], 3600)       # 夹到上限


if __name__ == "__main__":
    unittest.main()


class WindowCaptureThreadTest(unittest.TestCase):
    """窗口管道采集线程：墙钟节奏喂帧、停止关管道、异常黑帧兜底。"""

    W, H = 320, 240
    FRAME = None

    @classmethod
    def setUpClass(cls):
        cls.FRAME = b"\x11" * (cls.W * cls.H * 4)

    def _run(self, grabber, seconds, fps=100):
        import threading
        import time as _time
        frame_len = len(self.FRAME)
        writes = {"n": 0, "bad": 0}

        class FakeStdin:
            def write(self, b):
                if len(b) != frame_len:
                    writes["bad"] += 1
                writes["n"] += 1

            def flush(self):
                pass

            def close(self):
                writes["closed"] = True

        sin = FakeStdin()
        stop = threading.Event()
        ready = threading.Event()
        t = threading.Thread(target=rt._window_capture_thread,
                             args=(0, self.W, self.H, fps, sin, stop, ready,
                                   grabber),
                             daemon=True)
        t.start()
        self.assertTrue(ready.wait(2))
        _time.sleep(seconds)
        stop.set()
        t.join(2)
        self.assertFalse(t.is_alive())
        self.assertFalse(writes.get("bad"))
        return writes

    def test_feeds_at_wall_clock_pace(self):
        """100fps 跑 0.3s ≈ 30 帧（±10）：帧数对齐墙钟，音频时基才不漂。"""
        w = self._run(_OkGrabber(self.FRAME), 0.3, fps=100)
        self.assertTrue(25 <= w["n"] <= 40, w)
        self.assertTrue(w.get("closed"))

    def test_black_frame_on_grab_error(self):
        """抓帧持续异常：线程不崩，黑帧兜底维持时基。"""
        w = self._run(_BoomGrabber(), 0.15, fps=60)
        self.assertGreater(w["n"], 3)

    def test_none_grab_keeps_stream(self):
        """窗口最小化（grab 返回 None）：重发上一帧，不中断流。"""
        w = self._run(_NoneGrabber(self.FRAME), 0.15, fps=60)
        self.assertGreater(w["n"], 3)


class _OkGrabber:
    def __init__(self, frame):
        self.frame = frame

    def grab(self):
        return self.frame

    def close(self):
        pass


class _BoomGrabber:
    def grab(self):
        raise RuntimeError("boom")

    def close(self):
        pass


class _NoneGrabber:
    def __init__(self, frame):
        self.frame = frame
        self.n = 0

    def grab(self):
        self.n += 1
        return None if self.n % 2 else self.frame

    def close(self):
        pass
