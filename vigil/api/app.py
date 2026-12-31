"""数据目录 / 重启 / 升级。

方法定义在 Mixin 上，由 vigil.api.Api 继合，对外仍是 Api 实例方法。
"""
from __future__ import annotations

import logging
import os
import re
import sqlite3
import threading

from .common import (
    ApiError,
)

# 标题栏颜色只收 #RRGGBB（会直接塞进 DWM，不能让前端随便传）
_HEX6 = re.compile(r"^#[0-9a-fA-F]{6}$")
log = logging.getLogger('vigil.app')


class AppApiMixin:

    # ---------- 外观 ----------

    def app_theme(self, match, query, body):
        """前端把当前主题报上来 → 存进设置 + 把所有窗口的**原生标题栏**切成深/浅。

        两件事都在这里做，是因为前端**每次启动、每次切换**都会报一次：
        - 存 `app.theme`：这是能跨启动/跨设备留存的那份（WebView 的 localStorage
          在 InPrivate 下不保留；而且设置快照同步也会带上它）；
        - 标题栏是 Windows 自己画的，页面里的 CSS 令牌管不到它：不设 DWM 的
          immersive dark 属性，深色模式下顶部那条永远是白的（真实反馈）。
        浏览器模式 / 非 Windows 静默返回 `windows: 0`，调用方不用分支。
        """
        theme = str((body or {}).get("theme") or "").strip().lower()
        if theme not in ("dark", "light"):
            raise ApiError(400, "主题只能是 dark 或 light")
        palette = str((body or {}).get("palette") or "").strip().lower()
        if palette and palette not in ("pure", "paper", "neutral", "slate"):
            raise ApiError(400, "浅色配色只能是 pure / paper / neutral / slate")
        dark_palette = str((body or {}).get("dark_palette") or "").strip().lower()
        if dark_palette and dark_palette not in ("charcoal", "midnight", "oled", "warm"):
            raise ApiError(400, "深色配色只能是 charcoal / midnight / oled / warm")

        def _hex(key: str) -> str:
            """只接受 #RRGGBB——这几个值会被塞进 DWM，别让前端随便传。"""
            raw = str((body or {}).get(key) or "").strip()
            return raw if _HEX6.match(raw) else ""

        app = dict(self.storage.get_setting("app", {}) or {})
        dirty = False
        if app.get("theme") != theme:
            app["theme"] = theme
            dirty = True
        if palette and app.get("light_palette") != palette:
            app["light_palette"] = palette
            dirty = True
        if dark_palette and app.get("dark_palette") != dark_palette:
            app["dark_palette"] = dark_palette
            dirty = True
        if dirty:
            self.storage.set_setting("app", app)
        from ..desktop import win32 as desktop_win32
        return 200, {
            "ok": True,
            "theme": theme,
            "light_palette": app.get("light_palette") or "pure",
            "dark_palette": app.get("dark_palette") or "charcoal",
            "windows": desktop_win32.apply_theme_to_windows(theme, {
                "caption": _hex("caption"),
                "text": _hex("text"),
                "border": _hex("border"),
            }),
        }

    # ---------- 数据目录迁移 / 应用重启 ----------

    def get_data_dir(self, match, query, body):
        from ..storage import read_data_dir_marker
        return 200, {
            "data_dir": os.path.dirname(self.storage.path),
            "custom": read_data_dir_marker() or "",
            "can_restart": self.restart_callback is not None,
        }

    def move_data_dir(self, match, query, body):
        """校验完整快照后登记新数据目录。"""
        from ..data_snapshots import SnapshotError, move_snapshot
        from ..storage import write_data_dir_marker
        target = str(body.get("target") or "").strip().strip('"')
        if not target:
            raise ApiError(400, "请选择新的数据文件夹")
        try:
            result = move_snapshot(self.storage, target)
            write_data_dir_marker(result['target'])
        except SnapshotError as exc:
            raise ApiError(400, str(exc)) from exc
        except (OSError, sqlite3.Error) as exc:
            log.exception('数据目录迁移失败')
            raise ApiError(500, f"迁移失败：{exc}") from exc
        return 200, {"ok": True, **result, "can_restart": self.restart_callback is not None}

    def _backup_result(self, operation):
        from ..data_snapshots import SnapshotError

        try:
            return 200, operation()
        except SnapshotError as exc:
            raise ApiError(400, str(exc)) from exc
        except (OSError, sqlite3.Error) as exc:
            log.exception('读取或恢复数据备份失败')
            raise ApiError(500, f'备份操作失败：{exc}') from exc

    def get_backups(self, match, query, body):
        from ..data_snapshots import list_backups
        return self._backup_result(lambda: {'items': list_backups(self.storage)})

    def check_backup(self, match, query, body):
        from ..data_snapshots import preview_backup
        backup_id = (query.get('id') or [''])[0]
        return self._backup_result(lambda: preview_backup(self.storage, backup_id))

    def restore_data_backup(self, match, query, body):
        from ..data_snapshots import restore_backup
        from ..storage import write_data_dir_marker
        target = str(body.get('target') or '').strip().strip('"')
        if not target:
            raise ApiError(400, '请选择一个空的恢复目录')

        def restore():
            result = restore_backup(self.storage, body.get('id'), target)
            activate = body.get('activate') is True
            if activate:
                write_data_dir_marker(result['target'])
            return {**result, 'activated': activate, 'can_restart': self.restart_callback is not None}

        return self._backup_result(restore)

    def workspace_export(self, match, query, body):
        from .. import workspace_bundle
        return 200, workspace_bundle.export_bundle(self.storage)

    def workspace_import(self, match, query, body):
        from .. import workspace_bundle
        try:
            counts = workspace_bundle.import_bundle(self.storage, (body or {}).get("bundle") or body)
        except ValueError as exc:
            raise ApiError(400, str(exc)) from exc
        return 200, {"ok": True, "imported": counts}

    def data_dir_audit(self, match, query, body):
        from .. import storage_audit
        return 200, storage_audit.audit_data_dir(self.storage)

    def data_dir_cleanup(self, match, query, body):
        from .. import storage_audit
        try:
            res = storage_audit.cleanup_storage(self.storage, (body or {}).get("action") or "")
        except ValueError as exc:
            raise ApiError(400, str(exc)) from exc
        except (OSError, sqlite3.Error) as exc:
            log.exception("空间清理失败")
            raise ApiError(500, f"空间清理失败：{exc}") from exc
        return 200, res

    def models_overview(self, match, query, body):
        from .. import storage_audit
        return 200, storage_audit.models_overview(self.storage)

    def models_download(self, match, query, body):
        from .. import storage_audit
        try:
            res = storage_audit.start_model_download(self.storage, (body or {}).get("key") or "")
        except ValueError as exc:
            raise ApiError(400, str(exc)) from exc
        return 200, res

    def models_delete(self, match, query, body):
        from .. import storage_audit
        try:
            res = storage_audit.delete_local_model(self.storage, (body or {}).get("key") or "")
        except ValueError as exc:
            raise ApiError(400, str(exc)) from exc
        except OSError as exc:
            log.warning("删除模型文件失败：%s", exc)
            raise ApiError(500, f"删除模型失败：{exc}") from exc
        return 200, res

    def toolbox_deps(self, match, query, body):
        from .. import storage_audit
        return 200, storage_audit.toolbox_deps(self.storage)

    def restart_app(self, match, query, body):
        if not self.restart_callback:
            raise ApiError(400, "当前运行方式不支持自动重启，请手动重启服务")
        threading.Timer(0.6, self.restart_callback).start()
        return 200, {"ok": True}

    def app_runtime(self, match, query, body):
        """返回后端版本号与启动时间戳，供前端感知升级或重启状态。"""
        from .. import __version__
        return 200, {
            "version": __version__,
            "boot_time": getattr(self, "boot_time", 0),
        }

    # ---------- 应用自更新 ----------

    def _updater_cfg(self) -> dict:
        from ..settings_contract import updater_view
        return updater_view(self.storage.get_setting("updater", {}))

    def _start_update_download_locked(self) -> None:
        """在持有 self._update_lock 时启动后台下载线程。"""
        import threading
        import time
        from .. import updater

        target = dict(self._update_target)
        url = str(target.get("url") or "").strip()
        sha = str(target.get("sha256") or "").strip()
        fallbacks = list(target.get("fallback_urls") or [])
        version = str(target.get("version") or "").strip()
        expected_size = int(target.get("size") or 0)

        cancel_ev = threading.Event()
        self._update_cancel = cancel_ev
        st = self._update_state
        st.update(
            status="downloading",
            percent=0,
            downloaded=0,
            total=expected_size,
            speed_bps=0,
            eta_sec=0,
            error="",
            path="",
            version=version,
        )

        def _job():
            last_t = time.monotonic()
            last_done = 0
            ema_speed = 0.0

            def on_progress(done, total_size):
                nonlocal last_t, last_done, ema_speed
                now = time.monotonic()
                dt = now - last_t
                if dt >= 0.25:
                    inst = max(0.0, (done - last_done) / dt)
                    ema_speed = inst if ema_speed <= 0 else (ema_speed * 0.65 + inst * 0.35)
                    last_t = now
                    last_done = done
                tot = total_size or expected_size
                pct = int(done * 100 / tot) if tot else 0
                eta = int((tot - done) / ema_speed) if (tot > done and ema_speed > 1024) else 0
                with self._update_lock:
                    st.update(
                        downloaded=done,
                        total=tot,
                        percent=min(99, pct) if tot else 0,
                        speed_bps=int(ema_speed),
                        eta_sec=eta,
                    )

            try:
                path = updater.download_installer(
                    url,
                    sha256=sha,
                    progress_cb=on_progress,
                    fallback_urls=fallbacks,
                    cancel_event=cancel_ev,
                    require_sha256=True,
                )
                sz = os.path.getsize(path) if os.path.isfile(path) else st.get("total", 0)
                with self._update_lock:
                    st.update(
                        status="done",
                        percent=100,
                        downloaded=sz,
                        total=sz,
                        speed_bps=0,
                        eta_sec=0,
                        error="",
                        path=path,
                        version=version,
                    )
            except updater.DownloadCancelled:
                with self._update_lock:
                    st.update(status="cancelled", speed_bps=0, eta_sec=0, error="")
            except Exception as e:
                with self._update_lock:
                    st.update(status="error", error=str(e), speed_bps=0, eta_sec=0)

        threading.Thread(target=_job, name="vigil-updater-dl", daemon=True).start()

    def update_state(self, match, query, body):
        """只读快照：不触发网络请求，返回当前版本、包档位、配置、最近检查与下载状态。"""
        from .. import updater
        cfg = self._updater_cfg()
        pack_mode = updater.detect_pack_mode()
        channel = updater.effective_channel(cfg.get("channel"))
        with self._update_lock:
            last = dict(self._update_last_check) if self._update_last_check else None
            dl_snap = dict(self._update_state)
        if last is not None:
            last["skipped"] = bool(
                last.get("has_update")
                and cfg.get("skipped_version")
                and last.get("latest") == cfg.get("skipped_version")
            )
        return 200, {
            "current": updater.current_version(),
            "pack_mode": pack_mode,
            "pack_mode_label": updater.PACK_MODE_LABELS.get(pack_mode, pack_mode),
            "is_frozen": updater.is_frozen(),
            "channel": channel,
            "config": cfg,
            "last_check": last,
            "download": dl_snap,
        }

    def update_check(self, match, query, body):
        from .. import updater
        cfg = self._updater_cfg()
        custom_url = (query.get("url") or [""])[0] or None
        req_channel = (query.get("channel") or [""])[0].strip().lower()
        manual = (query.get("manual") or [""])[0] in ("1", "true", "yes")
        pre_q = (query.get("prerelease") or [""])[0].strip().lower()
        if pre_q in ("1", "true", "yes"):
            include_pre = True
        elif pre_q in ("0", "false", "no"):
            include_pre = False
        else:
            include_pre = bool(cfg.get("include_prerelease", False))
        channel = req_channel if req_channel in updater.CHANNELS else updater.effective_channel(cfg.get("channel"))
        try:
            info = updater.check_update(
                custom_url,
                channel=None if custom_url else channel,
                include_prerelease=include_pre,
            )
        except Exception as e:
            with self._update_lock:
                self._update_target = {"url": "", "fallback_urls": [], "sha256": "", "version": "", "size": 0}
            return 200, {
                "ok": False,
                "error": f"检查更新失败：{e}",
                "current": updater.current_version(),
                "pack_mode": updater.detect_pack_mode(),
                "channel": channel,
            }
        skipped = bool(
            info.get("has_update")
            and cfg.get("skipped_version")
            and info.get("latest") == cfg.get("skipped_version")
        )
        info["skipped"] = skipped
        with self._update_lock:
            self._update_last_check = dict(info)
            self._update_target = {
                "url": str(info.get("url") or ""),
                "fallback_urls": list(info.get("fallback_urls") or []),
                "sha256": str(info.get("sha256") or ""),
                "version": str(info.get("latest") or ""),
                "size": int(info.get("size") or 0),
            }
            cached = str(info.get("cached_path") or "")
            if cached and os.path.isfile(cached):
                sz = os.path.getsize(cached)
                self._update_state.update(
                    status="done",
                    percent=100,
                    downloaded=sz,
                    total=sz,
                    speed_bps=0,
                    eta_sec=0,
                    error="",
                    path=cached,
                    version=str(info.get("latest") or ""),
                )
            elif (
                not manual
                and info.get("has_update")
                and not skipped
                and cfg.get("auto_download")
                and info.get("is_frozen")
                and info.get("url")
                and info.get("sha256")
                and self._update_state.get("status") not in ("downloading", "done", "installing")
            ):
                self._start_update_download_locked()
        return 200, {"ok": True, **info, "download": dict(self._update_state)}

    def update_download(self, match, query, body):
        """后台下载安装包，支持多源回退、断点续传与取消，进度通过 /api/update/progress 轮询。

        地址与 sha256 一律以服务端刚检查过的清单为准：清单没给校验和就拒绝下载，
        客户端传来的 url 只用来做一致性校验，不接受另指地址。
        """
        url = str(self._update_target.get("url") or "").strip()
        sha = str(self._update_target.get("sha256") or "").strip()
        if not url or not sha:
            raise ApiError(400, "请先检查更新（更新清单里没有可用的下载地址或 sha256）")
        want_url = str((body or {}).get("url") or "").strip()
        if want_url and want_url != url:
            raise ApiError(400, "下载地址与更新清单不一致，已拒绝")

        with self._update_lock:
            if self._update_state.get("status") == "downloading":
                return 200, {"ok": True, "already_downloading": True}
            self._start_update_download_locked()
        return 200, {"ok": True}

    def update_cancel(self, match, query, body):
        """取消/暂停当前下载（保留 .part 临时文件以便下次续传）。"""
        with self._update_lock:
            ev = self._update_cancel
            if ev is not None:
                ev.set()
            if self._update_state.get("status") == "downloading":
                self._update_state.update(status="cancelled", speed_bps=0, eta_sec=0, error="")
        return 200, {"ok": True, "download": dict(self._update_state)}

    def update_progress(self, match, query, body):
        with self._update_lock:
            return 200, dict(self._update_state)

    def update_skip(self, match, query, body):
        """跳过或恢复某个版本的更新提醒。"""
        version = str((body or {}).get("version") or "").strip()[:40]
        cfg = self._updater_cfg()
        cfg["skipped_version"] = version
        self.storage.set_setting("updater", cfg)
        with self._update_lock:
            if self._update_last_check is not None:
                self._update_last_check["skipped"] = bool(
                    version and self._update_last_check.get("latest") == version
                )
        return 200, {"ok": True, "skipped_version": version}

    def update_open_folder(self, match, query, body):
        """在系统资源管理器中定位已下载的安装包。"""
        import subprocess
        import sys
        path = str(self._update_state.get("path") or "")
        if not path or not os.path.isfile(path):
            raise ApiError(400, "安装包尚未下载完成")
        if sys.platform == "win32":
            subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
        return 200, {"ok": True, "path": path}

    def update_install(self, match, query, body):
        """启动升级：本应用退出 → 升级脚本执行静默安装或弹出向导 → 完成后自动重启。"""
        import sys
        import threading
        with self._update_lock:
            st = self._update_state
            if st["status"] != "done" or not st["path"] or not os.path.isfile(st["path"]):
                raise ApiError(400, "安装包尚未下载完成")
            inst_path = st["path"]
            st["status"] = "installing"
        from .. import updater
        cfg = self._updater_cfg()
        req_mode = str((body or {}).get("mode") or cfg.get("install_mode") or "silent").strip().lower()
        if req_mode not in ("silent", "wizard"):
            req_mode = "silent"
        silent = (req_mode == "silent")
        # 打包环境 sys.argv[0] 即 Daymark.exe 的绝对路径；升级脚本等进程消失后执行安装
        app_exe = os.path.abspath(sys.argv[0]) if getattr(sys, "frozen", False) else None
        try:
            updater.launch_install(inst_path, app_exe=app_exe, silent=silent)
        except Exception:
            with self._update_lock:
                self._update_state["status"] = "done"
            raise

        def _shutdown():
            # 先走优雅退出（销毁窗口、收尾资源）；再兜底强制结束——即使优雅
            # 路径卡住，进程也一定消失，安装程序才能准时接管
            cb = self.app_exit_callback
            if cb is None:
                os._exit(0)
            try:
                cb()
            except Exception:
                os._exit(0)
            threading.Timer(3.0, lambda: os._exit(0)).start()

        # 让响应先送达再退出
        threading.Timer(0.8, _shutdown).start()
        return 200, {"ok": True, "mode": req_mode}
