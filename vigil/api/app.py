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

        def _hex(key: str) -> str:
            """只接受 #RRGGBB——这几个值会被塞进 DWM，别让前端随便传。"""
            raw = str((body or {}).get(key) or "").strip()
            return raw if _HEX6.match(raw) else ""

        app = dict(self.storage.get_setting("app", {}) or {})
        if app.get("theme") != theme:
            app["theme"] = theme
            self.storage.set_setting("app", app)
        from ..desktop import win32 as desktop_win32
        return 200, {
            "ok": True,
            "theme": theme,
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

    def update_check(self, match, query, body):
        from .. import updater
        custom_url = (query.get("url") or [""])[0] or None
        try:
            info = updater.check_update(custom_url)
        except Exception as e:
            self._update_target = {"url": "", "sha256": ""}
            return 200, {"ok": False, "error": f"检查更新失败：{e}",
                         "current": updater.current_version()}
        self._update_target = {"url": str(info.get("url") or ""),
                               "sha256": str(info.get("sha256") or "")}
        return 200, {"ok": True, **info}

    def update_download(self, match, query, body):
        """后台下载安装包，进度通过 /api/update/progress 轮询。

        地址与 sha256 一律以服务端刚检查过的清单为准：清单没给校验和就拒绝下载，
        客户端传来的 url 只用来做一致性校验，不接受另指地址。
        """
        import threading
        from .. import updater
        url = str(self._update_target.get("url") or "").strip()
        sha = str(self._update_target.get("sha256") or "").strip()
        if not url or not sha:
            raise ApiError(400, "请先检查更新（更新清单里没有可用的下载地址或 sha256）")
        want_url = str(body.get("url") or "").strip()
        if want_url and want_url != url:
            raise ApiError(400, "下载地址与更新清单不一致，已拒绝")

        def _job():
            st = self._update_state
            try:
                st.update(status="downloading", percent=0, downloaded=0, total=0, error="")

                def on_progress(done, total_size):
                    st["downloaded"] = done
                    st["total"] = total_size
                    st["percent"] = int(done * 100 / total_size) if total_size else 0

                path = updater.download_installer(url, sha256=sha, progress_cb=on_progress)
                st.update(status="done", percent=100, path=path)
            except Exception as e:
                st.update(status="error", error=str(e), percent=0)

        threading.Thread(target=_job, daemon=True).start()
        return 200, {"ok": True}

    def update_progress(self, match, query, body):
        return 200, {**self._update_state}

    def update_install(self, match, query, body):
        """启动升级：本应用退出 → 升级脚本弹出安装向导 → 完成后自动重启。"""
        import sys
        st = self._update_state
        if st["status"] != "done" or not st["path"] or not os.path.isfile(st["path"]):
            raise ApiError(400, "安装包尚未下载完成")
        from .. import updater
        # 打包环境 sys.argv[0] 即 Vigil.exe 的绝对路径；升级脚本等进程消失后弹向导
        app_exe = os.path.abspath(sys.argv[0]) if getattr(sys, "frozen", False) else None
        updater.launch_install(st["path"], app_exe=app_exe)
        st["status"] = "installing"

        def _shutdown():
            # 先走优雅退出（销毁窗口、收尾资源）；再兜底强制结束——即使优雅
            # 路径卡住，进程也一定消失，安装向导才能准时弹出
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
        return 200, {"ok": True}
