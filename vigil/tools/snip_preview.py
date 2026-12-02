"""截图遮罩的像素准备。由遮罩线程调用，Pillow 和 Tk 沿用截图入口的可选依赖。"""
import logging
from functools import lru_cache

log = logging.getLogger("vigil.ocr")

_DIM_BRIGHTNESS = 0.45
_LARGE_SELECTION_PIXELS = 1920 * 1080


@lru_cache(maxsize=1)
def _dim_table():
    from PIL import Image, ImageEnhance

    # 让 Pillow 决定 256 档的舍入，保持现有遮罩颜色逐像素一致。
    ramp = Image.frombytes("L", (256, 1), bytes(range(256)))
    return tuple(ImageEnhance.Brightness(ramp).enhance(_DIM_BRIGHTNESS).tobytes()) * 3


def dim_screen(screenshot):
    if screenshot.mode == "RGB":
        return screenshot.point(_dim_table())
    from PIL import ImageEnhance

    return ImageEnhance.Brightness(screenshot).enhance(_DIM_BRIGHTNESS)


class SelectionPreview:
    """在同一 Tcl 解释器中复用大选区位图，导出仍直接裁切原始截图。"""

    def __init__(self, root, screenshot, tk, image_tk):
        self._root = root
        self._screenshot = screenshot
        self._tk = tk
        self._image_tk = image_tk
        self._can_copy = True
        self._source_photo = None
        self._region_photo = None
        self._last_box = None
        self._last_photo = None

    def render(self, box):
        if box == self._last_box:
            return self._last_photo
        photo = None
        if self._can_copy and self._is_large_crop(box):
            try:
                photo = self._copy_photo(box)
            except self._tk.TclError:
                log.warning("截图预览无法复用 Tk 图片，改用 Pillow 裁切", exc_info=True)
                self._can_copy = False
                self.clear()
        if photo is None:
            photo = self._image_tk.PhotoImage(self._screenshot.crop(box), master=self._root)
        self._last_box = box
        self._last_photo = photo
        return photo

    def _is_large_crop(self, box):
        left, top, right, bottom = box
        width, height = self._screenshot.size
        # 小选区继续直接裁切，省掉为一次小截图上传整个桌面的开销。
        return (0 <= left < right <= width and 0 <= top < bottom <= height
                and (right - left) * (bottom - top) >= _LARGE_SELECTION_PIXELS)

    def _copy_photo(self, box):
        if self._source_photo is None:
            self._source_photo = self._image_tk.PhotoImage(self._screenshot, master=self._root)
            self._region_photo = self._tk.PhotoImage(master=self._root)
        photo = self._region_photo
        # -shrink 清掉缩选区后剩余的边缘，set 保留源像素及透明度。
        photo.tk.call(photo, "copy", self._source_photo, "-from", *box,
                      "-shrink", "-compositingrule", "set")
        return photo

    def clear(self):
        self._last_box = None
        self._last_photo = None
        self._region_photo = None
        self._source_photo = None
