"""Storage 组合：生命周期（连接/迁移/备份/关闭）+ 全局设置。

各域增删改查在 storage_*.py 的 Mixin 上，这里组合继承；跨域方法调用
一律经 self 在运行期解析（与 api_*.py Mixin 同一模式）。
"""
import contextlib
import json
import logging
import os
import sqlite3
import threading

from .ai_chat import AiChatStorageMixin
from .ai_usage import AiUsageStorageMixin
from .auto import AutoStorageMixin
from .blobs import BlobStorageMixin
from .cal import CalStorageMixin
from .clipboard import ClipboardStorageMixin
from .countdowns import CountdownStorageMixin
from .files import FilesStorageMixin
from .inbox import InboxStorageMixin
from .lan import LanStorageMixin
from .launcher import LauncherStorageMixin
from .memory import MemoryStorageMixin
from .media_tasks import MediaTaskStorageMixin
from .mobile import MobileStorageMixin
from .monitor import MonitorStorageMixin
from .notes import NotesStorageMixin
from .passwords import PasswordsStorageMixin
from .project_workspace import ProjectWorkspaceStorageMixin
from .repo_eval import RepoEvalStorageMixin
from .proxy import ProxyStorageMixin
from .radar import RadarStorageMixin
from .report import ReportStorageMixin
from .stats import StatsStorageMixin
from .ssh import SshStorageMixin
from .sync import SyncStorageMixin
from .trending import TrendingStorageMixin
from .schema import FTS_SCHEMA, SCHEMA
from .todo import TodoStorageMixin

from .. import secrets
from .upload import UploadStorageMixin
from .capture import CaptureStorageMixin
from .util import fts_match, fts_seg_text, like_all, now_ms

# get_setting 读缓存的「没缓存」哨兵：要把「键不存在（缓存 None）」和
# 「还没查过」区分开，否则缺失键每次都要再打一趟数据库
_SETTING_UNSET = object()


class Storage(
    AiChatStorageMixin,
    AiUsageStorageMixin,
    CountdownStorageMixin,
    AutoStorageMixin,
    MonitorStorageMixin,
    ReportStorageMixin,
    ProjectWorkspaceStorageMixin,
    RepoEvalStorageMixin,
    ClipboardStorageMixin,
    TodoStorageMixin,
    StatsStorageMixin,
    NotesStorageMixin,
    InboxStorageMixin,
    PasswordsStorageMixin,
    BlobStorageMixin,
    SyncStorageMixin,
    UploadStorageMixin,
    CaptureStorageMixin,
    MemoryStorageMixin,
    MediaTaskStorageMixin,
    MobileStorageMixin,
    SshStorageMixin,
    CalStorageMixin,
    LauncherStorageMixin,
    TrendingStorageMixin,
    RadarStorageMixin,
    FilesStorageMixin,
    LanStorageMixin,
    ProxyStorageMixin,
):
    def __init__(self, path: str):
        self.path = os.path.abspath(path)
        self._lock = threading.RLock()
        self._txn_depth = 0   # >0 表示正处在 transaction() 块内，写操作不单独提交
        # 域写变更订阅者（供手机伴侣 SSE 等实时推送使用，严格保持单向依赖）
        self._change_listeners: list = []
        self._pending_change_domains: set = set()
        # settings 读缓存（键 -> 原始 JSON 串或 None）：必须在 _migrate 之前就绪，
        # 迁移链里就有 get_setting 调用
        self._setting_cache: dict = {}
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        # 文件索引独立库（file_index.db）：惰性创建，见 FilesStorageMixin._index_store
        self._idx = None
        self._idx_init_lock = threading.Lock()
        # fts_seg 必须先于任何触发器执行注册：触发器随库持久化，
        # 本连接一写表就会调它（缺失即 no such function）
        self._db.create_function("fts_seg", 1, fts_seg_text, deterministic=True)
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA synchronous=NORMAL")
        self._db.execute("PRAGMA busy_timeout=10000")
        self._db.execute("PRAGMA temp_store=MEMORY")
        self._db.execute("PRAGMA cache_size=-16000")
        self._db.executescript(SCHEMA)
        self._fts_ok = self._create_fts_schema()
        self._migrate()
        self._migrate_secrets()
        self._migrate_report_llm_split()
        self._db.commit()

    def _create_fts_schema(self) -> bool:
        """建 FTS5 虚拟表与同步触发器。SQLite 未编入 FTS5 模块时返回 False，
        搜索条件整体回落 LIKE（见 _search_cond），不能拖垮启动。"""
        try:
            self._db.executescript(FTS_SCHEMA)
            return True
        except sqlite3.OperationalError:
            logging.getLogger("vigil.storage").warning(
                "SQLite 不支持 FTS5，全文搜索回落 LIKE", exc_info=True)
            return False

    def _search_cond(self, kind: str, id_expr: str, q, like_cols: tuple,
                     numeric: bool = True):
        """搜索查询条件：FTS5 能表达的走 search_index 子句，否则回落 LIKE。

        kind/ref 对应 FTS_SCHEMA 里的来源标记；numeric=False 给 notes.uid 这类
        文本主键。返回 (条件, 参数)，无关键词时条件为空串。
        """
        match = fts_match(q) if self._fts_ok else None
        if match:
            ref = "CAST(ref AS INTEGER)" if numeric else "ref"
            return (f"{id_expr} IN (SELECT {ref} FROM search_index "
                    f"WHERE search_index MATCH ? AND kind = ?)", [match, kind])
        return like_all(like_cols, q)

    def _add_column(self, table: str, col: str, ddl: str):
        """给老库补列：列已存在时静默跳过，其它错误记 warning。

        以前每处都是 `except OperationalError: pass`——锁超时、磁盘满、DDL
        写错都会被当成"列已存在"吞掉，迁移静默失效且没有任何痕迹。现在只
        忽略 duplicate column，其余落日志。
        """
        try:
            self._db.execute(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}")
        except sqlite3.OperationalError as e:
            if "duplicate column" not in str(e).lower():
                logging.getLogger("vigil.storage").warning(
                    "迁移补列失败 %s.%s：%s", table, col, e)

    def _migrate_report_llm_split(self):
        """把旧版共享 report.llm 一次性复制到四类报告与开发日志。

        2026-10-22 设置页拆分：四类报告和开发日志各自拥有 AI 配置，不再互相
        覆盖。marker 放在 report.llm_split_v1，用户之后清空某一类也不会被
        下次启动重新灌回去；旧 model 字段此前对报告不生效，不复制。
        """
        from ..report_llm import REPORT_LLM_FIELDS, REPORT_LLM_KINDS
        try:
            report = self.get_setting("report", {})
            if not isinstance(report, dict) or report.get("llm_split_v1"):
                return
            legacy = report.get("llm") if isinstance(report.get("llm"), dict) else {}
            base = {k: legacy[k] for k in REPORT_LLM_FIELDS
                    if k in legacy and k != "model"}
            if not base:
                # 新库没有旧共享配置：不写 marker、不造空的 devlog.llm，
                # 以后若通过旧接口补了 report.llm 仍能正常迁移
                return
            by_kind = report.get("llm_by_kind")
            by_kind = dict(by_kind) if isinstance(by_kind, dict) else {}
            for kind in REPORT_LLM_KINDS:
                if not isinstance(by_kind.get(kind), dict):
                    by_kind[kind] = dict(base)
            # 先写 devlog，再写带 marker 的 report：任何一步失败下次启动还能重试，
            # 不会出现「report 已标记迁移、日志却没复制」的半成品
            devlog = self.get_setting("devlog", {})
            if not isinstance(devlog, dict):
                devlog = {}
            if not isinstance(devlog.get("llm"), dict):
                dev_llm = dict(base)
                dev_llm.pop("examples", None)
                devlog["llm"] = dev_llm
                if (not str(devlog.get("examples") or "").strip()
                        and base.get("examples")):
                    # 旧日志实际会吃到报告 few-shot；迁移到日志自己的样例，
                    # 避免拆分后突然没有参考样例
                    devlog["examples"] = str(base["examples"])[:8000]
                self.set_setting("devlog", devlog)
            report["llm_by_kind"] = by_kind
            report["llm_split_v1"] = True
            self.set_setting("report", report)
            logging.getLogger("vigil.storage").info(
                "报告 AI 配置已拆分：四类周期报告与开发日志各自独立")
        except Exception:
            logging.getLogger("vigil.storage").exception(
                "报告 AI 配置拆分迁移失败（保留旧配置继续运行）")

    def _migrate(self):
        """轻量迁移：给老库补新列（IF NOT EXISTS 建表只对新建库生效）。"""
        # GitHub 收藏进阶字段：标签、备注、试用状态、最新 Release
        for col, ddl in (("tags", "TEXT NOT NULL DEFAULT '[]'"),
                         ("note", "TEXT NOT NULL DEFAULT ''"),
                         ("status", "TEXT NOT NULL DEFAULT ''"),
                         ("latest_release", "TEXT NOT NULL DEFAULT ''"),
                         ("release_at", "TEXT NOT NULL DEFAULT ''"),
                         ("pushed_at", "TEXT NOT NULL DEFAULT ''")):
            self._add_column("gh_favs", col, ddl)
        # 自动化任务从「AI 现场编排」改成「节点图」：老库补 graph 列，
        # 存量任务 graph 为空——界面会提示「还没有流程，用一句话生成一个」。
        self._add_column("auto_tasks", "graph", "TEXT NOT NULL DEFAULT '{}'")
        # 各节点完整产出缓存：失败续跑复用上游产出（steps 里只有 300 字摘要）
        self._add_column("auto_runs", "node_outputs", "TEXT NOT NULL DEFAULT '{}'")
        self._add_column("report_projects", "author_filter", "TEXT NOT NULL DEFAULT ''")
        # 项目分类：个人项目不进自动周期报告；老项目默认 work，行为不变
        self._add_column("report_projects", "category", "TEXT NOT NULL DEFAULT 'work'")
        # 报告生成范围与覆盖情况（JSON）：老报告为空，界面显示「范围未记录」
        self._add_column("reports", "meta", "TEXT NOT NULL DEFAULT ''")
        # 笔记分组：老库补列；新表 note_groups 由 SCHEMA 的 IF NOT EXISTS 建
        self._add_column("notes", "folder", "TEXT NOT NULL DEFAULT ''")
        self._add_column("notes", "ancestry", "TEXT NOT NULL DEFAULT '[]'")
        self._add_column("media_tasks", "retry_id", "TEXT")
        try:
            self._db.execute("CREATE INDEX IF NOT EXISTS idx_media_tasks_retry "
                             "ON media_tasks (retry_id) WHERE retry_id IS NOT NULL")
        except sqlite3.Error:
            logging.getLogger("vigil.storage").warning("后台任务重试索引创建失败", exc_info=True)
        # 旧历史没有分组快照，NULL 表示恢复时保留当前分组。
        self._add_column("note_revisions", "folder", "TEXT")
        for col, ddl in (("title", "TEXT NOT NULL DEFAULT ''"),
                         ("tags", "TEXT NOT NULL DEFAULT ''"),
                         ("author", "TEXT NOT NULL DEFAULT ''"),
                         ("committed_at", "INTEGER NOT NULL DEFAULT 0")):
            self._add_column("report_entries", col, ddl)
        # 老库 idx_entry_ref 用 (project_id, ref)：project_id 为 NULL 时互不排斥，
        # 重复任务条目会重复插入。换成 IFNULL(project_id,0) 的重建收口在
        # _rebuild_entry_ref_index（探测重复后才建，绝不删用户数据）。
        self._rebuild_entry_ref_index()
        self._add_column("todos", "repeat_dom", "INTEGER NOT NULL DEFAULT 0")
        self._add_column("todos", "source_note_uid", "TEXT NOT NULL DEFAULT ''")
        self._backfill_clipboard_image_kind()
        # 文件库元数据列：老库（这些列进 CREATE 之前建的）补列
        for col, ddl in (("desc", "TEXT NOT NULL DEFAULT ''"),
                         ("type", "TEXT NOT NULL DEFAULT ''"),
                         ("deleted_at", "INTEGER NOT NULL DEFAULT 0"),
                         # 文件库同步：远端拉来的行不能被 is_dirty 当成本机待上传
                         ("device_id", "TEXT NOT NULL DEFAULT ''")):
            self._add_column("uploads", col, ddl)
        # 局域网配对凭据版本：凭据推导方式变了就 +1，老行 key_ver=0
        # 表示「按旧规则配的」，前端据此提示需要重新配对一次
        self._add_column("lan_peers", "key_ver", "INTEGER NOT NULL DEFAULT 0")
        # 生成中会把半截正文写进 body：覆盖前先留一份上一版，可还原
        # 会话历史存思考：跨轮回传 reasoning_content（DeepSeek tools 口径）
        # 心跳存结构化探测结果（证书/域名到期等）：老库补列，历史心跳没有 info，
        # 读取端一律按 '{}' 处理，不能假设每条都有
        self._add_column("heartbeats", "info", "TEXT NOT NULL DEFAULT '{}'")
        # SSH 主机分组、系统徽标、环境标签与跳板机：老库幂等补列
        self._add_column("ssh_hosts", "group_name", "TEXT NOT NULL DEFAULT ''")
        self._add_column("ssh_hosts", "os", "TEXT NOT NULL DEFAULT ''")
        self._add_column("ssh_hosts", "env_tag", "TEXT NOT NULL DEFAULT ''")
        self._add_column("ssh_hosts", "jump_host_id", "INTEGER NOT NULL DEFAULT 0")
        self._add_column("ssh_hosts", "vault_item_id", "TEXT NOT NULL DEFAULT ''")
        # SSH 转发方向与公网绑定（内网穿透 -R）：老库补列
        self._add_column("ssh_forwards", "direction", "TEXT NOT NULL DEFAULT 'L'")
        self._add_column("ssh_forwards", "public", "INTEGER NOT NULL DEFAULT 0")
        # 热榜收藏进入云同步（2026-10）：老库补同步列。第一次升级时把存量
        # 收藏标记为「刚更新」，否则 auto push 只看 updated_at 会漏掉它们。
        for col, ddl in (("device_id", "TEXT NOT NULL DEFAULT ''"),
                         ("rev", "INTEGER NOT NULL DEFAULT 1"),
                         ("rev_at", "INTEGER NOT NULL DEFAULT 0"),
                         ("updated_at", "INTEGER NOT NULL DEFAULT 0"),
                         ("deleted_at", "INTEGER")):
            self._add_column("gh_favs", col, ddl)
        try:
            marker = self._db.execute(
                "SELECT 1 FROM sync_state WHERE key = 'gh_favs_sync_v1'").fetchone()
            if not marker:
                t = now_ms()
                self._db.execute(
                    "UPDATE gh_favs SET rev_at = CASE WHEN rev_at = 0 THEN ? ELSE rev_at END, "
                    "updated_at = CASE WHEN updated_at = 0 THEN ? ELSE updated_at END",
                    (t, t))
                self._db.execute(
                    "INSERT INTO sync_state (key, value) VALUES ('gh_favs_sync_v1', '1') "
                    "ON CONFLICT(key) DO UPDATE SET value = excluded.value")
                self._db.commit()
        except sqlite3.Error as e:
            logging.getLogger("vigil.storage").warning(
                "收藏同步元数据迁移失败：%s", e)
        if self._fts_ok and not self.get_setting("search_index_v1"):
            self._rebuild_search_index()
            self.set_setting("search_index_v1", True)
        # 帧索引首次启用：screen_frames 建在 FTS 可用之后的老库里没有 memory_fts 行
        if self._fts_ok and not self.get_setting("memory_fts_v1"):
            self._rebuild_memory_fts()
            self.set_setting("memory_fts_v1", True)
        # 文件索引已迁独立库（file_index.db）：清掉主库里的三张旧表
        self._drop_legacy_file_index()
        self._prune_orphan_global_chat_messages()

    def _prune_orphan_global_chat_messages(self) -> None:
        """全局 AI 会话淘汰曾依赖从不生效的级联删除（连接没开 foreign_keys），
        老库里可能积着无主消息。每次启动顺手清一遍：按 session_id 索引删，量很小，
        不值得为它单独设一次性标记。"""
        logger = logging.getLogger("vigil.storage")
        try:
            with self._lock:
                cur = self._db.execute(
                    "DELETE FROM global_chat_messages WHERE session_id NOT IN "
                    "(SELECT id FROM global_chat_sessions)")
                self._commit()
        except sqlite3.Error as e:
            logger.warning("清理全局 AI 孤儿消息失败：%s", e)
            return
        if cur.rowcount > 0:
            logger.info("已清理 %d 条无主的全局 AI 消息", cur.rowcount)

    def _rebuild_entry_ref_index(self):
        """按 IFNULL(project_id, 0) 口径建/重建 report_entries 的 ref 去重唯一索引。

        为什么建索引要走这里而不是 schema 的静态 DDL：老库里的重复 (NULL, ref)
        行是**合法用户数据**（重复任务条目会重复插入），直接 CREATE UNIQUE INDEX
        会抛 IntegrityError——它不是 OperationalError 的子类，2026-10 真实事故里
        异常从 Storage.__init__ 逸出＝每次启动都失败；而且老实现 DROP 在前、
        CREATE 在后，失败后旧索引丢失、守卫条件不再满足＝永久不再重试。

        语义：先探测重复（(IFNULL(project_id,0), ref) 分组计数>1）——
        无重复才 DROP+CREATE；有重复则保留旧索引（或不建）、WARNING 留痕、
        启动继续（去重约束降级为无，绝不删行去重）。幂等：已是新口径即跳过。
        """
        log = logging.getLogger("vigil.storage")
        old_sql = ""
        try:
            row = self._db.execute(
                "SELECT sql FROM sqlite_master WHERE type='index' AND name='idx_entry_ref'"
            ).fetchone()
            old_sql = (row["sql"] or "") if row else ""
            if "IFNULL" in old_sql:
                return                      # 已是新口径：重复执行也不破坏
            dup = self._db.execute(
                "SELECT IFNULL(project_id, 0) AS pid, ref, COUNT(*) AS n"
                " FROM report_entries WHERE ref != ''"
                " GROUP BY IFNULL(project_id, 0), ref HAVING COUNT(*) > 1"
                " LIMIT 1").fetchone()
            if dup:
                log.warning(
                    "report_entries 存在重复 (project_id, ref)（project_id=%s ref=%r ×%s）："
                    "保留用户数据不自动去重，%s——ref 去重唯一索引暂缺，程序照常启动",
                    dup["pid"], dup["ref"], dup["n"],
                    "旧索引原样保留" if old_sql else "跳过建索引")
                return
            if old_sql:
                self._db.execute("DROP INDEX IF EXISTS idx_entry_ref")
            self._db.execute(
                "CREATE UNIQUE INDEX idx_entry_ref"
                " ON report_entries (IFNULL(project_id, 0), ref) WHERE ref != ''")
        except sqlite3.Error as e:
            # IntegrityError 也归 sqlite3.Error 管（接 OperationalError 接不住它）。
            # DROP 后 CREATE 仍失败（如探测与建索引之间插进了新重复）：用事先
            # 捕获的旧索引 SQL 恢复原状，否则旧索引丢失＝永久不再重试。
            log.warning("重建 idx_entry_ref 失败：%s", e)
            if old_sql:
                try:
                    self._db.execute(old_sql)
                except sqlite3.Error as e2:
                    log.warning("恢复旧 idx_entry_ref 也失败：%s", e2)

    def _rebuild_search_index(self):
        """全量重建全文索引（首次启用或索引缺失时）。含 notes 墓碑行——
        LWW 合并可能把墓碑改回活笔记，索引里留着原文才搜得到；查询侧过滤。"""
        with self._lock:
            self._db.execute("DELETE FROM search_index")
            for sql in (
                "INSERT INTO search_index (kind, ref, title, body) "
                "SELECT 'entry', CAST(id AS TEXT), fts_seg(title), "
                "fts_seg(content || ' ' || detail || ' ' || tags || ' ' || author) "
                "FROM report_entries",
                "INSERT INTO search_index (kind, ref, title, body) "
                "SELECT 'report', CAST(id AS TEXT), fts_seg(kind || ' ' || period), "
                "fts_seg(content_md) FROM reports",
                "INSERT INTO search_index (kind, ref, title, body) "
                "SELECT 'devlog', CAST(id AS TEXT), fts_seg(title), fts_seg(content) "
                "FROM devlogs",
                "INSERT INTO search_index (kind, ref, title, body) "
                "SELECT 'clip', CAST(id AS TEXT), fts_seg(text_preview), "
                "fts_seg(content) FROM clipboard_items",
                "INSERT INTO search_index (kind, ref, title, body) "
                "SELECT 'todo', CAST(id AS TEXT), fts_seg(title), "
                "fts_seg(notes || ' ' || tags) FROM todos",
                "INSERT INTO search_index (kind, ref, title, body) "
                "SELECT 'note', uid, fts_seg(title), fts_seg(body || ' ' || tags) "
                "FROM notes",
            ):
                self._db.execute(sql)
            self._db.commit()

    def _drop_legacy_file_index(self):
        """文件索引已迁独立库（file_index.db）：清除主库里的三张旧表。

        DROP 只把页挂上 freelist（秒级，不逐页清零），主库文件大小不变、
        空间被后续写入复用；要真正瘦身需手工 VACUUM（不自动跑，避免启动期
        长时间独占）。顺带清 files_index_meta：调度器半秒内就会把新库重建
        起来（last_at 没了，增量判定直接放行）。没有旧表（新装库）时静默。"""
        rows = self._db.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
            " AND name IN ('file_index', 'file_fts', 'file_content_fts')").fetchall()
        if not rows:
            return
        logging.getLogger("vigil.storage").warning(
            "文件索引已迁往独立库 file_index.db：开始清除主库旧表"
            "（%s；大库首次迁移约需一分钟，仅此一次）",
            "、".join(r["name"] for r in rows))
        with self._lock:
            for t in ("file_fts", "file_content_fts", "file_index"):
                self._db.execute(f"DROP TABLE IF EXISTS {t}")
            self._db.execute("DELETE FROM settings WHERE key = 'files_index_meta'")
            self._setting_cache.pop("files_index_meta", None)
            self._db.commit()
        logging.getLogger("vigil.storage").warning(
            "文件索引已迁往独立库 file_index.db：主库旧表已清除，索引随后自动重建")

    def _backfill_clipboard_image_kind(self):
        """一次性：把旧规则写成 files 的纯图片条目重分类为 image，并重算 hash。

        分类规则改成"图片文件不论大小都算 image"后，老行若不回填，筛选/计数
        会一直按旧分类显示；hash 里带 kind，不一起重算的话同内容再复制一次
        会去重失败、插出重复条目。用设置标记保证只跑一遍。
        """
        if self.get_setting("clipboard_kind_v2"):
            return
        from ..clipboard import classify_files, content_hash
        try:
            with self._lock:
                rows = self._db.execute(
                    "SELECT id, kind, content FROM clipboard_items WHERE kind = 'files'").fetchall()
                for r in rows:
                    try:
                        paths = json.loads(r["content"] or "[]")
                    except ValueError:
                        continue
                    if not isinstance(paths, list) or not paths:
                        continue
                    kind = classify_files(paths)
                    if kind == r["kind"]:
                        continue
                    norm = json.dumps(paths, ensure_ascii=False)
                    self._db.execute(
                        "UPDATE clipboard_items SET kind = ?, hash = ? WHERE id = ?",
                        (kind, content_hash(kind, norm.lower()), r["id"]))
                self.set_setting("clipboard_kind_v2", True)
                self._db.commit()
        except Exception:
            # 回填只是展示口径修正，任何意外都不能把启动拖垮；下次启动还会再试
            logging.getLogger("vigil.storage").exception(
                "剪贴板图片分类回填失败，跳过（不影响启动）")

    def _migrate_secrets(self) -> None:
        """把历史明文密钥就地换成 DPAPI 密文（幂等；非 Windows 直接跳过）。

        放在启动迁移里而不是"首次保存时"：升级后第一次打开就得生效，且必须
        保证"还读得出来"——任何失败都保留明文并留日志，绝不能让设置页变空。
        """
        if not secrets.available():
            return
        log = logging.getLogger("vigil.storage")
        changed = 0
        try:
            rows = self._db.execute("SELECT key, value FROM settings").fetchall()
            for row in rows:
                key = row["key"]
                if key not in secrets.SECRET_DOMAINS:
                    continue
                try:
                    payload = json.loads(row["value"])
                except ValueError:
                    continue
                sealed = secrets.encrypt_tree(payload)
                if sealed == payload:
                    continue
                self._db.execute(
                    "UPDATE settings SET value = ? WHERE key = ?",
                    (json.dumps(sealed, ensure_ascii=False), key))
                changed += 1
            hosts = self._db.execute(
                "SELECT id, password, key_passphrase FROM ssh_hosts").fetchall()
            for row in hosts:
                updates = {}
                for col in ("password", "key_passphrase"):
                    value = row[col] or ""
                    if value and not secrets.is_protected(value):
                        updates[col] = secrets.protect(value)
                if not updates:
                    continue
                sets = ", ".join(f"{col} = ?" for col in updates)
                self._db.execute(
                    f"UPDATE ssh_hosts SET {sets} WHERE id = ?",
                    (*updates.values(), row["id"]))
                changed += 1
        except Exception:  # noqa: BLE001 - 迁移失败不许挡住启动
            log.exception("凭据加密迁移失败，本次保留明文（下次启动重试）")
            return
        if changed:
            self._setting_cache.clear()
            log.info("凭据加密迁移完成：%s 项", changed)

    def close(self):
        with self._lock:
            if self._idx is not None:
                self._idx.close()
                self._idx = None
            self._db.close()

    def backup_to(self, target_db_path: str):
        """用 SQLite 在线分步备份把当前库完整快照到目标路径（WAL 下不长占主写锁）。"""
        with self._lock:
            if self._txn_depth == 0:
                self._db.commit()
        src = sqlite3.connect(self.path, timeout=10.0)
        dest = sqlite3.connect(target_db_path)
        try:
            src.execute("PRAGMA busy_timeout=10000")
            # 分步拷贝（每片 256 页、片间让出 10ms），避免大库备份冻结前端和后台写入
            src.backup(dest, pages=256, sleep=0.01)
            dest.execute("PRAGMA journal_mode=WAL")
            dest.commit()
        finally:
            dest.close()
            src.close()


    # ---------- 读写样板 ----------
    # 单条写用 _execute（自带锁与提交），读路径用 _fetch_one/_fetch_all
    # （锁内取行、锁外做行转换），白名单部分更新用 _patch_row。
    # 多语句事务用 transaction()；需要在事务里手写多语句时，块内也一律走
    # _execute / set_setting，别直接 self._db.commit()——那样会提前收口。
    #
    # 全部写路径最终都经 _commit()：事务外立刻提交（与历史行为一致），
    # 事务内跳过，由 transaction() 统一提交或回滚。

    def add_change_listener(self, cb) -> None:
        """注册数据写变更监听（签名 `cb(domains: set[str])`），用于实时推送。"""
        if not callable(cb):
            return
        with self._lock:
            if cb not in self._change_listeners:
                self._change_listeners.append(cb)

    def remove_change_listener(self, cb) -> None:
        with self._lock:
            if cb in self._change_listeners:
                self._change_listeners.remove(cb)

    def _dispatch_change(self, domains: set, listeners: list) -> None:
        if not domains or not listeners:
            return
        for cb in listeners:
            try:
                cb(domains)
            except Exception:
                logging.getLogger("vigil.storage").debug(
                    "数据变更监听回调异常（忽略）", exc_info=True)

    def _emit_change(self, *domains: str) -> None:
        """通知业务域发生写变更：事务内暂存到提交后统一派发，事务外在锁外派发。"""
        clean = {str(d).strip() for d in domains if d}
        if not clean:
            return
        with self._lock:
            if self._txn_depth > 0:
                self._pending_change_domains.update(clean)
                return
            listeners = list(self._change_listeners)
        if listeners:
            self._dispatch_change(clean, listeners)

    def _commit(self):
        """提交写操作；处于 transaction() 块内时交给外层统一收口。"""
        if self._txn_depth == 0:
            self._db.commit()

    @contextlib.contextmanager
    def transaction(self):
        """把一组写操作收成一个事务：块内不提交，异常整体回滚。

        连接是共享单连接（check_same_thread=False），本方法**全程持锁**——
        块内其它线程的写会排队等待，因此 _txn_depth 用普通计数器即可。
        适合「一次保存一批设置」这类短小场景；不要在块内做网络/慢 IO，
        否则会阻塞所有其它读写线程。

        sqlite3 默认在第一条 DML 前隐式 BEGIN，所以这里不需要显式 BEGIN；
        块内没有任何写操作时 commit/rollback 都是空操作，安全。
        """
        pending_domains: set = set()
        listeners: list = []
        with self._lock:
            self._txn_depth += 1
            try:
                yield
            except BaseException:
                self._txn_depth -= 1
                if self._txn_depth == 0:
                    self._pending_change_domains.clear()
                    try:
                        self._db.rollback()
                    except sqlite3.Error:
                        logging.getLogger("vigil.storage").exception(
                            "设置事务回滚失败（连接可能已失效）")
                    finally:
                        self._setting_cache.clear()
                raise
            else:
                self._txn_depth -= 1
                if self._txn_depth == 0:
                    self._db.commit()
                    if self._pending_change_domains:
                        pending_domains = set(self._pending_change_domains)
                        self._pending_change_domains.clear()
                        listeners = list(self._change_listeners)
        if pending_domains and listeners:
            self._dispatch_change(pending_domains, listeners)

    def _execute(self, sql: str, args=()):
        """单条写语句：持锁执行并提交，返回 cursor。"""
        with self._lock:
            cur = self._db.execute(sql, args)
            self._commit()
            return cur

    def _fetch_one(self, sql: str, args=(), mapper=dict):
        with self._lock:
            row = self._db.execute(sql, args).fetchone()
        return mapper(row) if row else None

    def _fetch_all(self, sql: str, args=(), mapper=dict):
        with self._lock:
            rows = self._db.execute(sql, args).fetchall()
        return [mapper(r) for r in rows]

    def _patch_row(self, table: str, row_id: int, fields: dict,
                   transforms: dict, touch: str = "", touch_value=None) -> bool:
        """白名单部分更新骨架：只收 fields 里出现在 transforms 的键；
        transform 为 None 表示原样入库；touch 给列名时顺带盖该列——
        值默认 now_ms()，传 touch_value 可覆盖（uploads 用 HLC 保证同机
        写入严格递增，合并比较才不撞毫秒）。返回是否有可写改动。"""
        sets, args = [], []
        for key, trans in transforms.items():
            if key not in fields:
                continue
            sets.append(f"{key} = ?")
            args.append(trans(fields[key]) if trans else fields[key])
        if not sets:
            return False
        if touch:
            sets.append(f"{touch} = ?")
            args.append(now_ms() if touch_value is None else touch_value)
        args.append(row_id)
        self._execute(f"UPDATE {table} SET {', '.join(sets)} WHERE id = ?", args)
        return True

    # ---------- 设置 ----------

    def get_setting(self, key: str, default=None):
        raw = self._setting_raw(key)
        if raw is None:
            return default
        try:
            value = json.loads(raw)
        except ValueError:
            return default
        # 凭据域：落盘是密文，对调用方永远给明文（老库的明文原样返回）
        if key in secrets.SECRET_DOMAINS:
            value = secrets.decrypt_tree(value)
        return value

    def _setting_raw(self, key: str):
        """settings 表读路径的进程内缓存：键 -> 原始 JSON 串（或 None）。

        缓存**序列化串**而不是解析后的对象——get_setting 的返回值被大量
        调用方原地改再回写（cfg = get_setting(...); cfg[k] = v; set_setting），
        缓存共享 dict 会把半成品改动泄漏给下一个读者；str 不可变天然安全，
        json.loads 每次重 parse 的开销远小于持锁走一趟 SQLite。写侧
        set_setting 逐键失效（pop 而非预填：事务回滚后不能留下没落库的值）。
        """
        unset = _SETTING_UNSET
        with self._lock:
            # 处于外层事务中时直接读库不写回进程缓存，防止事务回滚后残留脏值
            if self._txn_depth > 0:
                row = self._db.execute(
                    "SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
                return row["value"] if row is not None else None
            raw = self._setting_cache.get(key, unset)
            if raw is unset:
                row = self._db.execute(
                    "SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
                raw = row["value"] if row is not None else None
                self._setting_cache[key] = raw
        return raw

    def set_setting(self, key: str, value):
        stored = (secrets.encrypt_tree(value)
                  if key in secrets.SECRET_DOMAINS else value)
        with self._lock:
            self._db.execute(
                "INSERT INTO settings (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, json.dumps(stored, ensure_ascii=False)))
            self._commit()
            self._setting_cache.pop(key, None)
