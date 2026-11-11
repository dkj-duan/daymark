"""桌面浏览器桥：允许网页并报告系统打开失败。"""
import types
import unittest
from unittest import mock

from vigil.desktop.jsapi import _make_js_api_class


class DesktopExternalLinksTest(unittest.TestCase):
    def setUp(self):
        self.api = _make_js_api_class(types.SimpleNamespace())()

    def test_http_links_open_in_browser(self):
        with mock.patch("webbrowser.open", return_value=True) as opener:
            self.assertEqual(self.api.open_external_url("https://example.com/a"), {"ok": True})
        opener.assert_called_once_with("https://example.com/a", new=2)

    def test_other_protocols_are_rejected(self):
        with mock.patch("webbrowser.open") as opener:
            for address in ("file:///a", "javascript:alert(1)", "https://", "not a url"):
                self.assertFalse(self.api.open_external_url(address)["ok"])
        opener.assert_not_called()

    def test_browser_failure_is_reported(self):
        with mock.patch("webbrowser.open", return_value=False):
            self.assertFalse(self.api.open_external_url("http://example.com")["ok"])
