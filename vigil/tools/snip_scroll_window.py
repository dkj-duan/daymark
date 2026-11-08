"""滚动长截图的小型控制条；采集与拼接在后台，Tk 操作只在截图线程。"""
import logging
import queue
import threading
import sys

from .snip_scroll import ScrollStitcher, StitchError
from .snip_scroll_preview import ScrollPreview
from .snip_save import choose_screenshot_save_path

log = logging.getLogger('vigil.snip_scroll')


def control_position(box, size, bounds):
    """右对齐选区上沿；空间不足时贴屏幕顶部。"""
    left, top, right, bottom = box
    width, height = size
    vx, vy, vr, vb = bounds
    return max(vx, min(right - width, vr - width)), max(vy, top - height - 8)


def _action_icons(win):
    """复用截图工具栏图标与颜色，避免长截图出现第二套图标风格。"""
    from PIL import Image, ImageDraw, ImageTk
    from . import snip_toolbar
    scale = snip_toolbar.dpi_scale()
    size = max(20, round(24 * scale))
    icons = {}
    for action, color in (('save', snip_toolbar.TEXT2), ('close', snip_toolbar.DANGER),
                          ('done', snip_toolbar.ACCENT)):
        image = Image.new('RGBA', (size * 2, size * 2), (255, 255, 255, 0))
        snip_toolbar._draw_icon(ImageDraw.Draw(image), action, size, size, size * 1.5, color)
        image = image.resize((size, size), Image.Resampling.LANCZOS)
        icons[action] = ImageTk.PhotoImage(image, master=win)
    return icons


def _virtual_bounds(win):
    if sys.platform == 'win32':
        import ctypes
        metrics = ctypes.windll.user32.GetSystemMetrics
        x, y, width, height = (metrics(index) for index in (76, 77, 78, 79))
        if width > 0 and height > 0:
            return x, y, x + width, y + height
    return 0, 0, win.winfo_screenwidth(), win.winfo_screenheight()


def _exclude_from_capture(win):
    """Ask Windows to omit the control strip from desktop capture when possible."""
    if sys.platform != 'win32':
        return False
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    user32.GetAncestor.argtypes = (wintypes.HWND, wintypes.UINT)
    user32.GetAncestor.restype = wintypes.HWND
    user32.SetWindowDisplayAffinity.argtypes = (wintypes.HWND, wintypes.DWORD)
    user32.SetWindowDisplayAffinity.restype = wintypes.BOOL
    hwnd = user32.GetAncestor(win.winfo_id(), 2)  # Tk's id can be a child HWND.
    if hwnd and user32.SetWindowDisplayAffinity(hwnd, 0x11):
        return True
    log.info('长截图控制条无法设置采集排除，将在采集期间隐藏')
    return False


def _round_toolbar(win):
    """与截图工具栏保持圆角；Windows 接管成功后负责释放区域。"""
    if sys.platform != 'win32':
        return
    import ctypes
    from ctypes import wintypes
    user32, gdi32 = ctypes.windll.user32, ctypes.windll.gdi32
    user32.GetAncestor.restype = wintypes.HWND
    user32.GetAncestor.argtypes = (wintypes.HWND, wintypes.UINT)
    gdi32.CreateRoundRectRgn.restype = wintypes.HRGN
    gdi32.CreateRoundRectRgn.argtypes = (ctypes.c_int,) * 6
    user32.SetWindowRgn.argtypes = (wintypes.HWND, wintypes.HRGN, wintypes.BOOL)
    gdi32.DeleteObject.argtypes = (wintypes.HGDIOBJ,)
    hwnd = user32.GetAncestor(win.winfo_id(), 2)
    if not hwnd:
        return
    radius = max(12, round(12 * win.winfo_fpixels('1i') / 96))
    region = gdi32.CreateRoundRectRgn(0, 0, win.winfo_width() + 1,
                                      win.winfo_height() + 1, radius * 2, radius * 2)
    if region and not user32.SetWindowRgn(hwnd, region, True):
        gdi32.DeleteObject(region)
        log.debug('无法设置长截图工具栏圆角')


def start_scroll_capture(root, first, screen_box, complete, cancel):
    import tkinter as tk
    from PIL import ImageChops, ImageGrab

    stitch = ScrollStitcher(first)
    root.withdraw()
    win = tk.Toplevel(root)
    win.overrideredirect(True)
    win.attributes('-topmost', True)
    panel = tk.Frame(win, bg='#ffffff', padx=8, pady=5,
                     highlightbackground='#d8e0e9', highlightthickness=1)
    panel.pack(fill='both', expand=True)
    status = tk.Label(panel, text='滚动页面截取更多内容', bg='#ffffff', fg='#64748b',
                      font=('Microsoft YaHei UI', 9), width=24, anchor='w')
    status.pack(side='left', padx=(4, 8))
    state = {'busy': False, 'closed': False, 'rejected': None, 'drag': None,
             'finish': None, 'finish_after_busy': False, 'hidden': False,
             'capture_excluded': False, 'last_error': None, 'preview_hidden': False}
    try:
        preview = ScrollPreview(root, first, screen_box, _virtual_bounds(win), _exclude_from_capture)
    except Exception:
        log.exception('长截图界面初始化失败')
        win.destroy()
        root.deiconify()
        raise

    def stop():
        if not state['closed']:
            state['closed'] = True
            preview.close()
            win.destroy()
            cancel()

    def finish(save):
        if state['closed'] or state['finish'] is not None:
            return
        state['finish'] = save
        state['finish_after_busy'] = state['busy']
        status.config(text='正在采集最后画面…')
        if not state['busy']:
            follow_tick()

    def complete_capture(save, image):
        nonlocal preview
        if save:
            # Native dialogs run a nested Tk event loop; keep the periodic
            # capture timer from sampling the dialog or changing stitch state.
            state['busy'] = True
            preview.suspend()
            try:
                win.attributes('-topmost', False)
                path = choose_screenshot_save_path(win)
            except tk.TclError:
                log.exception('长截图保存对话框打开失败')
                status.config(text='保存窗口打开失败，请重试')
                state['finish'] = None
                return
            finally:
                preview.resume()
                win.attributes('-topmost', True)
                win.lift()
                state['busy'] = False
            if not path:
                state['finish'] = None
                return
            try:
                image.save(path, format='PNG')
            except OSError as exc:
                log.exception('保存长截图失败')
                status.config(text=f'保存失败：{exc}')
                state['finish'] = None
                return
        preview.close()
        if not complete(image, not save):
            old_buffer = preview.buffer
            preview = ScrollPreview(root, first, screen_box, _virtual_bounds(win), _exclude_from_capture)
            preview.buffer = old_buffer
            preview.refresh()
            status.config(text='复制失败，请保存')
            state['finish'] = None
            return
        state['closed'] = True

    def start_composition(save):
        """PNG decoding and compositing can be expensive; keep Tk responsive."""
        state['busy'] = True
        status.config(text='正在生成长图…')
        replies = queue.Queue(maxsize=1)

        def work():
            try:
                replies.put((stitch.image(), ''))
            except Exception as exc:
                log.exception('长截图合成失败')
                replies.put((None, str(exc)))

        def poll():
            if state['closed']:
                return
            try:
                image, error = replies.get_nowait()
            except queue.Empty:
                root.after(60, poll)
                return
            state['busy'] = False
            if error:
                state['finish'] = None
                status.config(text=f'长图生成失败：{error}')
                root.after(120, follow_tick)
                return
            if stitch.unresolved:
                log.warning('长截图中部分固定区域无法从其他画面恢复，可能出现重复')
            complete_capture(save, image)
            if not state['closed']:
                root.after(120, follow_tick)

        threading.Thread(target=work, name='vigil-scroll-compose', daemon=True).start()
        root.after(60, poll)

    def follow_tick():
        if state['closed']:
            return
        if state['busy']:
            root.after(300, follow_tick)
            return
        left, top, right, bottom = screen_box
        wx, wy = win.winfo_rootx(), win.winfo_rooty()
        overlaps = wx < right and wx + win.winfo_width() > left and wy < bottom and wy + win.winfo_height() > top
        if overlaps and not state['capture_excluded']:
            win.withdraw()
            state['hidden'] = True
        if preview.needs_hide:
            preview.hide()
            state['preview_hidden'] = True
        state['busy'] = True
        replies = queue.Queue(maxsize=1)

        def work():
            image = None
            try:
                image = ImageGrab.grab(bbox=screen_box, all_screens=True).convert('RGB')
                if ImageChops.difference(stitch.previous, image).getbbox() is None:
                    replies.put(('unchanged', '', None))
                    return
                if state['rejected'] is not None and ImageChops.difference(state['rejected'], image).getbbox() is None:
                    replies.put(('waiting', '', None))
                    return
                previous_height = stitch.height
                stitch.add(image)
                added = stitch.height - previous_height
                strip = image.crop((0, image.height - added, image.width, image.height))
                replies.put(('ok', '', strip))
            except StitchError as exc:
                replies.put(('error', str(exc), image))
            except Exception as exc:
                log.exception('长截图采集发生异常')
                replies.put(('error', str(exc), image))

        def poll():
            if state['closed']:
                return
            try:
                result, error, rejected = replies.get_nowait()
            except queue.Empty:
                root.after(60, poll)
                return
            state['busy'] = False
            if state['hidden']:
                win.deiconify()
                state['hidden'] = False
            if state['preview_hidden']:
                preview.show()
                state['preview_hidden'] = False
            if result == 'error':
                state['rejected'] = rejected
                if error != state['last_error']:
                    log.warning('长截图采集或拼接失败：%s', error)
                    state['last_error'] = error
                status.config(text=f'未拼接：{error}')
            elif result == 'ok':
                state['rejected'] = None
                state['last_error'] = None
                preview.append(rejected)
                warning = ' · 固定区域请检查' if (stitch.regions[-1] or not stitch.has_fixed_detection) else ''
                status.config(text=f'滚动页面截取更多内容 · {stitch.frames} 屏{warning}')
            elif result == 'unchanged' and state['rejected'] is not None:
                state['rejected'] = None
                state['last_error'] = None
                status.config(text='↓ 继续缓慢滚动')
            if state['finish'] is not None:
                if result in ('error', 'waiting'):
                    state['finish'] = None
                    if result == 'waiting':
                        status.config(text='当前画面未能拼接，请回滚后重试')
                elif state['finish_after_busy']:
                    state['finish_after_busy'] = False
                    root.after(0, follow_tick)
                    return
                else:
                    start_composition(state['finish'])
                    return
            root.after(120, follow_tick)

        def start_worker():
            if state['closed']:
                return
            threading.Thread(target=work, name='vigil-scroll-capture', daemon=True).start()
            root.after(60, poll)

        # Hiding a window is asynchronous in the desktop compositor.
        if state['hidden'] or state['preview_hidden']:
            root.after(60, start_worker)
        else:
            start_worker()

    icons = _action_icons(win)
    win._scroll_icons = icons  # Tk 只保存图片名，窗口存活期间需保留 Python 引用。
    tk.Button(panel, text='保存', command=lambda: finish(True), relief='flat',
              image=icons['save'], bg='#ffffff', activebackground='#f3f6f9', padx=8).pack(side='left')
    tk.Button(panel, text='取消', command=stop, relief='flat',
              image=icons['close'], bg='#ffffff', activebackground='#fee2e2', padx=8).pack(side='left')
    tk.Button(panel, text='完成', command=lambda: finish(False), relief='flat',
              image=icons['done'], bg='#ffffff', activebackground='#d1fae5', padx=8).pack(side='left')
    win.bind('<Escape>', lambda _e: stop())
    win.update_idletasks()
    width, height = win.winfo_reqwidth(), win.winfo_reqheight()
    x, y = control_position(screen_box, (width, height), _virtual_bounds(win))
    # Tk interprets '-100' as an offset from the right screen edge; '+-100'
    # instead denotes the actual negative coordinate on a left-side monitor.
    # Windows Tk can ignore a position-only geometry on a newly mapped
    # override-redirect window and silently place it at the screen origin.
    win.geometry(f'{width}x{height}+{x}+{y}')
    win.lift()
    win.update_idletasks()
    _round_toolbar(win)
    state['capture_excluded'] = _exclude_from_capture(win)
    # Tk/Windows may reset the first geometry when the window is mapped after
    # the other topmost overlays. Reapply it once the mapping has completed.
    win.after_idle(lambda: (win.geometry(f'{width}x{height}+{x}+{y}'), win.lift()))
    root.after(300, follow_tick)
    return win
