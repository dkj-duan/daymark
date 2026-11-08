"""滚动截图的缩略预览与选区边框；仅依赖 Pillow 和 Tk。"""
import logging
from PIL import Image

log = logging.getLogger('vigil.snip_scroll')

PREVIEW_WIDTH = 180
MAX_PREVIEW_HEIGHT = 4096


class PreviewBuffer:
    """只保存缩略图，不重复持有完整长截图。"""
    def __init__(self, first):
        self.scale = min(1.0, PREVIEW_WIDTH / first.width, MAX_PREVIEW_HEIGHT / first.height)
        self._image = first.resize((max(1, round(first.width * self.scale)),
                                    max(1, round(first.height * self.scale))))

    def append(self, strip):
        height = max(1, round(strip.height * self.scale))
        if self._image.height + height > MAX_PREVIEW_HEIGHT:
            factor = MAX_PREVIEW_HEIGHT / (self._image.height + height)
            self.scale *= factor
            self._image = self._image.resize((max(1, round(self._image.width * factor)),
                                              max(1, round(self._image.height * factor))))
            height = max(1, round(strip.height * self.scale))
        height = min(height, MAX_PREVIEW_HEIGHT - self._image.height)
        if height <= 0:
            return
        part = strip.resize((self._image.width, height))
        image = Image.new('RGB', (self._image.width, self._image.height + height))
        image.paste(self._image, (0, 0))
        image.paste(part, (0, self._image.height))
        self._image = image

    def image(self):
        return self._image


def preview_position(box, size, bounds):
    left, top, right, bottom = box
    width, height = size
    vx, vy, vr, vb = bounds
    y = max(vy, min(top, vb - height))
    for x in (right + 10, left - width - 10):
        if vx <= x and x + width <= vr:
            return x, y
    return None


class ScrollPreview:
    def __init__(self, root, first, box, bounds, exclude):
        self.buffer = PreviewBuffer(first)
        self.windows = []
        self.hidden = []
        self.photo = None
        try:
            self._create_windows(root, box, bounds, exclude)
        except Exception:
            # Remove already-created overlays before the caller restores the
            # normal screenshot window and reports the initialization error.
            self.close()
            log.exception('长截图预览窗口创建失败')
            raise

    def _create_windows(self, root, box, bounds, exclude):
        import tkinter as tk
        left, top, right, bottom = box
        vx, vy, vr, vb = bounds
        # Four separate windows leave the selected area click-through so the
        # original application continues receiving mouse-wheel events.
        for x, y, w, h in ((vx, vy, vr - vx, top - vy),
                            (vx, bottom, vr - vx, vb - bottom),
                            (vx, top, left - vx, bottom - top),
                            (right, top, vr - right, bottom - top)):
            if w <= 0 or h <= 0:
                continue
            shade = tk.Toplevel(root)
            shade.overrideredirect(True)
            shade.attributes('-topmost', True)
            shade.attributes('-alpha', .42)
            shade.configure(bg='black')
            shade.geometry(f'{w}x{h}+{x}+{y}')
            self.windows.append(shade)
        for x, y, w, h in ((left - 2, top - 2, right - left + 4, 2),
                            (left - 2, bottom, right - left + 4, 2),
                            (left - 2, top, 2, bottom - top),
                            (right, top, 2, bottom - top)):
            border = tk.Toplevel(root)
            border.overrideredirect(True)
            border.attributes('-topmost', True)
            border.configure(bg='#00c878')
            border.geometry(f'{w}x{h}+{x}+{y}')
            self.windows.append(border)
        height = min(600, max(180, bottom - top))
        self.window = tk.Toplevel(root)
        self.window.overrideredirect(True)
        self.window.attributes('-topmost', True)
        self.label = tk.Label(self.window, bg='white', bd=1, relief='solid', anchor='n')
        self.label.pack(fill='both', expand=True)
        pos = preview_position(box, (PREVIEW_WIDTH + 2, height), bounds)
        if pos is None:
            pos = (max(left, right - PREVIEW_WIDTH - 4), max(top, bottom - height))
        self.window.geometry(f'{PREVIEW_WIDTH + 2}x{height}+{pos[0]}+{pos[1]}')
        self.windows.append(self.window)
        self.window.update_idletasks()
        self.needs_hide = preview_position(box, (PREVIEW_WIDTH + 2, height), bounds) is None and not exclude(self.window)
        self.height = height
        self.refresh()
        self.window.lift()

    def append(self, strip):
        self.buffer.append(strip)
        self.refresh()

    def refresh(self):
        from PIL import ImageTk
        image = self.buffer.image().copy()
        image.thumbnail((PREVIEW_WIDTH, self.height), Image.Resampling.LANCZOS)
        self.photo = ImageTk.PhotoImage(image, master=self.window)
        self.label.configure(image=self.photo)

    def hide(self):
        if self.needs_hide:
            self.window.withdraw()

    def show(self):
        if self.needs_hide:
            self.window.deiconify()

    def suspend(self):
        for window in self.windows:
            window.withdraw()

    def resume(self):
        for window in self.windows:
            window.deiconify()
        self.window.lift()

    def close(self):
        for window in self.windows:
            window.destroy()
        self.windows.clear()
        self.photo = None
