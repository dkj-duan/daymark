"""发布脚本契约：--lite 的产物名/清单名与 make_manifest 解析保持一致。

轻量包必须和完整包并行存在（DaymarkSetup-lite-<版本>.exe），且不能覆盖
update.json——否则应用内自动更新会把已装完整版换成轻量版。
"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from vigil import __version__

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class ReleaseLiteContractTest(unittest.TestCase):
    def _read(self, rel):
        with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
            return f.read()

    def test_lite_flag_contract(self):
        release = self._read(os.path.join("tools", "release.py"))
        for text in ("--lite", "--slim", "DaymarkSetup-lite-", "update-lite.json",
                     "DaymarkSetup-slim-", "update-slim.json",
                     "VIGIL_PACK_MODE", "PACK_TAG=-lite", "PACK_TAG=-slim"):
            self.assertIn(text, release)
        iss = self._read(os.path.join("installer", "vigil.iss"))
        self.assertIn("OutputBaseFilename=DaymarkSetup{#PACK_TAG}-{#APP_VERSION}", iss)
        bat = self._read("build_desktop.bat")
        self.assertIn("PACK_TAG_ARG=/DPACK_TAG=-lite", bat)
        self.assertIn("PACK_TAG_ARG=/DPACK_TAG=-slim", bat)
        self.assertIn("DaymarkSetup%PACK_TAG%-%APPVER%.exe", bat)
        manifest = self._read(os.path.join("tools", "make_manifest.py"))
        self.assertIn(r"(?:Daymark|Vigil)Setup-(?:(?:lite|slim)-)?(.+?)\.exe", manifest)

    def test_make_manifest_accepts_full_and_lite_names(self):
        for name in ("DaymarkSetup-9.9.9.exe", "DaymarkSetup-lite-9.9.9.exe",
                     "DaymarkSetup-slim-9.9.9.exe",
                     "VigilSetup-9.9.9.exe", "VigilSetup-lite-9.9.9.exe"):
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

    def test_make_manifest_accepts_beta_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            installer = os.path.join(tmp, "DaymarkSetup-slim-2.6.0-beta.1.exe")
            out = os.path.join(tmp, "manifest.json")
            with open(installer, "wb") as f:
                f.write(b"beta")
            subprocess.run(
                [sys.executable, os.path.join(ROOT, "tools", "make_manifest.py"),
                 installer, "--notes", "beta test", "--out", out],
                check=True, capture_output=True)
            with open(out, encoding="utf-8") as f:
                data = json.load(f)
            self.assertEqual(data["version"], "2.6.0-beta.1")
            self.assertEqual(data["channel"], "slim")

    @unittest.skipUnless(shutil.which('node'), '需要 Node.js 读取前端更新日志')
    def test_new_manifest_uses_release_data_instead_of_previous_notes(self):
        with tempfile.TemporaryDirectory() as tmp:
            installer = Path(tmp) / f'DaymarkSetup-{__version__}.exe'
            installer.write_bytes(b'package')
            out = Path(tmp) / 'manifest.json'
            out.write_text('{"notes":"stale"}', encoding='utf-8')
            subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'make_manifest.py'), str(installer),
                            '--out', str(out)], check=True, capture_output=True)
            actual = json.loads(out.read_text(encoding='utf-8'))
            expected = subprocess.check_output(['node', os.path.join(ROOT, 'frontend', 'scripts', 'release-data.mjs'),
                                                'notes', __version__], encoding='utf-8').strip()
            self.assertTrue(expected)
            self.assertEqual(actual['notes'], expected)

    @unittest.skipUnless(shutil.which('node'), '需要 Node.js 校验构建产物')
    def test_rejects_stale_changelog_selected_by_main_entry(self):
        with tempfile.TemporaryDirectory() as tmp:
            static = Path(tmp)
            assets = static / 'assets'
            assets.mkdir()
            (static / 'index.html').write_text('<script type="module" src="/static/assets/main-test.js"></script>')
            (assets / 'main-test.js').write_text('import("./ChangelogPage-old.js")')
            (assets / 'ChangelogPage-old.js').write_text('const releases=[{version:"0.0.0",date:"2026-12-02",title:"old"}]')
            result = subprocess.run(['node', os.path.join(ROOT, 'frontend', 'scripts', 'release-data.mjs'),
                                     'verify', __version__, str(static)], capture_output=True, encoding='utf-8')
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('运行目录加载的更新日志与源码不一致', result.stderr)


if __name__ == "__main__":
    unittest.main()
