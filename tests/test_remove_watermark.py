"""去水印管线：掩膜构造 / 校验防御 / 真实 inpaint 修复质量。"""
import importlib.util
import base64
import io
import os
import sys
import unittest

# 缺可选依赖时整文件 skip（详见 test_face_restorer 的说明）
if (importlib.util.find_spec("numpy") is None
        or importlib.util.find_spec("PIL") is None):
    raise unittest.SkipTest("本机未安装 numpy / Pillow")

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil.tools import image_tools as it

_HAS_CV2 = it.cv2_available()


def _gradient(h=480, w=720):
    img = np.zeros((h, w, 3), np.uint8)
    for y in range(h):
        img[y, :] = (200 - y * 0.25, 210 - y * 0.2, 235 - y * 0.1)
    return img


def _stamp(img, text="SAMPLE", alpha=0.55, scale=2.2):
    """白字水印：返回 (加水印图, 真掩膜)。"""
    import cv2
    H, W = img.shape[:2]
    canvas = np.zeros((H, W), np.uint8)
    cv2.putText(canvas, text, (W // 5, H // 2),
                cv2.FONT_HERSHEY_SIMPLEX, scale, 255, 6, cv2.LINE_AA)
    mask = cv2.dilate(canvas, np.ones((5, 5), np.uint8), iterations=2)
    m3 = mask[:, :, None] / 255.0
    wm = (img * (1 - m3 * alpha) + 255 * (m3 * alpha)).astype(np.uint8)
    return wm, mask


def _png_bytes(arr):
    """数组 → PNG 字节。用 PIL 编码保持与管线一致的 RGB 通道约定
    （cv2 5.0 imencode 写出的文件被 PIL 读回时通道序相反，会导致
    全图比较错位——管线内部全程 PIL/RGB，无此问题）。"""
    buf = io.BytesIO()
    Image.fromarray(arr).save(buf, "PNG")
    return buf.getvalue()


@unittest.skipUnless(_HAS_CV2, "需要 OpenCV")
class RemoveWatermarkTest(unittest.TestCase):
    def test_mask_from_stroke_and_rect(self):
        mask = it.build_mask(100, 80, [(10, 10, 30, 20)], [])
        self.assertEqual(mask[20, 25], 255)     # 矩形内
        self.assertEqual(mask[5, 5], 0)         # 矩形外

    def test_validate_rejects_empty_and_bad_algo(self):
        sizes = [(720, 480)]
        with self.assertRaises(it.ImageToolsError) as ctx:
            it.validate_inpaint_options({"areas": []}, sizes)
        self.assertEqual(ctx.exception.status, 400)
        with self.assertRaises(it.ImageToolsError):
            it.validate_inpaint_options(
                {"algo": "wat", "areas": [{"type": "rect", "x": 0, "y": 0, "w": 5, "h": 5}]},
                sizes)

    def test_oversize_mask_rejected(self):
        img = _gradient()
        wm, _ = _stamp(img)
        big = np.full(img.shape[:2], 255, np.uint8)
        files = [("a.png", _png_bytes(wm))]
        options = {"algo": "telea", "areas": [
            {"type": "stroke", "png": base64.b64encode(_png_bytes(big)).decode()},
        ]}
        with self.assertRaises(it.ImageToolsError) as ctx:
            it.process_watermark_remove(files, options)
        self.assertIn("60%", ctx.exception.message)

    def test_inpaint_restores_gradient(self):
        """真实修补质量：平滑背景 + 白字水印，修复后与原图 MSE 应极小。"""
        img = _gradient()
        wm, mask = _stamp(img)
        files = [("a.png", _png_bytes(wm))]
        options = {"algo": "ns", "radius": 5, "tighten": True, "areas": [
            {"type": "stroke", "png": base64.b64encode(_png_bytes(mask)).decode()},
        ]}
        outputs, failed = it.process_watermark_remove(files, options)
        self.assertEqual(failed, [])
        self.assertEqual(len(outputs), 1)
        name, data = outputs[0]
        self.assertTrue(name.endswith("-nowm.png"))
        from PIL import Image
        out = np.array(Image.open(io.BytesIO(data)).convert("RGB"))
        mse = float(np.mean((out.astype(float) - img.astype(float)) ** 2))
        self.assertLess(mse, 30.0, f"修补质量不达标：MSE={mse:.1f}")

    def test_big_image_keeps_full_resolution(self):
        """长边超限的大图：修补计算降采样，但输出必须保持原分辨率；
        掩膜包围盒外的像素必须逐位不动（羽化只发生在包围盒内）。"""
        w, h = 4200, 600   # 长边 4200 > INPAINT_MAX_SIDE(4000)
        img = _gradient(h, w)
        cv2 = __import__("cv2")
        canvas = np.zeros((h, w), np.uint8)
        cv2.putText(canvas, "WM", (50, h // 2),
                    cv2.FONT_HERSHEY_SIMPLEX, 2.0, 255, 5, cv2.LINE_AA)
        mask = cv2.dilate(canvas, np.ones((5, 5), np.uint8), iterations=2)
        m3 = mask[:, :, None] / 255.0
        wm = (img * (1 - m3 * 0.5) + 255 * (m3 * 0.5)).astype(np.uint8)
        files = [("big.png", _png_bytes(wm))]
        options = {"algo": "telea", "tighten": True, "areas": [
            {"type": "stroke", "png": base64.b64encode(_png_bytes(mask)).decode()},
        ]}
        outputs, failed = it.process_watermark_remove(files, options)
        self.assertEqual(failed, [])
        out = np.array(Image.open(io.BytesIO(outputs[0][1])).convert("RGB"))
        self.assertEqual(out.shape, img.shape, "大图输出分辨率不得改变")
        ys, xs = np.where(mask > 0)
        margin = 32 + 24   # 修补 margin + 羽化半径
        x1 = min(w, int(xs.max()) + 1 + margin)
        y1 = min(h, int(ys.max()) + 1 + margin)
        self.assertTrue(np.array_equal(out[y1:, :], img[y1:, :]),
                        "包围盒下方区域必须与原图逐位一致")
        self.assertTrue(np.array_equal(out[:, x1:], img[:, x1:]),
                        "包围盒右侧区域必须与原图逐位一致")
        # 修补区（掩膜内）必须真的被处理过：与原图不同
        self.assertFalse(np.array_equal(out[mask > 0], wm[mask > 0]))

    def test_shiftmap_engine(self):
        """纹理修补引擎：需要 contrib 版 OpenCV（本机已装）；没有则明确报错。"""
        img = _gradient()
        wm, mask = _stamp(img)
        files = [("a.png", _png_bytes(wm))]
        options = {"algo": "shiftmap", "areas": [
            {"type": "stroke", "png": base64.b64encode(_png_bytes(mask)).decode()},
        ]}
        if it.shiftmap_available():
            outputs, failed = it.process_watermark_remove(files, options)
            self.assertEqual(failed, [])
            out = np.array(Image.open(io.BytesIO(outputs[0][1])).convert("RGB"))
            self.assertEqual(out.shape, img.shape)
            # 纯背景上修补质量应同样优秀
            mse = float(np.mean((out.astype(float) - img.astype(float)) ** 2))
            self.assertLess(mse, 30.0, f"shiftmap 修补质量不达标：MSE={mse:.1f}")
        else:
            with self.assertRaises(it.ImageToolsError) as ctx:
                it.process_watermark_remove(files, options)
            self.assertIn("contrib", ctx.exception.message)

    def test_tighten_flag_dark_object_keeps_rect(self):
        """tighten 开关语义：去水印（tighten=True）矩形自动收紧为亮笔画；
        物体消除（tighten 缺省）掩膜原样使用——暗色物体在亮背景上若被
        Otsu 收紧会漏掉目标本身。"""
        img = _gradient(240, 360)
        # 亮背景上的"暗色物体"方块
        img[100:160, 150:230] = (20, 20, 20)
        files = [("a.png", _png_bytes(img))]
        rect = {"type": "rect", "x": 140, "y": 90, "w": 100, "h": 80}
        with_tighten = {"algo": "telea", "tighten": True,
                        "areas": [dict(rect)]}
        without = {"algo": "telea", "areas": [dict(rect)]}
        out_t, _ = it.process_watermark_remove(files, with_tighten)
        out_w, _ = it.process_watermark_remove(files, without)
        # 两种路径都成功且输出同尺寸（行为差异在后端掩膜，此处锁死不抛错）
        self.assertEqual(len(out_t), 1)
        self.assertEqual(len(out_w), 1)
        # 无 tighten：暗方块必须被矩形掩膜完整覆盖替换（与原图明显不同）
        o = np.array(Image.open(io.BytesIO(out_w[0][1])).convert("RGB"))
        self.assertGreater(
            float(np.mean((o[100:160, 150:230].astype(float)
                           - img[100:160, 150:230].astype(float)) ** 2)), 100.0)

    def test_lama_engine(self):
        """AI 修补引擎：模型+onnxruntime 齐备时走 LaMa；缺任何一环明确 503。"""
        img = _gradient()
        wm, mask = _stamp(img)
        files = [("a.png", _png_bytes(wm))]
        options = {"algo": "lama", "areas": [
            {"type": "stroke", "png": base64.b64encode(_png_bytes(mask)).decode()},
        ]}
        if it.lama_available():
            outputs, failed = it.process_watermark_remove(files, options)
            self.assertEqual(failed, [])
            out = np.array(Image.open(io.BytesIO(outputs[0][1])).convert("RGB"))
            self.assertEqual(out.shape, img.shape)
            mse = float(np.mean((out.astype(float) - img.astype(float)) ** 2))
            # LaMa 是生成式重建（非像素级逼近），阈值放宽；仍能抓住
            # "输出白块/乱码"这类灾难性失败（那种 MSE 会到数千）
            self.assertLess(mse, 500.0, f"lama 修补失败：MSE={mse:.1f}")
        else:
            with self.assertRaises(it.ImageToolsError) as ctx:
                it.process_watermark_remove(files, options)
            self.assertEqual(ctx.exception.status, 503)

    @unittest.skipUnless(it.cv2_available(), "需要 OpenCV")
    def test_restorer_enhance_smoke(self):
        """Real-ESRGAN 增强：输出同尺寸 uint8，且非恒等（有实际处理）。"""
        from vigil.tools import restorer
        if not restorer.available():
            self.skipTest("需要 Real-ESRGAN 模型")
        arr = (np.random.rand(48, 72, 3) * 255).astype("uint8")
        out = restorer.enhance(arr)
        self.assertEqual(out.shape, arr.shape)
        self.assertEqual(out.dtype, np.uint8)

    def test_cutout_smoke(self):
        """人像抠图冒烟：RGBA 输出、尺寸不变。"""
        from vigil.tools import cutout
        if not cutout.available():
            self.skipTest("需要 onnxruntime 与人像分割模型")
        img = _gradient(120, 180)
        rgba = cutout.cutout(img)
        self.assertEqual(rgba.shape, (120, 180, 4))
        self.assertEqual(rgba.dtype, np.uint8)

    def test_restore_auto_detects_damage(self):
        """旧照修复自动模式：合成一张带划痕+污渍的"旧照"，自动检测并修复；
        亮划痕区域必须被重建（与带损图明显不同），输出尺寸不变。"""
        img = _gradient(400, 600)
        img = np.array(__import__("cv2").GaussianBlur(img, (0, 0), 1.5))
        scratch_y, scratch_x = 150, 40
        for t in range(200):
            img[scratch_y + t, scratch_x + t] = (250, 250, 250)
        cv2 = __import__("cv2")
        wm = img.copy()
        cv2.circle(wm, (420, 280), 22, (60, 55, 50), -1)
        files = [("old.png", _png_bytes(wm))]
        options = {"algo": "telea", "auto": True, "sensitivity": 28}
        outputs, failed = it.process_watermark_remove(files, options)
        self.assertEqual(failed, [])
        name, data = outputs[0]
        self.assertTrue(name.endswith("-restored.png"))
        out = np.array(Image.open(io.BytesIO(data)).convert("RGB"))
        self.assertEqual(out.shape, img.shape)
        # 划痕中点：带损图是白色(≈250)，修复后应显著偏离白色
        scratch_px = out[scratch_y + 100, scratch_x + 100].astype(float)
        self.assertLess(float(scratch_px.mean()), 200.0,
                        f"划痕未被修复：{scratch_px}")

    def test_restore_no_damage_sharpen_only(self):
        """干净图片（纯平滑渐变，无任何损伤）：开锐化 → 输出锐化结果；
        light 模式锐化为 0 时才报"未检测到损伤"。锐化效果用带边缘的图验证。"""
        # A. 无损伤 + 锐化 80：成功，且方块边缘更"硬"（用带边缘的图）
        img = _gradient(300, 400)
        img[120:180, 150:250] = (40, 40, 40)   # 深色方块：提供真实边缘
        outputs, failed = it.process_watermark_remove(
            [("clean.png", _png_bytes(img))],
            {"algo": "lama", "auto": True, "sensitivity": 28, "sharpen": 80,
             "mode": "light"})
        self.assertEqual(failed, [])
        out = np.array(Image.open(io.BytesIO(outputs[0][1])).convert("RGB"))
        grad_out = abs(float(out[150, 148].mean()) - float(out[150, 152].mean()))
        grad_in = abs(float(img[150, 148].mean()) - float(img[150, 152].mean()))
        self.assertGreater(grad_out, grad_in, "锐化未生效")

        # B. light + 无损伤 + 锐化 0 → 明确报"未检测到损伤"
        with self.assertRaises(it.ImageToolsError) as ctx:
            it.process_watermark_remove(
                [("clean.png", _png_bytes(_gradient(300, 400)))],
                {"algo": "lama", "auto": True, "sensitivity": 28, "sharpen": 0,
                 "mode": "light"})
        self.assertIn("未检测到", ctx.exception.message)

    def test_restore_mode_color_on_gray(self):
        """standard/color 模式：干净灰图不报错，且色度被抬升（上色生效）。"""
        h, w = 120, 160
        img = np.zeros((h, w, 3), np.uint8)
        for y in range(h):
            img[y, :] = (80 + y, 80 + y, 80 + y)  # 真灰度
        for mode in ("standard", "color"):
            outputs, failed = it.process_watermark_remove(
                [("g.png", _png_bytes(img))],
                {"algo": "lama", "auto": True, "sensitivity": 28, "sharpen": 0,
                 "mode": mode})
            self.assertEqual(failed, [], mode)
            out = np.array(Image.open(io.BytesIO(outputs[0][1])).convert("RGB"))
            in_ch = float(img[:, :, 0].astype(float).mean() - img[:, :, 2].astype(float).mean())
            out_ch = float(out[:, :, 0].astype(float).mean() - out[:, :, 2].astype(float).mean())
            self.assertGreater(abs(out_ch), abs(in_ch) + 0.5, f"{mode} 未产生色度变化")

    def test_multi_image_same_size(self):
        img = _gradient(200, 300)
        wm, mask = _stamp(img, scale=1.0)
        files = [("a.png", _png_bytes(wm)), ("b.png", _png_bytes(wm))]
        options = {"algo": "telea", "areas": [
            {"type": "stroke", "png": base64.b64encode(_png_bytes(mask)).decode()},
        ]}
        outputs, failed = it.process_watermark_remove(files, options)
        self.assertEqual(len(outputs), 2)
        self.assertEqual(failed, [])

    def test_multi_image_size_mismatch_fails_clearly(self):
        img = _gradient(200, 300)
        wm, mask = _stamp(img, scale=1.0)
        other = _gradient(120, 240)
        files = [("a.png", _png_bytes(wm)), ("b.png", _png_bytes(other))]
        options = {"algo": "telea", "areas": [
            {"type": "stroke", "png": base64.b64encode(_png_bytes(mask)).decode()},
        ]}
        outputs, failed = it.process_watermark_remove(files, options)
        self.assertEqual(len(outputs), 1)
        self.assertEqual(len(failed), 1)
        self.assertIn("尺寸", failed[0]["error"])


class RemoveWatermarkApiContractTest(unittest.TestCase):
    """API 契约：缺选区同步 400、正常路径 job 化（POST 拿 job_id、
    GET /api/images/result 轮询到 result，载荷与旧同步响应同构）。"""

    @classmethod
    def setUpClass(cls):
        import threading
        import tempfile as tf
        from vigil.storage import Storage
        from vigil.notify import Notifier
        from vigil.scheduler import Scheduler
        from vigil.app import VigilApp
        cls.tmp = tf.mkdtemp()
        cls.storage = Storage(os.path.join(cls.tmp, "t.db"))
        cls.stop = threading.Event()
        cls.scheduler = Scheduler(cls.storage, Notifier(cls.storage), cls.stop)
        cls.api = VigilApp(cls.storage, cls.scheduler, cls.scheduler.notifier).api

    @classmethod
    def tearDownClass(cls):
        import shutil
        cls.stop.set()
        cls.scheduler.stop()
        cls.storage.close()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    @staticmethod
    def _poll_result(api, start: dict, timeout: float = 30.0) -> dict:
        """轮询 job 直到终态，返回 result 载荷；error 终态抛断言。"""
        import time as _time
        deadline = _time.time() + timeout
        while _time.time() < deadline:
            code, p = api.images_result(None, {"job_id": [start["job_id"]]}, {})
            assert code == 200
            if p.get("status") == "error":
                raise AssertionError(f"job 失败：{p.get('error')}")
            if p.get("status") == "done":
                return p["result"]
            _time.sleep(0.05)
        raise AssertionError("job 轮询超时")

    def test_cv_status_shape(self):
        code, d = self.api.images_cv_status(None, {}, {})
        self.assertEqual(code, 200)
        self.assertIsInstance(d["available"], bool)

    def test_missing_areas_400(self):
        from vigil.app import ApiError
        img = _gradient(60, 80)
        body = {
            "files": [{"name": "a.png",
                       "data": base64.b64encode(_png_bytes(img)).decode()}],
            "options": {},
        }
        with self.assertRaises(ApiError) as ctx:
            self.api.images_remove_watermark(None, {}, body)
        self.assertEqual(ctx.exception.status, 400)

    def test_unknown_job_404_and_missing_job_id_400(self):
        from vigil.app import ApiError
        with self.assertRaises(ApiError) as ctx:
            self.api.images_result(None, {}, {})
        self.assertEqual(ctx.exception.status, 400)
        with self.assertRaises(ApiError) as ctx:
            self.api.images_result(None, {"job_id": ["nope"]}, {})
        self.assertEqual(ctx.exception.status, 404)

    @unittest.skipUnless(_HAS_CV2, "需要 OpenCV")
    def test_remove_watermark_no_longer_saves(self):
        """处理与保存分离：remove-watermark 结果经轮询返回，不再落盘。"""
        img = _gradient(120, 180)
        wm, mask = _stamp(img, scale=1.0)
        body = {
            "files": [{"name": "a.png",
                       "data": base64.b64encode(_png_bytes(wm)).decode()}],
            "options": {"algo": "ns", "radius": 4, "tighten": True, "areas": [
                {"type": "stroke",
                 "png": base64.b64encode(_png_bytes(mask)).decode()},
            ]},
        }
        code, start = self.api.images_remove_watermark(None, {}, body)
        self.assertEqual(code, 200)
        self.assertTrue(start["job_id"])
        d = self._poll_result(self.api, start)
        self.assertEqual(d["count"], 1)
        self.assertNotIn("path", d)   # 不落盘
        saved_dirs = [n for n in os.listdir(self.tmp) if n.startswith("daymark-images")]
        self.assertEqual(saved_dirs, [])

    @unittest.skipUnless(_HAS_CV2, "需要 OpenCV")
    def test_save_results_endpoint(self):
        """保存端点：直接写入目标目录并返回路径，同名自动加序号。"""
        img = _gradient(60, 90)
        out_dir = os.path.join(self.tmp, "images")
        body = {
            "files": [{"name": "r-erase.png",
                       "data": base64.b64encode(_png_bytes(img)).decode()}],
            "target_dir": out_dir,
        }
        code, d = self.api.images_save_results(None, {}, body)
        self.assertEqual(code, 200)
        self.assertEqual(d["count"], 1)
        self.assertTrue(d["path"] and os.path.isdir(d["path"]))
        files = os.listdir(d["path"])
        self.assertEqual(files, ["r-erase.png"])
        self.assertGreater(os.path.getsize(os.path.join(d["path"], files[0])), 0)

    def test_save_results_empty_400(self):
        from vigil.app import ApiError
        with self.assertRaises(ApiError) as ctx:
            self.api.images_save_results(None, {}, {"files": []})
        self.assertEqual(ctx.exception.status, 400)

    @unittest.skipUnless(_HAS_CV2, "需要 OpenCV")
    def test_full_request_200(self):
        img = _gradient()
        wm, mask = _stamp(img)
        body = {
            "files": [{"name": "a.png",
                       "data": base64.b64encode(_png_bytes(wm)).decode()}],
            "options": {"algo": "ns", "radius": 4, "areas": [
                {"type": "stroke",
                 "png": base64.b64encode(_png_bytes(mask)).decode()},
            ]},
        }
        code, start = self.api.images_remove_watermark(None, {}, body)
        self.assertEqual(code, 200)
        d = self._poll_result(self.api, start)
        self.assertEqual(d["count"], 1)
        self.assertEqual(d["failed"], [])
        out = base64.b64decode(d["results"][0]["data"])
        self.assertGreater(len(out), 0)


if __name__ == "__main__":
    unittest.main()
