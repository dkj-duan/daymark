"""普通截图和长截图共享的保存对话框。"""
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock
from vigil.tools.snip_save import choose_screenshot_save_path, write_screenshot_png


class SnipSaveTest(unittest.TestCase):
    def test_dialog_uses_screenshot_filename_and_png_filter(self):
        parent = object()
        with mock.patch('tkinter.filedialog.asksaveasfilename', return_value='chosen.png') as dialog:
            self.assertEqual(choose_screenshot_save_path(parent), 'chosen.png')
        options = dialog.call_args.kwargs
        self.assertIs(options['parent'], parent)
        self.assertEqual(options['defaultextension'], '.png')
        self.assertEqual(options['filetypes'], [('PNG 图片', '*.png')])
        self.assertRegex(options['initialfile'], r'^snip-\d{8}-\d{6}\.png$')

    def test_png_save_replaces_existing_file_after_complete_write(self):
        with TemporaryDirectory() as temporary:
            path = Path(temporary) / 'shot.png'
            path.write_bytes(b'old')
            write_screenshot_png(path, b'new png')
            self.assertEqual(path.read_bytes(), b'new png')
            self.assertEqual(list(path.parent.iterdir()), [path])

    def test_failed_replace_keeps_previous_file_and_cleans_temporary(self):
        with TemporaryDirectory() as temporary:
            path = Path(temporary) / 'shot.png'
            path.write_bytes(b'old')
            with mock.patch('vigil.tools.snip_save.os.replace', side_effect=OSError('locked')):
                with self.assertRaisesRegex(OSError, 'locked'):
                    write_screenshot_png(path, b'new png')
            self.assertEqual(path.read_bytes(), b'old')
            self.assertEqual(list(path.parent.iterdir()), [path])
