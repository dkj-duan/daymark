"""跟随滚动采集：模拟计时器、控制窗和图像采集，不访问真实桌面。"""
import random
import unittest
from unittest import mock
from PIL import Image, ImageDraw
from vigil.tools.snip_scroll_window import start_scroll_capture, control_position


class Root:
    def __init__(self): self.jobs = []
    def withdraw(self): pass
    def after(self, delay, fn): self.jobs.append(fn)
    def run_next(self): self.jobs.pop(0)()


class Widget:
    instances = []
    def __init__(self, *args, **kwargs):
        self.options = kwargs; self.x = 0; self.y = 0
        self.instances.append(self)
    def pack(self, **kwargs): pass
    def title(self, *args): pass
    def overrideredirect(self, *args): pass
    def attributes(self, *args): pass
    def resizable(self, *args): pass
    def protocol(self, *args): pass
    def bind(self, *args): pass
    def update_idletasks(self): pass
    def winfo_reqwidth(self): return 200
    def winfo_reqheight(self): return 100
    def winfo_width(self): return 200
    def winfo_height(self): return 100
    def winfo_screenwidth(self): return 1200
    def winfo_screenheight(self): return 900
    def winfo_rootx(self): return self.x
    def winfo_rooty(self): return self.y
    def winfo_id(self): return 0
    def geometry(self, value):
        self.geometry_value = value
        coords = value.split('+', 1)[-1]
        self.x, self.y = map(int, coords.split('+'))
    def lift(self): pass
    def config(self, **kwargs): self.options.update(kwargs)
    def destroy(self): pass
    def withdraw(self): pass
    def deiconify(self): pass
    def after_idle(self, callback): pass


class ImmediateThread:
    def __init__(self, target, **kwargs): self.target = target
    def start(self): self.target()


class FollowTest(unittest.TestCase):
    def setUp(self):
        Widget.instances.clear()
        patcher = mock.patch('vigil.tools.snip_scroll_window.ScrollPreview')
        self.preview = patcher.start().return_value
        self.preview.needs_hide = False
        self.addCleanup(patcher.stop)
        icons = mock.patch('vigil.tools.snip_scroll_window._action_icons',
                           return_value={'save': 'save', 'close': 'close', 'done': 'done'})
        icons.start()
        self.addCleanup(icons.stop)

    def test_position_uses_negative_monitor_coordinates_and_avoids_selection(self):
        self.assertEqual(control_position((-1800, 100, -500, 800), (200, 50),
                                          (-1920, 0, 1920, 1080)), (-700, 42))

    def test_fullscreen_position_is_still_on_screen(self):
        self.assertEqual(control_position((0, 0, 1920, 1080), (200, 50),
                                          (0, 0, 1920, 1080)), (1720, 0))

    def test_toolbar_stays_above_and_aligns_to_selection_right(self):
        self.assertEqual(control_position((100, 300, 600, 700), (200, 50),
                                          (0, 0, 1000, 800)), (400, 242))

    def test_control_window_geometry_preserves_negative_screen_coordinates(self):
        root = Root()
        with mock.patch('tkinter.Toplevel', Widget), mock.patch('tkinter.Frame', Widget), \
             mock.patch('tkinter.Label', Widget), mock.patch('tkinter.Button', Widget), \
             mock.patch('vigil.tools.snip_scroll_window._exclude_from_capture', return_value=False), \
             mock.patch('vigil.tools.snip_scroll_window._virtual_bounds',
                        return_value=(-1920, 0, 1920, 1080)):
            win = start_scroll_capture(root, Image.new('RGB', (320, 400), 'white'),
                                       (-1800, 150, -1480, 550), lambda *_: True, lambda: None)
            self.assertEqual((win.x, win.y), (-1680, 42))
            self.assertEqual(win.geometry_value, '200x100+-1680+42')

    def test_finish_captures_latest_frame_before_copy(self):
        image = Image.new('RGB', (320, 800), 'white')
        draw = ImageDraw.Draw(image)
        rng = random.Random(88)
        for _ in range(450):
            x, y = rng.randrange(320), rng.randrange(800)
            draw.rectangle((x, y, x + 5, y + 3), fill=(rng.randrange(256), 20, 80))
        first = image.crop((0, 0, 320, 400))
        second = image.crop((0, 90, 320, 490))
        root, completed = Root(), []
        with mock.patch('tkinter.Toplevel', Widget), mock.patch('tkinter.Frame', Widget), \
             mock.patch('tkinter.Label', Widget), mock.patch('tkinter.Button', Widget), \
             mock.patch('PIL.ImageGrab.grab', return_value=second), \
             mock.patch('vigil.tools.snip_scroll_window.threading.Thread', ImmediateThread):
            start_scroll_capture(root, first, (100, 100, 420, 500),
                                 lambda result, copy: completed.append((result, copy)) or True,
                                 lambda: None)
            button = next(w for w in Widget.instances if w.options.get('text') == '完成')
            button.options['command']()
            for _ in range(5):
                if completed:
                    break
                root.run_next()
            self.assertTrue(completed)
            self.assertEqual(completed[0][0].tobytes(), image.crop((0, 0, 320, 490)).tobytes())
            self.assertTrue(completed[0][1])

    def test_user_scroll_is_captured_without_button_click(self):
        image = Image.new('RGB', (320, 800), 'white')
        draw = ImageDraw.Draw(image)
        rng = random.Random(88)
        for _ in range(450):
            x, y = rng.randrange(320), rng.randrange(800)
            draw.rectangle((x, y, x + 5, y + 3), fill=(rng.randrange(256), 20, 80))
        first = image.crop((0, 0, 320, 400))
        second = image.crop((0, 90, 320, 490))
        root = Root()
        with mock.patch('tkinter.Toplevel', Widget), mock.patch('tkinter.Frame', Widget), \
             mock.patch('tkinter.Label', Widget), mock.patch('tkinter.Button', Widget), \
             mock.patch('PIL.ImageGrab.grab', return_value=second), \
             mock.patch('vigil.tools.snip_scroll_window.threading.Thread', ImmediateThread):
            start_scroll_capture(root, first, (100, 100, 420, 500), lambda *_: True, lambda: None)
            root.run_next()  # 定时采集
            root.run_next()  # 收取结果
            self.preview.append.assert_called_once()
            self.assertEqual(self.preview.append.call_args.args[0].size, (320, 90))
            self.assertEqual(len(root.jobs), 1)  # 继续监听下一次滚动

    def test_finish_does_not_copy_when_last_frame_cannot_be_matched(self):
        first = Image.new('RGB', (320, 400), 'white')
        second = Image.new('RGB', (320, 400), 'black')
        root, completed = Root(), []
        with mock.patch('tkinter.Toplevel', Widget), mock.patch('tkinter.Frame', Widget), \
             mock.patch('tkinter.Label', Widget), mock.patch('tkinter.Button', Widget), \
             mock.patch('PIL.ImageGrab.grab', return_value=second), \
             mock.patch('vigil.tools.snip_scroll_window.threading.Thread', ImmediateThread):
            start_scroll_capture(root, first, (100, 100, 420, 500),
                                 lambda *args: completed.append(args) or True, lambda: None)
            button = next(w for w in Widget.instances if w.options.get('text') == '完成')
            button.options['command']()
            root.run_next()  # Previously scheduled capture sees the in-flight request.
            root.run_next()  # The capture result reports a rejected seam.
            self.assertFalse(completed)
            self.assertTrue(any('未拼接' in w.options.get('text', '') for w in Widget.instances))

    def test_overlapping_preview_is_hidden_during_screen_capture(self):
        first = Image.new('RGB', (320, 400), 'white')
        root = Root()
        self.preview.needs_hide = True
        with mock.patch('tkinter.Toplevel', Widget), mock.patch('tkinter.Frame', Widget), \
             mock.patch('tkinter.Label', Widget), mock.patch('tkinter.Button', Widget), \
             mock.patch('PIL.ImageGrab.grab', return_value=first), \
             mock.patch('vigil.tools.snip_scroll_window.threading.Thread', ImmediateThread):
            start_scroll_capture(root, first, (100, 100, 420, 500), lambda *_: True, lambda: None)
            root.run_next()
            self.preview.hide.assert_called_once()
            root.run_next()
            root.run_next()
            self.preview.show.assert_called_once()

    def test_save_dialog_is_not_covered_and_cancel_restores_preview(self):
        first = Image.new('RGB', (320, 400), 'white')
        root = Root()
        with mock.patch('tkinter.Toplevel', Widget), mock.patch('tkinter.Frame', Widget), \
             mock.patch('tkinter.Label', Widget), mock.patch('tkinter.Button', Widget), \
             mock.patch('PIL.ImageGrab.grab', return_value=first), \
             mock.patch('vigil.tools.snip_scroll_window.threading.Thread', ImmediateThread), \
             mock.patch('vigil.tools.snip_scroll_window.choose_screenshot_save_path', return_value='') as dialog:
            start_scroll_capture(root, first, (100, 100, 420, 500), lambda *_: True, lambda: None)
            button = next(w for w in Widget.instances if w.options.get('text') == '保存')
            button.options['command']()
            for _ in range(5):
                if dialog.called:
                    break
                root.run_next()
            dialog.assert_called_once()
            self.preview.suspend.assert_called_once()
            self.preview.resume.assert_called_once()
