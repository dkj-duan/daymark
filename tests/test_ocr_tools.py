"""OCR / 截图工具：状态探测与 base64 编解码（不真截图、不真 OCR）。"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil import ocr_tools


class OcrToolsTest(unittest.TestCase):
    def test_status_shape(self):
        d = ocr_tools.ocr_status()
        self.assertIn("available", d)
        self.assertIn("engines", d)

    def test_base64_roundtrip(self):
        png = b"\x89PNG\r\n\x1a\n" + b"x" * 32
        b64 = ocr_tools.png_to_base64(png)
        self.assertEqual(ocr_tools.base64_to_bytes(b64), png)
        self.assertEqual(ocr_tools.base64_to_bytes("data:image/png;base64," + b64), png)

    def test_bad_base64(self):
        with self.assertRaises(ocr_tools.OcrError):
            ocr_tools.base64_to_bytes("!!!not-b64")


if __name__ == "__main__":
    unittest.main()
