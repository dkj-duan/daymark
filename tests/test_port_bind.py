"""端口选择与绑定：排除端口段 / 已占用时不得误选 preferred（WinError 10013）。"""
import os
import socket
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil.desktop import free_port, port_in_use


class FreePortTest(unittest.TestCase):
    def test_preferred_already_listening_falls_back(self):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.bind(("127.0.0.1", 0))
            s.listen(1)
            preferred = s.getsockname()[1]
            self.assertTrue(port_in_use(preferred))
            port = free_port(preferred)
            self.assertNotEqual(port, preferred)
            self.assertGreater(port, 0)

    def test_preferred_bind_permission_denied_falls_back(self):
        """Windows 排除端口段：connect 连不上但 bind 抛 PermissionError(10013)。

        旧 free_port 只测 connect_ex，会误选 preferred，随后 VigilServer.bind 崩。
        """
        blocked = 62198
        real_bind = socket.socket.bind

        def fake_bind(sock, address):
            if len(address) > 1 and int(address[1]) == blocked:
                raise PermissionError(10013, "An attempt was made to access a socket in a way forbidden by its access permissions")
            return real_bind(sock, address)

        with patch.object(socket.socket, "bind", fake_bind):
            # connect 侧：端口无人 listen → port_in_use 为 False（复现误判前提）
            self.assertFalse(port_in_use(blocked))
            port = free_port(blocked)
        self.assertNotEqual(port, blocked)
        self.assertGreater(port, 0)

    def test_free_port_zero_returns_ephemeral(self):
        port = free_port(0)
        self.assertGreater(port, 0)


if __name__ == "__main__":
    unittest.main()
