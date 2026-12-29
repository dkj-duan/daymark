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

    def test_semver_prerelease_ordering(self):
        self.assertGreater(updater._ver_key("2.6.0-beta.1"), updater._ver_key("2.5.0"))
        self.assertGreater(updater._ver_key("2.6.0-beta.2"), updater._ver_key("2.6.0-beta.1"))
        self.assertGreater(updater._ver_key("2.6.0-rc.1"), updater._ver_key("2.6.0-beta.2"))
        self.assertGreater(updater._ver_key("2.6.0"), updater._ver_key("2.6.0-beta.1"))
        self.assertGreater(updater._ver_key("2.6.0"), updater._ver_key("2.6.0-rc.1"))


class CheckUpdateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def _check(self, manifest: dict, current: str = "1.0.2") -> dict:
        url = _manifest_url(self.tmp, manifest)
        with patch.object(updater, "current_version", return_value=current):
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

    def test_beta_upgrades_to_next_beta_and_stable(self):
        self.assertTrue(self._check({"version": "2.6.0-beta.2", "url": "http://x/v.exe"}, current="2.6.0-beta.1")["has_update"])
        self.assertTrue(self._check({"version": "2.6.0", "url": "http://x/v.exe"}, current="2.6.0-beta.1")["has_update"])
        self.assertFalse(self._check({"version": "2.6.0-beta.1", "url": "http://x/v.exe"}, current="2.6.0")["has_update"])

    def test_prerelease_branch_urls_and_toggle(self):
        dev_urls = updater.manifest_urls_for_channel("slim", branch="dev")
        self.assertTrue(any("/raw/dev/update-slim.json" in u for u in dev_urls))
        self.assertTrue(any("?ref=dev" in u for u in dev_urls))

        stable_m = {
            "version": "2.5.0", "channel": "slim", "notes": "stable",
            "url": "https://example.com/2.5.0.exe", "fallback_urls": [],
            "size": 100, "published_at": "2026-12-28", "sha256": "",
            "is_prerelease": False, "source_branch": "master",
        }
        beta_m = {
            "version": "2.6.0-beta.1", "channel": "slim", "notes": "beta",
            "url": "https://example.com/2.6.0-beta.1.exe", "fallback_urls": [],
            "size": 100, "published_at": "2026-12-28", "sha256": "",
            "is_prerelease": True, "source_branch": "dev",
        }

        def fake_fetch(url=None, timeout=10, *, channel=None, branch="master"):
            return beta_m if branch == "dev" else stable_m

        with patch.object(updater, "current_version", return_value="2.5.0"), \
             patch.object(updater, "fetch_manifest", side_effect=fake_fetch):
            # 未开启测试版开关：仅比对 master，不提示 beta
            r_off = updater.check_update(channel="slim", include_prerelease=False)
            self.assertFalse(r_off["has_update"])
            self.assertEqual(r_off["latest"], "2.5.0")

            # 开启测试版开关：同时比对 master 与 dev，提示 2.6.0-beta.1
            r_on = updater.check_update(channel="slim", include_prerelease=True)
            self.assertTrue(r_on["has_update"])
            self.assertEqual(r_on["latest"], "2.6.0-beta.1")
            self.assertTrue(r_on["is_prerelease"])
            self.assertEqual(r_on["source_branch"], "dev")

        # 正式版发布到 2.6.0 后，即便开启测试版开关也会自动选出更高的 2.6.0 正式版
        stable_260 = {**stable_m, "version": "2.6.0", "url": "https://example.com/2.6.0.exe"}

        def fake_fetch_260(url=None, timeout=10, *, channel=None, branch="master"):
            return beta_m if branch == "dev" else stable_260

        with patch.object(updater, "current_version", return_value="2.6.0-beta.1"), \
             patch.object(updater, "fetch_manifest", side_effect=fake_fetch_260):
            r_grad = updater.check_update(channel="slim", include_prerelease=True)
            self.assertTrue(r_grad["has_update"])
            self.assertEqual(r_grad["latest"], "2.6.0")
            self.assertFalse(r_grad["is_prerelease"])
            self.assertEqual(r_grad["source_branch"], "master")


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

    def test_bat_silent_mode_includes_inno_silent_flags(self):
        import unittest.mock as mock
        installer = os.path.join(self.tmp, "DaymarkSetup-slim-9.9.9.exe")
        with mock.patch("subprocess.Popen"):
            updater.launch_install(
                installer,
                app_exe=r"C:\Program Files\Daymark\Daymark.exe",
                silent=True,
            )
        with open(installer + "_upgrade.bat", "rb") as f:
            text = f.read().decode("gbk")
        self.assertIn("/SILENT /SUPPRESSMSGBOXES /NORESTART /CLOSEAPPLICATIONS /SP-", text)
        self.assertNotIn("/VERYSILENT", text)


class ChannelAndFallbackTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def test_manifest_urls_for_channel_cover_gitee_and_github(self):
        slim_urls = updater.manifest_urls_for_channel("slim")
        self.assertTrue(any("gitee.com" in u and u.endswith("update-slim.json") for u in slim_urls))
        self.assertTrue(any("githubusercontent.com" in u and u.endswith("update-slim.json") for u in slim_urls))
        full_urls = updater.manifest_urls_for_channel("full")
        self.assertTrue(all(u.endswith("update.json") for u in full_urls))

    def test_effective_channel_respects_explicit_and_source_default(self):
        self.assertEqual(updater.effective_channel("lite"), "lite")
        self.assertEqual(updater.effective_channel("full"), "full")
        with patch.object(updater, "detect_pack_mode", return_value="source"):
            self.assertEqual(updater.effective_channel("auto"), "slim")
        with patch.object(updater, "detect_pack_mode", return_value="lite"):
            self.assertEqual(updater.effective_channel("auto"), "lite")

    def test_download_fallback_and_cache_reuse_and_cancel(self):
        import threading
        src = os.path.join(self.tmp, "good.exe")
        payload = b"Daymark-v2.4.5-installer" * 512
        with open(src, "wb") as f:
            f.write(payload)
        digest = hashlib.sha256(payload).hexdigest()
        dest = os.path.join(self.tmp, "DaymarkSetup-slim-2.4.5.exe")

        # 主源不存在，自动回退到 fallback_urls
        bad_uri = _file_uri(os.path.join(self.tmp, "missing.exe"))
        got = updater.download_installer(
            bad_uri, dest=dest, sha256=digest, fallback_urls=[_file_uri(src)]
        )
        self.assertEqual(got, dest)
        self.assertTrue(os.path.isfile(dest))

        # 缓存复用：即使主源不可用，本地同路径且 sha256 匹配时直接命中缓存
        calls = []
        got2 = updater.download_installer(
            bad_uri, dest=dest, sha256=digest,
            progress_cb=lambda d, t: calls.append((d, t)),
        )
        self.assertEqual(got2, dest)
        self.assertEqual(calls[-1], (len(payload), len(payload)))

        # 取消下载：预先置位 cancel_event 立即抛 DownloadCancelled
        cancel_ev = threading.Event()
        cancel_ev.set()
        dest3 = os.path.join(self.tmp, "cancelled.exe")
        with self.assertRaises(updater.DownloadCancelled):
            updater.download_installer(_file_uri(src), dest=dest3, cancel_event=cancel_ev)
        self.assertFalse(os.path.isfile(dest3))


class UpdateApiTest(unittest.TestCase):
    def setUp(self):
        from vigil.storage import Storage
        from vigil.notify import Notifier
        from vigil.api import Api
        self.tmp = tempfile.mkdtemp()
        self.storage = Storage(os.path.join(self.tmp, "vigil.db"))
        self.api = Api(self.storage, scheduler=None, notifier=Notifier(self.storage))

    def tearDown(self):
        self.storage.close()

    def test_state_check_skip_and_settings(self):
        code, st = self.api.handle("GET", "/api/update/state", {}, {})
        self.assertEqual(code, 200)
        self.assertEqual(st["config"]["install_mode"], "silent")
        self.assertEqual(st["config"]["channel"], "auto")

        installer = os.path.join(self.tmp, "DaymarkSetup-slim-9.9.9.exe")
        with open(installer, "wb") as f:
            f.write(b"payload")
        sha = hashlib.sha256(b"payload").hexdigest()
        m_url = _manifest_url(self.tmp, {
            "version": "9.9.9",
            "channel": "slim",
            "notes": "测试新版说明",
            "url": _file_uri(installer),
            "size": 7,
            "published_at": "2026-12-25",
            "sha256": sha,
        })
        with patch.object(updater, "current_version", return_value="2.4.4"):
            code, res = self.api.handle("GET", "/api/update/check", {"url": [m_url], "manual": ["1"]}, {})
        self.assertEqual(code, 200)
        self.assertTrue(res["ok"])
        self.assertTrue(res["has_update"])
        self.assertEqual(res["notes"], "测试新版说明")

        # 跳过此版本
        code, sk = self.api.handle("POST", "/api/update/skip", {}, {"version": "9.9.9"})
        self.assertEqual(code, 200)
        self.assertEqual(sk["skipped_version"], "9.9.9")
        _, st2 = self.api.handle("GET", "/api/update/state", {}, {})
        self.assertTrue(st2["last_check"]["skipped"])

        # 通过 /api/settings 保存 updater 配置
        code, _ = self.api.handle("POST", "/api/settings", {}, {
            "updater": {
                "auto_check": False,
                "auto_download": True,
                "channel": "lite",
                "install_mode": "wizard",
                "skipped_version": "",
            }
        })
        self.assertEqual(code, 200)
        _, st3 = self.api.handle("GET", "/api/update/state", {}, {})
        self.assertFalse(st3["config"]["auto_check"])
        self.assertTrue(st3["config"]["auto_download"])
        self.assertEqual(st3["config"]["channel"], "lite")
        self.assertEqual(st3["config"]["install_mode"], "wizard")


if __name__ == "__main__":
    unittest.main()
