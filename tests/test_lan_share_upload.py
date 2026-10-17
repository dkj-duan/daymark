"""局域网上传的收尾契约（lan_share.parse_multipart）：句柄必关、半截必删、不留静默。

2026-10 缺陷：上传中断（「上传数据不完整」等异常路径）时句柄留开、半截 dest
留在收件箱，received_list() 会把它显示成完整文件。这里钉死：任何异常/早退都
关句柄 + 删掉没写完的文件（写 WARNING 日志），写完的文件照旧保留。
"""
import io
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil import lan_share

_BOUNDARY = b"testbound7d33x"


def _multipart(files):
    """files: [(filename, bytes)] → 完整 multipart 请求体（与手机端 FormData 同形）。"""
    parts = []
    for name, data in files:
        parts.append(b"--" + _BOUNDARY + b"\r\n"
                     + f'Content-Disposition: form-data; name="file"; '
                       f'filename="{name}"\r\n'.encode("utf-8")
                     + b"Content-Type: application/octet-stream\r\n\r\n"
                     + data + b"\r\n")
    parts.append(b"--" + _BOUNDARY + b"--\r\n")
    return b"".join(parts)


class ParseMultipartCleanupTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.share = lan_share.LanShare(os.path.join(self.tmp.name, "mobile-inbox"))
        self.out_dir = self.share.inbox_dir()

    def tearDown(self):
        self.tmp.cleanup()

    def _parse_tracked(self, stream_bytes: bytes, declared: int = None):
        """跑 parse_multipart 并记录所有被打开的文件对象——句柄泄漏要看得见。"""
        opened = []
        real_open = open

        def tracking_open(*args, **kwargs):
            f = real_open(*args, **kwargs)
            opened.append(f)
            return f

        with mock.patch("builtins.open", side_effect=tracking_open):
            result = lan_share.parse_multipart(
                io.BytesIO(stream_bytes),
                len(stream_bytes) if declared is None else declared,
                _BOUNDARY, self.out_dir)
        self.assertTrue(all(f.closed for f in opened), "句柄必须关闭")
        return result

    def test_complete_upload_saved_and_handles_closed(self):
        body = _multipart([("note.txt", "你好，日迹".encode("utf-8")),
                           ("a.bin", b"\x00\x01\x02")])
        saved = self._parse_tracked(body)
        self.assertEqual([s["name"] for s in saved], ["note.txt", "a.bin"])
        with open(os.path.join(self.out_dir, "note.txt"), "rb") as f:
            self.assertEqual(f.read(), "你好，日迹".encode("utf-8"))
        self.assertEqual(len(self.share.received_list()), 2)

    def test_truncated_upload_leaves_no_residue(self):
        """客户端发一半就断（Content-Length 仍是全长）：无残留文件、句柄不泄漏、
        received_list() 看不到半截文件（要写 WARNING 留痕）。"""
        full = _multipart([("big.bin", b"x" * 200_000)])
        cut = full[:len(full) // 2]     # 断在文件正文中间
        with self.assertLogs("vigil.lan_share", level="WARNING") as cm:
            with self.assertRaises(ValueError):
                self._parse_tracked(cut, declared=len(full))
        self.assertTrue(any("未完成" in line for line in cm.output), cm.output)
        self.assertEqual(os.listdir(self.out_dir), [], "半截文件必须删掉")
        self.assertEqual(self.share.received_list(), [],
                         "半截文件不许出现在收件列表")

    def test_truncation_keeps_earlier_complete_parts(self):
        """断在第二个文件中途：第一个是写完的，保留；第二个半截，删除。"""
        full = _multipart([("done.txt", b"ok"), ("half.bin", b"y" * 100_000)])
        cut = full[:full.index(b"half.bin") + 50_000]
        with self.assertLogs("vigil.lan_share", level="WARNING"):
            with self.assertRaises(ValueError):
                self._parse_tracked(cut, declared=len(full))
        self.assertEqual(os.listdir(self.out_dir), ["done.txt"])
        self.assertEqual([r["name"] for r in self.share.received_list()],
                         ["done.txt"])

    def test_not_multipart_leaves_no_residue(self):
        with self.assertRaises(ValueError):
            self._parse_tracked(b"not-multipart-at-all")
        self.assertEqual(os.listdir(self.out_dir), [])


if __name__ == "__main__":
    unittest.main()
