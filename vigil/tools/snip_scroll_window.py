"""滚动长截图的小型控制条；采集与拼接在后台，Tk 操作只在截图线程。"""
import logging
import queue
import sys
from concurrent.futures import ThreadPoolExecutor

from ..memory_tools import idle_seconds
from .snip_scroll import ScrollStitcher, StitchError, StitchLimitError
from .snip_scroll_auto import AutoScroll, bind_scroll_target
from .snip_scroll_compose import encode_frame
from .snip_scroll_preview import ScrollPreview
from .snip_scroll_toolbar import ScrollToolbar
from .snip_save import choose_screenshot_save_path, write_screenshot_png

log = logging.getLogger('vigil.snip_scroll')


def control_position(box, size, bounds):
    """右对齐选区上沿；空间不足时贴屏幕顶部。"""
    left, top, right, bottom = box
    width, height = size
    vx, vy, vr, vb = bounds
    return max(vx, min(right - width, vr - width)), max(vy, top - height - 8)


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


def _capture_sample(stitch, rejected, box):
    from PIL import ImageChops, ImageGrab

    image = None
    try:
        image = ImageGrab.grab(bbox=box, all_screens=True).convert('RGB')
        if ImageChops.difference(stitch.previous, image).getbbox() is None:
            return 'unchanged', '', None
        if rejected is not None and ImageChops.difference(rejected, image).getbbox() is None:
            return 'waiting', '', None
        height = stitch.height
        stitch.add(image)
        added = stitch.height - height
        return 'ok', '', image.crop((0, image.height - added, image.width, image.height))
    except StitchLimitError as exc:
        return 'limit', str(exc), None
    except StitchError as exc:
        return 'error', str(exc), image
    except Exception as exc:
        log.exception('长截图采集发生异常')
        return 'error', str(exc), image


def start_scroll_capture(root, first, screen_box, complete, cancel, *, copy_image):
    import tkinter as tk

    stitch = ScrollStitcher(first)
    auto = AutoScroll()
    scroll_target = None
    root.withdraw()
    win = tk.Toplevel(root)
    win.overrideredirect(True)
    win.attributes('-topmost', True)
    state = {'busy': False, 'closed': False, 'rejected': None,
             'finish': None, 'finish_after_busy': False, 'hidden': False,
             'capture_excluded': False, 'last_error': None, 'preview_hidden': False,
             'follow_job': None, 'limit': None, 'exporting': False, 'partial': None}
    try:
        preview = ScrollPreview(root, first, screen_box, _virtual_bounds(win), _exclude_from_capture)
    except Exception:
        log.exception('长截图界面初始化失败')
        win.destroy()
        root.deiconify()
        raise

    # 每次只允许一次采集、合成或导出。后台任务仅持有 PIL 数据，不捕获窗口。
    executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix='vigil-scroll')
    state.update(quiet_frames=0, skipped=0)

    def shutdown(event=None):
        if event is not None and event.widget is not win:
            return
        state['closed'] = True
        executor.shutdown(wait=False, cancel_futures=True)

    win.bind('<Destroy>', shutdown)

    def cancel_follow():
        if state['follow_job'] is not None:
            root.after_cancel(state['follow_job'])
            state['follow_job'] = None

    def schedule_follow(delay=120):
        if state['closed'] or state['limit']:
            return
        cancel_follow()

        def tick():
            state['follow_job'] = None
            follow_tick()

        state['follow_job'] = root.after(delay, tick)

    def stop():
        if not state['closed'] and not state['exporting']:
            shutdown()
            cancel_follow()
            preview.close()
            win.destroy()
            cancel()

    def pause_auto():
        auto.pause()
        toolbar.set_auto(False)

    def toggle_auto():
        nonlocal scroll_target
        if state['closed'] or state['finish'] is not None or state['limit']:
            return
        if auto.is_running:
            pause_auto()
            toolbar.set_status('自动滚动已暂停，可手动继续')
            return
        if scroll_target is None:
            try:
                scroll_target = bind_scroll_target(screen_box)
            except OSError as exc:
                log.info('长截图自动滚动不可用：%s', exc)
                toolbar.set_status(str(exc))
                return
        auto.start()
        state['partial'] = None
        toolbar.set_auto(True)
        toolbar.set_status('正在自动滚动…')
        if not state['busy']:
            schedule_follow(0)

    def finish(save):
        if state['closed'] or state['finish'] is not None:
            return
        pause_auto()
        state['finish'] = save
        state['finish_after_busy'] = state['busy']
        if state['limit']:
            start_composition(save)
            return
        toolbar.set_status('正在采集最后画面…')
        if not state['busy']:
            cancel_follow()
            follow_tick()

    def run_dialog(open_dialog):
        # Tk 对话框有嵌套事件循环，暂停采集并移开高亮、预览和置顶工具条。
        state['busy'] = True
        try:
            preview.suspend()
            win.attributes('-topmost', False)
            return open_dialog(win)
        finally:
            state['busy'] = False
            try:
                if win.winfo_exists():
                    preview.resume()
                    win.attributes('-topmost', True)
                    win.lift()
            except tk.TclError:
                log.debug('对话框已随长截图关闭', exc_info=True)

    def begin_export(save, image):
        path = None
        if save:
            try:
                path = run_dialog(choose_screenshot_save_path)
            except tk.TclError:
                log.exception('长截图保存对话框打开失败')
                toolbar.set_status('保存窗口打开失败，请重试')
                state['finish'] = None
                return
            if not path:
                toolbar.set_status(state['limit'] or '继续滚动，或选择复制与保存')
                state['finish'] = None
                return

        state['exporting'] = True
        toolbar.set_exporting(True)
        action = '保存' if save else '复制'
        warning = '\n部分固定区域可能残留' if stitch.unresolved else ''
        toolbar.set_status(f'正在{action}长图…{warning}')

        def export():
            png = encode_frame(image)
            if save:
                write_screenshot_png(path, png)
            elif not copy_image(image, png=png):
                return None
            return png

        def finish_export(png, error):
            if png is None:
                state['exporting'] = False
                toolbar.set_exporting(False)
                state['finish'] = None
                toolbar.set_status(f'{action}失败：{error}' if error else '复制失败，请保存')
                schedule_follow()
                return
            shutdown()
            preview.close()
            if warning:
                toolbar.set_status(f'已{action}长图{warning}')
                root.after(1500, lambda: complete(png, not save))
            else:
                complete(png, not save)

        run_background(f'{action}长截图', export, finish_export)

    def run_background(action, operation, on_done):
        """结果回到 Tk 线程，后台只持有图像和文件数据。"""
        state['busy'] = True
        replies = queue.Queue(maxsize=1)

        def work():
            try:
                replies.put((operation(), None))
            except Exception as exc:
                log.exception('%s失败', action)
                replies.put((None, str(exc)))

        def poll():
            if state['closed']:
                return
            try:
                result, error = replies.get_nowait()
            except queue.Empty:
                root.after(60, poll)
                return
            state['busy'] = False
            on_done(result, error)

        executor.submit(work)
        root.after(60, poll)

    def start_composition(save):
        toolbar.set_status('正在生成长图…')

        def composed(image, error):
            if error:
                state['finish'] = None
                toolbar.set_status(f'长图生成失败：{error}')
                schedule_follow()
                return
            if stitch.unresolved:
                log.warning('长截图中部分固定区域无法从其他画面恢复，可能出现重复')
            begin_export(save, image)
            if state['finish'] is None:
                schedule_follow()

        run_background('合成长截图', stitch.image, composed)

    def follow_tick():
        if state['closed'] or state['busy'] or state['limit']:
            return
        # 仍以 120ms 检查输入。连续静帧后只低频抓图；滚轮、翻页或
        # 最终确认立即恢复，不能让降频漏掉自动滚动和最后一帧。
        if not auto.is_running and state['finish'] is None and state['quiet_frames'] >= 3:
            idle = idle_seconds()
            skip_limit = 9 if state['quiet_frames'] >= 6 else 2
            if idle is not None and idle > 0.35 and state['skipped'] < skip_limit:
                state['skipped'] += 1
                schedule_follow()
                return
        state['skipped'] = 0
        try:
            delay = auto.prepare_capture(scroll_target)
        except OSError as exc:
            log.info('长截图自动滚动已暂停：%s', exc)
            pause_auto()
            toolbar.set_status(str(exc))
            delay = 0
        state['busy'] = True
        if delay:
            root.after(delay, capture_frame)
        else:
            capture_frame()

    def capture_frame():
        if state['closed']:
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
        replies = queue.Queue(maxsize=1)
        rejected = state['rejected']

        def work():
            replies.put(_capture_sample(stitch, rejected, screen_box))

        def poll():
            if state['closed']:
                return
            try:
                result, error, payload = replies.get_nowait()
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
            quiet = result in ('unchanged', 'waiting')
            state['quiet_frames'] = state['quiet_frames'] + 1 if quiet else 0
            if result == 'limit':
                pause_auto()
                state['limit'] = error
                state['rejected'] = None
                log.info('长截图停止采集：%s', error)
                toolbar.set_status(error)
                if state['finish'] is not None:
                    start_composition(state['finish'])
                return
            if result == 'error':
                state['rejected'] = payload
                if error != state['last_error']:
                    log.warning('长截图采集或拼接失败：%s', error)
                    state['last_error'] = error
                if state['partial'] is None:
                    toolbar.set_status(f'未拼接：{error}')
            elif result == 'ok':
                state['partial'] = None
                state['rejected'] = None
                state['last_error'] = None
                preview.append(payload)
                warning = '' if stitch.has_fixed_detection else ' · 基础拼接'
                mode = '正在自动滚动' if auto.is_running else '滚动页面截取更多内容'
                toolbar.set_status(f'{mode} · {stitch.frames} 屏{warning}')
            elif result == 'unchanged' and (state['rejected'] is not None or state['partial'] is not None):
                state['partial'] = None
                state['rejected'] = None
                state['last_error'] = None
                toolbar.set_status('↓ 继续缓慢滚动')
            if state['finish'] is not None:
                if result in ('error', 'waiting'):
                    save = state['finish']
                    if state['partial'] is save:
                        state['partial'] = None
                        start_composition(save)
                        return
                    state['partial'] = save
                    state['finish'] = None
                    action = '保存' if save else '完成'
                    toolbar.set_status(f'最新画面未拼接，可回滚续拼\n再次点「{action}」导出已拼接部分')
                    schedule_follow()
                    return
                elif state['finish_after_busy']:
                    state['finish_after_busy'] = False
                    schedule_follow(0)
                    return
                else:
                    start_composition(state['finish'])
                    return
            if auto.is_running:
                delay, hint = auto.observe(result)
                if not auto.is_running:
                    pause_auto()
                if hint:
                    toolbar.set_status(hint)
                schedule_follow(120 if delay is None else delay)
            else:
                schedule_follow()

        def start_worker():
            if state['closed']:
                return
            executor.submit(work)
            root.after(60, poll)

        # Hiding a window is asynchronous in the desktop compositor.
        if state['hidden'] or state['preview_hidden']:
            root.after(60, start_worker)
        else:
            start_worker()

    actions = {'save': lambda: finish(True), 'close': stop, 'done': lambda: finish(False)}
    if sys.platform == 'win32':
        actions['scroll'] = toggle_auto
    toolbar = ScrollToolbar(win, actions)
    win.bind('<Escape>', lambda _event: stop())
    win.bind('<Return>', lambda _event: finish(False))
    win.bind('<Control-s>', lambda _event: finish(True))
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
    state['capture_excluded'] = _exclude_from_capture(win)
    # Tk/Windows may reset the first geometry when the window is mapped after
    # the other topmost overlays. Reapply it once the mapping has completed.
    win.after_idle(lambda: (win.geometry(f'{width}x{height}+{x}+{y}'), win.lift()))
    schedule_follow(300)
    return win
