"""自更新模块单测：清单归一化 / 版本比较 / 下载校验。全部走本地 file://，不联网。"""
import base64
import hashlib
import json
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil import updater


def _manifest_url(tmpdir, data: dict) -> str:
    path = os.path.join(tmpdir, "update_%s.json" % hashlib.sha1(
        json.dumps(data, sort_keys=True).encode()).hexdigest()[:10])
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f)
    return _file_uri(path)


def _file_uri(path: str) -> str:
    import pathlib
    return pathlib.Path(path).as_uri()


class ManifestTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def test_null_fields_normalized_to_empty(self):
        # JSON 里显式 null 不应变成字符串 "None"（否则 sha256 会拿 "None" 去校验，必然失败）
        url = _manifest_url(self.tmp, {"version": "1.0.3", "notes": None,
                                       "url": None, "sha256": None})
        m = updater.fetch_manifest(url)
        self.assertEqual(m["version"], "1.0.3")
        self.assertEqual(m["notes"], "")
        self.assertEqual(m["url"], "")
        self.assertEqual(m["sha256"], "")

    def test_gitee_contents_api_form(self):
        inner = {"version": "1.0.4", "notes": "n", "url": "http://x/v.exe", "sha256": ""}
        wrapped = {"encoding": "base64",
                   "content": base64.b64encode(json.dumps(inner).encode()).decode()}
        m = updater.fetch_manifest(_manifest_url(self.tmp, wrapped))
        self.assertEqual(m["version"], "1.0.4")
        self.assertEqual(m["url"], "http://x/v.exe")

    def test_whitespace_sha256_treated_as_absent(self):
        url = _manifest_url(self.tmp, {"version": "1.0.3", "sha256": "   "})
        m = updater.fetch_manifest(url)
        self.assertEqual(m["sha256"], "")


class VerTupleTest(unittest.TestCase):
    def test_versions(self):
        self.assertEqual(updater._ver_tuple("1.0.2"), (1, 0, 2))
        self.assertEqual(updater._ver_tuple("1.0.10-rc1"), (1, 0, 10))
        self.assertEqual(updater._ver_tuple("v1.2"), (1, 2, 0))
        self.assertEqual(updater._ver_tuple(""), (0, 0, 0))

    def test_10_10_gt_10_2(self):
        self.assertGreater(updater._ver_tuple("1.0.10"), updater._ver_tuple("1.0.2"))


class CheckUpdateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def _check(self, manifest: dict) -> dict:
        url = _manifest_url(self.tmp, manifest)
        with patch.object(updater, "current_version", return_value="1.0.2"):
            return updater.check_update(url)

    def test_newer_version(self):
        res = self._check({"version": "1.0.10", "url": "http://x/v.exe"})
        self.assertTrue(res["has_update"])

    def test_same_version(self):
        res = self._check({"version": "1.0.2", "url": "http://x/v.exe"})
        self.assertFalse(res["has_update"])

    def test_higher_version_without_url(self):
        res = self._check({"version": "9.0.0", "url": ""})
        self.assertFalse(res["has_update"])


class DownloadVerifyTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.src = os.path.join(self.tmp, "src.bin")
        self.payload = b"Vigil-installer-payload" * 1024
        with open(self.src, "wb") as f:
            f.write(self.payload)
        self.digest = hashlib.sha256(self.payload).hexdigest()

    def test_sha256_match_keeps_file(self):
        dest = os.path.join(self.tmp, "ok.exe")
        got = updater.download_installer(_file_uri(self.src), dest=dest, sha256=self.digest)
        self.assertEqual(got, dest)
        self.assertTrue(os.path.isfile(dest))

    def test_sha256_mismatch_raises_and_cleans(self):
        dest = os.path.join(self.tmp, "bad.exe")
        with self.assertRaises(ValueError):
            updater.download_installer(_file_uri(self.src), dest=dest, sha256="ab" * 32)
        self.assertFalse(os.path.isfile(dest))

    def test_empty_sha256_skips_verify(self):
        dest = os.path.join(self.tmp, "nohash.exe")
        updater.download_installer(_file_uri(self.src), dest=dest, sha256="")
        self.assertTrue(os.path.isfile(dest))


@unittest.skipIf(os.name != "nt", "仅 Windows")
class LaunchInstallTest(unittest.TestCase):
    """升级脚本生成：等待应用退出 → 弹出安装向导；重启交给安装器 [Run] 段。"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def _generate(self, app_exe):
        import unittest.mock as mock
        installer = os.path.join(self.tmp, "DaymarkSetup-9.9.9.exe")
        with mock.patch("subprocess.Popen"):
            updater.launch_install(installer, app_exe=app_exe)
        with open(installer + "_upgrade.bat", "rb") as f:
            return f.read().decode("gbk")

    def test_bat_waits_then_opens_wizard(self):
        text = self._generate(r"C:\Program Files\Daymark\Daymark.exe")
        self.assertIn("ping -n 2 127.0.0.1 >nul", text)          # 无控制台可用 sleep
        self.assertNotIn("timeout ", text)                        # timeout 在分离进程会立即失败
        self.assertIn(":wait", text)
        self.assertIn(":run", text)
        self.assertIn('tasklist /FI "IMAGENAME eq Daymark.exe"', text)
        # 弹出安装向导：不允许静默参数；重启交给安装器 postinstall
        self.assertNotIn("/VERYSILENT", text)
        self.assertNotIn("/SILENT", text)
        self.assertNotIn("start \"\" " + chr(34) + r"C:\Program Files\Daymark\Daymark.exe" + chr(34), text)
        installer = os.path.join(self.tmp, "DaymarkSetup-9.9.9.exe")
        self.assertIn('start "" ' + chr(34) + installer + chr(34), text)
        self.assertIn('del "%~f0"', text)
        # bat 用 CRLF 行尾
        self.assertIn("\r\n", text)

    def test_bat_dev_mode_no_wait(self):
        text = self._generate(None)
        self.assertNotIn(":wait", text)
        self.assertNotIn("tasklist", text)
        self.assertIn("ping -n 3", text)
        self.assertIn('start "" ', text)

    def test_bat_gbk_decodable_and_self_delete(self):
        text = self._generate(r"C:\Program Files\Daymark\Daymark.exe")
        self.assertIn('del "%~f0"', text)


if __name__ == "__main__":
    unittest.main()
