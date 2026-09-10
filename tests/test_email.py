"""邮件通知功能测试：验证 _email 方法的各个分支。"""
import os
import sys
import unittest
from unittest.mock import patch, MagicMock, PropertyMock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil.notify import Notifier


class EmailNotifierTest(unittest.TestCase):
    def setUp(self):
        self.storage = MagicMock()
        self.storage.get_setting.return_value = {}
        self.storage.recent_beats.return_value = []
        self.storage.uptime_map.return_value = {}
        self.notifier = Notifier(self.storage, dashboard_url="http://localhost:8686")

    def test_email_disabled(self):
        """邮件未启用时不发送。"""
        mail = {"enabled": False, "to": "test@example.com"}
        self.storage.get_setting.return_value = {"email": mail}
        results = self.notifier.dispatch(
            {"id": 1, "name": "test"}, "test", "msg", None)
        # 没有 email 渠道
        self.assertFalse(any(r[0] == "email" for r in results))

    def test_email_no_to(self):
        """收件人为空时不发送。"""
        mail = {"enabled": True, "to": ""}
        self.storage.get_setting.return_value = {"email": mail}
        results = self.notifier.dispatch(
            {"id": 1, "name": "test"}, "test", "msg", None)
        self.assertFalse(any(r[0] == "email" for r in results))

    def test_email_no_host(self):
        """未配置 SMTP 服务器时返回错误。"""
        mail = {"enabled": True, "to": "test@example.com"}
        self.storage.get_setting.return_value = {"email": mail}
        results = self.notifier.dispatch(
            {"id": 1, "name": "test"}, "test", "msg", None)
        email_result = [r for r in results if r[0] == "email"]
        self.assertEqual(len(email_result), 1)
        self.assertIn("未配置 SMTP 服务器", email_result[0][1])

    @patch("vigil.notify.smtplib.SMTP_SSL")
    def test_email_ssl_success(self, mock_smtp):
        """SSL 连接成功发送。"""
        mock_server = MagicMock()
        mock_smtp.return_value = mock_server

        mail = {"enabled": True, "to": "test@example.com", "host": "smtp.example.com",
                "port": 465, "ssl": True, "user": "user", "password": "pass"}
        self.storage.get_setting.return_value = {"email": mail}
        results = self.notifier.dispatch(
            {"id": 1, "name": "test"}, "test", "msg", None)
        email_result = [r for r in results if r[0] == "email"]
        self.assertEqual(email_result[0][1], "ok")
        mock_smtp.assert_called_once()

    @patch("vigil.notify.smtplib.SMTP")
    def test_email_starttls_success(self, mock_smtp):
        """STARTTLS 连接成功发送。"""
        mock_server = MagicMock()
        mock_smtp.return_value = mock_server

        mail = {"enabled": True, "to": "test@example.com", "host": "smtp.example.com",
                "port": 587, "ssl": False, "user": "user", "password": "pass"}
        self.storage.get_setting.return_value = {"email": mail}
        results = self.notifier.dispatch(
            {"id": 1, "name": "test"}, "test", "msg", None)
        email_result = [r for r in results if r[0] == "email"]
        self.assertEqual(email_result[0][1], "ok")
        mock_server.starttls.assert_called_once()

    @patch("vigil.notify.smtplib.SMTP_SSL")
    def test_email_auth_failure(self, mock_smtp):
        """认证失败时返回错误信息。"""
        from smtplib import SMTPAuthenticationError
        mock_server = MagicMock()
        mock_server.login.side_effect = SMTPAuthenticationError(535, b"Auth failed")
        mock_smtp.return_value = mock_server

        mail = {"enabled": True, "to": "test@example.com", "host": "smtp.example.com",
                "port": 465, "ssl": True, "user": "user", "password": "wrong"}
        self.storage.get_setting.return_value = {"email": mail}
        results = self.notifier.dispatch(
            {"id": 1, "name": "test"}, "test", "msg", None)
        email_result = [r for r in results if r[0] == "email"]
        self.assertIn("失败", email_result[0][1])

    @patch("vigil.notify.smtplib.SMTP_SSL")
    def test_email_connection_timeout(self, mock_smtp):
        """连接超时时返回错误信息。"""
        mock_smtp.side_effect = TimeoutError("Connection timed out")

        mail = {"enabled": True, "to": "test@example.com", "host": "smtp.example.com",
                "port": 465, "ssl": True}
        self.storage.get_setting.return_value = {"email": mail}
        results = self.notifier.dispatch(
            {"id": 1, "name": "test"}, "test", "msg", None)
        email_result = [r for r in results if r[0] == "email"]
        self.assertIn("失败", email_result[0][1])

    @patch("vigil.notify.smtplib.SMTP_SSL")
    def test_email_multiple_recipients(self, mock_smtp):
        """多个收件人（逗号分隔）应该都被发送。"""
        mock_server = MagicMock()
        mock_smtp.return_value = mock_server

        mail = {"enabled": True, "to": "a@example.com, b@example.com, c@example.com",
                "host": "smtp.example.com", "port": 465, "ssl": True}
        self.storage.get_setting.return_value = {"email": mail}
        self.notifier.dispatch(
            {"id": 1, "name": "test"}, "test", "msg", None)
        # 验证 sendmail 被调用时收件人列表正确
        call_args = mock_server.sendmail.call_args
        recipients = call_args[0][1]
        self.assertEqual(len(recipients), 3)

    @patch("vigil.notify.smtplib.SMTP_SSL")
    def test_email_html_content(self, mock_smtp):
        """验证邮件包含 HTML 内容。"""
        mock_server = MagicMock()
        mock_smtp.return_value = mock_server

        mail = {"enabled": True, "to": "test@example.com", "host": "smtp.example.com",
                "port": 465, "ssl": True}
        self.storage.get_setting.return_value = {"email": mail}
        self.notifier.dispatch(
            {"id": 1, "name": "test"}, "down", "Service is down", None)
        # 验证 sendmail 被调用
        self.assertTrue(mock_server.sendmail.called)
        # 获取发送的邮件内容
        msg_string = mock_server.sendmail.call_args[0][2]
        # 验证邮件是 multipart/alternative 格式（包含 HTML）
        self.assertIn("multipart/alternative", msg_string)
        self.assertIn("text/html", msg_string)

    def test_email_dispatch_event_types(self):
        """验证不同事件类型（down/up/test）都能正确处理。"""
        with patch("vigil.notify.smtplib.SMTP_SSL") as mock_smtp:
            mock_server = MagicMock()
            mock_smtp.return_value = mock_server

            mail = {"enabled": True, "to": "test@example.com", "host": "smtp.example.com",
                    "port": 465, "ssl": True}
            self.storage.get_setting.return_value = {"email": mail}

            # 测试 down 事件
            self.notifier.dispatch(
                {"id": 1, "name": "test"}, "down", "Service down", None)
            self.assertTrue(mock_server.sendmail.called)

            # 测试 up 事件
            mock_server.reset_mock()
            self.notifier.dispatch(
                {"id": 1, "name": "test"}, "up", "Service up", 60000)
            self.assertTrue(mock_server.sendmail.called)

            # 测试 test 事件
            mock_server.reset_mock()
            self.notifier.dispatch(
                {"id": 1, "name": "test"}, "test", "Test msg", None)
            self.assertTrue(mock_server.sendmail.called)


if __name__ == "__main__":
    unittest.main()
