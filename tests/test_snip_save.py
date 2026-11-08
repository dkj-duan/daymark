"""普通截图和长截图共享的保存对话框。"""
import unittest
from unittest import mock
from vigil.tools.snip_save import choose_screenshot_save_path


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
