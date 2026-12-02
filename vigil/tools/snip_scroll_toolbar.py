"""长截图工具栏的 Tk 接线，视觉与命中区复用普通截图的 Pillow 渲染。"""
import logging
import sys

log = logging.getLogger('vigil.snip_scroll')
_KEY_COLOR = '#010203'


class ScrollToolbar:
    def __init__(self, window, actions):
        import tkinter as tk
        from . import snip_toolbar

        self.actions = actions
        self.scale = snip_toolbar.dpi_scale()
        self.status = '长截图 · 向下滚动'
        self.hover = None
        self.is_auto = False
        self.is_exporting = False
        self.photo = None
        self.buttons = []
        self.is_shaped = False
        if sys.platform == 'win32':
            try:
                window.attributes('-transparentcolor', _KEY_COLOR)
                self.is_shaped = True
            except tk.TclError:
                log.debug('长截图工具栏透明圆角不可用', exc_info=True)
        self.background = _KEY_COLOR if self.is_shaped else '#ffffff'
        self.canvas = tk.Canvas(window, bg=self.background, bd=0, highlightthickness=0)
        self.canvas.pack()
        self.item = self.canvas.create_image(0, 0, anchor='nw')
        self.canvas.bind('<Motion>', self._motion)
        self.canvas.bind('<Leave>', lambda _event: self._change_hover(None))
        self.canvas.bind('<Button-1>', self._click)
        self._render()

    def set_status(self, text):
        if text != self.status:
            self.status = text
            self._render()

    def set_auto(self, is_auto):
        if is_auto != self.is_auto:
            self.is_auto = is_auto
            self._render()

    def set_exporting(self, is_exporting):
        self.is_exporting = is_exporting
        if is_exporting:
            self.hover = None
            self.canvas.configure(cursor='arrow')
        self._render()

    def _render(self):
        from PIL import Image, ImageTk
        from . import snip_toolbar

        labels = {'scroll': '暂停自动滚动' if self.is_auto else '自动滚动',
                  'save': '保存 PNG', 'close': '取消 · Esc', 'done': '完成并复制'}
        caption = self.status
        if self.hover and '\n' not in caption:
            caption += '\n' + labels[self.hover]
        ribbon = snip_toolbar.build(
            ('scroll',) if 'scroll' in self.actions else (), (), ('save',),
            selected_tool='scroll' if self.is_auto else None, hover=self.hover,
            scale=self.scale, context='none', caption=caption,
            disabled_actions=self.actions if self.is_exporting else ())
        bitmap = ribbon['image']
        surface = Image.new('RGB', bitmap.size, self.background)
        alpha = bitmap.getchannel('A')
        # Windows Tk 的透明色是像素级开关，避免把半透明阴影混成一圈暗边。
        mask = alpha.point(lambda value: 255 if value >= 128 else 0) if self.is_shaped else alpha
        surface.paste(bitmap, mask=mask)
        photo = ImageTk.PhotoImage(surface, master=self.canvas)
        self.canvas.itemconfigure(self.item, image=photo)
        self.photo = photo
        self.canvas.configure(width=photo.width(), height=photo.height())
        self.buttons = ribbon['buttons']
        self.pad = ribbon['pad']

    def _hit(self, event):
        if self.is_exporting:
            return None
        x, y = event.x - self.pad, event.y - self.pad
        return next((b['act'] for b in self.buttons
                     if b['x'] <= x < b['x'] + b['w']
                     and b['y'] <= y < b['y'] + b['h']), None)

    def _change_hover(self, action):
        if action != self.hover:
            self.hover = action
            self.canvas.configure(cursor='hand2' if action else 'arrow')
            self._render()

    def _motion(self, event):
        self._change_hover(self._hit(event))

    def _click(self, event):
        action = self._hit(event)
        if action in self.actions:
            self.canvas.focus_set()
            self.actions[action]()
