"""桌面模式：原生窗口 + 托盘常驻 + 全局热键。

与 CLI 模式（vigil.py）共用同一套 storage/scheduler/notifier 装配，
区别在于：
- 数据目录默认 %APPDATA%/vigil（首次启动自动迁移旧位置的 data/vigil.db）；
- 端口自动挑选空闲端口；
- 关闭窗口 = 隐藏到托盘，监控继续；托盘菜单"退出"才真正停止；
- 三个功能小窗各绑一个全局热键（速记 Ctrl+Alt+D / 剪贴板 V / 待办 T）；
- pywebview / pystray / keyboard 缺任一时自动降级为 CLI 行为（开浏览器）。

拆分布局：数据目录/单实例/端口在 desktop_runtime，Win32 辅助在
desktop_win32，小窗类在 desktop_feature_windows，JS 桥在 desktop_jsapi。
本文件保留 run_desktop 主装配与托盘图标，并 re-export 历史导入路径
（from vigil.desktop import window_hwnd / free_port / ...）。
"""
import logging
import os
import sys
import threading
import time


def _enable_per_monitor_dpi() -> None:
    """进程升级为 Per-Monitor-V2 DPI 感知（必须在任何窗口/HWND 创建之前）。

    pywebview 的 WinForms 后端用的是老 API SetProcessDPIAware()（系统级
    感知，DPI 固定为登录时的值）。在 >100% 缩放的显示器上，WebView2 的
    布局按显示器 DPI 算（2560÷1.25=2048 CSS px）而渲染按 1:1，窗口
    最大化（尺寸剧变）时暴露成右侧大片空白——表现为「最大化后还是
    半屏」。升级为 PMv2 后三方（WinForms/WebView2/Chromium）DPI 一致。
    DPI 感知设置进程内先到先得：这里先调，pywebview 后面的
    SetProcessDPIAware 会静默失败，无害。"""
    try:
        import ctypes
        # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = -4
        if not ctypes.windll.user32.SetProcessDpiAwarenessContext(
                ctypes.c_void_p(-4)):
            # Win10 1703 前没有该 API：退回 per-monitor v1（Win8.1+）
            try:
                ctypes.windll.shcore.SetProcessDpiAwareness(2)
            except Exception as e:  # noqa: BLE001 - Win7/8 无 shcore
                log.debug("SetProcessDpiAwareness(2) 失败（回落旧 API）：%s", e)
                ctypes.windll.user32.SetProcessDPIAware()
    except Exception as e:  # noqa: BLE001 - 非 Windows/调用失败按原样跑
        log.debug("DPI 感知设置失败（按系统默认跑）：%s", e)


_enable_per_monitor_dpi()

from .feature_windows import MainPanelPopup, PalettePopup, WebviewFeaturePopup
from ..paths import assets_dir, static_dir
from ..tools.ocr_tools import SnipTool
from ..record_tools import RecordHotkey
from .jsapi import _file_dialog_kind, _make_js_api_class
from .runtime import (
    SingleInstance,
    _persist_port,
    app_base_dir,
    can_bind,
    default_data_dir,
    free_port,
    pick_main_window_size,
    port_in_use,
)
from .win32 import (
    _FOCUS_INPUT_JS,
    _center_xy,
    _focus_page_input,
    _foreground_hwnd,
    _force_topmost,
    _handle_to_int,
    _restore_focus_and_paste,
    _send_ctrl_v,
    _steal_foreground,
    post_close,
    set_caption_title,
    window_hwnd,
)

log = logging.getLogger("vigil.desktop")


def _arm_force_exit(seconds: float) -> None:
    """退出兜底：到点硬退出，任何收尾环节卡住都不让进程留在后台。

    解释器退出时会等 ThreadPoolExecutor 的在途任务（监控 / 同步 / AI），
    pywebview 的窗口销毁也可能卡在 Control.Invoke —— 这两条都不是
    「点了退出」时用户该等的事。os._exit 之前各退出路径已经做过 cleanup
    （storage.close 已调用；WAL 本身可崩溃恢复）。
    """
    timer = threading.Timer(seconds, lambda: os._exit(0))
    timer.daemon = True
    timer.start()


# ---------- 托盘图标 ----------

def _daymark_icon_path(names=("daymark-icon.png", "vigil.ico")):
    """定位日迹应用图标（开发目录 / 打包目录 / static 兜底）。"""
    roots = []
    if getattr(sys, "frozen", False):
        exe_dir = os.path.dirname(os.path.abspath(sys.argv[0]))
        meipass = getattr(sys, "_MEIPASS", exe_dir)
        roots += [
            os.path.join(exe_dir, "assets"),
            os.path.join(meipass, "assets"),
            os.path.join(exe_dir, "vigil", "static"),
            os.path.join(meipass, "vigil", "static"),
        ]
    # 开发态候选：<仓库根>/assets（去水印版）与 vigil/static（构建产物随包）。
    # 别再用 __file__ 数层数——本文件从 vigil/desktop.py 搬成 vigil/desktop/__init__.py
    # 后深了一层，`dirname(here)` 会算成 vigil/assets 而静默失配（2026-10 托盘丢图标）。
    roots += [assets_dir(), static_dir()]
    for root in roots:
        for name in names:
            path = os.path.join(root, name)
            if os.path.isfile(path):
                return path
    return None


def tray_icon_image():
    """托盘图标：使用日迹 AI 应用图标（去水印版）。"""
    try:
        from PIL import Image
    except ImportError:
        return None
    path = _daymark_icon_path()
    if not path:
        return None
    try:
        im = Image.open(path).convert("RGBA")
        return im.resize((64, 64), Image.LANCZOS)
    except OSError:
        return None


# ---------- 主入口 ----------

def _set_app_user_model_id():
    """显式注册 AppUserModelID。开机自启（HKCU Run）启动的进程没有快捷方式
    的 AID 上下文，Windows 托盘/任务栏会落到宿主默认图标（Python 图标）；
    在创建任何窗口与托盘之前设置，图标才稳定归属到日迹。"""
    if os.name != "nt":
        return
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("daymark.Daymark")
    except Exception:
        log.debug("设置 AppUserModelID 失败", exc_info=True)


def run_desktop(host: str = "127.0.0.1", port: int = 0, data_dir: str = None,
                start_hidden: bool = False, argv: list[str] | None = None) -> int:
    """桌面模式主流程。返回退出码。"""
    import webbrowser

    # 出网代理要在任何请求之前接管：应用是常驻托盘进程，用户「先开程序、
    # 后开代理」是常态（2026-10 真实反馈），而 urllib 的默认 opener 会把
    # 第一次出网时的代理快照永久缓存下来（详见 vigil/net.py）
    from ..net import install as _install_net
    _install_net()

    _set_app_user_model_id()

    import vigil.app as app_mod
    from vigil.hotkey import FEATURES, HotkeyListener, QuickEntryPopup
    from vigil.notify import Notifier
    from vigil.scheduler import Scheduler
    from vigil.storage import Storage

    if os.name == "nt":
        # 命名互斥体：安装器（Inno Setup）靠它检测正在运行的实例
        import ctypes
        ctypes.windll.kernel32.CreateMutexW(None, False, "DaymarkDesktopMutex")

    data_dir = data_dir or default_data_dir()
    os.makedirs(data_dir, exist_ok=True)
    # 应用内下载的 AI 模型落在 <数据目录>/bin，引擎查找模型时要认得这个目录
    from .. import paths as _paths
    _paths.set_model_data_dir(data_dir)
    # windowed exe 没有 stderr，文件日志是唯一的排查入口；要在拿单实例锁之前挂上，
    # 否则"已在运行"这条最该留痕的失败只会打到看不见的地方
    from .. import vigil_logging
    log_file = vigil_logging.setup(data_dir)
    from .. import ssh_handoff, ssh_uri
    external_ssh_req = ssh_uri.parse_ssh_launch_args(list(argv if argv is not None else sys.argv[1:]))
    if external_ssh_req:
        log.info("检测到外部 SSH 唤起参数（%s）：%s",
                 external_ssh_req.get("source_format"),
                 ssh_uri.redact_launch_args(list(argv if argv is not None else sys.argv[1:])))
        if ssh_handoff.try_forward_to_running_instance(data_dir, external_ssh_req):
            log.info("已将外部 SSH 连接交棒给运行中的日迹实例")
            return 0
    lock = SingleInstance(data_dir)
    if not lock.acquire():
        if external_ssh_req and ssh_handoff.try_forward_to_running_instance(data_dir, external_ssh_req):
            log.info("已将外部 SSH 连接交棒给运行中的日迹实例")
            return 0
        log.error("日迹 桌面端已在运行（数据目录 %s 被锁定）。", data_dir)
        return 1
    if external_ssh_req:
        ssh_handoff.enqueue(external_ssh_req, notify=False)

    storage = Storage(os.path.join(data_dir, "vigil.db"))
    # 旧版自启命令带 --tray（隐藏启动）：若开关仍开着，按当前格式重写为打开主窗口
    try:
        from .. import autostart
        if autostart.is_enabled():
            autostart.set_enabled(True)
    except Exception:
        log.debug("刷新开机自启命令失败", exc_info=True)
    # 端口：记住上次使用的，重启后窗口地址不变；被占用才换新的
    port_file = os.path.join(data_dir, "port.txt")
    preferred = 0
    try:
        with open(port_file, encoding="utf-8") as f:
            preferred = int(f.read().strip())
    except (OSError, ValueError):
        pass
    port = port or free_port(preferred)
    _persist_port(port_file, port)
    notifier = Notifier(storage, dashboard_url=f"http://{host}:{port}")
    stop_event = threading.Event()
    scheduler = Scheduler(storage, notifier, stop_event)
    url = f"http://{host}:{port}"

    # keyboard 只有非 Windows 平台的全局热键才用（requirements-desktop.txt 里也是
    # 这么注明的）；Windows 走原生 Win32 热键线程，不需要它——别每次启动都警告
    # 「未安装 keyboard」还让用户去 pip install
    deps = {name: None for name in ("webview", "pystray", "keyboard")}
    for name in ("webview", "pystray") if os.name == "nt" else ("webview", "pystray", "keyboard"):
        try:
            deps[name] = __import__(name)
        except ImportError:
            deps[name] = None
            log.warning("未安装 %s，相关桌面能力不可用（pip install -r requirements-desktop.txt）", name)

    # 剪贴板历史监听（与热键解耦：有 Windows 就监听，热键可在设置里关）
    if os.name == "nt":
        from vigil.clipboard import ClipboardMonitor
        ClipboardMonitor(storage, data_dir, stop_event).start()

    api_holder = {"api": None}
    _JsApi = _make_js_api_class(storage, api_holder)
    use_webview_gui = deps["webview"] is not None

    # 识字结果窗走 antd 小窗（pywebview）；不注入时 ocr_tools 自动 Tk 兜底
    from ..tools import ocr_tools as _ocr_tools
    from ..inbox import capture_ocr as _capture_ocr_inbox
    from ..ocr_notes import save_ocr_note as _save_ocr_note
    _ocr_tools.set_ocr_note_saver(
        lambda image, text: _save_ocr_note(storage, image, text),
        inbox=lambda image, text: _capture_ocr_inbox(storage, image, text))
    if use_webview_gui:
        from .ocr_panel import open_ocr_panel

        def _panel_theme():
            # 识字面板跟随「设置 → 外观」主题；读不到就按浅色（DEFAULTS 同口径）
            try:
                app_cfg = storage.get_setting("app", {}) or {}
                return "dark" if app_cfg.get("theme") == "dark" else "light"
            except Exception:
                return "light"

        _ocr_tools.set_panel_opener(open_ocr_panel(url, theme_getter=_panel_theme))
        from .pin_window import close_all_pin_windows, open_pin_window
        _ocr_tools.set_pin_opener(
            open_pin_window(url, theme_getter=_panel_theme),
            closer=close_all_pin_windows,
        )
    # AI 翻译（识字结果窗「翻译」按钮）：antd 小窗与 Tk 兜底共用这条注入
    from .. import translate as _translate
    _ocr_tools.set_translator(
        lambda text: _translate.translate_text(storage, text))
    _ocr_tools.set_segment_translator(
        lambda texts: _translate.translate_segments(storage, texts),
        label_fn=lambda: _translate.active_engine_label(storage))
    from ..ocr_format import format_ocr_result
    _ocr_tools.set_ocr_formatter(lambda result: format_ocr_result(storage, result))

    def _warm_screen_tools():
        if os.name == "nt":
            _ocr_tools.warm_up_snip()
        # RapidOCR/onnxruntime 访问模型更重，等主窗开始初始化后再预热识字。
        time.sleep(2.0)
        try:
            _ocr_tools.warm_up()
        except Exception:
            log.warning("OCR 预热线程异常（不影响识字功能）", exc_info=True)

    threading.Thread(target=_warm_screen_tools, name="vigil-ocr-warm",
                     daemon=True).start()

    # 功能热键：主面板呼出 + 三个小窗；popup 先于 start 注入
    hotkey_listeners = []
    feature_popups = {}
    used_combos = set()
    win_holder = {"win": None}
    for feature in FEATURES:
        if os.name != "nt":
            if feature.key != "quick" or not deps.get("keyboard"):
                continue
        if feature.key == "palette":
            popup = PalettePopup(win_holder, _force_topmost, url=url)
        elif feature.key == "snip":
            popup = SnipTool()
        elif feature.key == "record":
            popup = RecordHotkey()
        elif feature.key == "peek":
            from .peek_window import PeekPopup
            popup = PeekPopup(url, feature, _JsApi, _force_topmost)
        elif feature.is_main_panel:
            popup = MainPanelPopup(win_holder, _force_topmost, url=url)
        elif use_webview_gui:
            popup = WebviewFeaturePopup(url, feature, _JsApi, _force_topmost)
        elif feature.key == "quick":
            popup = QuickEntryPopup(storage)
        else:
            continue
        feature_popups[feature.key] = popup
        listener = HotkeyListener(storage, popup=popup, feature=feature)
        # 热键冲突时不重复注册：后注册的会抢系统热键，先到先得并告警。
        # 冲突被跳过的 listener 也必须进重载清单——否则用户在设置里改掉
        # 冲突组合保存后，这个功能的热键永远救不回来（只能重启应用）
        try:
            enabled, combo = feature.config_fn(storage)
        except Exception:
            enabled, combo = True, feature.default_hotkey
        if enabled and combo:
            key = (combo or "").strip().lower()
            if key in used_combos:
                log.warning("热键冲突：%s 与已有功能都用 %s，跳过注册 %s（改掉其一并保存即可恢复）",
                            feature.label, key, feature.key)
                hotkey_listeners.append(listener)
                continue
            used_combos.add(key)
        listener.start()
        hotkey_listeners.append(listener)
        log.info("功能热键已准备：%s → %s（默认 %s）",
                 feature.label, listener.combo or "未注册", feature.default_hotkey)

    # 让小窗的 close_* 能走"隐藏复用"而不是销毁（见 _JsApi._dismiss_feature）
    _JsApi.popups = {k: p for k, p in feature_popups.items()
                     if isinstance(p, WebviewFeaturePopup)}
    _JsApi.expanders = {k: p for k, p in feature_popups.items()
                        if hasattr(p, "toggle_expand")}

    # 桌面提醒弹窗：提醒触发时在屏幕右上角弹卡片（弹窗不可用时 Notifier 自行回退系统 Toast）
    def _focus_main_panel():
        w = win_holder.get("win")
        hwnd = window_hwnd(w) if w is not None else None
        if hwnd:
            try:
                MainPanelPopup._win32_show(w, hwnd)
            except Exception:
                log.exception("唤回主面板失败")

    # 启动器执行的跳转：先唤回主窗口（含最小化恢复），再改 hash 导航。
    # evaluate_js 在热键/JS 线程上调用与 PalettePopup 同一模式。
    def _navigate_main(hash_path):
        import json as _json
        _focus_main_panel()
        w = win_holder.get("win")
        if w is not None:
            w.evaluate_js(f"location.hash = {_json.dumps(str(hash_path))}")
    _JsApi.navigate_main = _navigate_main

    # 截图工具条 / 钉图右键「问 AI」：压缩 + 本机 OCR 写入暂存槽，唤回主窗并直推前端 AI 助手
    def _ask_ai_from_snip(png_bytes, name="截图.png"):
        import json as _json
        api_obj = api_holder.get("api")
        if api_obj is None:
            return
        try:
            payload = api_obj.queue_ai_image_bytes(png_bytes, name=name)
        except Exception:
            log.exception("解析待问 AI 截图失败")
            return
        _focus_main_panel()
        w = win_holder.get("win")
        if w is not None:
            try:
                w.evaluate_js(
                    f"window.dispatchEvent(new CustomEvent('vigil-ai-ask-image', {{detail: {_json.dumps(payload, ensure_ascii=False)}}}));"
                )
            except Exception as exc:
                log.debug("向主窗推送截图事件失败（聚焦后将自动拉取兜底）：%s", exc)

    _ocr_tools.set_ai_asker(_ask_ai_from_snip)

    def force_close_popups():
        """把功能小窗与提醒卡片真正关掉（小窗先摘掉引用再销毁）。

        小窗的 closing 处理器默认把关闭改成「隐藏复用」；Application.Exit 关闭
        其它窗口时，只要有**任意一个**小窗还活着（通常是隐藏着的），它返回
        cancel 就会中止整个退出流程，wv.start() 永远不返回——表现为托盘图标
        没了、进程却还挂在后台（2026-10 真实反馈）。所以退出前必须先关小窗。
        """
        for key, popup in feature_popups.items():
            # peek 预览窗是真销毁生命周期（PeekPopup 自管），同样要收
            if isinstance(popup, WebviewFeaturePopup) or hasattr(popup, "destroy"):
                try:
                    popup.destroy()
                except Exception:
                    log.exception("退出时销毁 %s 小窗失败", key)
        try:
            popup_mgr.close_all()   # 提醒卡片同样是 pywebview 窗口
        except Exception:
            log.exception("退出时关闭提醒弹窗失败")

    def force_close_windows():
        """退出路径的统一收尾：先所有辅助窗口、后主窗。"""
        force_close_popups()
        w = win_holder.get("win")
        # 兜底：识别结果窗这类临时 pywebview 窗口可能没被任何管理器持有，
        # 它们同样占着 BrowserView.instances，不关则主窗销毁也不触发退出
        try:
            import webview as _wv
            main_uid = getattr(w, "uid", None)
            for extra in list(getattr(_wv, "windows", []) or []):
                if extra is w or (main_uid is not None
                                  and getattr(extra, "uid", None) == main_uid):
                    continue
                try:
                    extra.destroy()
                except Exception:
                    log.exception("退出时销毁临时窗口失败")
        except Exception:
            log.exception("退出时枚举临时窗口失败")
        if w is None:
            return
        try:
            w.destroy()
        except Exception:
            # pywebview 的 destroy 在 GUI 消息泵退出后会卡在 Invoke；走到这里
            # 说明投递失败，改用不依赖消息泵投递的 WM_CLOSE 兜底
            log.exception("退出时主窗口销毁失败，改用 WM_CLOSE")
            if not post_close(w):
                log.error("退出时主窗口未能关闭，等待硬退出兜底")

    from .popup import DesktopPopupManager
    popup_mgr = DesktopPopupManager(url, win_holder, focus_main=_focus_main_panel)
    notifier.desktop_popup = popup_mgr.notify

    cleanup_done = []
    quitting = []  # 真退出标记：升级/托盘退出时置位，on_closing 不再把关闭拦截成隐藏

    def cleanup(server=None):
        if cleanup_done:
            return
        cleanup_done.append(True)
        # 收尾本身也可能卡（server.shutdown / 解释器 atexit 等线程池任务）：
        # 清理开始时就上硬退出兜底，正常路径会先返回、计时器随进程消失
        _arm_force_exit(3.0)
        stop_event.set()
        # 功能小窗不在这里销毁：cleanup 只在 GUI 消息泵退出后执行，此时
        # pywebview 的 Control.Invoke 没有人处理，再销毁小窗会永久阻塞。
        # 各退出路径都已在关主窗之前调用 force_close_popups()。
        if server is not None:
            server.shutdown()
        log.info("退出清理：HTTP 服务已停止")
        try:
            from ..tools import proxy_engine
            proxy_engine.shutdown_all()
        except Exception:
            log.warning("退出清理：停止抓包代理/还原系统代理失败", exc_info=True)
        scheduler.stop()
        for listener in hotkey_listeners:
            try:
                listener.stop()
            except Exception:
                log.exception("退出时注销热键失败（可能残留 Win32 线程）")
        storage.close()
        log.info("退出清理：数据库已关闭")
        try:
            ssh_handoff.remove_ipc_info(data_dir)
        except Exception as exc:
            log.debug("清理 SSH IPC 信息失败：%s", exc)
        lock.release()
        log.info("已退出，数据已保存。")

    if not use_webview_gui:
        # ---------- 降级：无 GUI 依赖，等同 CLI ----------
        log.warning("未安装 pywebview，降级为浏览器模式。")
        try:
            app = app_mod.VigilApp(storage, scheduler, notifier, self_port=port)
            server = app_mod.VigilServer((host, port), app)
        except OSError as e:
            new_port = free_port(0)
            log.warning("绑定 %s:%s 失败（%s），改用端口 %s", host, port, e, new_port)
            port = new_port
            _persist_port(port_file, port)
            url = f"http://{host}:{port}"
            notifier.dashboard_url = url
            try:
                app = app_mod.VigilApp(storage, scheduler, notifier, self_port=port)
                server = app_mod.VigilServer((host, port), app)
            except OSError as e2:
                log.error("监听失败：%s", e2)
                cleanup()
                return 1
        app.api.hotkey_listeners = hotkey_listeners
        api_holder["api"] = app.api
        scheduler.start()
        log.info("日迹 已启动：%s（数据目录 %s）", url, data_dir)
        threading.Timer(0.8, webbrowser.open, (url,)).start()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            cleanup(server)
        return 0

    # ---------- 桌面模式 ----------
    import webview as wv

    server_holder = {}
    server_ready = threading.Event()

    def serve():
        nonlocal port, url
        try:
            app = app_mod.VigilApp(storage, scheduler, notifier, self_port=port)
            app.api.hotkey_listeners = hotkey_listeners  # 设置保存后热重载
            api_holder["api"] = app.api

            def _do_restart():
                lock.release()  # 释放单实例锁，避免新进程抢锁失败
                if getattr(sys, "frozen", False):
                    os.execv(sys.argv[0], sys.argv)
                os.execv(sys.executable, [sys.executable] + sys.argv)

            app.api.restart_callback = _do_restart

            def _exit_for_update():
                """自更新 / 主动退出：本应用完全退出，升级脚本随后弹出安装向导。"""
                quitting.append(True)  # 否则 destroy 触发 closing 事件被 on_closing 拦成隐藏
                stop_event.set()
                log.info("应用退出：关闭窗口")
                # 旧进程赖着不走，安装器就会去覆盖正在运行的 exe —— 先上硬退出兜底
                _arm_force_exit(2.5)
                force_close_windows()

            app.api.app_exit_callback = _exit_for_update
            try:
                server = app_mod.VigilServer((host, port), app)
            except OSError as e:
                # free_port 到 bind 之间端口被抢 / 排除段竞态：换端口重试一次
                new_port = free_port(0)
                log.warning("绑定 %s:%s 失败（%s），改用端口 %s", host, port, e, new_port)
                port = new_port
                url = f"http://{host}:{port}"
                _persist_port(port_file, port)
                notifier.dashboard_url = url
                app = app_mod.VigilApp(storage, scheduler, notifier, self_port=port)
                app.api.hotkey_listeners = hotkey_listeners
                api_holder["api"] = app.api
                app.api.restart_callback = _do_restart
                app.api.app_exit_callback = _exit_for_update
                server = app_mod.VigilServer((host, port), app)
                w = win_holder.get("win")
                if w is not None:
                    try:
                        w.load_url(url)
                    except Exception:
                        log.exception("切换端口后刷新窗口失败，请手动打开 %s", url)
            server_holder["s"] = server
            ssh_handoff.write_ipc_info(data_dir, port)
        finally:
            server_ready.set()
        server.serve_forever()

    scheduler.start()
    threading.Thread(target=serve, name="vigil-http", daemon=True).start()
    if not server_ready.wait(timeout=4.0):
        log.warning("本地 HTTP 服务在 4s 内尚未完成绑定，继续创建主窗口")
    log.info("日迹 桌面端已启动：%s（数据目录 %s；日志 %s）",
             url, data_dir, log_file or "仅 stderr")

    tray_ready = deps["pystray"] is not None and tray_icon_image() is not None
    if deps["pystray"] is not None and not tray_ready:
        # 开机 IO 拥挤时图标读取偶发失败：重试一次，仍失败留痕
        time.sleep(0.5)
        tray_ready = tray_icon_image() is not None
        if not tray_ready:
            log.warning("托盘图标加载失败（daymark-icon.png/vigil.ico 均未找到或解码失败）")
    # 启动时在屏幕工作区居中：不传 x/y 时 Windows 会给级联默认位置
    # 默认期望 1600x1000，按当前屏工作区与 DPI 自动收放（见 pick_main_window_size）：
    # 大屏顶格舒展、小屏/高缩放屏不超界（此前写死 1600x1000 会在 768 高屏被裁）
    main_w, main_h = pick_main_window_size()
    cx, cy = _center_xy(main_w, main_h)
    pos = {}
    if cx is not None and cy is not None:
        pos = {"x": cx, "y": cy}
    # 标题栏显示「日迹 Daymark」+ 窗口图标。创建时仍用空串避免启动闪默认标题，
    # loaded/shown 事件里再写回品牌。
    # 2026-12 改回原生标题栏：自定义无边框标题栏与 DPI 缩放/贴靠布局根本冲突
    # （pywebview 的 WinForms 层管窗口，修不稳），原生让 Windows 全权处理。
    # 首帧底色与开屏底色一致，避免 WebView2 启动期间闪纯白屏
    try:
        _app_theme = str((storage.get_setting("app") or {}).get("theme") or "").lower()
    except Exception:
        _app_theme = ""
    main_bg = "#14171d" if _app_theme == "dark" else "#f8fbff"
    win_url = f"{url}/#/ssh" if external_ssh_req else url
    win = wv.create_window("", win_url, width=main_w, height=main_h,
                           min_size=(980, 640), js_api=_JsApi(),
                           hidden=bool(start_hidden and tray_ready and not external_ssh_req),
                           background_color=main_bg,
                           **pos)

    def _on_external_ssh(_req_id):
        try:
            ssh_cfg = storage.get_setting("ssh", {}) or {}
            if ssh_cfg.get("external_focus_window", True) is not False:
                win.show()
                try:
                    win.restore()
                except Exception as exc:
                    log.debug("恢复主窗口忽略：%s", exc)
            win.evaluate_js(
                "window.location.hash='#/ssh';"
                "window.dispatchEvent(new CustomEvent('daymark:ssh-external'));"
            )
        except Exception as exc:
            log.debug("唤醒主窗口处理外部 SSH 请求失败：%s", exc)

    ssh_handoff.set_enqueue_callback(_on_external_ssh)
    win_holder["win"] = win
    _JsApi.main_win_holder = win_holder

    caption_ready = []

    def _apply_caption_brand():
        if not caption_ready and set_caption_title(win):
            caption_ready.append(True)

    win.events.loaded += _apply_caption_brand
    win.events.shown += _apply_caption_brand
    log.info("主窗口已创建（原生标题栏），功能热键可呼出主面板")
    for f, l in zip(FEATURES, hotkey_listeners):
        log.info("  · %s：%s", f.label, l.combo or "未注册")

    def feature_popup_show(key):
        popup = feature_popups.get(key)
        if popup is not None:
            try:
                popup.show()
            except Exception:
                log.exception("打开 %s 小窗失败", key)

    def on_closing():  # 返回 False 取消关闭 -> 隐藏到托盘
        if quitting:
            return None
        if tray_holder.get("tray") is not None:
            try:
                win.hide()
                return False
            except Exception:
                return None
        # 无托盘：关闭即退出。必须先强制关掉功能小窗——它们的 FormClosing
        # 默认 cancel（隐藏复用），会把这次 Application.Exit 整条中止
        quitting.append(True)
        _arm_force_exit(3.0)
        force_close_popups()
        return None

    win.events.closing += on_closing

    tray_holder = {"tray": None}
    if deps["pystray"]:
        import pystray

        image = tray_icon_image()
        if image is not None:
            def open_panel(icon, item):
                try:
                    win.show()
                except Exception as e:
                    log.debug("托盘菜单打开面板失败（忽略）：%s", e)

            def quit_app(icon, item):
                quitting.append(True)
                log.info("托盘退出：关闭窗口")
                # 先撤托盘给即时反馈；后面任何一步卡住都有硬退出兜底
                icon.stop()
                _arm_force_exit(4.0)
                force_close_windows()

            def open_update(icon, item):
                try:
                    win.show()
                    win.evaluate_js(
                        "window.dispatchEvent(new CustomEvent('vigil-open-update',{detail:{check:true}}));"
                    )
                except Exception as e:
                    log.debug("托盘菜单打开更新窗口失败（忽略）：%s", e)

            def update_menu_label(item):
                api_obj = api_holder.get("api")
                if api_obj is None:
                    return "检查更新…"
                st = getattr(api_obj, "_update_state", None) or {}
                last = getattr(api_obj, "_update_last_check", None) or {}
                ver = str(st.get("version") or last.get("latest") or "").strip()
                if st.get("status") == "done" and ver:
                    return f"重启并更新到 v{ver}"
                if st.get("status") == "downloading":
                    return f"正在下载更新 ({int(st.get('percent') or 0)}%)…"
                if last.get("has_update") and not last.get("skipped") and ver:
                    return f"发现新版本 v{ver}"
                return "检查更新…"

            tray = pystray.Icon("daymark", image, "日迹 Daymark",
                                menu=pystray.Menu(
                                    pystray.MenuItem("打开面板", open_panel, default=True),
                                    pystray.MenuItem("主面板",
                                                     lambda icon, item: feature_popup_show("main")),
                                    pystray.MenuItem("日报速记",
                                                     lambda icon, item: feature_popup_show("quick")),
                                    pystray.MenuItem("剪贴板历史",
                                                     lambda icon, item: feature_popup_show("clipboard")),
                                    pystray.MenuItem("今日待办",
                                                     lambda icon, item: feature_popup_show("todo")),
                                    pystray.Menu.SEPARATOR,
                                    pystray.MenuItem(update_menu_label, open_update),
                                    pystray.MenuItem("退出", quit_app)))
            tray_holder["tray"] = tray
            threading.Thread(target=tray.run, name="vigil-tray", daemon=True).start()
            log.info("托盘已启动：关闭窗口即最小化到托盘。")
    if tray_holder["tray"] is None:
        log.warning("托盘不可用：关闭窗口即退出。")

    try:
        # 无边框小窗（SSH 快捷终端）的拖动**不走 pywebview 的 drag-region**：
        # 这个版本的 js/customize.js 会调 _jsApiCallback('pywebviewMoveWindow', …)，
        # 但 Python 侧没有接收者，按下去毫无反应。改为前端自己接手势 → 本地桥的
        # move_ssh_quick(dx, dy) → Window.move()。这里只保留关掉 easy_drag。
        # private_mode 默认是 True＝WebView2 的 InPrivate：**localStorage 与 cookie 都不保留**，
        # 于是每次启动界面状态全丢（真实反馈：「深色模式不会自动保存」就是它）。
        # 关掉并把网站数据落在数据目录里，localStorage 才真正跨启动留存。
        icon_path = _daymark_icon_path(("vigil.ico",))
        if not icon_path:
            log.warning("窗口图标 vigil.ico 未找到，将使用系统默认图标")
        try:
            store = os.path.join(os.path.dirname(storage.path), "webview")
            os.makedirs(store, exist_ok=True)
            wv.start(gui=None, private_mode=False, storage_path=store, icon=icon_path)
        except Exception:  # noqa: BLE001 - 建目录/换存储失败就退回原行为，不让启动挂掉
            log.warning("持久化 WebView 存储失败，退回 InPrivate 模式", exc_info=True)
            wv.start(gui=None, icon=icon_path)
    finally:
        cleanup(server_holder.get("s"))
    return 0
