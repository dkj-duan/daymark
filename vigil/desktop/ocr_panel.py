"""识别结果窗（antd 小窗版）。

SnipTool 点「识字」后把识别文字放进一个 pywebview 无边框小窗（加载前端
ocr-panel.html，真 antd 组件），贴在截图选区旁边。桌面 GUI 启动时由
desktop.py 调 ocr_tools.set_panel_opener 注入；pywebview 不可用（浏览器/CLI
模式）时 ocr_tools 自动回退 Tk 面板，故本模块任何异常都不得外抛到调用方。

设计约束（对齐 desktop_popup.py 的成熟打法，别自创）：
- hidden 创建 → 等句柄 → Win32 SetWindowPos 摆位（物理像素；选区坐标即
  物理坐标）→ win.show() 显示：hidden 窗里 WebView2 渲染是挂起的，用原生
  ShowWindow 直接显示会永远白屏；
- 识别文字经 js_api.get_result() 取——不塞 URL（识别文字可能很长）；
- 「复制全部」走 js_api.copy_text → 后端剪贴板（WebView2 的 clipboard API
  权限不可控），「关闭」/Esc 走 js_api.close()；
- 窗口不许拖（easy_drag=False）：定位由 _place 一次摆好，pywebview 默认
  easy_drag=True 会让任意位置按住拖动都移窗（连文本选区都会拽走窗口）；
- 窗口圆角走 DWM（Win11）；Win10 不认该属性时保持方角，与 Tk 兜底的
  shaped 降级同款口径。
"""
from __future__ import annotations

import logging
import threading

log = logging.getLogger("vigil.desktop.ocr_panel")

PANEL_WIDTH = 480          # 与 Tk 兜底一致的默认宽（CSS px）
PANEL_MAX_H = 440
PANEL_HANDLE_WAIT_SEC = 30  # 等窗口句柄：冷启动主窗/WebView2 初始化可能远超 5s
BG_LIGHT = "#ffffff"       # base.css [data-theme=light] --card（防渲染前露白）
BG_DARK = "#1f1f1f"        # base.css [data-theme=dark] --card


def _gui_loop_ready(webview) -> bool:
    """pywebview 的 GUI 循环是否已经跑起来（wv.start 内部才会设置 guilib）。

    启动早期（还没执行到 wv.start）创建的窗口只会被排进 children 队列，等主窗
    shown 后才真正创建；这段时间 _place 等不到句柄，窗就永远隐藏——用户看到
    的是「点识字没反应」（2026-10 用户反馈：启动后一段时间内识字都不出窗）。
    没就绪时返回 False，让调用方改用 Tk 兜底，先把文字显示出来。"""
    return getattr(webview, "guilib", None) is not None


class _PanelApi:
    """结果窗的 js_api：取文本、保存笔记、复制和关闭。"""

    def __init__(self, text, err, image=None):
        self._text = text or ""
        self._err = err or ""
        self._image = image
        self._panel = None          # create_window 后回填（关闭要走句柄）
        self._close_requested = False

    def get_result(self):
        """识别结果：text 为空时 err 非空即识别失败（前端据此渲染空态）。"""
        return {"text": self._text, "err": self._err, "has_image": bool(self._image)}

    def save_note(self, text):
        image = self._image
        from ..tools.ocr_tools import save_result_note
        try:
            note = save_result_note(image, str(text or ""))
            return {"ok": True, "uid": note["uid"]}
        except Exception as exc:
            log.exception("识字结果保存笔记失败")
            return {"ok": False, "error": str(exc) or "保存失败"}

    def save_inbox(self, text):
        image = self._image
        from ..tools.ocr_tools import save_result_inbox
        try:
            item = save_result_inbox(image, str(text or ""))
            return {"ok": True, "id": item["id"]}
        except (ValueError, RuntimeError, OSError) as exc:
            log.exception("识字结果保存到收件箱失败")
            return {"ok": False, "error": str(exc) or "保存失败"}

    def copy_text(self, text):
        """复制到系统剪贴板：走后端实现（WebView2 clipboard API 权限不可控）。"""
        from ..tools.ocr_tools import _copy_text_clipboard
        return bool(_copy_text_clipboard(str(text or "")))

    def translate(self, text):
        """AI 翻译一段文字（面板「翻译」按钮）。返回 {translation, err}。

        走 desktop 注入的翻译器（vigil/translate），不在前端 fetch——
        页面是独立无边框小窗，带访问密码的会话 token 不在它手里。"""
        from ..tools.ocr_tools import run_translate
        out, err = run_translate(str(text or ""))
        return {"translation": out or "", "err": err or ""}

    def close(self):
        self._close_requested = True
        if self._panel is not None:
            self._panel.close()


class OcrResultPanel:
    """一张识别结果窗的句柄（ocr_tools 收尾时 close()）。close() 幂等。"""

    def __init__(self, win, api):
        self._win = win
        self._api = api
        self._lock = threading.Lock()
        self._closed = False
        api._panel = self
        win.events.closed += self._release
        if win.events.closed.is_set():
            self._release()
        elif api._close_requested:
            self.close()

    def _release(self):
        with self._lock:
            self._closed = True
            self._win = None
            api = self._api
            self._api = None
            if api is not None:
                api._panel = None
                api._image = None
                api._text = api._err = ""

    def close(self):
        with self._lock:
            if self._closed:
                return
            self._closed = True
            win = self._win
        try:
            win.destroy()
        except Exception:
            from .win32 import post_close

            if win.events.closed.is_set():
                self._release()
            elif not post_close(win):
                with self._lock:
                    if self._win is win:
                        self._closed = False
                log.warning("关闭 OCR 结果窗失败", exc_info=True)


def open_ocr_panel(base_url, theme_getter=None):
    """返回 opener(text, err, geom) -> OcrResultPanel | None，供 set_panel_opener。

    theme_getter 由桌面壳注入（读 app.theme）；页面按 ?theme= 初次上色，
    之后 watchTheme 跟着主窗切换。取不到就按浅色，和设置默认值一致。
    """
    base = (base_url or "").rstrip("/")

    def opener(text, err, geom):
        import webview

        if not _gui_loop_ready(webview):
            # 主窗口/WebView2 还在初始化：这时建子窗要等主窗 shown 才真正创建，
            # 摆位线程等不到句柄会让窗口永远隐藏。直接退回 Tk 面板，文字不丢。
            log.warning("桌面 GUI 循环尚未就绪，识字结果窗改用 Tk 兜底")
            return None

        try:
            theme = "dark" if (theme_getter and theme_getter() == "dark") else "light"
        except Exception:
            theme = "light"
        api = _PanelApi(text, err, geom.get("image"))
        w = max(280, int(geom.get("w") or PANEL_WIDTH))
        h = max(160, int(geom.get("h") or PANEL_MAX_H))
        win = webview.create_window(
            "识别文字", f"{base}/static/ocr-panel.html?theme={theme}",
            width=w, height=h,
            resizable=False, frameless=True, on_top=True,
            hidden=True, js_api=api,
            # easy_drag 必须显式关：pywebview 默认 True＝无边框窗里任意位置
            # 按住拖动都会移窗（文本选区也把窗口拽走，真反馈）。面板定位由
            # _place 一次摆好，窗不许拖。
            easy_drag=False,
            background_color=BG_DARK if theme == "dark" else BG_LIGHT,
        )
        panel = OcrResultPanel(win, api)
        if not panel._closed:
            threading.Thread(target=_place, args=(panel, win, int(geom.get("x") or 0),
                                                  int(geom.get("y") or 0), w, h),
                             name="vigil-ocr-panel-place", daemon=True).start()
        return panel

    return opener


def _place(panel, win, x, y, w, h):
    """等句柄就绪后摆位（物理像素 = CSS px × devicePixelRatio）并显示。

    与 desktop_popup._place 同一约定：必须走 pywebview 的 win.show() 显示；
    摆位直接 SetWindowPos——pywebview 的 resize() 对无边框窗口会多加标题栏
    高度。x/y 是调用方折算好的屏幕坐标（含虚拟屏原点），本身就是物理像素。"""
    import time as _time

    try:
        import ctypes

        from .win32 import window_hwnd
        u32 = ctypes.windll.user32

        raw = None
        # 冷启动时主窗/WebView2 初始化会拖慢子窗创建，原来只等 5 秒：
        # 超时后窗口永远隐藏，日志只有一条 warning（用户看到「识字没反应」）。
        # 改成等 30 秒——多等一会总比把识别结果丢了强。
        for _ in range(int(PANEL_HANDLE_WAIT_SEC / 0.05)):
            if panel._closed:
                return                # 等句柄期间已被收尾关掉
            raw = window_hwnd(win)
            if raw:
                break
            _time.sleep(0.05)
        if not raw:
            log.warning("识别结果窗句柄 %.0fs 内未就绪，关闭隐藏窗口",
                        PANEL_HANDLE_WAIT_SEC)
            panel.close()
            return
        # 物理尺寸 = CSS × dpr（页面按 CSS px 设计，窗口按 dpr 放大）。
        # dpr 必须走 Win32 GetDpiForWindow——pywebview 的 evaluate_js 在隐藏窗上
        # 可能永远等不到 JS 回包（hidden 窗的 WebView 渲染是挂起的），本线程一挂死
        # win.show() 就永远不执行，现象是「识字面板不出现、日志零报错」（2026-10
        # 真实反馈）。Win32 取 DPI 不依赖页面执行 JS，天然拿得到。
        try:
            import ctypes as _ct
            dpr = float(_ct.windll.user32.GetDpiForWindow(raw)) / 96.0
        except Exception:
            dpr = 1.0
        hwnd = ctypes.c_void_p(raw)
        _round_corners(raw)
        if panel._closed:
            return
        # 先 NOACTIVATE 摆位置顶（不抢焦），show() 的 SW_SHOW 会激活窗口——
        # 结果窗要键盘焦点（Ctrl+A 全选 / Ctrl+C 复制所选），同 Tk 兜底 focus_force
        u32.SetWindowPos(hwnd, ctypes.c_void_p(-1), int(x), int(y),
                         int(w * dpr), int(h * dpr), 0x0010)  # SWP_NOACTIVATE
        if panel._closed:
            return
        win.show()                    # pywebview 显示：同步 WebView2 可见性
        # show 之后再钉一次 TOPMOST：WinForms 的 Show/Activate 不会把「hidden
        # 建好再显示」的窗抬到既有 TOPMOST 窗之上——截图遮罩（TkTopLevel，
        # 全屏置顶）一直开着，结果窗就整块被压在遮罩下面：日志说已显示、探针
        # vis=True，屏幕上却什么都看不到（2026-11-05 真机抓现行：EnumWindows
        # Z 序 TkTopLevel 在 WindowsForms「识别文字」之前；show 后重设
        # TOPMOST 面板立刻浮出）。只重设 Z 序，不动位置尺寸、不抢焦点——
        # 用户点面板时自然拿焦点（Ctrl+A/C 还能用）。
        u32.SetWindowPos(hwnd, ctypes.c_void_p(-1), 0, 0, 0, 0,
                         0x0001 | 0x0002 | 0x0010)  # SWP_NOSIZE|SWP_NOMOVE|SWP_NOACTIVATE
        log.info("识别结果窗已显示 %sx%s @%s,%s（dpr %.2f）", w, h, x, y, dpr)
    except Exception:
        log.exception("识别结果窗摆位失败")
        panel.close()


def _round_corners(hwnd):
    """DWM 圆角（Win11 DWMWA_WINDOW_CORNER_PREFERENCE=33, ROUND=2）。

    Win10 不认该属性直接返回错误——静默保持方角，与 Tk 兜底 shaped=False
    降级同款。失败不影响功能。"""
    try:
        import ctypes

        DWMWA_WINDOW_CORNER_PREFERENCE = 33
        DWMWCP_ROUND = 2
        pref = ctypes.c_int(DWMWCP_ROUND)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            ctypes.c_void_p(hwnd), ctypes.c_uint(DWMWA_WINDOW_CORNER_PREFERENCE),
            ctypes.byref(pref), ctypes.sizeof(pref))
    except Exception as e:
        log.debug("设置 Win11 圆角失败（老系统无此属性，忽略）：%s", e)
