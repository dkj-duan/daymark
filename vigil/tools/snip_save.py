"""截图保存路径和已编码 PNG 的写入。"""
import datetime
import logging
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

log = logging.getLogger('vigil.ocr')


def choose_screenshot_save_path(parent):
    from tkinter import filedialog
    name = f"snip-{datetime.datetime.now():%Y%m%d-%H%M%S}.png"
    return filedialog.asksaveasfilename(parent=parent, defaultextension='.png',
                                        initialfile=name, filetypes=[('PNG 图片', '*.png')])


def write_screenshot_png(path, png):
    """先写同目录临时文件，避免保存失败时只留下半张 PNG 或破坏原文件。"""
    destination = Path(path)
    staged = None
    try:
        with NamedTemporaryFile(dir=destination.parent, suffix='.png.tmp',
                                prefix='.daymark-', delete=False) as stream:
            staged = stream.name
            stream.write(png)
        os.replace(staged, destination)
    finally:
        if staged is not None:
            try:
                Path(staged).unlink(missing_ok=True)
            except OSError:
                log.warning('无法清理截图保存临时文件：%s', staged, exc_info=True)
