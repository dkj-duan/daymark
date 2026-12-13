"""跟随滚动采集：模拟计时器、控制窗和图像采集，不访问真实桌面。"""
import random
import sys
import unittest
from io import BytesIO
from unittest import mock
from PIL import Image, ImageDraw
from vigil.tools.snip_scroll_window import start_scroll_capture as open_capture, control_position


def start_scroll_capture(root, first, box, complete, cancel, *, copy_image=lambda *_args, **_kw: True):
    def decoded(png, copied):
        with Image.open(BytesIO(png)) as image:
            complete(image.copy(), copied)

    return open_capture(root, first, box, decoded, cancel, copy_image=copy_image)


class Root:
    def __init__(self): self.jobs = {}; self.next_job = 0
    def withdraw(self): pass
    def after(self, delay, fn):
        self.next_job += 1
        self.jobs[self.next_job] = fn
        return self.next_job
    def after_cancel(self, job): del self.jobs[job]
    def run_next(self): self.jobs.pop(next(iter(self.jobs)))()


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
    def winfo_exists(self): return True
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


class FakeToolbar:
    def __init__(self, window, actions):
        self.status = Widget(text='长截图')
        labels = {'save': '保存', 'done': '完成', 'close': '取消', 'scroll': '自动滚动'}
        self.buttons = {action: Widget(text=labels[action], command=callback)
                        for action, callback in actions.items()}

    def set_status(self, text):
        self.status.config(text=text)

    def set_auto(self, is_auto):
        if 'scroll' in self.buttons:
            self.buttons['scroll'].config(text='暂停自动' if is_auto else '自动滚动')

    def set_exporting(self, is_exporting):
        self.buttons['close'].config(state='disabled' if is_exporting else 'normal')


class ImmediateExecutor:
    def __init__(self, **kwargs): self.closed = False
    def submit(self, target):
        assert not self.closed
        target()
    def shutdown(self, **kwargs): self.closed = True


class FollowTest(unittest.TestCase):
    def setUp(self):
        Widget.instances.clear()
        patcher = mock.patch('vigil.tools.snip_scroll_window.ScrollPreview')
        self.preview = patcher.start().return_value
        self.preview.needs_hide = False
        self.addCleanup(patcher.stop)
        toolbar = mock.patch('vigil.tools.snip_scroll_window.ScrollToolbar', FakeToolbar)
        toolbar.start()
        self.addCleanup(toolbar.stop)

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

    def test_idle_skips_grabs_then_wakes_and_reuses_worker(self):
        first = Image.new('RGB', (320, 400), 'white')
        root = Root()
        with mock.patch('tkinter.Toplevel', Widget), \
             mock.patch('PIL.ImageGrab.grab', return_value=first) as grab, \
             mock.patch('vigil.tools.snip_scroll_window.idle_seconds', return_value=5) as idle, \
             mock.patch('vigil.tools.snip_scroll_window.ThreadPoolExecutor',
                        return_value=ImmediateExecutor()) as pool:
            start_scroll_capture(root, first, (700, 300, 1020, 700), lambda *_: True, lambda: None)
            for _ in range(18):
                root.run_next()
            self.assertLess(grab.call_count, 7)
            before = grab.call_count
            idle.return_value = 0
            root.run_next()
            root.run_next()
            self.assertGreater(grab.call_count, before)
            pool.assert_called_once()
            close = next(w for w in Widget.instances if w.options.get('text') == '取消')
            close.options['command']()
            self.assertTrue(pool.return_value.closed)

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
             mock.patch('vigil.tools.snip_scroll_window.ThreadPoolExecutor', ImmediateExecutor):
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
             mock.patch('vigil.tools.snip_scroll_window.ThreadPoolExecutor', ImmediateExecutor):
            start_scroll_capture(root, first, (100, 100, 420, 500), lambda *_: True, lambda: None)
            root.run_next()  # 定时采集
            root.run_next()  # 收取结果
            self.preview.append.assert_called_once()
            self.assertEqual(self.preview.append.call_args.args[0].size, (320, 90))
            self.assertEqual(len(root.jobs), 1)  # 继续监听下一次滚动

    @unittest.skipUnless(sys.platform == 'win32', '自动滚动需要 Windows')
    def test_auto_scroll_stops_at_unchanged_view_and_exports_bottom(self):
        page = Image.new('RGB', (320, 600), 'white')
        draw = ImageDraw.Draw(page)
        rng = random.Random(80)
        for _ in range(500):
            x, y = rng.randrange(320), rng.randrange(600)
            draw.rectangle((x, y, x + 5, y + 3), fill=(rng.randrange(256), 20, 70))
        first = page.crop((0, 0, 320, 400))
        bottom = page.crop((0, 200, 320, 600))
        root, completed = Root(), []
        with mock.patch('tkinter.Toplevel', Widget), mock.patch('tkinter.Frame', Widget), \
             mock.patch('tkinter.Label', Widget), mock.patch('tkinter.Button', Widget), \
             mock.patch('PIL.ImageGrab.grab', side_effect=(first, *([bottom] * 6))), \
             mock.patch('vigil.tools.snip_scroll_window.bind_scroll_target') as bind, \
             mock.patch('vigil.tools.snip_scroll_window.ThreadPoolExecutor', ImmediateExecutor):
            start_scroll_capture(root, first, (100, 150, 420, 550),
                                 lambda result, copy: completed.append(result) or True,
                                 lambda: None)
            auto = next(w for w in Widget.instances if w.options.get('text') == '自动滚动')
            auto.options['command']()
            for _ in range(25):
                if auto.options.get('text') == '自动滚动':
                    break
                root.run_next()
            self.assertEqual(auto.options['text'], '自动滚动')
            self.assertEqual(bind.return_value.call_count, 2)
            finish = next(w for w in Widget.instances if w.options.get('text') == '完成')
            finish.options['command']()
            for _ in range(5):
                if completed:
                    break
                root.run_next()
            self.assertEqual(completed[0].tobytes(), page.tobytes())
            self.assertEqual(bind.return_value.call_count, 2)

    def test_rejected_tail_requires_confirmation_before_exporting(self):
        first = Image.new('RGB', (320, 400), 'white')
        second = Image.new('RGB', (320, 400), 'black')
        root, completed = Root(), []
        with mock.patch('tkinter.Toplevel', Widget), mock.patch('tkinter.Frame', Widget), \
             mock.patch('tkinter.Label', Widget), mock.patch('tkinter.Button', Widget), \
             mock.patch('PIL.ImageGrab.grab', return_value=second), \
             mock.patch('vigil.tools.snip_scroll_window.ThreadPoolExecutor', ImmediateExecutor), \
             mock.patch('tkinter.messagebox.askyesno', side_effect=AssertionError('长截图不应弹窗')) as confirm:
            start_scroll_capture(root, first, (100, 100, 420, 500),
                                 lambda *args: completed.append(args) or True, lambda: None)
            button = next(w for w in Widget.instances if w.options.get('text') == '完成')
            button.options['command']()
            for _ in range(5):
                if any('再次点' in w.options.get('text', '') for w in Widget.instances):
                    break
                root.run_next()
            self.assertFalse(completed)
            confirm.assert_not_called()
            self.assertTrue(any('再次点' in w.options.get('text', '') for w in Widget.instances))
            button.options['command']()
            for _ in range(5):
                if completed:
                    break
                root.run_next()
            confirm.assert_not_called()
            self.assertTrue(completed[0][1])
            self.assertEqual(completed[0][0].tobytes(), first.tobytes())

    def test_reaching_capture_limit_exports_confirmed_rows_without_retrying(self):
        page = Image.new('RGB', (320, 900), 'white')
        draw = ImageDraw.Draw(page)
        rng = random.Random(14)
        for _ in range(500):
            x, y = rng.randrange(320), rng.randrange(900)
            draw.rectangle((x, y, x + 8, y + 4), fill=(rng.randrange(256), 70, 90))
        first, second, third = (page.crop((0, offset, 320, offset + 400))
                                for offset in (0, 120, 240))
        root, completed = Root(), []
        with mock.patch('tkinter.Toplevel', Widget), mock.patch('tkinter.Frame', Widget), \
             mock.patch('tkinter.Label', Widget), mock.patch('tkinter.Button', Widget), \
             mock.patch('PIL.ImageGrab.grab', side_effect=(second, third)) as grab, \
             mock.patch('vigil.tools.snip_scroll.MAX_FRAMES', 2), \
             mock.patch('vigil.tools.snip_scroll_window.ThreadPoolExecutor', ImmediateExecutor):
            start_scroll_capture(root, first, (100, 150, 420, 550),
                                 lambda result, copy: completed.append((result, copy)) or True,
                                 lambda: None)
            for _ in range(4):
                root.run_next()
            self.assertTrue(any('上限' in w.options.get('text', '') for w in Widget.instances))
            button = next(w for w in Widget.instances if w.options.get('text') == '完成')
            button.options['command']()
            for _ in range(4):
                if completed:
                    break
                root.run_next()
            self.assertEqual(grab.call_count, 2)
            self.assertTrue(completed[0][1])
            self.assertEqual(completed[0][0].tobytes(), page.crop((0, 0, 320, 520)).tobytes())

    def test_rollback_recovers_after_skipping_past_overlap(self):
        page = Image.new('RGB', (320, 1260), 'white')
        draw = ImageDraw.Draw(page)
        rng = random.Random(15)
        for _ in range(700):
            x, y = rng.randrange(320), rng.randrange(page.height)
            draw.rectangle((x, y, x + 8, y + 4), fill=(rng.randrange(256), 70, 90))
        first, second, jumped, third = (
            page.crop((0, offset, 320, offset + 400)) for offset in (0, 120, 760, 240))
        root, completed = Root(), []
        with mock.patch('tkinter.Toplevel', Widget), mock.patch('tkinter.Frame', Widget), \
             mock.patch('tkinter.Label', Widget), mock.patch('tkinter.Button', Widget), \
             mock.patch('PIL.ImageGrab.grab', side_effect=(second, jumped, second, third, third)), \
             mock.patch('vigil.tools.snip_scroll_window.ThreadPoolExecutor', ImmediateExecutor), \
             mock.patch('tkinter.messagebox.askyesno') as confirm:
            start_scroll_capture(root, first, (100, 150, 420, 550),
                                 lambda result, copy: completed.append(result) or True,
                                 lambda: None)
            for _ in range(4):
                root.run_next()
            self.assertEqual(self.preview.append.call_count, 1)
            self.assertTrue(any('未拼接' in w.options.get('text', '') for w in Widget.instances))
            for _ in range(4):
                root.run_next()
            self.assertEqual(self.preview.append.call_count, 2)
            finish = next(w for w in Widget.instances if w.options.get('text') == '完成')
            finish.options['command']()
            for _ in range(5):
                if completed:
                    break
                root.run_next()
            confirm.assert_not_called()
            self.assertEqual(completed[0].tobytes(), page.crop((0, 0, 320, 640)).tobytes())

    def test_fixed_content_warning_does_not_block_export(self):
        first = Image.new('RGB', (320, 400), 'white')
        root, completed = Root(), []

        def render(stitcher):
            stitcher.unresolved = 1
            return first

        with mock.patch('tkinter.Toplevel', Widget), mock.patch('tkinter.Frame', Widget), \
             mock.patch('tkinter.Label', Widget), mock.patch('tkinter.Button', Widget), \
             mock.patch('PIL.ImageGrab.grab', return_value=first), \
             mock.patch('vigil.tools.snip_scroll_window.ThreadPoolExecutor', ImmediateExecutor), \
             mock.patch('vigil.tools.snip_scroll_window.ScrollStitcher.image',
                        autospec=True, side_effect=render), \
             mock.patch('tkinter.messagebox.askyesno', side_effect=AssertionError('遮挡提示不应弹窗')) as confirm:
            start_scroll_capture(root, first, (100, 150, 420, 550),
                                 lambda *args: completed.append(args) or True, lambda: None)
            finish = next(w for w in Widget.instances if w.options.get('text') == '完成')
            finish.options['command']()
            for _ in range(6):
                if completed:
                    break
                root.run_next()
            confirm.assert_not_called()
            self.assertTrue(completed)
            self.assertTrue(any('可能残留' in w.options.get('text', '') for w in Widget.instances))

    def test_copy_and_completion_share_one_background_png(self):
        from vigil.tools.snip_scroll_compose import encode_frame

        first = Image.new('RGB', (320, 400), 'white')
        root, completed = Root(), []
        copy_image = mock.Mock(return_value=True)
        with mock.patch('tkinter.Toplevel', Widget), mock.patch('tkinter.Frame', Widget), \
             mock.patch('tkinter.Label', Widget), mock.patch('tkinter.Button', Widget), \
             mock.patch('PIL.ImageGrab.grab', return_value=first), \
             mock.patch('vigil.tools.snip_scroll_window.ThreadPoolExecutor', ImmediateExecutor), \
             mock.patch('vigil.tools.snip_scroll_window.encode_frame', wraps=encode_frame) as encoder:
            open_capture(root, first, (100, 150, 420, 550),
                         lambda *args: completed.append(args), lambda: None, copy_image=copy_image)
            finish = next(w for w in Widget.instances if w.options.get('text') == '完成')
            finish.options['command']()
            for _ in range(5):
                if completed:
                    break
                root.run_next()
            encoder.assert_called_once()
            copy_image.assert_called_once()
            self.assertIs(copy_image.call_args.kwargs['png'], completed[0][0])
            self.assertTrue(completed[0][1])

    def test_failed_copy_keeps_preview_ready_for_another_export(self):
        first = Image.new('RGB', (320, 400), 'white')
        root, completed = Root(), []
        copy_image = mock.Mock(side_effect=(False, True))
        with mock.patch('tkinter.Toplevel', Widget), mock.patch('tkinter.Frame', Widget), \
             mock.patch('tkinter.Label', Widget), mock.patch('tkinter.Button', Widget), \
             mock.patch('PIL.ImageGrab.grab', return_value=first), \
             mock.patch('vigil.tools.snip_scroll_window.ThreadPoolExecutor', ImmediateExecutor):
            start_scroll_capture(root, first, (100, 150, 420, 550),
                                 lambda *args: completed.append(args), lambda: None,
                                 copy_image=copy_image)
            finish = next(w for w in Widget.instances if w.options.get('text') == '完成')
            close = next(w for w in Widget.instances if w.options.get('text') == '取消')
            finish.options['command']()
            for _ in range(3):
                root.run_next()
            self.assertFalse(completed)
            self.preview.close.assert_not_called()
            self.assertEqual(close.options['state'], 'normal')
            finish.options['command']()
            for _ in range(3):
                root.run_next()
            self.preview.close.assert_called_once()
            self.assertEqual(completed[0][0].tobytes(), first.tobytes())

    def test_overlapping_preview_is_hidden_during_screen_capture(self):
        first = Image.new('RGB', (320, 400), 'white')
        root = Root()
        self.preview.needs_hide = True
        with mock.patch('tkinter.Toplevel', Widget), mock.patch('tkinter.Frame', Widget), \
             mock.patch('tkinter.Label', Widget), mock.patch('tkinter.Button', Widget), \
             mock.patch('PIL.ImageGrab.grab', return_value=first), \
             mock.patch('vigil.tools.snip_scroll_window.ThreadPoolExecutor', ImmediateExecutor):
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
             mock.patch('vigil.tools.snip_scroll_window.ThreadPoolExecutor', ImmediateExecutor), \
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
            self.assertEqual(len(root.jobs), 1)
