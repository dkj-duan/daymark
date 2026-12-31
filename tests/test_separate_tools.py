"""人声 / 伴奏分离（vigil/tools/separate_tools.py）。

锁的是：
1. 纯逻辑：STFT 无关的波形读写、加权窗口、模型可用性判定；
2. 契约：模型没装时必须**报错**而不是悄悄退回相位抵消（用户投诉过"分不开"）；
3. 有模型时真跑一遍：四轨和回接近原曲、人声轨与伴奏轨确实不同；
4. 前端契约：分离页签要有模型状态与下载入口。

模型 158MB、不进 git，本机没有时相关用例 skip（与 FFmpeg 用例同口径）。
"""
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil.tools import audio_tools as at  # noqa: E402
from vigil.tools import separate_tools as st  # noqa: E402
from vigil.tools.video_tools import VideoToolsError, find_ffmpeg  # noqa: E402

HAS_FFMPEG = find_ffmpeg() is not None
HAS_MODEL = bool(st.model_path())


class WaveIoTest(unittest.TestCase):
    """波形读写：16bit PCM 立体声往返。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def test_write_then_read(self):
        import numpy as np
        arr = np.zeros((2, 1000), dtype=np.float32)
        arr[0] = np.linspace(-0.5, 0.5, 1000)
        arr[1] = np.linspace(0.5, -0.5, 1000)
        path = os.path.join(self.tmp.name, "a.wav")
        st._write_wav(path, arr)
        got, sr = st._read_wav(path)
        self.assertEqual(sr, st.SAMPLE_RATE)
        self.assertEqual(got.shape, (2, 1000))
        self.assertLess(abs(float(got[0][500]) - float(arr[0][500])), 1e-3)

    def test_ramp_shape(self):
        import numpy as np
        w = st._ramp(100, 25)
        self.assertEqual(w.shape, (100,))
        self.assertAlmostEqual(float(w[0]), 0.0, places=5)
        self.assertAlmostEqual(float(w[-1]), 0.0, places=5)
        self.assertAlmostEqual(float(w[50]), 1.0, places=5)

    def test_status_shape(self):
        s = st.status()
        for key in ("installed", "engine", "model", "size", "sha256", "license"):
            self.assertIn(key, s)
        self.assertEqual(s["model"], st.MODEL_NAME)
        self.assertEqual(s["size"], st.MODEL_SIZE)

    def test_manifest_has_url(self):
        m = st.fetch_manifest()
        self.assertTrue(m["url"].startswith("http"))
        self.assertEqual(len(m["sha256"]), 64)


class NoModelTest(unittest.TestCase):
    """模型不在时：必须明确报错，不许悄悄退回相位抵消。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.wav = os.path.join(self.tmp.name, "a.wav")
        with open(self.wav, "wb") as f:
            f.write(b"\x00" * 100)

    def test_run_without_model_raises(self):
        with mock.patch.object(st, "model_path", return_value=""):
            with self.assertRaises(VideoToolsError) as cm:
                at.run("separate", {"mode": "both", "method": "model"},
                       [self.wav], self.tmp.name)
        self.assertIn("模型", cm.exception.message)

    def test_available_requires_model_and_engine(self):
        with mock.patch.object(st, "model_path", return_value=""):
            self.assertFalse(st.available())
        with mock.patch.object(st, "model_path", return_value="/tmp/x.onnx"):
            with mock.patch.object(st, "engine_ready", return_value=False):
                self.assertFalse(st.available())


class ModelRunTest(unittest.TestCase):
    """真跑模型（需本机已下载 158MB 模型 + FFmpeg）。"""

    def setUp(self):
        if not (HAS_MODEL and HAS_FFMPEG):
            self.skipTest("本机没有分离模型或 ffmpeg")
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def _make_mix(self, path: str) -> None:
        """造一段立体声测试音：220Hz 居中 + 4kHz 偏右（numpy 直接写，省得依赖 ffmpeg 滤镜）。"""
        import numpy as np
        sr = st.SAMPLE_RATE
        t = np.arange(sr * 8, dtype=np.float32) / sr
        arr = np.zeros((2, sr * 8), dtype=np.float32)
        arr[0] = 0.3 * np.sin(2 * np.pi * 220 * t)
        arr[1] = 0.3 * np.sin(2 * np.pi * 220 * t) + 0.2 * np.sin(2 * np.pi * 4000 * t)
        st._write_wav(path, arr)

    def test_separate_produces_two_distinct_stems(self):
        src = os.path.join(self.tmp.name, "mix.wav")
        self._make_mix(src)
        out = os.path.join(self.tmp.name, "out")
        os.makedirs(out, exist_ok=True)
        res = st.separate(src, out, mode="both", fmt="wav")
        self.assertEqual(res["count"], 2)
        names = sorted(os.path.basename(r["path"]) for r in res["results"])
        self.assertEqual(names, ["mix-人声.wav", "mix-伴奏.wav"])
        for r in res["results"]:
            self.assertGreater(os.path.getsize(r["path"]), 1000)

    def test_vocal_mode_only_one_file(self):
        src = os.path.join(self.tmp.name, "mix2.wav")
        self._make_mix(src)
        out = os.path.join(self.tmp.name, "out2")
        os.makedirs(out, exist_ok=True)
        res = st.separate(src, out, mode="vocal", fmt="wav")
        self.assertEqual(res["count"], 1)
        self.assertTrue(res["results"][0]["name"].endswith("-人声.wav"))

    def test_stems_reconstruct_mix(self):
        """四轨加起来应接近原曲（模型真的在工作，不是复制输入）。"""
        import numpy as np
        src = os.path.join(self.tmp.name, "mix3.wav")
        self._make_mix(src)
        mix, _ = st._read_wav(src)
        stems = st.separate_stems(mix)
        total = sum(stems.values())
        rel = float(np.sqrt(((total - mix) ** 2).mean()) / np.sqrt((mix ** 2).mean()))
        self.assertLess(rel, 0.25, f"四轨和与原曲相对误差过大：{rel}")
        voc, ins = stems["vocals"], stems["drums"] + stems["bass"] + stems["other"]
        self.assertGreater(float(np.abs(voc).mean()), 1e-4, "人声轨是静音")
        self.assertGreater(float(np.abs(ins).mean()), 1e-4, "伴奏轨是静音")


class FrontendContractTest(unittest.TestCase):
    """前端契约：分离页签要有方式选择与模型下载入口。"""

    def _page(self) -> str:
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        path = os.path.join(root, "frontend", "src", "pages", "AudioPage.jsx")
        with open(path, "r", encoding="utf-8") as f:
            return f.read()

    def test_has_model_method_and_download(self):
        src = self._page()
        self.assertIn("AI 模型分离", src)
        self.assertIn("/api/audio/separate/download", src)
        self.assertIn("/api/audio/separate/status", src)

    def test_phase_fallback_is_labelled(self):
        src = self._page()
        self.assertIn("快速相位抵消", src)
        self.assertIn("无法替代 AI 源分离", src)

    def test_model_strip_outside_empty_state(self):
        """模型下载入口必须渲染在舞台外的右侧参数坞里。

        放空态里面的话，用户没加文件时只看到一句提示、连下载按钮都没有，
        就会以为"点了没反应"（真实投诉：装完轻量包点下载模型没反应）。
        """
        src = self._page()
        self.assertIn("分离模型未下载", src)
        self.assertIn("downloadSepModel", src)
        # 右侧控制坞 aud-inspector 独立于左侧舞台 stageEmpty ? 之外
        stage_empty_block = src.split("stageEmpty ?", 1)[1].split("<aside className=\"aud-inspector\">", 1)[0]
        self.assertNotIn("downloadSepModel", stage_empty_block,
                         "模型下载入口不能藏在空态分支里")
        self.assertIn("{renderInspectorBody()}", src.split("<aside className=\"aud-inspector\">", 1)[1])


class ApiContractTest(unittest.TestCase):
    """接口契约：状态 / 清单 / 下载 三个口都在。"""

    def setUp(self):
        import threading
        from vigil.api import Api
        from vigil.notify import Notifier
        from vigil.scheduler import Scheduler
        from vigil.storage import Storage
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.storage = Storage(os.path.join(self.tmp.name, "t.db"))
        self.notifier = Notifier(self.storage)
        self.scheduler = Scheduler(self.storage, self.notifier, threading.Event())
        self.api = Api(self.storage, self.scheduler, self.notifier, self_port=8699)
        self.addCleanup(self.scheduler.stop)
        self.addCleanup(self.storage.close)

    def test_status_and_manifest(self):
        st_code, data = self.api.handle("GET", "/api/audio/separate/status", {}, {})
        self.assertEqual(st_code, 200)
        self.assertIn("installed", data)
        self.assertIn("download", data)
        st_code, data = self.api.handle("POST", "/api/audio/separate/manifest", {}, {})
        self.assertEqual(st_code, 200)
        self.assertTrue(data["manifest"]["url"].startswith("http"))

    def test_progress_endpoint(self):
        st_code, data = self.api.handle("GET", "/api/audio/separate/progress", {}, {})
        self.assertEqual(st_code, 200)
        self.assertIn("download", data)

    def test_download_response_says_downloading(self):
        """点下载后接口回的状态必须是 downloading。

        状态是进程级单例：线程还没跑到 set downloading 时快照可能还是上一轮的
        idle，前端据此判断"要不要轮询进度"就会整个不轮询——用户点了下载看不到
        任何动静，后台却在下（真实投诉：装完轻量包点下载模型没反应）。
        """
        with mock.patch.object(st, "download_model", side_effect=KeyboardInterrupt):
            with mock.patch.object(st, "available", return_value=False):
                st_code, data = self.api.handle(
                    "POST", "/api/audio/separate/download", {}, {})
        self.assertEqual(st_code, 200)
        self.assertEqual(data["download"]["status"], "downloading")


if __name__ == "__main__":
    unittest.main()
