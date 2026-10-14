"""人脸修复引擎：检测兜底与无人脸时原样返回。"""
import importlib.util
import os
import sys
import unittest

# 缺可选依赖时整文件 skip：导入期报错会被 unittest 计成 error，
# 淹没真实的回归失败（README「已知边界」承诺的是 skip）。
if importlib.util.find_spec("numpy") is None:
    raise unittest.SkipTest("本机未安装 numpy")

import numpy as np  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil.tools import face_restorer as fr


class FaceRestorerTest(unittest.TestCase):
    def test_available_reports_models(self):
        st = fr.available()
        self.assertIsInstance(st, bool)
        self.assertTrue(os.path.isfile(fr.gfpgan_path()) or not st)

    def test_enhance_faces_no_face_returns_copy(self):
        """纯色图应检测不到人脸，返回同尺寸图。"""
        if not fr.available():
            self.skipTest("GFPGAN 模型未安装")
        img = np.full((120, 100, 3), 180, np.uint8)
        out = fr.enhance_faces(img)
        self.assertEqual(out.shape, img.shape)

    def test_enhance_faces_on_synthetic_keeps_shape(self):
        """合成“脸”（肤色圆+五官）跑通管线不抛错、尺寸不变。"""
        if not fr.available():
            self.skipTest("GFPGAN 模型未安装")
        img = np.full((240, 200, 3), 40, np.uint8)
        yy, xx = np.mgrid[0:240, 0:200]
        face = ((yy - 120) ** 2 / 80.0 ** 2 + (xx - 100) ** 2 / 60.0 ** 2) <= 1
        img[face] = (200, 160, 140)
        img[100:110, 70:90] = (30, 30, 30)
        img[100:110, 110:130] = (30, 30, 30)
        img[140:150, 90:110] = (120, 60, 60)
        out = fr.enhance_faces(img)
        self.assertEqual(out.shape, img.shape)


if __name__ == "__main__":
    unittest.main()
