"""暴露给前端 window.pywebview.api 的桌面能力桥（_make_js_api_class）。

闭包绑定 storage 直读本地库（免鉴权）；api_holder 由 run_desktop 在
serve 线程就绪后填入，头像上传等走完整 API 的能力经它取。
"""
import logging
import os
import subprocess
import threading

log = logging.getLogger("vigil.desktop")


def _file_dialog_kind(wv, folder: bool = False):
    """pywebview 对话框常量：优先新 API FileDialog.*，回退旧 OPEN_DIALOG/FOLDER_DIALOG。"""
    fd = getattr(wv, "FileDialog", None)
    if folder:
        if fd is not None and hasattr(fd, "FOLDER"):
            return fd.FOLDER
        return getattr(wv, "FOLDER_DIALOG", 2)
    if fd is not None and hasattr(fd, "OPEN"):
        return fd.OPEN
    return getattr(wv, "OPEN_DIALOG", 10)


def _make_js_api_class(storage, api_holder=None):
    """暴露给前端 window.pywebview.api 的桌面能力（闭包绑定 storage）。"""
    if api_holder is None:
        api_holder = {}

    class _JsApi:
        feature_windows = {}  # feature.key -> [打开中的窗口]
        popups = {}           # feature.key -> WebviewFeaturePopup（run_desktop 注入）
        expanders = {}        # feature.key -> 支持放大/还原的弹窗（如 peek）
        drag_pos = {}         # feature.key -> (x, y)：一次拖动会话里累计的位置
        drag_at = {}          # feature.key -> 上次拖动的时间戳（隔得久＝新手势，重新读窗口位置）

        @classmethod
        def _dismiss_feature(cls, key):
            """小窗的"关闭"= 隐藏复用；没有 popup 句柄时才退回真销毁。"""
            popup = cls.popups.get(key)
            if popup is None or not popup.hide():
                cls._close_feature(key)

        @classmethod
        def _close_feature(cls, key):
            wins = list(cls.feature_windows.get(key, []))
            for w in wins:
                try:
                    w.destroy()
                except Exception:
                    # 销毁失败会留下"窗口还在但注册表已清空"的孤儿窗，
                    # 下次热键看起来就是没反应，必须留痕
                    log.exception("关闭 %s 小窗失败（窗口可能残留）", key)
            cls.feature_windows[key] = []

        def _pick_paths(self, what="文件", file_types=(), folder=False,
                        multiple=False, start_dir=""):
            """原生文件/文件夹对话框样板：pywebview 新旧签名不一，TypeError
            回退旧签名。start_dir 指定初始目录——不传的话 Windows 会落在
            "上次访问过的文件夹"，用户经常被这行为迷惑。返回路径列表
            （取消/无窗口/失败返回空列表）。"""
            try:
                import webview as wv
                win = wv.windows[0] if wv.windows else None
                if not win:
                    return []
                kind = _file_dialog_kind(wv, folder=folder)
                kwargs = {}
                if start_dir:
                    kwargs["directory"] = start_dir   # 老版不认识该参数会 TypeError，走兜底
                if file_types:
                    kwargs["file_types"] = file_types
                if multiple:
                    kwargs["allow_multiple"] = True
                try:
                    result = (win.create_file_dialog(kind, **kwargs) if kwargs
                              else win.create_file_dialog(kind))
                except (TypeError, ValueError):
                    # TypeError：旧版 pywebview 不认识 file_types/allow_multiple；
                    # ValueError：过滤器格式非法（pywebview 要求 '描述 (*.a;*.b)'）。
                    # 任一情况都退回无过滤对话框（所有文件），别让按钮整个失效
                    result = win.create_file_dialog(kind)
                return [str(p) for p in (result or [])]
            except Exception:
                log.exception("选择%s失败", what)
                return []

        def pick_folder(self, start_dir=""):
            """原生文件夹选择对话框，返回绝对路径（取消返回空串）。"""
            start = str(start_dir or "").strip()
            if start and os.path.isfile(start):
                start = os.path.dirname(start)
            elif start and not os.path.isdir(start):
                start = ""
            paths = self._pick_paths(what="文件夹", folder=True, start_dir=start)
            return paths[0] if paths else ""

        def pick_save_path(self, start_dir="", default_name=""):
            """另存为对话框，返回目标文件路径（取消返回空串）。

            写文件节点与桌面导出共用：兼容 pywebview 新旧 API（FileDialog.SAVE /
            SAVE_DIALOG）以及单字符串或单元素元组/列表返回值。
            """
            try:
                import webview as wv
                win = wv.windows[0] if wv.windows else None
                fd = getattr(wv, "FileDialog", None)
                kind = getattr(fd, "SAVE", None) if fd is not None else None
                if kind is None:
                    kind = getattr(wv, "SAVE_DIALOG", None)
                if not win or kind is None:
                    return ""
                kwargs = {}
                start = str(start_dir or "").strip()
                if start and os.path.isfile(start):
                    start = os.path.dirname(start)
                if start and os.path.isdir(start):
                    kwargs["directory"] = start
                if str(default_name or "").strip():
                    kwargs["save_filename"] = str(default_name).strip()
                try:
                    result = (win.create_file_dialog(kind, **kwargs) if kwargs
                              else win.create_file_dialog(kind))
                except (TypeError, ValueError):
                    result = win.create_file_dialog(kind)
                if isinstance(result, (list, tuple)):
                    result = result[0] if result else ""
                return str(result or "").strip()
            except Exception:
                log.exception("选择保存位置失败")
                return ""

        def save_text_file(self, content, default_name="export.txt"):
            """打开原生另存为对话框并写入 UTF-8 文本，供桌面导出使用。"""
            text = str(content or "")
            path = self.pick_save_path(default_name=default_name)
            if not path:
                return {"ok": False, "cancelled": True}
            try:
                with open(path, "w", encoding="utf-8", newline="\n") as output:
                    output.write(text)
            except OSError as exc:
                log.exception("桌面文本导出失败：%s", path)
                return {"ok": False, "error": exc.strerror or str(exc)}
            log.info("桌面文本已导出：%s", path)
            return {"ok": True, "path": path, "bytes": len(text.encode("utf-8"))}

        def open_external_url(self, url):
            """在系统默认浏览器打开网页，拒绝文件和系统协议。"""
            import webbrowser
            from urllib.parse import urlsplit

            address = str(url or "").strip()
            try:
                parsed = urlsplit(address)
                if parsed.scheme.lower() not in ("http", "https") or not parsed.hostname:
                    return {"ok": False, "error": "仅支持打开 HTTP 或 HTTPS 网页链接"}
                if not webbrowser.open(address, new=2):
                    log.warning("系统浏览器未能打开链接")
                    return {"ok": False, "error": "系统浏览器未能打开链接"}
                return {"ok": True}
            except (OSError, ValueError, webbrowser.Error):
                log.exception("打开网页链接失败")
                return {"ok": False, "error": "无法打开系统浏览器"}

        def open_path(self, path):
            """在系统资源管理器中打开目录；若为文件则定位到该文件。"""
            import subprocess
            p = str(path or "").strip().strip('"')
            if not p:
                return {"ok": False, "error": "路径为空"}
            p = os.path.abspath(os.path.expanduser(p))
            try:
                if os.name == "nt":
                    if os.path.isdir(p):
                        os.startfile(p)  # noqa: S606
                    else:
                        # 选中文件所在文件夹
                        folder = os.path.dirname(p) if os.path.isfile(p) else p
                        if os.path.isdir(folder):
                            subprocess.Popen(["explorer", "/select,", os.path.normpath(p)])  # noqa: S603
                        else:
                            return {"ok": False, "error": "路径不存在"}
                else:
                    target = p if os.path.isdir(p) else os.path.dirname(p)
                    subprocess.Popen(["xdg-open", target])  # noqa: S603
                return {"ok": True, "path": p}
            except Exception as e:
                log.exception("打开路径失败: %s", p)
                return {"ok": False, "error": str(e)}

        def open_file(self, path):
            """用系统默认程序打开一个文件（open_path 对文件只是在资源管理器里选中它）。"""
            p = str(path or "").strip().strip('"')
            if not p:
                return {"ok": False, "error": "路径为空"}
            p = os.path.abspath(os.path.expanduser(p))
            if not os.path.isfile(p):
                return {"ok": False, "error": "文件不存在"}
            try:
                if os.name == "nt":
                    os.startfile(p)  # noqa: S606
                else:
                    subprocess.Popen(["xdg-open", p])  # noqa: S603
                return {"ok": True, "path": p}
            except Exception as e:
                log.exception("打开文件失败: %s", p)
                return {"ok": False, "error": str(e)}

        def pick_avatar_file(self):
            """原生图片选择对话框，返回绝对路径（取消返回空串）。"""
            paths = self._pick_paths(
                what="头像图片",
                file_types=("图片 (*.png;*.jpg;*.jpeg;*.webp;*.gif)",
                            "所有文件 (*.*)"))
            return paths[0] if paths else ""

        def pick_compare_file(self, kind="all", start_dir=""):
            """对比页选文件：kind = text / image / all。"""
            start = str(start_dir or "").strip()
            if start and os.path.isfile(start):
                start = os.path.dirname(start)
            elif start and not os.path.isdir(start):
                start = ""
            filters = {
                "image": ("图片 (*.png;*.jpg;*.jpeg;*.webp;*.gif;*.bmp)",),
                "text": (
                    "文本与文档 (*.txt;*.md;*.log;*.json;*.xml;*.csv;*.yml;*.yaml;*.ini;*.html;*.css;*.js;*.py;*.docx;*.xlsx;*.pptx;*.pdf)",
                    "所有文件 (*.*)",
                ),
                "all": ("所有文件 (*.*)",),
            }
            paths = self._pick_paths(what="文件", start_dir=start,
                                     file_types=filters.get(str(kind) or "all",
                                                           filters["all"]))
            return paths[0] if paths else ""

        def pick_pdf_files(self, start_dir=""):
            """PDF 工具页多选 PDF（按列表顺序参与合并等操作）。"""
            start = str(start_dir or "").strip()
            if start and os.path.isfile(start):
                start = os.path.dirname(start)
            elif start and not os.path.isdir(start):
                start = ""
            return self._pick_paths(
                what="PDF", start_dir=start, multiple=True,
                file_types=("PDF (*.pdf)",))

        def pick_any_files(self, start_dir=""):
            """手机传文件等场景的多选文件（不限定类型）。"""
            start = str(start_dir or "").strip()
            if start and os.path.isfile(start):
                start = os.path.dirname(start)
            elif start and not os.path.isdir(start):
                start = ""
            return self._pick_paths(
                what="文件", start_dir=start, multiple=True,
                file_types=("所有文件 (*.*)",))

        def pick_image_files(self, start_dir=""):
            """图片转 PDF 等场景的多选图片对话框（过滤器与 image_tools 同源）。"""
            start = str(start_dir or "").strip()
            if start and os.path.isfile(start):
                start = os.path.dirname(start)
            elif start and not os.path.isdir(start):
                start = ""
            return self._pick_paths(
                what="图片", start_dir=start, multiple=True,
                file_types=("图片 (*.jpg;*.jpeg;*.png;*.bmp;*.gif;*.tif;*.tiff;*.webp)",
                            "所有文件 (*.*)",))

        def pick_video_files(self, start_dir=""):
            """视频/音频处理页多选媒体文件，过滤器与 video_tools 白名单同源
            （视频 + 音频 + 封面图），避免各自手写漂移。"""
            from ..tools import video_tools
            start = str(start_dir or "").strip()
            if start and os.path.isfile(start):
                start = os.path.dirname(start)
            elif start and not os.path.isdir(start):
                start = ""
            exts = "".join(
                f";*{e}" for e in (*video_tools.VIDEO_EXTS,
                                   *video_tools.AUDIO_INPUT_EXTS,
                                   *video_tools.IMAGE_EXTS))
            return self._pick_paths(
                what="视频/音频", start_dir=start, multiple=True,
                file_types=(f"视频/音频/图片 ({exts})",
                            "所有文件 (*.*)",))

        def pick_ffmpeg_file(self, start_dir=""):
            """选择本地 ffmpeg 可执行文件。start_dir 传当前 ffmpeg 的完整路径时，
            对话框直接落在它所在目录（Windows 默认落在上次访问的文件夹）。"""
            start = str(start_dir or "").strip()
            if start and os.path.isfile(start):
                start = os.path.dirname(start)
            elif start and not os.path.isdir(start):
                start = ""
            paths = self._pick_paths(what="FFmpeg", start_dir=start,
                                     file_types=("FFmpeg (*.exe)",))  # 过滤器必须 *.ext 形式
            return paths[0] if paths else ""

        def upload_avatar_from_path(self, path):
            """桌面端上传头像：读本地文件并走 API（超过 20MB 直接拒绝）。"""
            import base64
            path = str(path or "").strip()
            if not path or not os.path.isfile(path):
                return {"ok": False, "error": "未选择文件或文件不存在"}
            max_bytes = 20 * 1024 * 1024
            try:
                size = os.path.getsize(path)
            except OSError as e:
                return {"ok": False, "error": f"无法读取文件：{e}"}
            if size > max_bytes:
                mb = size / (1024 * 1024)
                return {
                    "ok": False,
                    "error": f"图片 {mb:.1f}MB 超过 20MB 限制，无法上传，请压缩后再试",
                    "size": size,
                    "limit": max_bytes,
                }
            api = (api_holder or {}).get("api")
            if api is None:
                return {"ok": False, "error": "服务尚未就绪，请稍后重试"}
            try:
                with open(path, "rb") as f:
                    raw = f.read()
            except OSError as e:
                return {"ok": False, "error": f"读取图片失败：{e}"}
            try:
                status, data = api.handle(
                    "POST", "/api/profile/avatar", {},
                    {"image": base64.b64encode(raw).decode("ascii")},
                )
            except Exception as e:
                log.exception("桌面端头像上传失败")
                return {"ok": False, "error": str(e) or "上传失败"}
            if status != 200 or not isinstance(data, dict):
                err = data.get("error") if isinstance(data, dict) else None
                return {"ok": False, "error": err or "上传失败"}
            return {"ok": True, **data}

        def save_quick(self, title, content, tags=""):
            """速记小窗保存条目（免鉴权，写库由本地进程完成）。"""
            from datetime import datetime
            content = (content or "").strip()
            if not content:
                return False
            storage.add_report_entry(
                day=datetime.now().strftime("%Y-%m-%d"),
                content=content[:2000], source="manual",
                title=(title or "").strip()[:100],
                tags=(tags or "").strip()[:200])
            return True

        def close_quick(self):
            _JsApi._dismiss_feature("quick")

        def close_peek(self):
            """Quick Look 预览小窗 Esc 关闭（隐藏复用）。"""
            _JsApi._dismiss_feature("peek")

        def close_launcher(self):
            """启动器窗口的 Esc/执行后隐藏（与 close_quick 同一窗口）。"""
            _JsApi._dismiss_feature("quick")

        def launcher_search(self, q=""):
            """启动器聚合搜索（免鉴权，本地进程直读）。"""
            from vigil import launcher
            return {"items": launcher.build_results(storage, str(q or ""))}

        def launcher_clipboard(self):
            """启动器打开时识别剪贴板（免鉴权，本地直读）。"""
            from vigil import launcher_content
            return {"content": launcher_content.clipboard_content(storage)}

        def launcher_detect(self, payload=None):
            """粘贴/拖放后的内容识别。"""
            from vigil import launcher_content
            data = payload if isinstance(payload, dict) else {}
            return {"content": launcher_content.detect_content(
                storage,
                text=str(data.get("text") or ""),
                paths=data.get("paths") if isinstance(data.get("paths"), list) else None)}

        def launcher_exec(self, item):
            """执行启动器结果。带 navigate 的结果先唤起主窗口再跳 hash，
            主窗口可能最小化——必须走 _win32_show 那套恢复（WebView2 白屏坑）。"""
            from vigil import launcher
            if not isinstance(item, dict):
                return {"ok": False, "error": "无效的结果"}
            api = (api_holder or {}).get("api")
            r = launcher.execute(storage, item, scheduler=getattr(api, "scheduler", None),
                                 lan_send=getattr(api, "_lan_send_files", None))
            nav = str(r.get("navigate") or "")
            if nav and r.get("ok"):
                navigate = type(self).navigate_main
                if callable(navigate):
                    try:
                        navigate(nav)
                    except Exception:
                        log.exception("启动器跳转主窗口失败：%s", nav)
                else:
                    # 桌面壳没接导航（理论上不会发生）：至少把主面板带出来
                    return {**r, "navigate": nav, "message": r.get("message") or "已打开"}
            # 跳剪贴板详情等没有 message 的静默成功
            return r

        navigate_main = None  # desktop.run_desktop 注入：fn(hash)
        main_win_holder = None  # desktop.run_desktop 注入：{"win": 主窗}（无边框标题栏用）

        @classmethod
        def _main_win(cls):
            holder = cls.main_win_holder
            if not holder:
                return None
            return holder.get("win")

        def move_main_window(self, dx, dy):
            """无边框主窗标题栏拖动：按位移移动（与 move_ssh_quick 同口径）。

            pywebview 的 drag-region 在这版是断的（见 move_ssh_quick 注释）；
            位移在一次手势里累计，隔久没动重新以窗口真实位置为基准。
            """
            import time as _time
            win = type(self)._main_win()
            if win is None:
                return {"ok": False, "error": "窗口不在"}
            try:
                step = (int(round(float(dx))), int(round(float(dy))))
            except (TypeError, ValueError):
                return {"ok": False, "error": "位移无效"}
            now = _time.monotonic()
            fresh = now - float(_JsApi.drag_at.get("main") or 0) > 1.2
            base = None if fresh else _JsApi.drag_pos.get("main")
            if base is None:
                try:
                    base = (int(win.x), int(win.y))
                except Exception:  # noqa: BLE001 - 读不到位置就这一手势不动
                    log.debug("读取主窗位置失败", exc_info=True)
                    return {"ok": False, "error": "读不到窗口位置"}
            x, y = base[0] + step[0], base[1] + step[1]
            try:
                win.move(x, y)
            except Exception as e:  # noqa: BLE001 - 移动失败只回执，不打断前端
                log.debug("移动主窗失败", exc_info=True)
                return {"ok": False, "error": str(e) or "移动失败"}
            _JsApi.drag_pos["main"] = (x, y)
            _JsApi.drag_at["main"] = now
            return {"ok": True, "x": x, "y": y}

        def minimize_main(self):
            """标题栏最小化。"""
            win = type(self)._main_win()
            if win is None:
                return {"ok": False, "error": "窗口不在"}
            try:
                win.minimize()
                return {"ok": True}
            except Exception as e:  # noqa: BLE001
                log.debug("最小化主窗失败", exc_info=True)
                return {"ok": False, "error": str(e) or "最小化失败"}

        def toggle_max_main(self):
            """标题栏最大化/还原切换；返回 {ok, maximized}。"""
            win = type(self)._main_win()
            if win is None:
                return {"ok": False, "error": "窗口不在"}
            try:
                from .win32 import is_window_zoomed, window_hwnd
                hwnd = window_hwnd(win)
                if is_window_zoomed(hwnd):
                    win.restore()
                    zoomed = False
                else:
                    win.maximize()
                    zoomed = True
                return {"ok": True, "maximized": zoomed}
            except Exception as e:  # noqa: BLE001
                log.debug("切换主窗最大化失败", exc_info=True)
                return {"ok": False, "error": str(e) or "切换失败"}

        def close_main(self):
            """标题栏关闭：走 WM_CLOSE → closing 事件（有托盘则隐藏到托盘）。"""
            win = type(self)._main_win()
            if win is None:
                return {"ok": False, "error": "窗口不在"}
            from .win32 import post_close
            if post_close(win):
                return {"ok": True}
            # 兜底：句柄取不到时退回 pywebview hide（等价托盘隐藏）
            try:
                win.hide()
                return {"ok": True}
            except Exception as e:  # noqa: BLE001
                log.debug("关闭主窗失败", exc_info=True)
                return {"ok": False, "error": str(e) or "关闭失败"}

        def main_window_state(self):
            """标题栏按钮图标状态：{ok, maximized}。"""
            win = type(self)._main_win()
            if win is None:
                return {"ok": False, "maximized": False}
            from .win32 import is_window_zoomed, window_hwnd
            return {"ok": True, "maximized": is_window_zoomed(window_hwnd(win))}

        def list_clipboard(self, q="", kind="", limit=60, offset=0):
            """小窗读历史（免鉴权，本地进程直读）。"""
            limit = max(1, min(int(limit or 60), 200))
            offset = max(0, int(offset or 0))
            items = storage.clipboard_items(
                kind=(kind or "").strip() or None,
                q=(q or "").strip() or None, limit=limit, offset=offset)
            return {"items": items}

        def copy_clipboard_item(self, cid):
            """小窗点击条目：写回系统剪贴板。返回 {"ok": bool, "error": str}。"""
            from vigil.clipboard import data_dir_of, write_to_clipboard
            try:
                item = storage.get_clipboard_item(int(cid))
            except (TypeError, ValueError):
                return {"ok": False, "error": "无效的条目"}
            if not item:
                return {"ok": False, "error": "条目不存在或已被清理"}
            ok = write_to_clipboard(item, data_dir_of(storage))
            if ok:
                # 写回时监听被抑制，这里显式把该条刷到最新
                storage.touch_clipboard_item(item["id"])
                popup = type(self).popups.get("clipboard")
                if popup is not None:
                    popup.mark_copied()  # 关窗时自动粘回呼出前的窗口
            return {"ok": bool(ok), "error": "" if ok else "剪贴板被占用，请重试"}

        def pin_clipboard_item(self, cid, pinned=None):
            """小窗右键置顶/取消置顶。pinned 不传时自动取反。"""
            try:
                item = storage.get_clipboard_item(int(cid))
            except (TypeError, ValueError):
                return {"ok": False, "error": "无效的条目"}
            if not item:
                return {"ok": False, "error": "条目不存在或已被清理"}
            next_val = (not item["pinned"]) if pinned is None else bool(pinned)
            storage.set_clipboard_pinned(item["id"], next_val)
            return {"ok": True, "pinned": next_val}

        def close_clipboard(self):
            _JsApi._dismiss_feature("clipboard")

        def move_clipboard_popup(self, dx, dy):
            """无边框剪贴板小窗拖动：只接受页面顶部的拖动手势。"""
            import time as _time
            key = "clipboard"
            wins = list(_JsApi.feature_windows.get(key, []))
            win = next((item for item in reversed(wins) if item is not None), None)
            if win is None:
                return {"ok": False, "error": "窗口不在"}
            try:
                step = (int(round(float(dx))), int(round(float(dy))))
            except (TypeError, ValueError):
                return {"ok": False, "error": "位移无效"}
            now = _time.monotonic()
            fresh = now - float(_JsApi.drag_at.get(key) or 0) > 1.2
            base = None if fresh else _JsApi.drag_pos.get(key)
            if base is None:
                try:
                    base = (int(win.x), int(win.y))
                except Exception:  # noqa: BLE001 - 读不到位置就取消本次拖动
                    log.debug("读取剪贴板小窗位置失败", exc_info=True)
                    return {"ok": False, "error": "读不到窗口位置"}
            x, y = base[0] + step[0], base[1] + step[1]
            try:
                win.move(x, y)
            except Exception as exc:  # noqa: BLE001 - 移动失败仅回执，不打断前端
                log.exception("移动剪贴板小窗失败")
                return {"ok": False, "error": str(exc) or "移动失败"}
            _JsApi.drag_pos[key] = (x, y)
            _JsApi.drag_at[key] = now
            return {"ok": True, "x": x, "y": y}

        def merge_clipboard(self, ids, save_as_note=False):
            from ..clipboard_merge import paste_items, save_note

            popup = type(self).popups.get("clipboard")
            shown = popup.copy_session() if popup is not None else None
            try:
                if save_as_note:
                    return {"ok": True, "uid": save_note(storage, ids)["uid"]}
                if not paste_items(storage, ids):
                    return {"ok": False, "error": "剪贴板写入失败，请重试"}
            except ValueError as exc:
                return {"ok": False, "error": str(exc)}
            except OSError:
                log.exception("剪贴板合并操作失败")
                return {"ok": False, "error": "合并失败，请检查所选内容是否仍可读取"}
            dismissed = shown is not None and popup.hide(paste_session=shown)
            return {"ok": True, "dismissed": dismissed}

        def capture_clipboard_inbox(self, ids):
            from ..inbox import capture_clipboard
            try:
                item = capture_clipboard(storage, ids)
            except ValueError as exc:
                return {"ok": False, "error": str(exc)}
            except OSError as exc:
                log.exception("剪贴板存入收件箱失败")
                return {"ok": False, "error": str(exc) or "存入收件箱失败"}
            return {"ok": True, "id": item['id']}

        def close_todo(self):
            _JsApi._dismiss_feature("todo")

        def close_ssh_quick(self):
            _JsApi._dismiss_feature("ssh")

        def close_search(self):
            _JsApi._dismiss_feature("search")

        def close_ip(self):
            _JsApi._dismiss_feature("ip")

        def move_feature_popup(self, key, dx, dy):
            """Move a frameless feature popup from its header drag area."""
            import time as _time
            key = str(key or "")
            if key not in {"quick", "todo", "ip", "search", "peek"}:
                return {"ok": False, "error": "窗口不支持拖动"}
            wins = list(_JsApi.feature_windows.get(key, []))
            win = next((item for item in reversed(wins) if item is not None), None)
            if win is None:
                return {"ok": False, "error": "窗口不在"}
            try:
                step = (int(round(float(dx))), int(round(float(dy))))
            except (TypeError, ValueError):
                return {"ok": False, "error": "位移无效"}
            now = _time.monotonic()
            fresh = now - float(_JsApi.drag_at.get(key) or 0) > 1.2
            base = None if fresh else _JsApi.drag_pos.get(key)
            if base is None:
                try:
                    base = (int(win.x), int(win.y))
                except Exception:
                    log.debug("读取 %s 小窗位置失败", key, exc_info=True)
                    return {"ok": False, "error": "读不到窗口位置"}
            x, y = base[0] + step[0], base[1] + step[1]
            try:
                win.move(x, y)
            except Exception as exc:
                log.exception("移动 %s 小窗失败", key)
                return {"ok": False, "error": str(exc) or "移动失败"}
            _JsApi.drag_pos[key] = (x, y)
            _JsApi.drag_at[key] = now
            return {"ok": True, "x": x, "y": y}

        def toggle_feature_expand(self, key):
            """切换无边框小窗的最大化/还原（目前供 Quick Look 预览窗使用）。"""
            key = str(key or "")
            expander = _JsApi.expanders.get(key)
            if expander is None:
                return {"ok": False, "error": "窗口不支持放大"}
            try:
                return expander.toggle_expand()
            except Exception as exc:
                log.exception("切换 %s 小窗大小失败", key)
                return {"ok": False, "error": str(exc) or "切换失败"}

        def nav_main(self, target=""):
            """小窗请求唤起主窗口并跳到指定 hash（搜索小窗「发去工具 / 去建立索引」）。

            走与启动器 execute 相同的 navigate_main 注入（desktop.run_desktop）；
            只收 #/ 开头的站内路由，别的当无效请求拒绝。
            """
            nav = str(target or "").strip()
            if not nav.startswith("#/") or len(nav) > 2000:
                return {"ok": False, "error": "无效的跳转目标"}
            navigate = type(self).navigate_main
            if not callable(navigate):
                return {"ok": False, "error": "浏览器模式不支持唤起主窗口"}
            try:
                navigate(nav)
            except Exception:
                log.exception("小窗唤起主窗口失败：%s", nav)
                return {"ok": False, "error": "唤回主窗口失败"}
            return {"ok": True}

        def move_ssh_quick(self, dx, dy):
            """无边框 SSH 小窗的拖动：按位移移动窗口，返回 {ok, x, y}。

            为什么不用 pywebview 的 easy_drag / `.pywebview-drag-region`：这个版本的
            `js/customize.js` 会调 `_jsApiCallback('pywebviewMoveWindow', …)`，但
            **Python 侧没有任何接收者**（整包搜不到），按下去安安静静什么都不发生
            （真实反馈："拖动不了"）。所以自己接一条：前端按住拖动 → 报位移 → 这里
            调 pywebview 的 `Window.move()`。

            位置在一次手势里累计（`drag_pos`），避免每个像素都去读 GUI 线程上的
            `win.x/win.y`；隔 1.2s 没动就当作新手势，重新以窗口真实位置为基准。
            """
            import time as _time
            key = "ssh"
            wins = list(_JsApi.feature_windows.get(key, []))
            win = next((w for w in reversed(wins) if w is not None), None)
            if win is None:
                return {"ok": False, "error": "窗口不在"}
            try:
                step = (int(round(float(dx))), int(round(float(dy))))
            except (TypeError, ValueError):
                return {"ok": False, "error": "位移无效"}
            now = _time.monotonic()
            fresh = now - float(_JsApi.drag_at.get(key) or 0) > 1.2
            base = None if fresh else _JsApi.drag_pos.get(key)
            if base is None:
                try:
                    base = (int(win.x), int(win.y))
                except Exception:  # noqa: BLE001 - 读不到位置就这一手势不动
                    log.debug("读取 %s 小窗位置失败", key, exc_info=True)
                    return {"ok": False, "error": "读不到窗口位置"}
            x, y = base[0] + step[0], base[1] + step[1]
            try:
                win.move(x, y)
            except Exception as e:  # noqa: BLE001 - 移动失败只回执，不打断前端
                log.debug("移动 %s 小窗失败", key, exc_info=True)
                return {"ok": False, "error": str(e) or "移动失败"}
            _JsApi.drag_pos[key] = (x, y)
            _JsApi.drag_at[key] = now
            return {"ok": True, "x": x, "y": y}

        def todo_list_today(self):
            """待办小窗：今日（含逾期）+ 即将到来列表（免鉴权，本地进程直读）。"""
            import datetime
            now = datetime.datetime.now()
            start = now.replace(hour=0, minute=0, second=0, microsecond=0)
            day_end = int((start + datetime.timedelta(days=1)).timestamp() * 1000)
            return {
                "items": storage.todos("today", limit=50, day_end=day_end),
                "upcoming": storage.todos("upcoming", limit=10, day_end=day_end),
            }

        def todo_add(self, title, due_at=None, priority=1, remind_at=None, notes=""):
            """快捷添加：支持截止/提醒时间与优先级（热键小窗用）。"""
            title = str(title or "").strip()
            if not title:
                return {"ok": False, "error": "标题不能为空"}

            def _ms(v):
                if v in (None, "", 0, "0"):
                    return None
                try:
                    n = int(v)
                    return n if n > 0 else None
                except (TypeError, ValueError):
                    return None

            try:
                pri = int(priority or 1)
            except (TypeError, ValueError):
                pri = 1
            if pri not in (0, 1, 2):
                pri = 1

            tid = storage.add_todo(
                title[:200],
                notes=str(notes or "")[:2000],
                priority=pri,
                due_at=_ms(due_at),
                remind_at=_ms(remind_at),
                source="quick",
            )
            return {"ok": True, "id": tid}

        def todo_toggle(self, tid):
            try:
                item = storage.toggle_todo(int(tid))
            except (TypeError, ValueError):
                return {"ok": False, "error": "无效的待办"}
            if item is None:
                return {"ok": False, "error": "待办不存在"}
            return {"ok": True, "item": item}

        def todo_today_summary(self):
            """热键小窗速览：今日待办数量 / 逾期 / 最近一条（免鉴权，本地进程直读）。"""
            import datetime
            now = datetime.datetime.now()
            day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
            day_end = day_start + datetime.timedelta(days=1)
            try:
                return storage.todo_today_summary(int(day_end.timestamp() * 1000))
            except Exception:
                return {"today": 0, "overdue": 0, "next": None}

        # ---------- 笔记附件 ----------

        def pick_note_files(self):
            """原生多选图片。笔记只保留图片附件，视频/任意文件入口已退役。"""
            return self._pick_paths(
                what="笔记图片", multiple=True,
                file_types=("图片 (*.png;*.jpg;*.jpeg;*.gif;*.webp;*.bmp;*.svg;*.avif)",))

        def add_note_files(self, note_uid, paths):
            """导入本地文件为笔记附件。桥方法跑在 JS 线程上，hash+拷贝一个
            2GB 视频会把窗口假死——必须起后台线程；前端轮询 /api/notes/<uid>
            看新附件出现。"""
            paths = [str(p) for p in (paths or []) if str(p).strip()]
            if not paths:
                return {"ok": False, "error": "没有选择文件"}
            note_uid = str(note_uid or "").strip()
            note = storage.get_note(note_uid)
            if not note or note["deleted"]:
                return {"ok": False, "error": "笔记不存在，先保存笔记再上传"}

            def _work():
                from vigil import notes as notes_mod
                done = 0
                for p in paths:
                    ext = os.path.splitext(p)[1].lower()
                    if ext not in notes_mod.IMAGE_EXTS and ext not in (
                            ".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".svg", ".avif"):
                        continue  # 只收图片
                    try:
                        blob, _ = notes_mod.ingest_path(storage, p)
                        if storage.attachment_by_sha(note_uid, blob["sha256"]) is None:
                            notes_mod.attach_to_note(storage, note_uid, blob,
                                                     os.path.basename(p))
                        done += 1
                    except Exception:
                        log.exception("笔记附件导入失败：%s", p)
                log.info("笔记附件导入完成 %s/%s", done, len(paths))

            threading.Thread(target=_work, name="vigil-note-files", daemon=True).start()
            return {"ok": True, "queued": len(paths)}

        def open_note_file(self, sha):
            """用系统默认程序打开附件。WebView2 里 <a download> 对本地大文件
            静默不落盘，系统播放器才是播不了 H.265/mkv 时的正解。"""
            from vigil import notes as notes_mod
            blob = storage.get_blob(str(sha or ""))
            if not blob:
                return {"ok": False, "error": "附件不存在"}
            full = notes_mod.blob_abspath(storage, blob["rel_path"])
            if not full or not os.path.isfile(full):
                return {"ok": False, "error": "文件还没下载到本机，请先拉取"}
            try:
                if os.name == "nt":
                    os.startfile(full)  # noqa: S606
                else:
                    import subprocess
                    subprocess.Popen(["xdg-open", full])  # noqa: S603
                return {"ok": True}
            except Exception as e:
                return {"ok": False, "error": str(e)}

    return _JsApi
