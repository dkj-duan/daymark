"""资源路径契约：仓库根 / 模型候选 / 托盘图标 / 静态目录。

**为什么要锁这些**：2026-10 目录重构把扁平模块收进同名子包，`__file__`
到根的层数变了，一批「自己数层数」的路径推算静默失配——托盘没图标、
5 个 AI 模型 `available()` 恒 False、旧数据迁移不触发。这类失败都有兜底，
不报错、只降级，所以必须靠测试把「根在哪」钉住（见 vigil/paths.py）。
"""
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil import paths

try:
    from PIL import Image  # noqa: F401
    _HAS_PIL = True
except ImportError:
    _HAS_PIL = False


class PathsRootTest(unittest.TestCase):
    """根的三条关系：包目录、仓库根、静态/模型/资源目录。"""

    def test_package_root_is_vigil_package(self):
        self.assertEqual(os.path.basename(paths.package_root()), "vigil")
        self.assertTrue(os.path.isfile(
            os.path.join(paths.package_root(), "__init__.py")))

    def test_repo_root_contains_package(self):
        self.assertEqual(paths.repo_root(), os.path.dirname(paths.package_root()))
        self.assertTrue(os.path.isdir(os.path.join(paths.repo_root(), "vigil")))
        self.assertTrue(os.path.isdir(os.path.join(paths.repo_root(), "tests")))

    def test_dev_app_dir_is_repo_root(self):
        """开发态（非打包）应用基目录 = 仓库根——旧数据迁移靠它定位 data/vigil.db。"""
        if paths.is_frozen():
            self.skipTest("打包态不适用")
        self.assertEqual(paths.app_dir(), paths.repo_root())
        self.assertEqual(paths.assets_dir(), os.path.join(paths.repo_root(), "assets"))
        self.assertEqual(paths.static_dir(), os.path.join(paths.package_root(), "static"))
        self.assertEqual(paths.models_dir(), os.path.join(paths.repo_root(), "models"))

    def test_static_dir_is_built_frontend(self):
        """静态目录必须是构建产物所在（小窗兜底页与 index.html 都在这里）。"""
        self.assertTrue(os.path.isdir(paths.static_dir()))
        self.assertTrue(os.path.isfile(os.path.join(paths.static_dir(), "index.html")))


class ModelDirsTest(unittest.TestCase):
    """模型候选顺序：<data_dir>/bin → 打包资源 → 仓库 models/。"""

    def test_candidate_order_and_dev_tail(self):
        dirs = paths.model_dirs()
        self.assertEqual(dirs[-1], os.path.join(paths.repo_root(), "models"),
                         "开发态最后一个候选必须是仓库 models/")

    def test_data_dir_prepended(self):
        dirs = paths.model_dirs(r"X:\data")
        self.assertEqual(dirs[0], os.path.join(r"X:\data", "bin"))
        self.assertEqual(dirs[-1], os.path.join(paths.repo_root(), "models"))

    def test_empty_data_dir_skips_bin(self):
        self.assertNotIn(os.path.join("", "bin"), paths.model_dirs(""))

    def test_engine_candidates_point_at_repo_models(self):
        """5 个推理引擎的候选路径必须落在仓库 models/（重构曾算成 vigil/models/）。"""
        from vigil.tools import (colorizer, cutout, face_restorer, lama,
                                 restorer)
        expected = {
            colorizer: "colorize.onnx",
            lama: "lama_fp32.onnx",
            cutout: "u2net_human_seg.onnx",
            restorer: "realesrgan_x4.onnx",
        }
        for mod, name in expected.items():
            with self.subTest(mod=mod.__name__):
                want = os.path.join(paths.models_dir(), name)
                self.assertIn(want, mod._candidates())
                if os.path.isfile(want):
                    self.assertEqual(mod.model_path(), want)

        for name in (face_restorer._GFP_NAME, face_restorer._YU_NAME):
            with self.subTest(mod="face_restorer", name=name):
                want = os.path.join(paths.models_dir(), name)
                self.assertIn(want, face_restorer._candidates(name))

    def test_available_matches_model_presence(self):
        """模型在盘上就必须可用——曾经「文件在、available() 恒 False」。"""
        from vigil.tools import colorizer, cutout, face_restorer, lama, restorer
        for mod in (colorizer, lama, cutout, restorer, face_restorer):
            with self.subTest(mod=mod.__name__):
                found = (mod.model_path() if hasattr(mod, "model_path")
                         else mod.gfpgan_path())
                if found:
                    self.assertTrue(mod.available())

    def test_dest_model_path_under_data_dir(self):
        """应用内下载落点：数据目录 bin/（传空则回落到仓库 models/）。"""
        from vigil.tools import colorizer
        self.assertEqual(
            colorizer.dest_model_path(r"X:\data"),
            os.path.join(r"X:\data", "bin", "colorize.onnx"))
        self.assertEqual(
            colorizer.dest_model_path(),
            os.path.join(paths.models_dir(), "colorize.onnx"))


class TrayIconTest(unittest.TestCase):
    """托盘图标必须能定位到真实文件并解码出图像（否则托盘只剩降级菜单）。"""

    def test_icon_path_resolves(self):
        from vigil.desktop import _daymark_icon_path
        p = _daymark_icon_path()
        self.assertIsNotNone(p, "托盘图标定位失败（assets/ 与 vigil/static/ 都没找到）")
        self.assertTrue(os.path.isfile(p))

    @unittest.skipUnless(_HAS_PIL, "需要 Pillow")
    def test_tray_image_loads(self):
        from vigil.desktop import tray_icon_image
        im = tray_icon_image()
        self.assertIsNotNone(im, "托盘图标加载失败（pystray 会退化成无图标托盘）")
        self.assertEqual(im.size, (64, 64))
        self.assertEqual(im.mode, "RGBA")


class ConsumerWiringTest(unittest.TestCase):
    """其余消费点也要走 paths（改了根就一起改，别各算各的）。"""

    def test_web_pages_static_dir(self):
        from vigil import web_pages
        self.assertEqual(web_pages.STATIC_DIR, paths.static_dir())

    def test_app_base_dir_is_repo_root_in_dev(self):
        from vigil.desktop.runtime import app_base_dir
        if paths.is_frozen():
            self.skipTest("打包态不适用")
        self.assertEqual(app_base_dir(), paths.repo_root())

    def test_autostart_points_at_existing_entry(self):
        """自启命令里的入口脚本必须真实存在（desktop.py 在仓库根）。"""
        from vigil import autostart
        if not autostart.supported():
            self.skipTest("非 Windows")
        cmd = autostart._command()
        m = re.search(r'"([^"]*desktop\.py)"', cmd)
        self.assertIsNotNone(m, f"自启命令里没有 desktop.py：{cmd}")
        self.assertTrue(os.path.isfile(m.group(1)), f"自启指向不存在的入口：{m.group(1)}")


class NoManualRootMathTest(unittest.TestCase):
    """架构守卫：根一律由 paths 推出，`vigil/` 内不许再自己数 __file__ 层数。"""

    _PATTERN = re.compile(
        r"os\.path\.dirname\(\s*os\.path\.dirname\(\s*os\.path\.abspath\(\s*__file__")

    def test_no_two_level_file_math_inside_package(self):
        pkg = paths.package_root()
        offenders = []
        for root, _dirs, files in os.walk(pkg):
            for fn in files:
                if not fn.endswith(".py"):
                    continue
                path = os.path.join(root, fn)
                if path == os.path.join(pkg, "paths.py"):
                    continue
                with open(path, encoding="utf-8") as f:
                    for i, line in enumerate(f, 1):
                        if self._PATTERN.search(line):
                            offenders.append(f"{path}:{i}")
        self.assertFalse(
            offenders,
            "以下位置自己数 __file__ 层数定位仓库根——请改用 vigil.paths：\n  "
            + "\n  ".join(offenders))


if __name__ == "__main__":
    unittest.main()
