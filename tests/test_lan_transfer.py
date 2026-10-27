"""局域网设备直传：协议纯函数 + 两端回环实传（不依赖真实网卡）。

覆盖：配对密钥推导、签名校验、文件名净化、真实推送落盘、未配对拒绝。
"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil import lan_transfer
from vigil.storage import Storage


def _storage():
    return Storage(":memory:")


class PairKeyTest(unittest.TestCase):
    def test_key_is_symmetric(self):
        a = lan_transfer.pair_key("123456", "dev-a", "dev-b")
        b = lan_transfer.pair_key("123456", "dev-b", "dev-a")
        self.assertEqual(a, b)
        self.assertNotEqual(a, lan_transfer.pair_key("123457", "dev-a", "dev-b"))

    def test_sign_roundtrip(self):
        key = lan_transfer.pair_key("123456", "a", "b")
        ts = int(__import__("time").time() * 1000)
        sig = lan_transfer.sign_key(key, ts, "POST", "/lt/push")
        self.assertTrue(lan_transfer.verify_sign(key, ts, "POST", "/lt/push", sig))
        # 路径/方法/时间戳任一不同都不认
        self.assertFalse(lan_transfer.verify_sign(key, ts, "POST", "/lt/other", sig))
        self.assertFalse(lan_transfer.verify_sign(key, ts + 10_000_000, "POST", "/lt/push", sig))
        self.assertFalse(lan_transfer.verify_sign("wrong", ts, "POST", "/lt/push", sig))

    def test_safe_name(self):
        for raw in ("../../etc/passwd", "CON", "a<b>c:d.txt", ""):
            out = lan_transfer.safe_name(raw)
            self.assertNotIn("/", out)
            self.assertNotIn("\\", out)
            self.assertNotIn("..", out)
            self.assertFalse(out.startswith("."))
        self.assertEqual(lan_transfer.safe_name("CON"), "_CON")
        self.assertEqual(lan_transfer.safe_name("a<b>c:d.txt"), "a_b_c_d.txt")


class TransferLoopTest(unittest.TestCase):
    """两台「设备」在回环上互传：配对 → 推送 → 落盘校验。"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="vigil-lan-test-")
        self.st_a = _storage()
        self.st_b = _storage()
        self.a = lan_transfer.LanTransfer(self.st_a, os.path.join(self.tmp, "a"),
                                          "机器A", bind_host="127.0.0.1")
        self.b = lan_transfer.LanTransfer(self.st_b, os.path.join(self.tmp, "b"),
                                          "机器B", bind_host="127.0.0.1")
        self.a.start()
        self.b.start()

    def tearDown(self):
        self.a.stop()
        self.b.stop()
        try:
            import shutil
            shutil.rmtree(self.tmp, ignore_errors=True)
        except Exception:
            pass

    def test_pair_and_push(self):
        r = self.a.pair_with("127.0.0.1", self.b.port, self.b.code)
        self.assertTrue(r["ok"])
        peers = self.a.peers()
        self.assertEqual(len(peers), 1)
        self.assertEqual(peers[0]["name"], "机器B")

        src = os.path.join(self.tmp, "hello.txt")
        with open(src, "wb") as fh:
            fh.write(b"hello lan" * 1024)
        res = self.a.send_file(peers[0]["device_id"], src)
        self.assertTrue(res["ok"])
        self.assertEqual(res["sent"], os.path.getsize(src))

        landed = res["saved_path"]
        self.assertTrue(os.path.isfile(landed))
        with open(landed, "rb") as fh:
            self.assertEqual(fh.read(), b"hello lan" * 1024)
        # 落在对方收件目录里，目录名是**来源设备**的名字
        self.assertIn("机器A", landed)
        rows = self.st_b.list_lan_transfers()
        self.assertEqual(rows[0]["state"], "done")

    def test_push_without_pair_is_rejected(self):
        src = os.path.join(self.tmp, "x.txt")
        with open(src, "wb") as fh:
            fh.write(b"x")
        with self.assertRaises(ValueError):
            self.a.send_file("unknown-device", src)

    def test_chinese_filename_survives_the_round_trip(self):
        """文件名走 HTTP 头（只能 latin-1），必须编码后再传——中文名直传会炸。"""
        peer_id = self.a.pair_with("127.0.0.1", self.b.port, self.b.code)["peer"]["device_id"]
        src = os.path.join(self.tmp, "报告-最终版.txt")
        with open(src, "wb") as fh:
            fh.write("内容".encode("utf-8"))
        res = self.a.send_file(peer_id, src)
        self.assertEqual(os.path.basename(res["saved_path"]), "报告-最终版.txt")
        self.assertTrue(os.path.isfile(res["saved_path"]))

    def test_wrong_code_fails_pairing(self):
        with self.assertRaises(ValueError):
            self.a.pair_with("127.0.0.1", self.b.port, "000000")

    def test_reverse_pairing_keeps_peer_port(self):
        """对方主动来配对时，要记住的是**对方**的端口。

        2026-10-27 踩过：被配对方把发起方的端口记成了自己的端口 →
        发起方再发文件时把文件发回自己，自己 403 关连接 →
        发送端表现为「传了 1MB 就断」（WinError 10053）。
        """
        self.b.pair_with("127.0.0.1", self.a.port, self.a.code)
        row = self.a.storage.get_lan_peer(self.b.device_id) or {}
        self.assertEqual(int(row.get("last_port") or 0), self.b.port)
        self.assertNotEqual(int(row.get("last_port") or 0), self.a.port)
        # 配完之后发起方能真的把文件发过去
        src = os.path.join(self.tmp, "rev.txt")
        with open(src, "wb") as fh:
            fh.write(b"x" * 4096)
        res = self.a.send_file(self.b.device_id, src)
        self.assertTrue(os.path.isfile(res["saved_path"]))

    def test_send_to_self_is_refused(self):
        """地址指向自己时要直接说清楚，别等传了 1MB 才断。"""
        self.a.storage.save_lan_peer("fake-peer", "假设备", "x",
                                     "127.0.0.1", self.a.port)
        src = os.path.join(self.tmp, "s.txt")
        with open(src, "wb") as fh:
            fh.write(b"x")
        with self.assertRaises(ValueError) as ctx:
            self.a.send_file("fake-peer", src)
        self.assertIn("本机", str(ctx.exception))

    def test_pair_requires_port(self):
        with self.assertRaises(ValueError) as ctx:
            self.a.pair_with("127.0.0.1", 0, self.b.code)
        self.assertIn("端口", str(ctx.exception))

    def test_pair_wrong_port_gives_actionable_hint(self):
        """连不上（10061 之类）要说清「对方没开 / 端口填错 / 防火墙」。"""
        with self.assertRaises(ConnectionError) as ctx:
            self.a.pair_with("127.0.0.1", 1, self.b.code)
        msg = str(ctx.exception)
        self.assertIn("防火墙", msg)
        self.assertIn("端口", msg)

    def test_stop_releases_port(self):
        port = self.b.port
        self.b.stop()
        self.assertFalse(self.b.running)
        self.assertEqual(self.b.port, 0)
        # 端口已释放：再连应当失败
        import socket
        with self.assertRaises(OSError):
            with socket.create_connection(("127.0.0.1", port), timeout=1):
                pass


if __name__ == "__main__":
    unittest.main()
