"""截图事件循环回归。真实 Windows Tk 在子进程中运行，使用合成画面和内存剪贴板。"""
import gc
import io
import subprocess
import sys
import threading
import time
import unittest
from unittest.mock import Mock, patch

from vigil.tools import ocr_tools, snip_loop


class SnipLoopTest(unittest.TestCase):
    def test_pin_waits_for_new_input_but_yields_on_a_flood(self):
        root = Mock()
        loop = snip_loop.OverlayLoop()
        loop.shown = True
        stop = threading.Event()
        root.tk.dooneevent.return_value = 0

        def wake(delay):
            root.tk.dooneevent.return_value = 1
            return True

        with patch.object(snip_loop, "_wait_for_input", side_effect=wake) as wait, \
                patch.object(stop, "wait", side_effect=lambda _: stop.set()) as sleep:
            loop.run(root, stop, idle_sec=0.016, wake_on_input=True)
        wait.assert_called_once_with(0.016)
        sleep.assert_called_once()
        self.assertEqual(root.tk.dooneevent.call_count, 1 + snip_loop._BATCH_SIZE)

    def test_pin_drag_uses_screen_anchor_and_applies_final_release(self):
        from types import SimpleNamespace
        from PIL import Image

        root, label = Mock(), Mock()
        root.winfo_rootx.return_value = root.winfo_x.return_value = 100
        root.winfo_rooty.return_value = root.winfo_y.return_value = 70
        root.winfo_width.return_value = 480
        root.winfo_height.return_value = 300
        png = ocr_tools._img_bytes(Image.new("RGB", (480, 300)))

        def dispatch(_flags):
            callbacks = dict(call.args for call in root.bind.call_args_list)
            events = dict(call.args for call in label.bind.call_args_list)
            callbacks["<Map>"](SimpleNamespace(widget=root))
            root.after.call_args.args[1]()  # 初始化真实窗口尺寸
            # 模拟窗口尚未落位时收到下一条消息，局部坐标仍停在旧值。
            def pointer(x, y):
                return SimpleNamespace(x_root=x, y_root=y, x=60, y=50)
            # 无边框窗口点一下角落再松手，不能缩小 2px 或重采样。
            events["<Button-1>"](pointer(579, 369))
            events["<ButtonRelease-1>"](pointer(579, 369))
            events["<Button-1>"](pointer(160, 120))
            events["<B1-Motion>"](pointer(190, 150))
            events["<B1-Motion>"](pointer(190, 150))
            events["<ButtonRelease-1>"](pointer(30, 40))
            callbacks["<Destroy>"](SimpleNamespace(widget=root))
            return 1

        root.tk.dooneevent.side_effect = dispatch
        with patch.object(ocr_tools, "pin_copy_to_clipboard"), \
                patch("tkinter.Tk", return_value=root), patch("tkinter.Label", return_value=label), \
                patch("PIL.ImageTk.PhotoImage") as photo:
            ocr_tools.pin_image(png)
            ocr_tools.close_all_pins()
        self.assertEqual([call.args[0] for call in root.geometry.call_args_list],
                         ["480x300", "+130+100", "+-30+-10"])
        photo.assert_called_once()

    def test_empty_queue_and_endless_messages_both_wait_and_allow_stop(self):
        from _tkinter import DONT_WAIT

        for busy in (0, 1):
            with self.subTest(busy=busy):
                stop = threading.Event()
                root = Mock()
                loop = snip_loop.OverlayLoop()
                loop.shown = True

                def dispatch(flags):
                    self.assertTrue(flags & DONT_WAIT)
                    self.assertLessEqual(root.tk.dooneevent.call_count, 128)
                    return busy

                def cancel(delay):
                    self.assertGreater(delay, 0)
                    stop.set()

                root.tk.dooneevent.side_effect = dispatch
                with patch.object(stop, "wait", side_effect=cancel) as wait:
                    loop.run(root, stop)
                wait.assert_called_once()
                self.assertGreaterEqual(root.tk.dooneevent.call_count, 1)

    def test_stop_is_checked_between_messages(self):
        stop = threading.Event()
        root = Mock()
        root.tk.dooneevent.side_effect = lambda _: stop.set() or 1
        snip_loop.OverlayLoop().run(root, stop)
        root.tk.dooneevent.assert_called_once()

    def test_explicit_idle_dispatch_rescues_unmapped_windows(self):
        from _tkinter import DONT_WAIT, IDLE_EVENTS
        stop = threading.Event()
        root = Mock()
        loop = snip_loop.OverlayLoop()

        def dispatch(flags):
            if flags == IDLE_EVENTS | DONT_WAIT:
                loop.shown = True
                stop.set()
                return 1
            return 0

        root.tk.dooneevent.side_effect = dispatch
        with patch.object(stop, "wait", side_effect=lambda _: stop.set()):
            loop.run(root, stop)
        self.assertTrue(loop.shown)

    def test_first_frame_timeout_does_not_require_a_tk_timer(self):
        root = Mock()
        root.tk.dooneevent.return_value = 0
        with patch.object(snip_loop, "_FIRST_FRAME_SEC", 0), self.assertLogs("vigil.ocr", "WARNING"):
            snip_loop.OverlayLoop().run(root, threading.Event())
        root.tk.dooneevent.assert_not_called()

    @unittest.skipUnless(sys.platform == "win32", "需要 Windows Tk")
    def test_real_windows_tk_lifecycle(self):
        proc = subprocess.run(
            [sys.executable, "-X", "utf8", "-m", "tests.test_snip_loop", "--exercise"],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=40, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertNotIn("Exception in Tkinter callback", proc.stderr)


def _exercise_windows():
    import tkinter as tk
    from PIL import Image, ImageGrab
    from vigil.tools import snip_toolbar, snip_windows

    # 真 Tk 控件和事件绑定，但不读取桌面、不抢焦点、不操作系统剪贴板。
    ImageGrab.grab = lambda **kw: Image.new("RGB", (1200, 600), "#3467ab")
    snip_windows.window_candidates = lambda *_: []
    ocr_tools._virtual_origin = lambda: (-200, 0)
    ocr_tools._copy_image_clipboard = lambda image, *, png: copies.append(png) or action != "retry"
    snip_toolbar.dpi_scale = lambda: 1.0
    real_tk = tk.Tk
    copies, deliveries = [], []
    ready = threading.Event()
    release = threading.Event()
    delivered = threading.Event()

    def recognize(image):
        assert release.wait(5)
        return {"text": "sample", "engine": "fixture"}

    def opener(text, err, geom):
        deliveries.append((text, geom["parent"] is None, Image.open(io.BytesIO(geom["image"])).size))
        delivered.set()
        return Mock()

    def make_root():
        root = real_tk()
        root.attributes("-alpha", 0)
        root.focus_force = lambda: None
        if action == "pin":
            return root
        if action == "starved":
            root.after_idle = lambda fn: ready.set()
            root.after = lambda *args: None
        else:
            root.after(80, lambda: _interact(root, action, ready, delivered))
        return root

    tk.Tk = make_root
    ocr_tools.ocr_image = recognize
    ocr_tools.set_panel_opener(opener)
    action = "pin"
    with patch.object(ocr_tools, "pin_copy_to_clipboard", return_value=True):
        for _ in range(2):
            assert ocr_tools.pin_image(ocr_tools._img_bytes(Image.new("RGB", (120, 80))))["ok"]
        assert ocr_tools.close_all_pins() == {"ok": True, "closed": 2, "remaining": 0}
        assert not ocr_tools._pin_windows
    tool = ocr_tools.SnipTool()
    for action in ("starved", "idle", "idle", "idle"):
        ready.clear()
        tool.show()
        assert ready.wait(3), action
        if action == "starved":
            time.sleep(0.1)
        assert len(_snip_threads()) == 1, _snip_threads()
    _measure_idle()
    action = "cancel"
    assert tool.show_and_wait(3).get("cancelled")
    action = "retry"
    assert tool.show_and_wait(3).get("cancelled") and len(copies) == 1
    action = "done"
    result = tool.show_and_wait(3)
    assert result["ok"] and copies[-1] is result["png"], result.keys()
    assert Image.open(io.BytesIO(result["png"])).size == (300, 150)
    assert Image.open(io.BytesIO(result["png"])).getpixel((0, 0)) == (52, 103, 171)
    for action in ("late", "live"):
        delivered.clear()
        assert tool.show_and_wait(4).get("cancelled")
        release.set()
        assert delivered.wait(3)
    assert deliveries == [("sample", True, (300, 150)), ("sample", False, (300, 150))], deliveries
    gc.collect()
    assert not _snip_threads(), _snip_threads()
    assert ocr_tools._snip_current is None


def _interact(root, action, ready, delivered):
    from vigil.tools import snip_toolbar

    canvas, = root.winfo_children()
    if action == "idle":
        ready.set()
        return
    if action == "cancel":
        canvas.event_generate("<Button-3>")
        return
    canvas.event_generate("<ButtonPress-1>", x=100, y=100)
    canvas.event_generate("<B1-Motion>", x=400, y=250)
    canvas.event_generate("<ButtonRelease-1>", x=400, y=250)
    bar = snip_toolbar.build(
        [key for _, key in ocr_tools._SNIP_TOOLS], ocr_tools._SNIP_COLORS,
        [key for _, key in ocr_tools._SNIP_ACTIONS if key not in ("close", "done")],
        context="none",
    )
    key = "done" if action in ("done", "retry") else "ocr"
    button = next(item for item in bar["buttons"] if item["act"] == key)
    x, y = snip_toolbar.toolbar_position(
        dict(x=100, y=100, w=300, h=150), (bar["w"], bar["h"]), (1200, 600), 8, 10)
    canvas.event_generate("<ButtonPress-1>", x=x + button["x"] + button["w"] // 2,
                          y=y + button["y"] + button["h"] // 2)
    if action == "done":
        return

    def cancel():
        if action == "live" and not delivered.is_set():
            root.after(20, cancel)
            return
        canvas.event_generate("<Button-3>")

    cancel()


def _snip_threads():
    return [t.name for t in threading.enumerate() if t.name.startswith("vigil-snip-")]


def _measure_idle():
    cpu = time.process_time()
    start = time.monotonic()
    time.sleep(1.0)
    fraction = (time.process_time() - cpu) / (time.monotonic() - start)
    print(f"idle: {fraction:.2%} of one core", flush=True)
    assert fraction < 0.20, fraction


if __name__ == "__main__":
    if "--exercise" in sys.argv:
        _exercise_windows()
    else:
        unittest.main()
