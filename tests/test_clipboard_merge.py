"""批量剪贴板、原图与笔记合并，系统剪贴板写入使用替身。"""
import io
import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

try:
    from PIL import Image
except ImportError:
    Image = None

from vigil import clipboard, clipboard_merge
from vigil.storage import Storage


class ClipboardMergeTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.storage = Storage(str(self.root / "test.db"))
        self.addCleanup(self.storage.close)

    def add_picture(self, name, color):
        relative = f"clipboard/{name}.png"
        path = self.root / relative
        path.parent.mkdir(exist_ok=True)
        Image.new("RGB", (10, 8), color).save(path)
        return self.storage.add_clipboard_item("image", "", file=relative)

    def test_text_keeps_selection_order_and_json_text_is_not_a_file_list(self):
        first = self.storage.add_clipboard_item("text", '["文本"]')
        second = self.storage.add_clipboard_item("text", "第一段")
        with patch.object(clipboard_merge.os, "name", "nt"), \
                patch.object(clipboard, "_put_formats", return_value=True) as put:
            self.assertTrue(clipboard_merge.paste_items(self.storage, [second, first, second]))
        self.assertEqual(put.call_args.args, ((clipboard.CF_UNICODETEXT,
                         '第一段\n\n["文本"]\0'.encode("utf-16-le")),))

    def test_image_files_merge_as_paths(self):
        first = self.storage.add_clipboard_item("image", json.dumps([r"C:\\image.png"]))
        second = self.storage.add_clipboard_item("files", json.dumps([r"C:\\other.pdf"]))
        with patch.object(clipboard_merge.os, "name", "nt"), \
                patch.object(clipboard, "_put_formats", return_value=True) as put:
            self.assertTrue(clipboard_merge.paste_items(self.storage, [first, second]))
        self.assertEqual(put.call_args.args,
                         ((clipboard.CF_HDROP, clipboard.hdrop_bytes([r"C:\\image.png", r"C:\\other.pdf"])),))

    @unittest.skipUnless(Image, "需要 Pillow")
    def test_bitmaps_merge_vertically(self):
        ids = [self.add_picture("top", "blue"), self.add_picture("bottom", "red")]
        def write(image):
            self.assertEqual(image.size, (10, 16))
            self.assertEqual(image.getpixel((1, 2)), (0, 0, 255, 255))
            self.assertEqual(image.getpixel((1, 9)), (255, 0, 0, 255))
            return True
        with patch.object(clipboard_merge.os, "name", "nt"), \
                patch.object(clipboard, "write_image", side_effect=write):
            self.assertTrue(clipboard_merge.paste_items(self.storage, ids))

    @unittest.skipUnless(Image, "需要 Pillow")
    def test_mixed_payload_uses_utf8_offsets_and_escapes_text(self):
        text = self.storage.add_clipboard_item("text", "<中文>")
        picture = self.add_picture("photo", "red")
        native = Mock()
        native.RegisterClipboardFormatW.return_value = 49190
        with patch.object(clipboard_merge.os, "name", "nt"), \
                patch.object(clipboard, "_win", return_value=(native, None)), \
                patch.object(clipboard, "_put_formats", return_value=True) as put:
            self.assertTrue(clipboard_merge.paste_items(self.storage, [text, picture]))
        payload = dict(put.call_args.args)[49190]
        start = int(re.search(rb"StartFragment:(\d+)", payload)[1])
        end = int(re.search(rb"EndFragment:(\d+)", payload)[1])
        fragment = payload[start:end].decode("utf-8")
        self.assertIn("&lt;中文&gt;", fragment)
        self.assertIn("data:image/png;base64,", fragment)
        self.assertEqual(put.call_args.kwargs["required"], 49190)

    @unittest.skipUnless(Image, "需要 Pillow")
    def test_note_keeps_picture_independent_of_clipboard_history(self):
        text = self.storage.add_clipboard_item("text", "第一段")
        picture = self.add_picture("photo", "red")
        note = clipboard_merge.save_note(self.storage, [text, picture])
        self.storage.delete_clipboard_item(picture)
        (self.root / "clipboard" / "photo.png").unlink()
        self.assertTrue(note["body"].startswith("第一段\n\n![剪贴板图片"))
        self.assertIn("/api/notes/file/", note["body"])
        self.assertEqual(len(self.storage.note_attachments(note["uid"])), 1)

    def test_missing_record_leaves_no_partial_note(self):
        existing = self.storage.add_clipboard_item("text", "正文")
        with self.assertRaisesRegex(ValueError, "已被清理"):
            clipboard_merge.save_note(self.storage, [existing, 998])
        self.assertEqual(self.storage.count_notes(), 0)

    @unittest.skipUnless(Image, "需要 Pillow")
    def test_thumbnail_keeps_aspect_and_alpha(self):
        path = self.root / "large.png"
        Image.new("RGBA", (900, 600), (20, 40, 60, 128)).save(path)
        with Image.open(io.BytesIO(clipboard.thumbnail_bytes(path))) as thumb:
            self.assertEqual(thumb.size, (360, 240))
            pixel = thumb.getpixel((2, 2))
            self.assertEqual(pixel[3], 128)
            self.assertTrue(all(abs(actual - expected) <= 1
                                for actual, expected in zip(pixel[:3], (20, 40, 60))))
