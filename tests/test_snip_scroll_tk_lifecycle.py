"""Run the real Tk capture windows in a child process to catch Tcl thread crashes."""
import os
import subprocess
import sys
import unittest


@unittest.skipUnless(sys.platform == 'win32', '需要 Windows 桌面 Tk')
class ScrollTkLifecycleTest(unittest.TestCase):
    def test_toolbar_keeps_screen_position_after_windows_are_mapped(self):
        script = r'''
import tkinter as tk
from PIL import Image
from vigil.tools.snip_scroll_window import start_scroll_capture, control_position, _virtual_bounds
root = tk.Tk(); root.withdraw()
box = (800, 200, 1400, 700)
bar = start_scroll_capture(root, Image.new('RGB', (600, 500), 'white'), box,
                           lambda *_: True, lambda: None, copy_image=lambda *_a, **_kw: True)
expected = control_position(box, (bar.winfo_reqwidth(), bar.winfo_reqheight()), _virtual_bounds(bar))
def check():
    actual = (bar.winfo_rootx(), bar.winfo_rooty())
    print(actual, expected, flush=True)
    root.destroy()
    if actual != expected:
        raise SystemExit(1)
root.after(150, check)
root.mainloop()
'''
        completed = subprocess.run(
            [sys.executable, '-c', script], cwd=os.getcwd(), capture_output=True,
            text=True, encoding='utf-8', errors='replace', timeout=15,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        )
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)

    def test_cancel_during_capture_and_finish_release_tk_on_owner_thread(self):
        # Tcl_AsyncDelete terminates the interpreter, so this cannot safely be
        # asserted in the main unittest process or represented by Tk mocks.
        script = r'''
import gc, threading, time, tkinter as tk
from PIL import Image, ImageGrab
from vigil.tools.snip_scroll_window import start_scroll_capture
from vigil.tools import snip_toolbar

main = tk.Tk(); main.withdraw()
errors = []
def grab(*args, **kwargs):
    time.sleep(.45)
    return Image.new('RGB', (120, 120), 'white')
ImageGrab.grab = grab

def run(action):
    try:
        root = tk.Tk(); root.withdraw()
        def close(*_):
            root.destroy()
            return True
        bar = start_scroll_capture(root, Image.new('RGB', (120, 120), 'white'),
                                   (100, 100, 220, 220), close, close,
                                   copy_image=lambda *_a, **_kw: True)
        canvas, = bar.winfo_children()
        ribbon = snip_toolbar.build(('scroll',), (), ('save',), context='none',
                                    caption='长截图', scale=snip_toolbar.dpi_scale())
        name = 'close' if action == '取消' else 'done'
        button = next(item for item in ribbon['buttons'] if item['act'] == name)
        x = ribbon['pad'] + button['x'] + button['w'] // 2
        y = ribbon['pad'] + button['y'] + button['h'] // 2
        root.after(400, lambda: canvas.event_generate('<Button-1>', x=x, y=y))
        root.mainloop()
        del canvas, bar, root
        gc.collect()
    except Exception as exc:
        errors.append(repr(exc))

for action in ('取消', '完成', '取消'):
    thread = threading.Thread(target=run)
    thread.start(); thread.join(8)
    assert not thread.is_alive(), '截图线程没有退出'
    del thread
    gc.collect(); time.sleep(.6); gc.collect()
main.destroy(); del main; gc.collect()
assert not errors, errors
'''
        completed = subprocess.run(
            [sys.executable, '-c', script], cwd=os.getcwd(), capture_output=True,
            text=True, encoding='utf-8', errors='replace', timeout=30,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        )
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
