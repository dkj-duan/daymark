"""普通截图和滚动截图共用的图片保存对话框。"""
import datetime


def choose_screenshot_save_path(parent):
    from tkinter import filedialog
    name = f"snip-{datetime.datetime.now():%Y%m%d-%H%M%S}.png"
    return filedialog.asksaveasfilename(parent=parent, defaultextension='.png',
                                        initialfile=name, filetypes=[('PNG 图片', '*.png')])
