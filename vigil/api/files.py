"""文件管理 API：浏览 / 预览读取 / 基础操作 / 打开定位。

方法定义在 Mixin 上，由 vigil.api.Api 继承；业务在 tools/file_manager.py。

写操作组合三层闸门：结构拒写区（file_manager.refuse_reason）→ 凭据区
（auto_graph.path_is_sensitive，只拦写不拦读）→ 日迹数据目录根；读操作要求
路径已放行（本会话浏览过的目录 / 用户选过的文件 / 数据目录，注册逻辑见
web_streams）。流式读取（/api/files/raw、/api/files/pdf-page）在 web_streams.py
按既有媒体流模式单独接线。
"""
from __future__ import annotations

import logging
import os
import threading
import time

from .common import ApiError

log = logging.getLogger("vigil.api.files")

MAX_MUTATE_ITEMS = 500      # 单次复制/移动/删除的条目上限（长任务走同步逐项执行）

# 索引任务状态（单飞）：全进程同时只跑一个扫描；status / stop / 僵尸判定都读它
_index_state = {"running": False, "stop": False, "phase": "", "scanned": 0,
                "current": "", "error": ""}
_index_thread = {"t": None}
_index_lock = threading.Lock()

# 查重任务状态（单飞）：结果直接挂在 state 上供前端轮询取回
_dupes_state = {"running": False, "stop": False, "phase": "", "scanned": 0,
                "hashed": 0, "current": "", "error": "", "groups": [],
                "group_total": 0, "wasted": 0, "dir": "", "min_size": 0}
_dupes_thread = {"t": None}
_dupes_lock = threading.Lock()


class FilesApiMixin:

    @staticmethod
    def _fm():
        from ..tools import file_manager
        return file_manager

    def _clean_or_error(self, raw) -> str:
        fm = self._fm()
        try:
            return fm.clean_path(raw)
        except fm.FileManagerError as e:
            raise ApiError(e.status, e.message) from e

    def _clean_list(self, body) -> list:
        paths = (body or {}).get("paths")
        if not isinstance(paths, list) or not paths:
            raise ApiError(400, "没有需要处理的路径")
        if len(paths) > MAX_MUTATE_ITEMS:
            raise ApiError(400, f"一次最多处理 {MAX_MUTATE_ITEMS} 项")
        return [self._clean_or_error(p) for p in paths]

    def _is_data_dir_root(self, full: str) -> bool:
        fm = self._fm()
        data_dir = os.path.dirname(os.path.abspath(self.storage.path))
        # 两侧都过短名展开（refuse_reason 同口径）：否则 C:\PROGRA~1 这类 8.3
        # 短名指到数据目录根时，字面比较会漏拦
        left = fm.expand_long_path(full)
        right = fm.expand_long_path(data_dir)
        return bool(data_dir) and os.path.normcase(left) == os.path.normcase(right)

    def _reject_write(self, full: str):
        """写闸：结构拒写区 → 凭据区 → 数据目录根。命中直接 403。"""
        from ..auto_graph import path_is_sensitive
        fm = self._fm()
        reason = fm.refuse_reason(full)
        if reason:
            raise ApiError(403, reason)
        if path_is_sensitive(full):
            name = os.path.basename(full.rstrip("\\/"))
            raise ApiError(403, f"「{name}」在凭据区，已阻止写操作")
        if self._is_data_dir_root(full):
            raise ApiError(403, "日迹数据目录不允许直接改动")
        return None

    def _reject_read(self, full: str):
        """读闸：仅放行「本会话浏览过的目录 / 用户选过的文件 / 数据目录」下的路径，
        挡的是跨站探测（恶意页面拿不到用户没在应用里看过的路径）。"""
        from ..web_streams import FileStreamsMixin
        data_dir = os.path.dirname(os.path.abspath(self.storage.path))
        if not FileStreamsMixin.files_read_allowed(full, data_dir):
            raise ApiError(403, "路径未放行：请先在文件页浏览该文件所在目录")
        return None

    def _index_touch(self, note: str, added=(), removed=()):
        """让索引立即跟上文件操作（尽力而为：失败只写日志，下一轮扫描兜底收敛）。"""
        if not added and not removed:
            return
        try:
            from .. import file_index
            from ..settings_contract import files_settings
            if removed:
                file_index.drop_paths(self.storage, removed)
            if added:
                cfg = files_settings(self.storage)
                # 与 scan 同一份内容口径（按根 + 预算；此前 reindex 无条件读正文）
                file_index.reindex_paths(
                    self.storage, cfg["roots"], added,
                    content_roots=cfg["content_roots"],
                    content_budget_mb=cfg["content_budget_mb"])
        except Exception:
            log.warning("索引热更新失败（%s），下一轮扫描会自动收敛", note, exc_info=True)

    # ---------- 浏览 ----------

    def files_list(self, match, query, body):
        """空 path 返回驱动器 + 快捷目录（首屏）；否则列目录并登记读放行。"""
        from ..web_streams import FileStreamsMixin
        fm = self._fm()
        raw = str((query.get("path") or [""])[0]).strip()
        if not raw:
            return 200, {"path": "", "parent": None, "entries": [], "truncated": 0,
                         "drives": fm.list_drives(), "quick": fm.quick_roots()}
        try:
            data = fm.list_dir(raw)
        except fm.FileManagerError as e:
            raise ApiError(e.status, e.message) from e
        FileStreamsMixin.allow_fm_dir(data["path"])
        return 200, data

    # ---------- 预览读取 ----------

    def files_info(self, match, query, body):
        fm = self._fm()
        full = self._clean_or_error((query.get("path") or [""])[0])
        self._reject_read(full)
        try:
            return 200, fm.path_info(full)
        except fm.FileManagerError as e:
            raise ApiError(e.status, e.message) from e

    def files_text(self, match, query, body):
        """文本类预览：txt/md/代码直接读，docx/xlsx/pptx 走 OOXML 提取。"""
        fm = self._fm()
        full = self._clean_or_error((query.get("path") or [""])[0])
        self._reject_read(full)
        try:
            return 200, fm.read_text_preview(full)
        except fm.FileManagerError as e:
            raise ApiError(e.status, e.message) from e

    def files_xlsx(self, match, query, body):
        """xlsx 网格预览（工作表 / 行号 / 单元格；行列表数与大小闸在业务层）。"""
        fm = self._fm()
        full = self._clean_or_error((query.get("path") or [""])[0])
        self._reject_read(full)
        try:
            return 200, fm.read_xlsx_preview(full)
        except fm.FileManagerError as e:
            raise ApiError(e.status, e.message) from e

    def files_table(self, match, query, body):
        """CSV/TSV 网格预览（分隔符嗅探、行列上限与大小闸都在业务层）。"""
        fm = self._fm()
        full = self._clean_or_error((query.get("path") or [""])[0])
        self._reject_read(full)
        try:
            return 200, fm.read_table_preview(full)
        except fm.FileManagerError as e:
            raise ApiError(e.status, e.message) from e

    def files_archive(self, match, query, body):
        """压缩包清单：zip / tar 系 / gz / bz2 / xz / 7z（只读元数据）。"""
        fm = self._fm()
        full = self._clean_or_error((query.get("path") or [""])[0])
        self._reject_read(full)
        try:
            return 200, fm.list_archive(full)
        except fm.FileManagerError as e:
            raise ApiError(e.status, e.message) from e

    def files_zip(self, match, query, body):
        """旧接口兼容：统一转发到 archive（旧前端/旧链接仍可用）。"""
        return self.files_archive(match, query, body)

    # ---------- 写操作 ----------

    def files_mkdir(self, match, query, body):
        fm = self._fm()
        name = str((body or {}).get("name") or "")
        base = self._clean_or_error((body or {}).get("dir"))
        try:
            fm.validate_name(name)
        except fm.FileManagerError as e:
            raise ApiError(e.status, e.message) from e
        self._reject_write(os.path.join(base, name))
        try:
            out = fm.mkdir(base, name)
        except fm.FileManagerError as e:
            raise ApiError(e.status, e.message) from e
        self._index_touch("新建文件夹", added=[out["path"]])
        return 200, out

    def files_rename(self, match, query, body):
        fm = self._fm()
        src = self._clean_or_error((body or {}).get("path"))
        self._reject_write(src)
        try:
            out = fm.rename(src, str((body or {}).get("name") or ""))
        except fm.FileManagerError as e:
            raise ApiError(e.status, e.message) from e
        self._index_touch("重命名", added=[out["path"]],
                          removed=[src] if out.get("renamed") else [])
        return 200, out

    # ---------- 批量重命名（预览 → 应用，两端口径一致） ----------

    def files_rename_plan(self, match, query, body):
        """批量重命名预览：规则 → 旧名/新名对照（不落盘，供确认）。"""
        fm = self._fm()
        body = body or {}
        paths = self._clean_list(body)
        rule = body.get("rule") if isinstance(body.get("rule"), dict) else {}
        entries = []
        for full in paths:
            try:
                st = os.stat(full)
            except OSError:
                raise ApiError(404, f"路径不存在：{full}") from None
            entries.append({"path": full, "name": os.path.basename(full),
                            "mtime": int(st.st_mtime * 1000)})
        try:
            return 200, fm.plan_renames(entries, rule)
        except fm.FileManagerError as e:
            raise ApiError(e.status, e.message) from e

    def files_rename_apply(self, match, query, body):
        """应用重命名计划：先全量预检写闸、再逐项改名（两阶段，与 files_move /
        files_delete 同口径）。预检必须整批先行——否则混进一个拒写路径会
        「前面的项已改名才 403」，批量改名留半截（2026-10 缺陷）。"""
        fm = self._fm()
        items = (body or {}).get("items")
        if not isinstance(items, list) or not items:
            raise ApiError(400, "没有要应用的重命名")
        if len(items) > MAX_MUTATE_ITEMS:
            raise ApiError(400, f"一次最多处理 {MAX_MUTATE_ITEMS} 项")
        plan = []
        for item in items:
            src = self._clean_or_error((item or {}).get("path"))
            plan.append((src, str((item or {}).get("name") or "")))
        for src, _name in plan:
            self._reject_write(src)    # 预检全过才动手；任一不过整单不动
        results, touched = [], []
        for src, name in plan:
            try:
                out = fm.rename(src, name)
                results.append({"src": src, "ok": True, "name": out["name"],
                                "path": out["path"], "renamed": out["renamed"]})
                if out["renamed"]:
                    touched.append((src, out["path"]))
            except fm.FileManagerError as e:
                results.append({"src": src, "ok": False, "error": e.message})
        if touched:
            self._index_touch("批量重命名", added=[dst for _, dst in touched],
                              removed=[src for src, _ in touched])
        failed = [r for r in results if not r["ok"]]
        return 200, {"results": results, "failed": failed,
                     "renamed": len([r for r in results if r.get("renamed")])}

    def files_rename_ai(self, match, query, body):
        """AI 批量起名：文件名（文本类附内容摘录）交给模型，回建议名映射。

        只回建议、不改磁盘——前端把它并进预览（mode=ai），用户确认后走
        rename_plan/rename_apply。场景配置在「设置 → AI 设置 → 文件命名」。
        """
        fm = self._fm()
        paths = self._clean_list(body)
        if len(paths) > 50:
            raise ApiError(400, "AI 起名一次最多 50 个文件（分批更稳）")
        from .. import reports
        from ..settings_contract import llm_config
        cfg = llm_config(self.storage, "files")
        if not (cfg and cfg.get("api_key")):
            raise ApiError(400, "还没有可用的 AI 连接：到「设置 → AI 设置」配好连接再试")
        lines = []
        for i, full in enumerate(paths):
            name = os.path.basename(full)
            hint = ""
            if fm.kind_of(name) in ("text", "markdown", "table"):
                try:
                    data = fm.read_text_preview(full)
                    excerpt = " ".join(str(data.get("text") or "")[:200].split())
                    hint = f"（内容开头：{excerpt}）" if excerpt else ""
                except fm.FileManagerError:
                    hint = ""   # 提取失败只少一段上下文，不挡起名
            lines.append(f"{i + 1}. {name}{hint}")
        prompt = ("给下面每个文件起一个更清晰的名字：主题_关键信息，可含中文，"
                  "不含扩展名与编号，每个不超过 40 字。\n"
                  '只输出 JSON：{"names": [{"i": 序号, "name": "新名"}]}\n\n'
                  + "\n".join(lines))
        messages = [{"role": "system", "content": "你是文件命名助手，只输出严格 JSON。"},
                    {"role": "user", "content": prompt}]
        text, err = reports.llm_call(messages, cfg, json_mode=True)
        if err or not text:
            raise ApiError(400, f"AI 起名失败：{err or '空回复'}")
        try:
            from ..novels import parse_json_block   # JSON 抠取唯一实现（reports 没有它，
            parsed = parse_json_block(text)         # 旧引用 AttributeError 被吞成「回包不是 JSON」）
        except Exception:
            log.warning("AI 起名回包不是 JSON：%s", str(text)[:200])
            parsed = None
        names = {}
        for item in (parsed or {}).get("names") or []:
            try:
                idx = int(item.get("i")) - 1
            except (TypeError, ValueError, AttributeError):
                continue
            if 0 <= idx < len(paths):
                nm = str(item.get("name") or "").strip()
                if nm:
                    names[paths[idx]] = nm
        if not names:
            raise ApiError(400, "AI 没有给出可用的名称，请重试或调整连接")
        return 200, {"ok": True, "names": names}

    def files_copy(self, match, query, body):
        """复制不删除原件：目标目录过写闸，来源不设写闸（只读）。"""
        fm = self._fm()
        paths = self._clean_list(body)
        dst = self._clean_or_error((body or {}).get("dst"))
        self._reject_write(dst)
        out = fm.copy_items(paths, dst)
        self._index_touch("复制",
                          added=[r["dest"] for r in out["results"] if r.get("ok")])
        return 200, out

    def files_move(self, match, query, body):
        fm = self._fm()
        paths = self._clean_list(body)
        dst = self._clean_or_error((body or {}).get("dst"))
        self._reject_write(dst)
        for full in paths:
            self._reject_write(full)    # 移动 = 删除原件，源也要过闸
        out = fm.move_items(paths, dst)
        done = [r for r in out["results"] if r.get("ok")]
        self._index_touch("移动", added=[r["dest"] for r in done],
                          removed=[r["src"] for r in done])
        return 200, out

    def files_delete(self, match, query, body):
        """删除（默认回收站）。blocked 非空表示整单未删，需前端确认后再带
        permanent=true 重发（只对 blocked 的那部分）。"""
        fm = self._fm()
        paths = self._clean_list(body)
        for full in paths:
            self._reject_write(full)
        try:
            out = fm.delete_items(paths, permanent=bool((body or {}).get("permanent")))
        except fm.FileManagerError as e:
            raise ApiError(e.status, e.message) from e
        self._index_touch("删除", removed=out.get("deleted") or [])
        return 200, out

    # ---------- 系统剪贴板（Ctrl+C/X/V 的服务端半程） ----------

    def files_clipboard_set(self, match, query, body):
        """把文件写进系统剪贴板（CF_HDROP + 复制/移动语义），或 op=clear 清空。

        写剪贴板不动磁盘、不设写闸；路径只做归一化（允许复制后文件被删——
        资源管理器自己也是这个口径）。"""
        fm = self._fm()
        body = body or {}
        op = str(body.get("op") or "copy")
        try:
            if op == "clear":
                return 200, fm.clear_file_clipboard()
            paths = self._clean_list(body)
            return 200, fm.set_file_clipboard(paths, move=(op == "cut"))
        except fm.FileManagerError as e:
            raise ApiError(e.status, e.message) from e

    def files_clipboard_get(self, match, query, body):
        """读系统剪贴板里的文件列表（资源管理器里复制来的也能粘进日迹）。"""
        fm = self._fm()
        try:
            return 200, fm.get_file_clipboard()
        except fm.FileManagerError as e:
            raise ApiError(e.status, e.message) from e

    # ---------- 打开 / 定位 ----------

    def files_open(self, match, query, body):
        fm = self._fm()
        full = self._clean_or_error((body or {}).get("path"))
        self._reject_read(full)
        try:
            fm.open_default(full)
        except fm.FileManagerError as e:
            raise ApiError(e.status, e.message) from e
        try:
            self.storage.file_usage_touch(full)   # 「最近打开」+ 排序加权的数据来源
        except Exception:
            log.warning("文件使用记录写入失败（不影响打开）：%s", full, exc_info=True)
        return 200, {"ok": True}

    def files_reveal(self, match, query, body):
        """在资源管理器中选中该路径。复用 record_tools 的唯一实现（api 层可跨域引用）。"""
        from .. import record_tools
        full = self._clean_or_error((body or {}).get("path"))
        self._reject_read(full)
        if not record_tools.reveal_in_explorer(full):
            raise ApiError(400, "无法在资源管理器中定位该路径（文件不存在或系统不支持）")
        return 200, {"ok": True}

    def _allow_index_roots(self, cfg=None):
        """索引根 = 用户明确授权的搜索范围：登记进会话读放行。

        搜索出的文件按定义都在索引根下——不登记的话，从搜索结果（尤其是搜索
        小窗）打开/定位/预览都会被读闸 403（真实反馈：小窗点结果弹「路径未放行」）。
        """
        from ..web_streams import FileStreamsMixin
        if cfg is None:
            from ..settings_contract import files_settings
            cfg = files_settings(self.storage)
        for root in cfg.get("roots") or []:
            FileStreamsMixin.allow_fm_dir(root)

    # ---------- 索引搜索 ----------

    def files_search(self, match, query, body):
        """索引搜索。语法：ext:pdf,doc size:>10M mtime:>2026-01-01 path:报告；
        裸词按名称（含拼音首字母，如 xmbg）匹配，多词 AND。
        结果带 `match`（name/pinyin/content）供前端标注「拼音命中」小徽章。"""
        from .. import file_index
        fm = self._fm()
        self._allow_index_roots()
        q = str((query.get("q") or [""])[0] or "").strip()
        if not q:
            return 200, {"ok": True, "results": [], "parsed": None, "total": 0}
        try:
            limit = max(1, min(500, int((query.get("limit") or ["200"])[0])))
        except ValueError:
            limit = 200
        out = file_index.search(self.storage, q, limit)
        parsed = out["parsed"]
        results = []
        for row in out["results"]:
            item = {"path": row["path"], "name": row["name"], "dir": row["dir"],
                    "ext": row["ext"], "size": row["size"], "mtime": row["mtime"],
                    "is_dir": bool(row["is_dir"]),
                    "kind": "dir" if row["is_dir"] else fm.kind_of(row["name"]),
                    "match": self._match_kind(row, parsed)}
            results.append(item)
        return 200, {"ok": True, "results": results, "parsed": parsed,
                     "total": out["total"]}

    @staticmethod
    def _match_kind(row, parsed) -> str:
        """这条结果靠什么命中：name（名称子串）/ pinyin（拼音列）/ content（正文）。
        名称优先；名称全词命中之外再看拼音列——搜索小窗靠它显示「拼」徽章，
        否则用户输入 jdbg 看到「季度报告」会反应不过来。"""
        tokens = [str(t).lower() for t in (parsed or {}).get("tokens") or []]
        has_content = bool((parsed or {}).get("content_tokens"))
        if not tokens:
            return "content" if has_content else ""
        name = str(row.get("name") or "").lower()
        if all(token in name for token in tokens):
            return "name"
        pinyin_pool = (str(row.get("py_init") or "") + "\n"
                       + str(row.get("py_full") or "")).lower()
        if pinyin_pool.strip("\n") and all(t in pinyin_pool for t in tokens):
            return "pinyin"
        return "content" if has_content else "name"

    def files_recent(self, match, query, body):
        """最近打开（搜索小窗空态用）：file_usage 里还在磁盘上的近期条目。"""
        fm = self._fm()
        results = []
        for row in self.storage.file_usage_top(12):
            path = row.get("path") or ""
            if not path or not os.path.isfile(path):
                continue
            name = os.path.basename(path)
            results.append({
                "path": path, "name": name, "dir": os.path.dirname(path),
                "ext": os.path.splitext(name)[1].lower(),
                "kind": fm.kind_of(name),
                "used_at": row.get("used_at") or 0, "hits": row.get("hits") or 0,
            })
        return 200, {"ok": True, "results": results}

    def files_index_status(self, match, query, body):
        from .. import file_index
        from ..settings_contract import files_settings
        cfg = files_settings(self.storage)
        self._allow_index_roots(cfg)   # 搜索小窗挂载时就会调 status：这里登记根，点开结果不 403
        with _index_lock:
            state = dict(_index_state)
            thread = _index_thread["t"]
        if state["running"] and (thread is None or not thread.is_alive()):
            # 线程没了却标着运行中：按收尾处理（僵尸判定口径同 novels 的 job）
            with _index_lock:
                _index_state.update(running=False, phase=state.get("phase") or "done")
            state["running"] = False
        meta = self.storage.get_setting("files_index_meta", {}) or {}
        return 200, {
            "ok": True,
            "running": bool(state["running"]),
            # 已收到停止请求、扫描线程还没退：前端据此显示「正在停止」而不是继续报进度
            "stopping": bool(state.get("stop")) and bool(state["running"]),
            "phase": state.get("phase", ""),
            "scanned": state.get("scanned", 0),
            "current": state.get("current", ""),
            "error": state.get("error", ""),
            "roots": cfg["roots"],
            "auto_interval_min": cfg["auto_interval_min"],
            "custom_excludes": cfg["custom_excludes"],
            "content_roots": cfg["content_roots"],
            "content_budget_mb": cfg["content_budget_mb"],
            "count": self.storage.file_index_count(),
            "db_size": self.storage.file_index_db_size(),
            "content_used_bytes": self.storage.file_index_content_bytes(),
            "content_capped": bool(
                (meta.get("last_stats") or {}).get("content_capped")),
            # 上次扫描是「停止」中断收尾的：陈旧行没清，用户要能看见（不许静默）
            "last_scan_aborted": bool(
                (meta.get("last_stats") or {}).get("aborted")),
            # schema 升级把 meta 置成的标记：横幅据此提示「需重建」（重建完成
            # 时 meta 被扫描收尾整字典覆盖，标记自然清除）
            "needs_rebuild": bool(meta.get("schema_upgraded")),
            "last_at": int(meta.get("last_at") or 0),
            "last_stats": meta.get("last_stats") or {},
            "last_error": str(meta.get("last_error") or ""),
            "last_error_count": int(meta.get("last_error_count") or 0),
            "pinyin": file_index.pinyin_available(),
        }

    def files_index_start(self, match, query, body):
        """开始索引（单飞）。roots 传了就校验并落库，没传用设置里的；
        rebuild=true 先清库再全量（换根/口径变化后用）。"""
        from .. import file_index
        from ..settings_contract import files_settings
        body = body or {}
        raw_roots = body.get("roots")
        if isinstance(raw_roots, list) and raw_roots:
            roots = self._clean_roots(raw_roots)
            if not roots:
                raise ApiError(400, "没有有效的目录（请选择存在的文件夹）")
            cfg = files_settings(self.storage)
            cfg["roots"] = roots
            self.storage.set_setting("files", cfg)
        else:
            roots = files_settings(self.storage)["roots"]
        if not roots:
            raise ApiError(400, "请先选择要建立索引的目录")
        cfg = files_settings(self.storage)
        self._allow_index_roots(cfg)
        if not file_index.try_begin_scan():
            raise ApiError(409, "索引正在运行中，请等它跑完")
        try:
            with _index_lock:
                _index_state.update(running=True, stop=False, phase="scan",
                                    scanned=0, current="", error="")
                # 线程句柄先占位再启动：status 的存活判定要能立刻拿到它
                _index_thread["t"] = threading.Thread(
                    target=self._index_work,
                    args=(roots, cfg.get("custom_excludes") or [],
                          bool(body.get("rebuild")),
                          cfg["content_roots"], cfg["content_budget_mb"]),
                    daemon=True, name="file-index")
                thread = _index_thread["t"]
            thread.start()
        except Exception:
            file_index.end_scan()
            with _index_lock:
                _index_state.update(running=False, phase="error")
            raise
        return 200, {"ok": True, "roots": roots}

    def _index_work(self, roots, excludes, rebuild, content_roots, content_budget_mb):
        from .. import file_index
        try:
            if rebuild:
                self.storage.file_index_clear()

            def on_progress(scanned, current):
                with _index_lock:
                    _index_state.update(scanned=scanned, current=current)

            stats = file_index.scan(self.storage, roots, excludes,
                                    on_progress=on_progress,
                                    should_stop=lambda: _index_state.get("stop"),
                                    content_roots=content_roots,
                                    content_budget_mb=content_budget_mb)
            self.storage.set_setting("files_index_meta", {
                "last_at": int(time.time() * 1000),
                # aborted=中途停止：陈旧行没清，弹窗要能看见「本次为中断」
                "last_stats": {k: stats[k] for k in
                               ("scanned", "updated", "removed", "content_capped",
                                "aborted")},
                "last_error": stats["errors"][0] if stats["errors"] else "",
                "last_error_count": len(stats["errors"]),
            })
            if stats["errors"]:
                log.warning("文件索引完成但 %d 条目录读取失败（首条：%s）",
                            len(stats["errors"]), stats["errors"][0])
            elif not stats["stopped"] and stats["scanned"] == 0:
                log.warning("文件索引完成但一个文件都没扫到（目录是否为空？）：%s", roots)
            with _index_lock:
                _index_state.update(running=False,
                                    phase="stopped" if stats["stopped"] else "done",
                                    current="")
        except Exception as e:
            log.exception("文件索引任务失败")
            with _index_lock:
                _index_state.update(running=False, phase="error", error=str(e))
        finally:
            file_index.end_scan()

    def files_index_stop(self, match, query, body):
        with _index_lock:
            _index_state["stop"] = True
        return 200, {"ok": True}

    def files_index_clear(self, match, query, body):
        """删除整个索引并压缩索引库回收磁盘（后台 job，进度走 status 的
        phase=clearing）。扫描/删除互斥（同一把单飞锁）；清除后 meta 归零，
        界面回到「未建立」态，可随时重新建立。"""
        from .. import file_index
        if not file_index.try_begin_scan():
            raise ApiError(409, "索引正在运行中，请先停止扫描再删除索引")
        try:
            with _index_lock:
                _index_state.update(running=True, stop=False, phase="clearing",
                                    scanned=0, current="", error="")
                _index_thread["t"] = threading.Thread(
                    target=self._index_clear_work,
                    daemon=True, name="file-index-clear")
                thread = _index_thread["t"]
            thread.start()
        except Exception:
            file_index.end_scan()
            with _index_lock:
                _index_state.update(running=False, phase="error")
            raise
        return 200, {"ok": True}

    def _index_clear_work(self):
        from .. import file_index
        try:
            size0 = self.storage.file_index_db_size()
            self.storage.file_index_clear()
            self.storage.file_index_vacuum()
            size1 = self.storage.file_index_db_size()
            self.storage.set_setting("files_index_meta", {
                "last_at": 0, "last_stats": {},
                "last_error": "", "last_error_count": 0})
            log.info("文件索引已删除并压缩：%.1f MB → %.1f MB",
                     size0 / 1048576, size1 / 1048576)
            with _index_lock:
                _index_state.update(running=False, phase="done", current="")
        except Exception as e:
            log.exception("删除文件索引失败")
            with _index_lock:
                _index_state.update(running=False, phase="error", error=str(e))
        finally:
            file_index.end_scan()

    def files_index_cfg(self, match, query, body):
        """索引设置的独立保存口（文件页内联配置用；设置页走整包 payload 同样生效）。"""
        from ..settings_contract import files_view
        body = body or {}
        cur = files_view(self.storage.get_setting("files", {}))
        if "roots" in body:
            cur["roots"] = self._clean_roots(body.get("roots") or [])
        if "auto_interval_min" in body:
            cur["auto_interval_min"] = body["auto_interval_min"]
        if "custom_excludes" in body:
            cur["custom_excludes"] = body["custom_excludes"]
        if "content_roots" in body:
            cur["content_roots"] = body.get("content_roots") or []
        if "content_budget_mb" in body:
            cur["content_budget_mb"] = body.get("content_budget_mb")
        if "index_content" in body:
            # 旧字段兼容：老 payload 的全局开关映射成「全部根开/全关」
            cur["content_roots"] = list(cur["roots"]) if body["index_content"] else []
        new = files_view(cur)
        self.storage.set_setting("files", new)
        self._allow_index_roots(new)
        return 200, {"ok": True, "roots": new["roots"],
                     "auto_interval_min": new["auto_interval_min"],
                     "custom_excludes": new["custom_excludes"],
                     "content_roots": new["content_roots"],
                     "content_budget_mb": new["content_budget_mb"]}

    def _clean_roots(self, roots) -> list:
        """校验索引根：必须存在目录、去重（normcase）、条目数与 file_index 对齐。"""
        from .. import file_index
        cleaned, seen = [], set()
        for raw in (roots or [])[:64]:
            text = str(raw or "").strip().strip('"')
            if not text:
                continue
            path = os.path.abspath(os.path.expanduser(text))
            if not os.path.isdir(path):
                raise ApiError(400, f"目录不存在：{path}")
            key = os.path.normcase(path.rstrip("\\/"))
            if key in seen:
                continue
            seen.add(key)
            cleaned.append(path)
        return cleaned[:file_index.MAX_ROOTS]

    # ---------- 分析：重复文件 / 大文件 / 目录占用 ----------

    def files_dupes_start(self, match, query, body):
        """重复文件扫描（单飞）：dir 必传；min_kb 默认 16（KB）。"""
        from .. import file_index
        from ..settings_contract import files_settings
        fm = self._fm()
        body = body or {}
        directory = self._clean_or_error(body.get("dir"))
        try:
            fm.resolve_dir(directory)
        except fm.FileManagerError as e:
            raise ApiError(e.status, e.message) from e
        try:
            min_size = max(1024, min(100 * 1024 * 1024,
                                     int(body.get("min_kb") or 16) * 1024))
        except (TypeError, ValueError):
            min_size = fm.DUPE_MIN_SIZE
        with _dupes_lock:
            if _dupes_state["running"]:
                raise ApiError(409, "查重正在运行中，等它跑完或先停止")
            cfg = files_settings(self.storage)
            excludes = set(file_index.DEFAULT_EXCLUDES) | set(cfg["custom_excludes"])
            _dupes_state.update(running=True, stop=False, phase="scan", scanned=0,
                                hashed=0, current="", error="", groups=[],
                                group_total=0, wasted=0, dir=directory,
                                min_size=min_size)
            _dupes_thread["t"] = threading.Thread(
                target=self._dupes_work, args=(directory, excludes, min_size),
                daemon=True, name="file-dupes")
            thread = _dupes_thread["t"]
        thread.start()
        return 200, {"ok": True}

    def _dupes_work(self, directory, excludes, min_size):
        fm = self._fm()
        try:
            def on_progress(scanned, current):
                with _dupes_lock:
                    _dupes_state.update(scanned=scanned, current=current)

            out = fm.scan_duplicates(directory, excludes=excludes, min_size=min_size,
                                     on_progress=on_progress,
                                     should_stop=lambda: _dupes_state.get("stop"))
            err = ""
            if out["errors"]:
                err = f"{len(out['errors'])} 个目录读取失败（示例：{out['errors'][0]}）"
            with _dupes_lock:
                _dupes_state.update(running=False,
                                    phase="stopped" if out["stopped"] else "done",
                                    groups=out["groups"],
                                    group_total=out["group_total"],
                                    wasted=out["wasted"], scanned=out["scanned"],
                                    hashed=out["hashed"], current="", error=err)
        except Exception as e:
            log.exception("查重任务失败")
            with _dupes_lock:
                _dupes_state.update(running=False, phase="error", error=str(e))

    def files_dupes_status(self, match, query, body):
        with _dupes_lock:
            state = dict(_dupes_state)
            thread = _dupes_thread["t"]
        if state["running"] and (thread is None or not thread.is_alive()):
            with _dupes_lock:
                _dupes_state.update(running=False, phase="done")
            state["running"] = False
        # 已收到停止请求、线程还没退：前端据此把按钮切成「停止中」
        state["stopping"] = bool(state.get("stop")) and bool(state["running"])
        return 200, {"ok": True, **state}

    def files_dupes_stop(self, match, query, body):
        with _dupes_lock:
            _dupes_state["stop"] = True
        return 200, {"ok": True}

    def files_large(self, match, query, body):
        """大文件榜（索引驱动；未建索引时 rows 为空，前端引导先建立）。"""
        fm = self._fm()
        try:
            limit = max(1, min(300, int((query.get("limit") or ["100"])[0])))
        except ValueError:
            limit = 100
        rows = self.storage.file_index_top_files(limit)
        results = [{**row, "kind": fm.kind_of(row["name"])} for row in rows]
        return 200, {"ok": True, "results": results,
                     "count": self.storage.file_index_count()}

    def files_dirsize(self, match, query, body):
        """目录占用一级汇总（含直接子文件与递归并入的子目录大小）。"""
        from .. import file_index
        directory = self._clean_or_error((body or {}).get("dir"))
        rows = self.storage.file_index_subtree_rows(directory)
        breakdown = file_index.dir_size_breakdown(rows, directory)
        return 200, {"ok": True, "dir": directory, **breakdown,
                     "indexed": self.storage.file_index_count()}

    # ---------- Quick Look 全局文件预览 ----------

    def peek_current(self, match, query, body):
        """预览页取当前目标（桌面壳按 Space 时写入 vigil.peek.CURRENT）。

        载荷用 file_manager.path_info 的形状——预览页直接复用文件页的
        FmPreview 全格式渲染（docx/pptx 前端库、xlsx 网格、PDF 按页、
        压缩包清单），与文件管理页同一套能力，不再各自维护一份。
        顺手把这一个文件登记进会话白名单（allow_user_path 进
        files_read_allowed 口径）：FmPreview 的 /api/files/read、
        /api/files/xlsx、/api/files/pdf-page、/api/files/raw 全部由此放行。
        只登记该文件本身，不登记父目录（一次空格不该交出整个目录的读权限）。"""
        from urllib.parse import quote

        from .. import peek as peek_mod
        from ..tools import file_manager as fm
        from ..web_streams import FileStreamsMixin
        path = peek_mod.CURRENT.get("path") or ""
        if not path or not os.path.isfile(path):
            return 200, {"ok": False, "reason": "no-target"}
        full = os.path.abspath(path)
        FileStreamsMixin.allow_user_path(full)
        info = fm.path_info(full)
        info["ok"] = True
        paths = peek_mod.file_sequence()
        info["position"] = paths.index(full) + 1 if full in paths else 1
        info["total"] = len(paths) if len(paths) > 1 else 0
        # FmPreview 的媒体窗格按 ext 判断走 <video>/<audio>，URL 统一给
        # /api/files/raw（已放行；Range/206，视频拖进度可用）
        info["url"] = "/api/files/raw?path=" + quote(full)
        return 200, info

    def peek_step(self, match, query, body):
        """预览窗内 ←/→ 切换到同目录的下一个/上一个文件。

        同一 WebView 实例内换内容（不重建窗口）；切到哪个文件就放行哪个
        （会话白名单），权限面不因「能切换」而变大。到头返回 same=true。"""
        from urllib.parse import quote

        from .. import peek as peek_mod
        from ..tools import file_manager as fm
        from ..web_streams import FileStreamsMixin
        direction = 1 if str((query.get("dir") or ["next"])[0]) != "prev" else -1
        nxt = peek_mod.step_file(direction)
        if not nxt:
            return 200, {"ok": True, "edge": True}
        peek_mod.CURRENT.update(path=nxt, at=__import__("time").time())
        full = os.path.abspath(nxt)
        FileStreamsMixin.allow_user_path(full)
        info = fm.path_info(full)
        info["ok"] = True
        paths = peek_mod.file_sequence()
        info["position"] = paths.index(full) + 1 if full in paths else 0
        info["total"] = len(paths) if len(paths) > 1 else 0
        info["url"] = "/api/files/raw?path=" + quote(full)
        return 200, info

    def peek_dismiss(self, match, query, body):
        """预览页 Esc/空格的关闭通道（HTTP）。

        走这里而不是 pywebview 桥：桥依赖 WebView 输入管线，复用窗焦点
        丢失时整个失效；fetch 是独立通道，事件只要进了页面就一定到达。
        本端点同时是探针——日志有 dismiss 而用户观感没关＝关窗动作问题；
        没出现＝键盘事件没进页面（焦点问题实锤）。"""
        from .. import peek as peek_mod
        src_tag = str((query.get("src") or ["?"])[0])
        ok = peek_mod.dismiss()
        if ok:
            log.info("peek dismiss（HTTP 通道，src=%s）", src_tag)
        return 200, {"ok": ok}

    def peek_note(self, match, query, body):
        """页面按键探针：与钩子日志对账用（事件进没进页面一目了然）。"""
        log.info("peek 页面收到按键：%s", str((query.get("k") or ["?"])[0]))
        return 200, {"ok": True}
