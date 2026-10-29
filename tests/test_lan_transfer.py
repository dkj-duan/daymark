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
        # 两台「设备」跑在同一台物理机上，端口必须错开：生产上一台机器只有
        # 一个实例（端口固定，配对关系跨重启活着），测试里要模拟两台就得两个端口
        self.st_b.set_setting("lan", {"port": 45302})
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
                                     "127.0.0.1", self.a.port,
                                     key_ver=lan_transfer.KEY_VER)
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


class PersistentCredentialTest(unittest.TestCase):
    """凭据必须跨重启活着：端口与配对码都是长期项。

    老实现两样都每次重开就换（bind 0 随机端口 + 每次 gen_code），
    于是对方重启后本机存的地址与密钥全废——而地址只在「传输成功后」才刷新，
    连不上就永远更新不了，死锁。
    """

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="vigil-lan-cred-")

    def tearDown(self):
        try:
            import shutil
            shutil.rmtree(self.tmp, ignore_errors=True)
        except Exception:
            pass

    def _svc(self, storage, name="机器"):
        return lan_transfer.LanTransfer(storage, os.path.join(self.tmp, name),
                                        name, bind_host="127.0.0.1")

    def test_port_and_code_survive_restart(self):
        st = _storage()
        first = self._svc(st)
        first.start()
        port, code = first.port, first.code
        self.assertTrue(port)
        self.assertEqual(len(code), 6)
        first.stop()

        # 重开（新实例＝应用重启）：端口与码都必须是原来那个
        again = self._svc(st)
        again.start()
        try:
            self.assertEqual(again.port, port)
            self.assertEqual(again.code, code)
        finally:
            again.stop()

    def test_code_persists_across_stop_start(self):
        st = _storage()
        svc = self._svc(st)
        svc.start()
        code = svc.code
        svc.stop()
        svc.start()
        try:
            self.assertEqual(svc.code, code)
        finally:
            svc.stop()

    def test_reset_code_changes_and_persists(self):
        st = _storage()
        svc = self._svc(st)
        svc.start()
        old = svc.code
        new = svc.reset_code()
        try:
            self.assertNotEqual(new, old)
            self.assertEqual(len(new), 6)
            svc.stop()
            svc.start()
            self.assertEqual(svc.code, new)
        finally:
            svc.stop()

    def test_old_peer_marked_needs_repair(self):
        """按老规则配出来的行（key_ver=0）要标成需重新配对，而不是静默发不出去。"""
        st = _storage()
        svc = self._svc(st)
        svc.start()
        try:
            svc.storage.save_lan_peer("old-dev", "老设备", "secret",
                                      "192.168.1.20", 45301)
            rows = svc.peers()
            self.assertEqual(len(rows), 1)
            self.assertTrue(rows[0]["needs_repair"])
            # 新配的（key_ver 对得上）不该被标
            svc._save_peer("new-dev", "新设备", "k", "192.168.1.21", 45301)
            rows = {r["device_id"]: r for r in svc.peers()}
            self.assertFalse(rows["new-dev"]["needs_repair"])
            # 需重配的设备发文件要给出人话，而不是莫名失败
            with self.assertRaises(ValueError) as ctx:
                svc.send_file("old-dev", os.path.join(self.tmp, "x.txt"))
            self.assertIn("重新配对", str(ctx.exception))
        finally:
            svc.stop()

    def test_peer_restart_keeps_pairing_alive(self):
        """**对方重启后配对关系必须还在**（这是本次修复的核心）。

        老实现端口随机、配对码每次重开就换 → 对方重启后本机存的地址与密钥
        全废，而地址只在「传输成功后」才刷新，连不上就永远更新不了（死锁）。
        端口与码都固定之后，对方重启 → 地址不变、密钥不变 → 直接能传。
        """
        st_a = _storage()
        st_b = _storage()
        st_b.set_setting("lan", {"port": 45302})
        a = lan_transfer.LanTransfer(st_a, os.path.join(self.tmp, "a"),
                                     "机器A", bind_host="127.0.0.1")
        b = lan_transfer.LanTransfer(st_b, os.path.join(self.tmp, "b"),
                                     "机器B", bind_host="127.0.0.1")
        a.start()
        b.start()
        try:
            peer_id = a.pair_with("127.0.0.1", b.port, b.code)["peer"]["device_id"]
            src = os.path.join(self.tmp, "cross.txt")
            with open(src, "wb") as fh:
                fh.write(b"before restart" * 64)

            # 对方重启：同一个存储 → 同一个配对码、同一个固定端口
            b_code = b.code
            b_port = b.port
            b.stop()
            b2 = lan_transfer.LanTransfer(st_b, os.path.join(self.tmp, "b"),
                                          "机器B", bind_host="127.0.0.1")
            b2.start()
            try:
                self.assertEqual(b2.code, b_code)
                self.assertEqual(b2.port, b_port)
                # 我方**没有重新配对**，直接就能发过去
                res = a.send_file(peer_id, src)
                self.assertTrue(res["ok"])
                self.assertTrue(os.path.isfile(res["saved_path"]))
            finally:
                b2.stop()
        finally:
            a.stop()
            b.stop()


class TransferRecordDeleteTest(unittest.TestCase):
    """删除传输记录的 API：只清记录、不动文件。

    handler 只依赖 self.storage，所以用最小 stub 直接调 Mixin 方法——
    不用拉起整个 Api（同 tests/test_countdown.py 的先例）。
    """

    class _Api:
        def __init__(self, storage):
            self.storage = storage

    def setUp(self):
        from vigil.api.lan import LanTransferApiMixin
        self.mixin = LanTransferApiMixin
        self.storage = _storage()

    def tearDown(self):
        self.storage.close()

    def _delete(self, tid):
        api = self._Api(self.storage)
        return self.mixin.lan_transfer_delete(api, None, None, {"tid": tid})

    def test_failed_out_record_is_removed_without_touching_files(self):
        self.storage.add_lan_transfer("t1", "out", "dev-a", "机器B",
                                      "big.bin", 200, "failed", error="WinError 10053")
        status, body = self._delete("t1")
        self.assertEqual(status, 200)
        self.assertTrue(body["ok"])
        self.assertEqual(self.storage.list_lan_transfers(), [])

    def test_done_out_record_is_removed(self):
        self.storage.add_lan_transfer("t2", "out", "dev-a", "机器B",
                                      "big.bin", 200, "done")
        _, body = self._delete("t2")
        self.assertTrue(body["ok"])
        self.assertEqual(self.storage.list_lan_transfers(), [])

    def test_in_record_is_removed(self):
        self.storage.add_lan_transfer("t3", "in", "dev-a", "机器A",
                                      "big.bin", 200, "cancelled")
        _, body = self._delete("t3")
        self.assertTrue(body["ok"])
        self.assertEqual(self.storage.list_lan_transfers(), [])

    def test_missing_tid_is_400(self):
        from vigil.api.common import ApiError
        with self.assertRaises(ApiError) as ctx:
            self._delete("  ")
        self.assertEqual(ctx.exception.status, 400)

    def test_unknown_tid_is_404(self):
        from vigil.api.common import ApiError
        with self.assertRaises(ApiError) as ctx:
            self._delete("no-such-tid")
        self.assertEqual(ctx.exception.status, 404)

    def test_running_record_is_refused(self):
        """还在传的记录不能直接删——先取消，否则发送线程收不了尾。"""
        from vigil.api.common import ApiError
        self.storage.add_lan_transfer("t4", "out", "dev-a", "机器B",
                                      "big.bin", 200, "sending")
        with self.assertRaises(ApiError) as ctx:
            self._delete("t4")
        self.assertEqual(ctx.exception.status, 400)
        self.assertIn("取消", ctx.exception.message)
        # 记录还在
        self.assertEqual(len(self.storage.list_lan_transfers()), 1)


if __name__ == "__main__":
    unittest.main()
