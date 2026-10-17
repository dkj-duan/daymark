"""发布脚本契约：--lite 的产物名/清单名与 make_manifest 解析保持一致。

轻量包必须和完整包并行存在（VigilSetup-lite-<版本>.exe），且不能覆盖
update.json——否则应用内自动更新会把已装完整版换成轻量版。
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class ReleaseLiteContractTest(unittest.TestCase):
    def _read(self, rel):
        with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
            return f.read()

    def test_lite_flag_contract(self):
        release = self._read(os.path.join("tools", "release.py"))
        for text in ("--lite", "VigilSetup-lite-", "update-lite.json",
                     "VIGIL_PACK_MODE", "PACK_TAG=-lite"):
            self.assertIn(text, release)
        iss = self._read(os.path.join("installer", "vigil.iss"))
        self.assertIn("OutputBaseFilename=VigilSetup{#PACK_TAG}-{#APP_VERSION}", iss)
        bat = self._read("build_desktop.bat")
        self.assertIn("PACK_TAG_ARG=/DPACK_TAG=-lite", bat)
        self.assertIn("VigilSetup%PACK_TAG%-%APPVER%.exe", bat)
        manifest = self._read(os.path.join("tools", "make_manifest.py"))
        self.assertIn(r"VigilSetup-(?:lite-)?(.+?)\.exe", manifest)

    def test_make_manifest_accepts_full_and_lite_names(self):
        for name in ("VigilSetup-9.9.9.exe", "VigilSetup-lite-9.9.9.exe"):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as tmp:
                installer = os.path.join(tmp, name)
                out = os.path.join(tmp, "manifest.json")
                with open(installer, "wb") as f:
                    f.write(b"x")
                subprocess.run(
                    [sys.executable, os.path.join(ROOT, "tools", "make_manifest.py"),
                     installer, "--out", out],
                    check=True, capture_output=True)
                with open(out, encoding="utf-8") as f:
                    data = json.load(f)
                self.assertEqual(data["version"], "9.9.9")
                self.assertTrue(data["url"].endswith(f"/{name}"))


if __name__ == "__main__":
    unittest.main()
