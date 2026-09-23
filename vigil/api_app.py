"""数据目录 / 重启 / 升级。

方法定义在 Mixin 上，由 vigil.api.Api 继合，对外仍是 Api 实例方法。
"""
from __future__ import annotations

import datetime
import hashlib
import json
import os
import re
import secrets
import sqlite3
import threading
import traceback

from .api_common import (
    ApiError,
    MONITOR_TYPES,
    HTTP_METHODS,
    RANGES,
    SESSION_TTL_MS,
    SEVERITY as _SEVERITY,
    _clamp,
    _clamp_int,
)
from .checker import check, parse_headers, split_host_port
from .storage import now_ms


class AppApiMixin:

    # ---------- 数据目录迁移 / 应用重启 ----------

    def get_data_dir(self, match, query, body):
        from .storage import read_data_dir_marker
        return 200, {
            "data_dir": os.path.dirname(self.storage.path),
            "custom": read_data_dir_marker() or "",
            "can_restart": self.restart_callback is not None,
        }

    def move_data_dir(self, match, query, body):
        """把当前数据完整迁移到新文件夹（在线备份，不中断监控）。"""
        from .storage import write_data_dir_marker
        target = str(body.get("target") or "").strip().strip('"')
        if not target:
            raise ApiError(400, "请选择新的数据文件夹")
        target = os.path.abspath(target)
        src_dir = os.path.dirname(self.storage.path)
        if target == src_dir:
            raise ApiError(400, "新目录与当前目录相同")
        if src_dir.startswith(target):
            raise ApiError(400, "新目录不能是当前数据目录的上级目录")
        try:
            os.makedirs(target, exist_ok=True)
        except OSError as e:
            raise ApiError(400, f"无法创建目标文件夹：{e}")

        dst_db = os.path.join(target, "vigil.db")
        if os.path.exists(dst_db):
            raise ApiError(400, "目标文件夹里已有 vigil.db，请换一个空文件夹")
        try:
            self.storage.backup_to(dst_db)
        except Exception as e:
            try:
                os.remove(dst_db)
            except OSError:
                pass
            raise ApiError(500, f"迁移失败：{e}")

        # 校验新库可读且数据完整
        try:
            check = sqlite3.connect(dst_db)
            n = check.execute("SELECT COUNT(*) FROM monitors").fetchone()[0]
            check.close()
        except Exception as e:
            raise ApiError(500, f"迁移校验失败：{e}")

        # 附件类子目录跟着搬：剪贴板图片 / 头像 / 笔记附件 / 周备份。
        # 老逻辑只迁 DB，剪贴板历史图片会失联；笔记附件落地后这坑更碰不得。
        import shutil
        copied = {}
        for sub in ("clipboard", "avatars", "notes", "backups"):
            src_sub = os.path.join(src_dir, sub)
            if not os.path.isdir(src_sub):
                continue
            try:
                shutil.copytree(src_sub, os.path.join(target, sub), dirs_exist_ok=True)
                copied[sub] = sum(len(files) for _, _, files in
                                  os.walk(os.path.join(target, sub)))
            except (OSError, shutil.Error) as e:
                raise ApiError(500, f"迁移 {sub}/ 文件失败：{e}")

        write_data_dir_marker(target)
        return 200, {"ok": True, "target": target, "monitors": n,
                     "copied": copied,
                     "old_dir": src_dir, "can_restart": self.restart_callback is not None}

    def restart_app(self, match, query, body):
        if not self.restart_callback:
            raise ApiError(400, "当前运行方式不支持自动重启，请手动重启服务")
        threading.Timer(0.6, self.restart_callback).start()
        return 200, {"ok": True}

    # ---------- 应用自更新 ----------

    def update_check(self, match, query, body):
        from . import updater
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
        from . import updater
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
        from . import updater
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
