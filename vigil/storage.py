"""SQLite 持久层：监控配置、心跳历史、故障事件与全局设置。

约定：
- 所有时间字段均为 Unix 毫秒时间戳；
- 心跳状态：0=故障 1=正常 2=降级（慢但可用）；
- 线程安全：单连接 + 可重入锁串行化所有访问（本工具读写频率很低，足够）。
"""
import json
import logging
import os
import re
import sqlite3
import threading
import time

STATUS_DOWN = 0
STATUS_UP = 1
STATUS_DEGRADED = 2

SCHEMA = """
CREATE TABLE IF NOT EXISTS monitors (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT NOT NULL,
    type       TEXT NOT NULL,
    target     TEXT NOT NULL,
    config     TEXT NOT NULL DEFAULT '{}',
    notify     INTEGER NOT NULL DEFAULT 1,
    active     INTEGER NOT NULL DEFAULT 1,
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS heartbeats (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    monitor_id INTEGER NOT NULL,
    time       INTEGER NOT NULL,
    status     INTEGER NOT NULL,
    latency    REAL NOT NULL DEFAULT 0,
    msg        TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_hb_monitor_time ON heartbeats (monitor_id, time);

CREATE TABLE IF NOT EXISTS incidents (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    monitor_id INTEGER NOT NULL,
    start_time INTEGER NOT NULL,
    end_time   INTEGER,
    message    TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_inc_monitor ON incidents (monitor_id, start_time);

CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS report_projects (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT NOT NULL,
    path       TEXT NOT NULL,
    active     INTEGER NOT NULL DEFAULT 1,
    last_sync  INTEGER NOT NULL DEFAULT 0,
    author_filter TEXT NOT NULL DEFAULT '',
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS report_entries (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    day        TEXT NOT NULL,
    project_id INTEGER,
    source     TEXT NOT NULL DEFAULT 'manual',
    title      TEXT NOT NULL DEFAULT '',
    content    TEXT NOT NULL,
    tags       TEXT NOT NULL DEFAULT '',
    detail     TEXT NOT NULL DEFAULT '',
    ref        TEXT NOT NULL DEFAULT '',
    author     TEXT NOT NULL DEFAULT '',
    committed_at INTEGER NOT NULL DEFAULT 0,  -- git 作者提交时间（Unix ms）；手动记录为 0
    created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_entry_day ON report_entries (day);
CREATE UNIQUE INDEX IF NOT EXISTS idx_entry_ref
    ON report_entries (project_id, ref) WHERE ref != '';

CREATE TABLE IF NOT EXISTS reports (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    kind       TEXT NOT NULL,
    period     TEXT NOT NULL,
    content_md TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    UNIQUE(kind, period)
);

CREATE TABLE IF NOT EXISTS clipboard_items (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    kind         TEXT NOT NULL,              -- text / image / files / video
    content      TEXT NOT NULL DEFAULT '',   -- text: 文本内容；files: JSON 路径数组
    file         TEXT NOT NULL DEFAULT '',   -- image: 数据目录下 PNG 的相对路径
    text_preview TEXT NOT NULL DEFAULT '',   -- files: 文件名列表（展示/搜索用）
    size         INTEGER NOT NULL DEFAULT 0, -- 字节数（文本按 UTF-8 计）
    pinned       INTEGER NOT NULL DEFAULT 0, -- 置顶收藏不参与过期清理
    hash         TEXT NOT NULL DEFAULT '',   -- 内容指纹（命中历史记录则把该条刷回最前）
    created_at   INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_clip_time ON clipboard_items (created_at);

CREATE TABLE IF NOT EXISTS todos (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    title        TEXT NOT NULL,              -- 标题
    notes        TEXT NOT NULL DEFAULT '',   -- 备注
    subtasks     TEXT NOT NULL DEFAULT '[]', -- 子任务 JSON：[{"id","title","done"}]
    done         INTEGER NOT NULL DEFAULT 0, -- 0/1 完成（重复任务完成即滚动到下一次）
    priority     INTEGER NOT NULL DEFAULT 1, -- 0 低 / 1 中 / 2 高
    tags         TEXT NOT NULL DEFAULT '',   -- 逗号分隔标签
    due_at       INTEGER,                    -- 截止时间（Unix 毫秒，可空）
    remind_at    INTEGER,                    -- 提醒时间（可空）
    reminded     INTEGER NOT NULL DEFAULT 0, -- 已提醒标记（防重复提醒）
    repeat       TEXT NOT NULL DEFAULT '',   -- '' / daily / weekly / weekdays / monthly
    pinned       INTEGER NOT NULL DEFAULT 0, -- 置顶
    source       TEXT NOT NULL DEFAULT 'manual', -- 来源（manual 等）
    created_at   INTEGER NOT NULL,
    updated_at   INTEGER NOT NULL,
    completed_at INTEGER                     -- 完成时间
);
CREATE INDEX IF NOT EXISTS idx_todos_done ON todos (done, pinned);
CREATE INDEX IF NOT EXISTS idx_todos_due ON todos (due_at);

CREATE TABLE IF NOT EXISTS devlogs (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    day        TEXT NOT NULL UNIQUE,             -- 一天一篇 YYYY-MM-DD
    title      TEXT NOT NULL DEFAULT '',
    content    TEXT NOT NULL DEFAULT '',         -- Markdown 正文
    source     TEXT NOT NULL DEFAULT 'manual',   -- manual 手写 / auto 自动总结
    word_count INTEGER NOT NULL DEFAULT 0,       -- 去空白字数（列表展示与"是否写过"判断）
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
);

-- 笔记：uid 是跨设备身份（uuid4）。同步按 uid 做 LWW 合并，主键第一天就定死，
-- SQLite 没法改主键，之后想换身份只能重建表。
CREATE TABLE IF NOT EXISTS notes (
    uid        TEXT PRIMARY KEY,
    title      TEXT NOT NULL DEFAULT '',
    body       TEXT NOT NULL DEFAULT '',         -- Markdown 正文
    tags       TEXT NOT NULL DEFAULT '',         -- 逗号分隔
    day        TEXT NOT NULL DEFAULT '',         -- 归属日 YYYY-MM-DD（可空，笔记不必挂到某天）
    pinned     INTEGER NOT NULL DEFAULT 0,
    word_count INTEGER NOT NULL DEFAULT 0,
    device_id  TEXT NOT NULL DEFAULT '',         -- 最后一次写入来自哪台设备
    rev        INTEGER NOT NULL DEFAULT 1,
    rev_at     INTEGER NOT NULL DEFAULT 0,       -- 混合逻辑钟（毫秒）：本机写入单调递增
    created_at INTEGER NOT NULL DEFAULT 0,
    updated_at INTEGER NOT NULL DEFAULT 0,
    deleted_at INTEGER                            -- 非空即墓碑；参与 LWW 且永不清理
);
CREATE INDEX IF NOT EXISTS idx_notes_updated ON notes (updated_at);

-- 附件内容寻址存储：sha256 即身份，同内容全局只有一份
CREATE TABLE IF NOT EXISTS blobs (
    sha256         TEXT PRIMARY KEY,
    size           INTEGER NOT NULL DEFAULT 0,
    mime           TEXT NOT NULL DEFAULT '',
    ext            TEXT NOT NULL DEFAULT '',
    rel_path       TEXT NOT NULL DEFAULT '',     -- 数据目录内相对路径 notes/files/<aa>/<bb>/<sha>.<ext>
    remote_key     TEXT NOT NULL DEFAULT '',     -- 云端对象键（随 space 变化，上传时刷新）
    upload_state   TEXT NOT NULL DEFAULT 'local',    -- local / uploading / remote / error
    download_state TEXT NOT NULL DEFAULT 'present',  -- present / pending / missing / error
    upload_id      TEXT,                         -- 分片上传断点（oss2 upload_id）
    part_size      INTEGER,
    parts_total    INTEGER,
    attempts       INTEGER NOT NULL DEFAULT 0,   -- 失败次数（指数退避）
    next_at        INTEGER NOT NULL DEFAULT 0,   -- 下次重试时刻（ms）
    last_error     TEXT,
    refs           INTEGER NOT NULL DEFAULT 0,   -- 引用该 blob 的附件数（含墓碑不计）
    created_at     INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS attachments (
    id         TEXT PRIMARY KEY,
    note_uid   TEXT NOT NULL,
    sha256     TEXT NOT NULL,
    kind       TEXT NOT NULL DEFAULT 'file',     -- image / video / file
    name       TEXT NOT NULL DEFAULT '',         -- 原始文件名（展示与下载）
    caption    TEXT NOT NULL DEFAULT '',
    position   INTEGER NOT NULL DEFAULT 0,
    device_id  TEXT NOT NULL DEFAULT '',
    rev_at     INTEGER NOT NULL DEFAULT 0,       -- 附件自己的 LWW 时钟（删除/改名也是一次写）
    created_at INTEGER NOT NULL DEFAULT 0,
    deleted_at INTEGER
);
-- 同一篇笔记不会挂两个相同内容的附件；合并也按这个键去重
CREATE UNIQUE INDEX IF NOT EXISTS idx_att_note_sha ON attachments (note_uid, sha256);

-- 冲突或被覆盖前的旧版本快照（每篇上限由写入方维护）
CREATE TABLE IF NOT EXISTS note_revisions (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    note_uid   TEXT NOT NULL,
    title      TEXT NOT NULL DEFAULT '',
    body       TEXT NOT NULL DEFAULT '',
    tags       TEXT NOT NULL DEFAULT '',
    day        TEXT NOT NULL DEFAULT '',
    rev        INTEGER NOT NULL DEFAULT 0,
    rev_at     INTEGER NOT NULL DEFAULT 0,
    device_id  TEXT NOT NULL DEFAULT '',
    reason     TEXT NOT NULL DEFAULT '',         -- conflict / overwrite
    created_at INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_nrev_uid ON note_revisions (note_uid, created_at);

-- 同步游标/设备信息专用键值：刻意不放 settings——set_setting 是整值覆盖，
-- 设置页保存和后台同步线程写同一个键会互相踩掉
CREATE TABLE IF NOT EXISTS sync_state (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL DEFAULT ''
);
"""


def now_ms() -> int:
    return int(time.time() * 1000)


def normalize_author_filter(value) -> str:
    """上传人过滤规范化：接受 str（逗号分隔）或 list，返回逗号连接串；空表示不过滤。"""
    if value is None:
        return ""
    if isinstance(value, (list, tuple, set)):
        parts = [str(v).strip() for v in value]
    else:
        parts = [p.strip() for p in str(value).split(",")]
    seen, out = set(), []
    for p in parts:
        if p and p not in seen:
            seen.add(p)
            out.append(p)
    return ",".join(out)


def parse_author_filter(value) -> list:
    """author_filter 字符串 → 去重后的作者列表。"""
    s = normalize_author_filter(value)
    return s.split(",") if s else []


def _like_token(tok: str) -> str:
    """把搜索词里的 LIKE 通配符转义掉：搜 "100%" / "a_b" 要按字面匹配，
    否则会命中一堆不相关的条目，前端按原词高亮还什么都标不出来。"""
    return tok.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def like_all(cols: tuple, q: str) -> tuple:
    """多关键词模糊匹配的 SQL 片段：按空格拆词，词之间 AND、词内命中任意列即可。

    这样 "日志 搜索" 能命中「开发日志的搜索功能」，比整串 %q% 更符合
    随手输两三个词的搜法；SQLite 的 LIKE 对 ASCII 大小写不敏感，中文按字匹配。
    返回 ("(a LIKE ? ESCAPE '\\' OR b LIKE ? ESCAPE '\\') AND (...)", [参数...])，
    无关键词时返回 ("", [])。
    """
    tokens = [t for t in str(q or "").split() if t]
    if not tokens:
        return "", []
    one = "(" + " OR ".join(f"{c} LIKE ? ESCAPE '\\'" for c in cols) + ")"
    conds = " AND ".join([one] * len(tokens))
    args = [f"%{_like_token(t)}%" for t in tokens for _ in cols]
    return conds, args


# ---------- 数据目录标记（设置里更换数据文件夹后，重启时据此定位） ----------

def data_dir_marker() -> str:
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    return os.path.join(base, "vigil", "data_location.txt")


def read_data_dir_marker():
    """标记文件里记录的自定义数据目录；不存在或目录无效返回 None。"""
    try:
        with open(data_dir_marker(), encoding="utf-8") as f:
            path = f.read().strip()
        return path if path and os.path.isdir(path) else None
    except OSError:
        return None


def write_data_dir_marker(path: str):
    marker = data_dir_marker()
    os.makedirs(os.path.dirname(marker), exist_ok=True)
    with open(marker, "w", encoding="utf-8") as f:
        f.write(path)


class Storage:
    def __init__(self, path: str):
        self.path = os.path.abspath(path)
        self._lock = threading.RLock()
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA synchronous=NORMAL")
        self._db.executescript(SCHEMA)
        self._migrate()
        self._db.commit()

    def _migrate(self):
        """轻量迁移：给老库补新列（IF NOT EXISTS 建表只对新建库生效）。"""
        try:
            self._db.execute(
                "ALTER TABLE report_projects ADD COLUMN author_filter TEXT NOT NULL DEFAULT ''")
        except sqlite3.OperationalError:
            pass
        for col, ddl in (("title", "TEXT NOT NULL DEFAULT ''"),
                         ("tags", "TEXT NOT NULL DEFAULT ''"),
                         ("author", "TEXT NOT NULL DEFAULT ''"),
                         ("committed_at", "INTEGER NOT NULL DEFAULT 0")):
            try:
                self._db.execute(f"ALTER TABLE report_entries ADD COLUMN {col} {ddl}")
            except sqlite3.OperationalError:
                pass  # 列已存在
        self._backfill_clipboard_image_kind()

    def _backfill_clipboard_image_kind(self):
        """一次性：把旧规则写成 files 的纯图片条目重分类为 image，并重算 hash。

        分类规则改成"图片文件不论大小都算 image"后，老行若不回填，筛选/计数
        会一直按旧分类显示；hash 里带 kind，不一起重算的话同内容再复制一次
        会去重失败、插出重复条目。用设置标记保证只跑一遍。
        """
        if self.get_setting("clipboard_kind_v2"):
            return
        from .clipboard import classify_files, content_hash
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

    def close(self):
        with self._lock:
            self._db.close()

    def backup_to(self, target_db_path: str):
        """用 SQLite 在线备份把当前库完整快照到目标路径（迁移数据目录用）。"""
        with self._lock:
            dest = sqlite3.connect(target_db_path)
            try:
                self._db.backup(dest)
                dest.execute("PRAGMA journal_mode=WAL")
                dest.commit()
            finally:
                dest.close()

    # ---------- 监控 ----------

    def _row_to_monitor(self, row) -> dict:
        return {
            "id": row["id"],
            "name": row["name"],
            "type": row["type"],
            "target": row["target"],
            "config": json.loads(row["config"] or "{}"),
            "notify": bool(row["notify"]),
            "active": bool(row["active"]),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def add_monitor(self, name: str, mtype: str, target: str, config: dict,
                    notify: bool = True, active: bool = True) -> int:
        t = now_ms()
        with self._lock:
            cur = self._db.execute(
                "INSERT INTO monitors (name, type, target, config, notify, active, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (name, mtype, target, json.dumps(config, ensure_ascii=False),
                 1 if notify else 0, 1 if active else 0, t, t))
            self._db.commit()
            return cur.lastrowid

    def update_monitor(self, monitor_id: int, **fields):
        """按传入的字段更新监控，config 传 dict 自动序列化。"""
        allowed = {}
        for key in ("name", "type", "target"):
            if key in fields:
                allowed[key] = fields[key]
        if "config" in fields:
            allowed["config"] = json.dumps(fields["config"], ensure_ascii=False)
        for key in ("notify", "active"):
            if key in fields:
                allowed[key] = 1 if fields[key] else 0
        if not allowed:
            return
        allowed["updated_at"] = now_ms()
        sets = ", ".join(f"{k} = ?" for k in allowed)
        with self._lock:
            self._db.execute(f"UPDATE monitors SET {sets} WHERE id = ?",
                             (*allowed.values(), monitor_id))
            self._db.commit()

    def delete_monitor(self, monitor_id: int):
        with self._lock:
            self._db.execute("DELETE FROM heartbeats WHERE monitor_id = ?", (monitor_id,))
            self._db.execute("DELETE FROM incidents WHERE monitor_id = ?", (monitor_id,))
            self._db.execute("DELETE FROM monitors WHERE id = ?", (monitor_id,))
            self._db.commit()

    def get_monitor(self, monitor_id: int):
        with self._lock:
            row = self._db.execute("SELECT * FROM monitors WHERE id = ?", (monitor_id,)).fetchone()
        return self._row_to_monitor(row) if row else None

    def list_monitors(self):
        with self._lock:
            rows = self._db.execute("SELECT * FROM monitors ORDER BY id").fetchall()
        return [self._row_to_monitor(r) for r in rows]

    # ---------- 心跳 ----------

    def insert_heartbeat(self, monitor_id: int, time_ms: int, status: int,
                         latency: float, msg: str = ""):
        with self._lock:
            self._db.execute(
                "INSERT INTO heartbeats (monitor_id, time, status, latency, msg) VALUES (?, ?, ?, ?, ?)",
                (monitor_id, time_ms, status, latency, msg))
            self._db.commit()

    def get_heartbeats(self, monitor_id: int, since: int = None, until: int = None,
                       limit: int = None):
        sql = "SELECT time, status, latency, msg FROM heartbeats WHERE monitor_id = ?"
        args = [monitor_id]
        if since is not None:
            sql += " AND time >= ?"
            args.append(since)
        if until is not None:
            sql += " AND time <= ?"
            args.append(until)
        sql += " ORDER BY time ASC"
        if limit:
            sql += " LIMIT ?"
            args.append(limit)
        with self._lock:
            rows = self._db.execute(sql, args).fetchall()
        return [dict(r) for r in rows]

    def recent_beats(self, monitor_id: int, n: int = 100):
        """最近 n 条心跳，按时间升序返回。"""
        with self._lock:
            rows = self._db.execute(
                "SELECT time, status, latency, msg FROM ("
                "  SELECT time, status, latency, msg FROM heartbeats"
                "  WHERE monitor_id = ? ORDER BY time DESC LIMIT ?"
                ") ORDER BY time ASC", (monitor_id, n)).fetchall()
        return [dict(r) for r in rows]

    def recent_beats_all(self, n: int = 30):
        """所有监控各自最近 n 条心跳（用窗口函数一次查完），按监控分组、组内升序。"""
        with self._lock:
            rows = self._db.execute(
                "SELECT monitor_id, time, status, latency, msg FROM ("
                "  SELECT monitor_id, time, status, latency, msg,"
                "         ROW_NUMBER() OVER (PARTITION BY monitor_id ORDER BY time DESC) AS rn"
                "  FROM heartbeats"
                ") WHERE rn <= ? ORDER BY monitor_id, time ASC", (n,)).fetchall()
        grouped = {}
        for r in rows:
            grouped.setdefault(r["monitor_id"], []).append(dict(r))
        return grouped

    def uptime_map(self, since: int):
        """时间窗口内各监控的在线率（降级也算在线），{monitor_id: 百分数}。"""
        with self._lock:
            rows = self._db.execute(
                "SELECT monitor_id,"
                "       100.0 * SUM(CASE WHEN status != 0 THEN 1 ELSE 0 END) / COUNT(*) AS pct"
                " FROM heartbeats WHERE time >= ? GROUP BY monitor_id", (since,)).fetchall()
        return {r["monitor_id"]: round(r["pct"], 3) for r in rows}

    def prune_heartbeats(self, before: int) -> int:
        with self._lock:
            cur = self._db.execute("DELETE FROM heartbeats WHERE time < ?", (before,))
            self._db.commit()
            return cur.rowcount or 0

    # ---------- 故障事件 ----------

    def open_incident(self, monitor_id: int, time_ms: int, message: str) -> int:
        with self._lock:
            cur = self._db.execute(
                "INSERT INTO incidents (monitor_id, start_time, message) VALUES (?, ?, ?)",
                (monitor_id, time_ms, message))
            self._db.commit()
            return cur.lastrowid

    def close_incidents(self, monitor_id: int, time_ms: int):
        """关闭该监控所有进行中的故障，返回从最早开始到关闭的持续毫秒数；无进行中故障返回 None。"""
        with self._lock:
            rows = self._db.execute(
                "SELECT id, start_time FROM incidents WHERE monitor_id = ? AND end_time IS NULL",
                (monitor_id,)).fetchall()
            if not rows:
                return None
            self._db.execute(
                "UPDATE incidents SET end_time = ? WHERE monitor_id = ? AND end_time IS NULL",
                (time_ms, monitor_id))
            self._db.commit()
            return time_ms - min(r["start_time"] for r in rows)

    def open_incident_map(self):
        """当前进行中的故障 {monitor_id: start_time}（用于重启后恢复状态机）。"""
        with self._lock:
            rows = self._db.execute(
                "SELECT monitor_id, start_time FROM incidents WHERE end_time IS NULL").fetchall()
        return {r["monitor_id"]: r["start_time"] for r in rows}

    def incidents(self, monitor_id: int = None, limit: int = 50):
        sql = ("SELECT i.*, m.name AS monitor_name FROM incidents i "
               "LEFT JOIN monitors m ON m.id = i.monitor_id")
        args = []
        if monitor_id is not None:
            sql += " WHERE i.monitor_id = ?"
            args.append(monitor_id)
        sql += " ORDER BY i.start_time DESC LIMIT ?"
        args.append(limit)
        with self._lock:
            rows = self._db.execute(sql, args).fetchall()
        return [dict(r) for r in rows]

    # ---------- 设置 ----------

    def get_setting(self, key: str, default=None):
        with self._lock:
            row = self._db.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        if row is None:
            return default
        try:
            return json.loads(row["value"])
        except ValueError:
            return default

    def set_setting(self, key: str, value):
        with self._lock:
            self._db.execute(
                "INSERT INTO settings (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, json.dumps(value, ensure_ascii=False)))
            self._db.commit()

    # ---------- 日报：项目（本地 git 仓库） ----------

    def add_report_project(self, name: str, path: str, active: bool = True,
                           author_filter=None) -> int:
        t = now_ms()
        with self._lock:
            cur = self._db.execute(
                "INSERT INTO report_projects (name, path, active, author_filter, "
                "created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
                (name, path, 1 if active else 0,
                 normalize_author_filter(author_filter), t, t))
            self._db.commit()
            return cur.lastrowid

    def _report_project_row(self, row) -> dict:
        data = {"id": row["id"], "name": row["name"], "path": row["path"],
                "active": bool(row["active"]), "last_sync": row["last_sync"],
                "author_filter": row["author_filter"] or "",
                "created_at": row["created_at"], "updated_at": row["updated_at"]}
        try:
            data["last_commit_at"] = int(row["last_commit_at"] or 0)
        except (IndexError, KeyError, TypeError, ValueError):
            data["last_commit_at"] = 0
        return data

    def get_report_project(self, pid: int):
        with self._lock:
            row = self._db.execute(
                "SELECT * FROM report_projects WHERE id = ?", (pid,)).fetchone()
        return self._report_project_row(row) if row else None

    def list_report_projects(self):
        """Git 项目列表：按最近一条提交时间降序（无提交的排在后面）。"""
        with self._lock:
            rows = self._db.execute(
                "SELECT p.*, COALESCE(MAX(COALESCE(NULLIF(e.committed_at, 0), e.created_at)), 0)"
                " AS last_commit_at"
                " FROM report_projects p"
                " LEFT JOIN report_entries e ON e.project_id = p.id AND e.source = 'git'"
                " GROUP BY p.id"
                " ORDER BY last_commit_at DESC, p.id DESC").fetchall()
        return [self._report_project_row(r) for r in rows]

    def update_report_project(self, pid: int, **fields):
        allowed = {}
        for key in ("name", "path"):
            if key in fields:
                allowed[key] = fields[key]
        if "author_filter" in fields:
            allowed["author_filter"] = normalize_author_filter(fields["author_filter"])
        if "active" in fields:
            allowed["active"] = 1 if fields["active"] else 0
        if "last_sync" in fields:
            allowed["last_sync"] = int(fields["last_sync"])
        if not allowed:
            return
        allowed["updated_at"] = now_ms()
        sets = ", ".join(f"{k} = ?" for k in allowed)
        with self._lock:
            self._db.execute(f"UPDATE report_projects SET {sets} WHERE id = ?",
                             (*allowed.values(), pid))
            self._db.commit()

    def delete_report_project(self, pid: int, delete_entries: bool = False):
        """删除项目。delete_entries=True 时连同该项目收集的 Git 提交记录一并删除。"""
        with self._lock:
            if delete_entries:
                self._db.execute("DELETE FROM report_entries WHERE project_id = ?", (pid,))
            self._db.execute("DELETE FROM report_projects WHERE id = ?", (pid,))
            self._db.commit()

    def adopt_orphan_git_entry(self, new_project_id: int, ref: str, title: str, tag: str = "开发") -> bool:
        """删除项目后重加同仓库时，把遗留的同 hash 提交条目认领到新项目下，
        避免同一提交出现两份。认领时补主题（项目名）与默认标签（仅空值）。"""
        with self._lock:
            row = self._db.execute(
                "SELECT id FROM report_entries WHERE source = 'git' AND ref = ? "
                "AND project_id IS NOT NULL AND project_id NOT IN (SELECT id FROM report_projects) "
                "LIMIT 1", (ref,)).fetchone()
            if not row:
                return False
            self._db.execute(
                "UPDATE report_entries SET project_id = ?, "
                "title = ?, tags = CASE WHEN tags = '' THEN ? ELSE tags END WHERE id = ?",
                (new_project_id, title[:100], tag, row["id"]))
            self._db.commit()
            return True

    # ---------- 日报：条目 ----------

    def add_report_entry(self, day: str, content: str, source: str = "manual",
                         project_id=None, detail: str = "", ref: str = "",
                         title: str = "", tags: str = "", author: str = "",
                         committed_at=None):
        """插入一条日报条目。ref 非空时按 (project_id, ref) 去重，重复返回 None。

        committed_at：git 提交人时间（Unix ms）；缺省/0 时排序回落到 created_at。
        """
        try:
            committed_at = int(committed_at or 0)
        except (TypeError, ValueError):
            committed_at = 0
        with self._lock:
            try:
                cur = self._db.execute(
                    "INSERT INTO report_entries "
                    "(day, project_id, source, title, content, tags, detail, ref, author, "
                    " committed_at, created_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (day, project_id, source, title, content, tags, detail, ref,
                     author or "", committed_at, now_ms()))
                self._db.commit()
                return cur.lastrowid
            except sqlite3.IntegrityError:
                return None

    def backfill_entry_author(self, ref: str, author: str, project_id=None) -> bool:
        """老数据缺作者时，同步遇到重复 ref 可回填 author。"""
        if not ref or not author:
            return False
        with self._lock:
            if project_id is None:
                cur = self._db.execute(
                    "UPDATE report_entries SET author = ? WHERE ref = ? AND (author = '' OR author IS NULL)",
                    (author, ref))
            else:
                cur = self._db.execute(
                    "UPDATE report_entries SET author = ? WHERE project_id = ? AND ref = ? "
                    "AND (author = '' OR author IS NULL)",
                    (author, project_id, ref))
            self._db.commit()
            return bool(cur.rowcount)

    def backfill_entry_committed_at(self, ref: str, committed_at, project_id=None) -> bool:
        """老数据缺提交时间时，同步遇到重复 ref 可回填 committed_at。"""
        if not ref:
            return False
        try:
            committed_at = int(committed_at or 0)
        except (TypeError, ValueError):
            return False
        if committed_at <= 0:
            return False
        with self._lock:
            if project_id is None:
                cur = self._db.execute(
                    "UPDATE report_entries SET committed_at = ? WHERE ref = ? "
                    "AND (committed_at = 0 OR committed_at IS NULL)",
                    (committed_at, ref))
            else:
                cur = self._db.execute(
                    "UPDATE report_entries SET committed_at = ? WHERE project_id = ? AND ref = ? "
                    "AND (committed_at = 0 OR committed_at IS NULL)",
                    (committed_at, project_id, ref))
            self._db.commit()
            return bool(cur.rowcount)

    def update_report_entry(self, eid: int, **fields):
        allowed = {}
        for key in ("day", "title", "content", "tags"):
            if key in fields:
                allowed[key] = fields[key]
        if not allowed:
            return
        sets = ", ".join(f"{k} = ?" for k in allowed)
        with self._lock:
            self._db.execute(f"UPDATE report_entries SET {sets} WHERE id = ?",
                             (*allowed.values(), eid))
            self._db.commit()

    def get_report_entry(self, eid: int):
        with self._lock:
            row = self._db.execute(
                "SELECT e.*, p.name AS project_name FROM report_entries e "
                "LEFT JOIN report_projects p ON p.id = e.project_id WHERE e.id = ?",
                (eid,)).fetchone()
        return dict(row) if row else None

    def report_entries(self, day: str = None, start_day: str = None, end_day: str = None,
                       source: str = None, project_id=None, q: str = None,
                       author: str = None,
                       order: str = "asc", limit: int = None, offset: int = None):
        """按日/区间/来源/项目/作者/关键词查条目，附项目名。"""
        sql = ("SELECT e.*, p.name AS project_name FROM report_entries e "
               "LEFT JOIN report_projects p ON p.id = e.project_id WHERE 1=1")
        args = []
        if day is not None:
            sql += " AND e.day = ?"
            args.append(day)
        if start_day is not None:
            sql += " AND e.day >= ?"
            args.append(start_day)
        if end_day is not None:
            sql += " AND e.day <= ?"
            args.append(end_day)
        if source is not None:
            sql += " AND e.source = ?"
            args.append(source)
        if project_id is not None:
            sql += " AND e.project_id = ?"
            args.append(project_id)
        if author is not None and author != "":
            sql += " AND e.author = ?"
            args.append(author)
        cond, cond_args = like_all(
            ("e.content", "e.title", "e.author", "e.tags", "e.detail"), q)
        if cond:
            sql += " AND " + cond
            args += cond_args
        # 日期优先：最新日期在最上；同日再按提交/记录时间（git 用 committed_at）
        direction = "ASC" if order == "asc" else "DESC"
        sql += (
            f" ORDER BY e.day {direction}, "
            f"COALESCE(NULLIF(e.committed_at, 0), e.created_at) {direction}, "
            f"e.id {direction}"
        )
        if limit is not None:
            sql += " LIMIT ?"
            args.append(limit)
            if offset:
                sql += " OFFSET ?"
                args.append(offset)
        with self._lock:
            rows = self._db.execute(sql, args).fetchall()
        return [dict(r) for r in rows]

    def count_report_entries(self, day: str = None, start_day: str = None, end_day: str = None,
                             source: str = None, project_id=None, q: str = None,
                             author: str = None) -> int:
        sql = "SELECT COUNT(*) AS n FROM report_entries WHERE 1=1"
        args = []
        if day is not None:
            sql += " AND day = ?"
            args.append(day)
        if start_day is not None:
            sql += " AND day >= ?"
            args.append(start_day)
        if end_day is not None:
            sql += " AND day <= ?"
            args.append(end_day)
        if source is not None:
            sql += " AND source = ?"
            args.append(source)
        if project_id is not None:
            sql += " AND project_id = ?"
            args.append(project_id)
        if author is not None and author != "":
            sql += " AND author = ?"
            args.append(author)
        cond, cond_args = like_all(("content", "title", "author", "tags", "detail"), q)
        if cond:
            sql += " AND " + cond
            args += cond_args
        with self._lock:
            row = self._db.execute(sql, args).fetchone()
        return row["n"] if row else 0

    def list_git_authors(self) -> list:
        """已收集到的 git 作者（上传人）列表。"""
        with self._lock:
            rows = self._db.execute(
                "SELECT author, COUNT(*) AS n FROM report_entries "
                "WHERE source = 'git' AND author != '' "
                "GROUP BY author ORDER BY n DESC, author ASC"
            ).fetchall()
        return [dict(r) for r in rows]

    def delete_report_entry(self, eid: int):
        with self._lock:
            self._db.execute("DELETE FROM report_entries WHERE id = ?", (eid,))
            self._db.commit()

    # ---------- 报告（生成结果） ----------

    def save_report(self, kind: str, period: str, content_md: str) -> int:
        with self._lock:
            cur = self._db.execute(
                "INSERT INTO reports (kind, period, content_md, created_at) VALUES (?, ?, ?, ?) "
                "ON CONFLICT(kind, period) DO UPDATE SET content_md = excluded.content_md, "
                "created_at = excluded.created_at",
                (kind, period, content_md, now_ms()))
            self._db.commit()
            return cur.lastrowid

    def get_report(self, kind: str, period: str):
        with self._lock:
            row = self._db.execute(
                "SELECT * FROM reports WHERE kind = ? AND period = ?",
                (kind, period)).fetchone()
        return dict(row) if row else None

    def list_reports(self, kind: str = None, limit: int = 50, q: str = None):
        sql = "SELECT * FROM reports WHERE 1=1"
        args = []
        if kind is not None:
            sql += " AND kind = ?"
            args.append(kind)
        cond, cond_args = like_all(("content_md", "period"), q)
        if cond:
            sql += " AND " + cond
            args += cond_args
        sql += " ORDER BY period DESC LIMIT ?"
        args.append(limit)
        with self._lock:
            rows = self._db.execute(sql, args).fetchall()
        return [dict(r) for r in rows]

    # ---------- 开发日志（一天一篇 Markdown） ----------

    def save_devlog(self, day: str, title: str = None, content: str = None,
                    source: str = None) -> dict:
        """按天写入开发日志：不传的字段保持原值，空正文不计字数。"""
        t = now_ms()
        with self._lock:
            row = self._db.execute(
                "SELECT * FROM devlogs WHERE day = ?", (day,)).fetchone()
            old = dict(row) if row else {}
            new_title = old.get("title", "") if title is None else str(title)[:120]
            new_content = old.get("content", "") if content is None else str(content)
            new_source = old.get("source", "manual") if source is None else source
            self._db.execute(
                "INSERT INTO devlogs (day, title, content, source, word_count,"
                " created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)"
                " ON CONFLICT(day) DO UPDATE SET title = excluded.title,"
                " content = excluded.content, source = excluded.source,"
                " word_count = excluded.word_count, updated_at = excluded.updated_at",
                (day, new_title, new_content, new_source,
                 len(re.sub(r"\s", "", new_content)),
                 old.get("created_at") or t, t))
            self._db.commit()
            row = self._db.execute(
                "SELECT * FROM devlogs WHERE day = ?", (day,)).fetchone()
        return dict(row)

    def get_devlog(self, day: str):
        with self._lock:
            row = self._db.execute(
                "SELECT * FROM devlogs WHERE day = ?", (day,)).fetchone()
        return dict(row) if row else None

    def get_devlog_by_id(self, did: int):
        with self._lock:
            row = self._db.execute(
                "SELECT * FROM devlogs WHERE id = ?", (did,)).fetchone()
        return dict(row) if row else None

    def delete_devlog(self, did: int) -> bool:
        with self._lock:
            cur = self._db.execute("DELETE FROM devlogs WHERE id = ?", (did,))
            self._db.commit()
            return cur.rowcount > 0

    def list_devlogs(self, start_day: str = None, end_day: str = None,
                     q: str = None, has_content: bool = False,
                     limit: int = 60, offset: int = 0):
        """日志列表（不含正文，只给摘要），按日期降序。"""
        sql = ("SELECT id, day, title, source, word_count, created_at, updated_at,"
               " substr(content, 1, 400) AS excerpt FROM devlogs WHERE 1=1")
        args = []
        if start_day is not None:
            sql += " AND day >= ?"
            args.append(start_day)
        if end_day is not None:
            sql += " AND day <= ?"
            args.append(end_day)
        cond, cond_args = like_all(("title", "content"), q)
        if cond:
            sql += " AND " + cond
            args += cond_args
        if has_content:
            sql += " AND word_count > 0"
        sql += " ORDER BY day DESC LIMIT ? OFFSET ?"
        args += [limit, offset]
        with self._lock:
            rows = self._db.execute(sql, args).fetchall()
        from .notes import md_excerpt   # 与笔记卡片同口径：摘要里不带 # / | 等记号
        out = []
        for r in rows:
            d = dict(r)
            d["excerpt"] = md_excerpt(d.get("excerpt") or "", 160)
            out.append(d)
        return out

    def devlog_month_days(self, month: str) -> list:
        """某月（YYYY-MM）写过内容的日期与字数，供月历打点。"""
        with self._lock:
            rows = self._db.execute(
                "SELECT day, word_count, title FROM devlogs"
                " WHERE day LIKE ? AND word_count > 0 ORDER BY day",
                (f"{month}%",)).fetchall()
        return [dict(r) for r in rows]

    # ---------- 剪贴板历史 ----------

    def add_clipboard_item(self, kind: str, content: str, file: str = "",
                           text_preview: str = "", size: int = 0, hash: str = ""):
        """插入剪贴板条目；hash 命中历史记录时不新增，只把该条刷回最前，返回 None。"""
        t = now_ms()
        with self._lock:
            if hash:
                row = self._db.execute(
                    "SELECT id FROM clipboard_items WHERE hash = ? "
                    "ORDER BY created_at DESC, id DESC LIMIT 1", (hash,)).fetchone()
                if row:
                    self._db.execute(
                        "UPDATE clipboard_items SET created_at = ? WHERE id = ?",
                        (t, row["id"]))
                    self._db.commit()
                    return None
            cur = self._db.execute(
                "INSERT INTO clipboard_items (kind, content, file, text_preview, size, "
                "pinned, hash, created_at) VALUES (?, ?, ?, ?, ?, 0, ?, ?)",
                (kind, content, file, text_preview, size, hash, t))
            self._db.commit()
            return cur.lastrowid

    def touch_clipboard_item(self, cid: int) -> int:
        """把已有条目刷到最新（点击历史条目重新复制后调用），返回新的时间戳。"""
        t = now_ms()
        with self._lock:
            self._db.execute("UPDATE clipboard_items SET created_at = ? WHERE id = ?",
                             (t, cid))
            self._db.commit()
        return t

    def _clipboard_row(self, row) -> dict:
        return {
            "id": row["id"], "kind": row["kind"], "content": row["content"],
            "file": row["file"], "text_preview": row["text_preview"],
            "size": row["size"], "pinned": bool(row["pinned"]),
            "created_at": row["created_at"],
        }

    def get_clipboard_item(self, cid: int):
        with self._lock:
            row = self._db.execute(
                "SELECT * FROM clipboard_items WHERE id = ?", (cid,)).fetchone()
        return self._clipboard_row(row) if row else None

    def clipboard_items(self, kind: str = None, q: str = None,
                        limit: int = 50, offset: int = 0):
        sql = "SELECT * FROM clipboard_items WHERE 1=1"
        args = []
        if kind:
            sql += " AND kind = ?"
            args.append(kind)
        cond, cond_args = like_all(("content", "text_preview"), q)
        if cond:
            sql += " AND " + cond
            args += cond_args
        # 置顶在前，其余按时间倒序
        sql += " ORDER BY pinned DESC, created_at DESC, id DESC LIMIT ? OFFSET ?"
        args += [limit, offset]
        with self._lock:
            rows = self._db.execute(sql, args).fetchall()
        return [self._clipboard_row(r) for r in rows]

    def count_clipboard_items(self, kind: str = None, q: str = None) -> int:
        sql = "SELECT COUNT(*) AS n FROM clipboard_items WHERE 1=1"
        args = []
        if kind:
            sql += " AND kind = ?"
            args.append(kind)
        cond, cond_args = like_all(("content", "text_preview"), q)
        if cond:
            sql += " AND " + cond
            args += cond_args
        with self._lock:
            row = self._db.execute(sql, args).fetchone()
        return row["n"] if row else 0

    def set_clipboard_pinned(self, cid: int, pinned: bool):
        with self._lock:
            self._db.execute("UPDATE clipboard_items SET pinned = ? WHERE id = ?",
                             (1 if pinned else 0, cid))
            self._db.commit()

    def delete_clipboard_item(self, cid: int) -> str:
        """删除条目，返回其图片文件相对路径（供调用方删文件，空串表示无）。"""
        with self._lock:
            row = self._db.execute(
                "SELECT file FROM clipboard_items WHERE id = ?", (cid,)).fetchone()
            if not row:
                return ""
            self._db.execute("DELETE FROM clipboard_items WHERE id = ?", (cid,))
            self._db.commit()
        return row["file"] or ""

    def clear_clipboard_items(self, keep_pinned: bool = True) -> list:
        """清空历史（默认保留置顶），返回被删图片的相对路径列表。"""
        sql = "DELETE FROM clipboard_items"
        if keep_pinned:
            sql += " WHERE pinned = 0"
        with self._lock:
            files = [r["file"] for r in self._db.execute(
                f"SELECT file FROM clipboard_items WHERE file != '' "
                f"{'AND pinned = 0' if keep_pinned else ''}").fetchall()]
            self._db.execute(sql)
            self._db.commit()
        return files

    def purge_clipboard(self, before: int) -> list:
        """删除 before（毫秒）之前的非置顶条目，返回被删图片的相对路径列表。"""
        with self._lock:
            files = [r["file"] for r in self._db.execute(
                "SELECT file FROM clipboard_items WHERE created_at < ? AND pinned = 0 "
                "AND file != ''", (before,)).fetchall()]
            cur = self._db.execute(
                "DELETE FROM clipboard_items WHERE created_at < ? AND pinned = 0", (before,))
            self._db.commit()
        return files

    def clipboard_files(self) -> list:
        """库中仍被引用的图片文件相对路径（清理孤儿文件用）。"""
        with self._lock:
            rows = self._db.execute(
                "SELECT file FROM clipboard_items WHERE file != ''").fetchall()
        return [r["file"] for r in rows]

    # ---------- 待办事项 ----------

    def add_todo(self, title: str, notes: str = "", subtasks: str = "[]",
                 priority: int = 1, tags: str = "", due_at=None,
                 remind_at=None, repeat: str = "", pinned: bool = False,
                 source: str = "manual") -> int:
        t = now_ms()
        with self._lock:
            cur = self._db.execute(
                "INSERT INTO todos (title, notes, subtasks, priority, tags, due_at, "
                "remind_at, repeat, pinned, source, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (title, notes or "", subtasks or "[]", int(priority or 1), tags or "",
                 due_at, remind_at, repeat or "", 1 if pinned else 0, source, t, t))
            self._db.commit()
            return cur.lastrowid

    def _todo_row(self, row) -> dict:
        return {
            "id": row["id"], "title": row["title"], "notes": row["notes"],
            "subtasks": row["subtasks"], "done": bool(row["done"]),
            "priority": row["priority"], "tags": row["tags"],
            "due_at": row["due_at"], "remind_at": row["remind_at"],
            "reminded": bool(row["reminded"]), "repeat": row["repeat"],
            "pinned": bool(row["pinned"]), "source": row["source"],
            "created_at": row["created_at"], "updated_at": row["updated_at"],
            "completed_at": row["completed_at"],
        }

    def get_todo(self, tid: int):
        with self._lock:
            row = self._db.execute("SELECT * FROM todos WHERE id = ?", (tid,)).fetchone()
        return self._todo_row(row) if row else None

    def _todo_filters(self, sql: str, args: list, q: str = None,
                      priority=None, tag: str = None):
        cond, cond_args = like_all(("title", "notes"), q)
        if cond:
            sql += " AND " + cond
            args += cond_args
        if priority is not None:
            sql += " AND priority = ?"
            args.append(int(priority))
        if tag:
            # 逗号串精确匹配单个标签：tags='a,b' 时命中 'b' 不误伤 'bc'
            sql += " AND (',' || tags || ',') LIKE ?"
            args.append(f"%,{tag},%")
        return sql, args

    def todos(self, view: str = "all", q: str = None, priority=None,
              tag: str = None, limit: int = 50, offset: int = 0,
              day_end: int = 0):
        """按视图列待办。day_end=明天 0 点的毫秒时间戳（由调用方按本地时区算）。"""
        sql, args = "SELECT * FROM todos WHERE 1=1", []
        if view == "done":
            sql += " AND done = 1"
        elif view == "today":    # 今天到期（含逾期）
            sql += " AND done = 0 AND due_at IS NOT NULL AND due_at < ?"
            args.append(day_end)
        elif view == "upcoming":  # 未来到期 + 无截止
            sql += " AND done = 0 AND (due_at IS NULL OR due_at >= ?)"
            args.append(day_end)
        else:                     # all：全部未完成
            sql += " AND done = 0"
        sql, args = self._todo_filters(sql, args, q, priority, tag)
        if view == "done":
            sql += " ORDER BY completed_at DESC, id DESC LIMIT ? OFFSET ?"
        else:  # 置顶 → 有截止在前按时间升序 → 优先级高在前
            sql += (" ORDER BY pinned DESC, (due_at IS NULL) ASC, due_at ASC, "
                    "priority DESC, created_at DESC LIMIT ? OFFSET ?")
        args += [limit, offset]
        with self._lock:
            rows = self._db.execute(sql, args).fetchall()
        return [self._todo_row(r) for r in rows]

    def count_todos(self, view: str = "all", q: str = None, priority=None,
                    tag: str = None, day_end: int = 0) -> int:
        sql, args = "SELECT COUNT(*) AS n FROM todos WHERE 1=1", []
        if view == "done":
            sql += " AND done = 1"
        elif view == "today":
            sql += " AND done = 0 AND due_at IS NOT NULL AND due_at < ?"
            args.append(day_end)
        elif view == "upcoming":
            sql += " AND done = 0 AND (due_at IS NULL OR due_at >= ?)"
            args.append(day_end)
        else:
            sql += " AND done = 0"
        sql, args = self._todo_filters(sql, args, q, priority, tag)
        with self._lock:
            row = self._db.execute(sql, args).fetchone()
        return row["n"] if row else 0

    def todo_counts(self, day_start: int, day_end: int) -> dict:
        """首页统计：today 含 overdue；upcoming = 未来到期 + 无截止的未完成。"""
        with self._lock:
            row = self._db.execute(
                "SELECT "
                " SUM(CASE WHEN done=0 AND due_at IS NOT NULL AND due_at < ? "
                "     THEN 1 ELSE 0 END) AS today, "
                " SUM(CASE WHEN done=0 AND due_at IS NOT NULL AND due_at < ? "
                "     THEN 1 ELSE 0 END) AS overdue, "
                " SUM(CASE WHEN done=0 AND (due_at IS NULL OR due_at >= ?) "
                "     THEN 1 ELSE 0 END) AS upcoming, "
                " SUM(CASE WHEN done=1 THEN 1 ELSE 0 END) AS done "
                "FROM todos", (day_end, day_start, day_end)).fetchone()
        return {"today": row["today"] or 0, "overdue": row["overdue"] or 0,
                "upcoming": row["upcoming"] or 0, "done": row["done"] or 0}

    def update_todo(self, tid: int, **fields):
        """白名单部分更新；改动截止/提醒时间后重置已提醒标记（重新可提醒）。"""
        allowed = ("title", "notes", "subtasks", "priority", "tags",
                   "due_at", "remind_at", "repeat", "pinned")
        sets, args = [], []
        for k in allowed:
            if k not in fields:
                continue
            v = fields[k]
            if k == "pinned":
                v = 1 if v else 0
            sets.append(f"{k} = ?")
            args.append(v)
        if not sets:
            return self.get_todo(tid)
        if "due_at" in fields or "remind_at" in fields:
            sets.append("reminded = 0")
        sets.append("updated_at = ?")
        args.append(now_ms())
        args.append(tid)
        with self._lock:
            self._db.execute(f"UPDATE todos SET {', '.join(sets)} WHERE id = ?", args)
            self._db.commit()
        return self.get_todo(tid)

    def toggle_todo(self, tid: int):
        """切换完成状态。重复任务完成时不落定，而是滚动到下一次截止。"""
        with self._lock:
            row = self._db.execute("SELECT * FROM todos WHERE id = ?", (tid,)).fetchone()
            if not row:
                return None
            t = now_ms()
            if row["repeat"] and not row["done"]:
                # 重复任务：滚动截止 + 提醒，保持未完成并重置提醒标记
                base = row["due_at"] or t
                next_due = next_repeat_due(row["repeat"], base)
                next_remind = None
                if row["remind_at"]:
                    next_remind = next_repeat_due(row["repeat"], row["remind_at"])
                self._db.execute(
                    "UPDATE todos SET due_at = ?, remind_at = ?, done = 0, reminded = 0, "
                    "completed_at = NULL, updated_at = ? WHERE id = ?",
                    (next_due, next_remind, t, tid))
                # 重复滚动：completed_at 为空进不了「完成待办」，用 source=todo 条目补日报
                self._log_todo_report_locked(row, t)
            elif row["done"]:
                self._db.execute(
                    "UPDATE todos SET done = 0, completed_at = NULL, updated_at = ? "
                    "WHERE id = ?", (t, tid))
            else:
                # 普通完成：只靠 todos 表进「完成待办」，不写 manual 条目（避免双显）
                self._db.execute(
                    "UPDATE todos SET done = 1, completed_at = ?, reminded = 1, "
                    "updated_at = ? WHERE id = ?", (t, t, tid))
            self._db.commit()
        return self.get_todo(tid)

    def _log_todo_report_locked(self, row, at_ms: int) -> None:
        """重复任务本次完成写入日报（source=todo，不进「我的记录」）。
        备注放 content，便于日报卡片直接展示。调用方须已持有 self._lock。"""
        import datetime
        day = datetime.datetime.fromtimestamp(at_ms / 1000).strftime("%Y-%m-%d")
        title = row["title"] or ""
        notes = (row["notes"] or "").strip()
        content = notes if notes else title
        try:
            self._db.execute(
                "INSERT INTO report_entries "
                "(day, project_id, source, title, content, tags, detail, ref, author, "
                " committed_at, created_at) "
                "VALUES (?, NULL, 'todo', ?, ?, ?, ?, ?, '', 0, ?)",
                (day, title, content,
                 row["tags"] or "", notes,
                 f"todo-{row['id']}-{at_ms}", at_ms))
        except sqlite3.IntegrityError:
            pass

    def end_todo_repeat(self, tid: int):
        """结束重复：清除规则并标记完成，不再滚动。"""
        with self._lock:
            row = self._db.execute("SELECT * FROM todos WHERE id = ?", (tid,)).fetchone()
            if not row:
                return None
            t = now_ms()
            self._db.execute(
                "UPDATE todos SET repeat = '', done = 1, completed_at = ?, "
                "reminded = 1, updated_at = ? WHERE id = ?",
                (t, t, tid))
            # done=1 + completed_at 已进「完成待办」，不写 manual 条目
            self._db.commit()
        return self.get_todo(tid)

    def set_todo_pinned(self, tid: int, pinned: bool):
        return self.update_todo(tid, pinned=pinned)

    def delete_todo(self, tid: int) -> bool:
        with self._lock:
            cur = self._db.execute("DELETE FROM todos WHERE id = ?", (tid,))
            self._db.commit()
        return cur.rowcount > 0

    def clear_done_todos(self) -> int:
        with self._lock:
            cur = self._db.execute("DELETE FROM todos WHERE done = 1")
            self._db.commit()
        return cur.rowcount

    def due_todo_reminders(self, now: int = None) -> list:
        """到提醒时间且尚未提醒过的未完成待办（调度器扫描用）。"""
        now = now or now_ms()
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM todos WHERE done = 0 AND remind_at IS NOT NULL "
                "AND remind_at <= ? AND reminded = 0 "
                "ORDER BY remind_at ASC LIMIT 20", (now,)).fetchall()
        return [self._todo_row(r) for r in rows]

    def todo_notice_items(self, now: int = None, limit: int = 8) -> list:
        """应用内「系统通知」面板：已触发提醒或已逾期的未完成待办。"""
        now = now or now_ms()
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM todos WHERE done = 0 AND ("
                "  (remind_at IS NOT NULL AND remind_at <= ? AND reminded = 1) "
                "  OR (due_at IS NOT NULL AND due_at < ?)"
                ") ORDER BY "
                "CASE WHEN remind_at IS NOT NULL AND reminded = 1 THEN 0 ELSE 1 END, "
                "COALESCE(remind_at, due_at) ASC LIMIT ?",
                (now, now, limit)).fetchall()
        return [self._todo_row(r) for r in rows]

    def completed_todos_between(self, start_ms: int, end_ms: int, limit: int = 100) -> list:
        """区间内完成的待办（按完成时间升序），用于回顾统计与日报汇总。"""
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM todos WHERE done = 1 AND completed_at IS NOT NULL "
                "AND completed_at >= ? AND completed_at < ? "
                "ORDER BY completed_at ASC LIMIT ?",
                (start_ms, end_ms, limit)).fetchall()
        return [self._todo_row(r) for r in rows]

    def todo_day_bounds(self, day: str) -> tuple:
        """本地日 'YYYY-MM-DD' → (day_start_ms, next_day_start_ms)。"""
        import datetime as _dt
        d = _dt.datetime.strptime(day, "%Y-%m-%d")
        start = int(d.timestamp() * 1000)
        end = int((d + _dt.timedelta(days=1)).timestamp() * 1000)
        return start, end

    def stats_summary(self, start_ms: int, end_ms: int) -> dict:
        """区间回顾：记录/提交/待办/故障，供首页与导出使用。"""
        import datetime as _dt
        start_d = _dt.datetime.fromtimestamp(start_ms / 1000).strftime("%Y-%m-%d")
        end_d = _dt.datetime.fromtimestamp((end_ms - 1) / 1000).strftime("%Y-%m-%d")
        # 逾期只能以「现在」为界：回顾本周时区间末还在未来，
        # 直接用 end_ms 会把今天晚些才到期的待办算成逾期
        overdue_ms = min(now_ms(), end_ms)
        with self._lock:
            ent = self._db.execute(
                "SELECT "
                " SUM(CASE WHEN source='manual' THEN 1 ELSE 0 END) AS manual, "
                " SUM(CASE WHEN source!='manual' THEN 1 ELSE 0 END) AS git, "
                " COUNT(*) AS total "
                "FROM report_entries WHERE day >= ? AND day <= ?",
                (start_d, end_d)).fetchone()
            todo = self._db.execute(
                "SELECT "
                " SUM(CASE WHEN done=1 AND completed_at >= ? AND completed_at < ? "
                "     THEN 1 ELSE 0 END) AS done, "
                " SUM(CASE WHEN created_at >= ? AND created_at < ? THEN 1 ELSE 0 END) AS created, "
                " SUM(CASE WHEN done=0 AND due_at IS NOT NULL AND due_at < ? THEN 1 ELSE 0 END) AS overdue "
                "FROM todos",
                (start_ms, end_ms, start_ms, end_ms, overdue_ms)).fetchone()
            inc = self._db.execute(
                "SELECT COUNT(*) AS n FROM incidents WHERE start_time >= ? AND start_time < ?",
                (start_ms, end_ms)).fetchone()
            reports = self._db.execute(
                "SELECT COUNT(*) AS n FROM reports WHERE created_at >= ? AND created_at < ?",
                (start_ms, end_ms)).fetchone()
            projects = self._db.execute(
                "SELECT COUNT(DISTINCT project_id) AS n FROM report_entries "
                "WHERE day >= ? AND day <= ? AND project_id IS NOT NULL",
                (start_d, end_d)).fetchone()
        return {
            "start_ms": start_ms, "end_ms": end_ms,
            "start_day": start_d, "end_day": end_d,
            "manual": ent["manual"] or 0,
            "git": ent["git"] or 0,
            "entries": ent["total"] or 0,
            "projects": projects["n"] or 0,
            "todos_done": todo["done"] or 0,
            "todos_created": todo["created"] or 0,
            "todos_overdue": todo["overdue"] or 0,
            "incidents": inc["n"] or 0,
            "reports": reports["n"] or 0,
        }

    def stats_series(self, start_day: str, end_day: str) -> list:
        """按天序列：manual/git/记录数 + 当日完成待办，用于回顾曲线。"""
        import datetime as _dt
        s = _dt.datetime.strptime(start_day, "%Y-%m-%d").date()
        e = _dt.datetime.strptime(end_day, "%Y-%m-%d").date()
        days = []
        d = s
        while d <= e:
            ds = d.strftime("%Y-%m-%d")
            d0, d1 = self.todo_day_bounds(ds)
            with self._lock:
                ent = self._db.execute(
                    "SELECT "
                    " SUM(CASE WHEN source='manual' THEN 1 ELSE 0 END) AS manual, "
                    " SUM(CASE WHEN source!='manual' THEN 1 ELSE 0 END) AS git "
                    "FROM report_entries WHERE day = ?", (ds,)).fetchone()
                td = self._db.execute(
                    "SELECT COUNT(*) AS n FROM todos WHERE done=1 "
                    "AND completed_at >= ? AND completed_at < ?", (d0, d1)).fetchone()
            days.append({
                "day": ds,
                "manual": ent["manual"] or 0,
                "git": ent["git"] or 0,
                "entries": (ent["manual"] or 0) + (ent["git"] or 0),
                "todos_done": td["n"] or 0,
            })
            d += _dt.timedelta(days=1)
        return days

    def notice_timeline(self, limit: int = 40) -> list:
        """通知中心时间线：故障/恢复、报告生成、待办提醒/逾期，统一倒序。"""
        items = []
        with self._lock:
            for i in self._db.execute(
                    "SELECT i.*, m.name AS monitor_name FROM incidents i "
                    "LEFT JOIN monitors m ON m.id = i.monitor_id "
                    "ORDER BY i.start_time DESC LIMIT ?", (limit,)).fetchall():
                items.append({
                    "id": f"inc-{i['id']}",
                    "kind": "incident",
                    "title": f"网站监听异常 - {i['monitor_name'] or ('#' + str(i['monitor_id']))}",
                    "body": (i["message"] or "")[:80],
                    "time": i["start_time"],
                    "href": "#/sites",
                    "status": "error",
                })
                if i["end_time"]:
                    items.append({
                        "id": f"inc-up-{i['id']}",
                        "kind": "incident_up",
                        "title": f"网站监听恢复 - {i['monitor_name'] or ('#' + str(i['monitor_id']))}",
                        "body": "",
                        "time": i["end_time"],
                        "href": "#/sites",
                        "status": "success",
                    })
            for r in self._db.execute(
                    "SELECT kind, period, created_at FROM reports "
                    "ORDER BY created_at DESC LIMIT ?", (max(8, limit // 3),)).fetchall():
                what = "日报" if r["kind"] == "daily" else "周报"
                items.append({
                    "id": f"rep-{r['kind']}-{r['period']}",
                    "kind": "report",
                    "title": f"{what}已生成 · {r['period']}",
                    "body": "",
                    "time": r["created_at"],
                    "href": "#/generate",
                    "status": "processing",
                })
            now = now_ms()
            for t in self._db.execute(
                    "SELECT id, title, notes, remind_at, due_at FROM todos "
                    "WHERE done = 0 AND ("
                    "  (remind_at IS NOT NULL AND remind_at <= ? AND reminded = 1) "
                    "  OR (due_at IS NOT NULL AND due_at < ?)"
                    ") ORDER BY COALESCE(remind_at, due_at) DESC LIMIT ?",
                    (now, now, max(8, limit // 3))).fetchall():
                ms = t["remind_at"] or t["due_at"]
                overdue = t["due_at"] is not None and t["due_at"] < now
                items.append({
                    "id": f"todo-{t['id']}",
                    "kind": "todo",
                    "title": f"待办{'逾期' if overdue else '提醒'} - {t['title']}",
                    "body": (t["notes"] or "")[:60],
                    "time": ms or now,
                    "href": "#/todo",
                    "status": "warning" if overdue else "processing",
                })
        items.sort(key=lambda x: x["time"] or 0, reverse=True)
        return items[:limit]

    def export_bundle(self) -> dict:
        """导出业务数据（不含剪贴板图片二进制与密钥）。"""
        with self._lock:
            monitors = [dict(r) for r in self._db.execute(
                "SELECT * FROM monitors ORDER BY id").fetchall()]
            for m in monitors:
                try:
                    m["config"] = json.loads(m["config"] or "{}")
                except ValueError:
                    m["config"] = {}
                m["notify"] = bool(m["notify"])
                m["active"] = bool(m["active"])
            entries = [dict(r) for r in self._db.execute(
                "SELECT * FROM report_entries ORDER BY day, created_at").fetchall()]
            reports = [{
                "kind": r["kind"], "period": r["period"],
                "content_md": r["content_md"], "created_at": r["created_at"],
            } for r in self._db.execute(
                "SELECT * FROM reports ORDER BY created_at").fetchall()]
            todos = [self._todo_row(r) for r in self._db.execute(
                "SELECT * FROM todos ORDER BY created_at").fetchall()]
            projects = [dict(r) for r in self._db.execute(
                "SELECT id, name, path, active, author_filter, created_at "
                "FROM report_projects ORDER BY id").fetchall()]
            incidents = [dict(r) for r in self._db.execute(
                "SELECT * FROM incidents ORDER BY start_time DESC LIMIT 500").fetchall()]
            devlogs = [dict(r) for r in self._db.execute(
                "SELECT * FROM devlogs ORDER BY day").fetchall()]
            notes = [self._note_row(r) for r in self._db.execute(
                "SELECT * FROM notes ORDER BY updated_at DESC").fetchall()]
            attachments = [dict(r) for r in self._db.execute(
                "SELECT id, note_uid, sha256, kind, name, caption, position, "
                "created_at FROM attachments WHERE deleted_at IS NULL "
                "ORDER BY note_uid, position").fetchall()]
            notify = self.get_setting("notify", {}) or {}
            if isinstance(notify, dict):
                mail = dict(notify.get("email") or {})
                if mail.get("password"):
                    mail["password"] = "***"
                if mail.get("api_key"):
                    mail["api_key"] = "***"
                notify = {**notify, "email": mail}
            report_cfg = self.get_setting("report", {}) or {}
            if isinstance(report_cfg, dict):
                llm = dict(report_cfg.get("llm") or {})
                if llm.get("api_key"):
                    llm["api_key"] = "***"
                report_cfg = {**report_cfg, "llm": llm}
            profile = self.get_setting("profile", {}) or {}
        return {
            "app": "daymark",
            "version": "2.0.0",
            "exported_at": now_ms(),
            "profile": {k: v for k, v in (profile or {}).items() if k != "avatar"},
            "monitors": monitors,
            "report_projects": projects,
            "report_entries": entries,
            "reports": reports,
            "todos": todos,
            "incidents": incidents,
            "devlogs": devlogs,
            "notes": notes,
            "attachments": attachments,
            "settings": {
                "notify": notify,
                "report": report_cfg,
                "retention_days": self.get_setting("retention_days", 30),
            },
        }

    def export_markdown(self) -> str:
        """人可读导出：工作记录按日汇总 + 待办 + 报告存档索引。"""
        import datetime as _dt
        lines = ["# 日迹 Daymark 数据导出", "",
                 f"导出时间：{_dt.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}", ""]
        with self._lock:
            open_todos = [self._todo_row(r) for r in self._db.execute(
                "SELECT * FROM todos WHERE done = 0 ORDER BY "
                "pinned DESC, (due_at IS NULL) ASC, due_at ASC").fetchall()]
            done_todos = [self._todo_row(r) for r in self._db.execute(
                "SELECT * FROM todos WHERE done = 1 AND completed_at IS NOT NULL "
                "ORDER BY completed_at DESC LIMIT 200").fetchall()]
            days = [r["day"] for r in self._db.execute(
                "SELECT DISTINCT day FROM report_entries ORDER BY day DESC").fetchall()]
            for day in days:
                lines.append(f"## {day}")
                for e in self._db.execute(
                        "SELECT * FROM report_entries WHERE day = ? ORDER BY created_at",
                        (day,)).fetchall():
                    body = (e["content"] or "").strip().replace("\n", " ")
                    if e["source"] != "manual":
                        repo = (e["title"] or "").strip()
                        lines.append(f"- [Git] {repo}｜{body}" if repo else f"- [Git] {body}")
                        continue
                    lines.append(f"- [随手记] {e['title'] or body[:40]}")
                    if body:
                        lines.append(f"  - {body[:120]}")
                d0, d1 = self.todo_day_bounds(day)
                for t in done_todos:
                    if d0 <= (t["completed_at"] or 0) < d1:
                        lines.append(f"- [待办完成] {t['title']}")
                lines.append("")
            if open_todos:
                lines.append("## 待办（未完成）")
                for t in open_todos:
                    lines.append(f"- {t['title']}")
                lines.append("")
            if done_todos:
                lines.append("## 待办（已完成）")
                for t in done_todos:
                    stamp = ""
                    if t.get("completed_at"):
                        stamp = _dt.datetime.fromtimestamp(
                            t["completed_at"] / 1000).strftime(" %Y-%m-%d")
                    lines.append(f"- {t['title']}{stamp}")
                lines.append("")
            reps = self._db.execute(
                "SELECT kind, period, created_at FROM reports ORDER BY created_at DESC LIMIT 30"
            ).fetchall()
            if reps:
                lines.append("## 报告存档")
                for r in reps:
                    what = "日报" if r["kind"] == "daily" else "周报"
                    lines.append(f"- {what} · {r['period']}")
                lines.append("")
        return "\n".join(lines).strip() + "\n"

    def mark_todo_reminded(self, tid: int):
        with self._lock:
            self._db.execute("UPDATE todos SET reminded = 1 WHERE id = ?", (tid,))
            self._db.commit()

    def todo_today_summary(self, day_end: int) -> dict:
        """热键小窗速览：今日数量 / 逾期数量 / 最近一条（截止最早的未完成）。"""
        counts = self.todo_counts(day_end - 86400000, day_end)
        with self._lock:
            row = self._db.execute(
                "SELECT title, due_at FROM todos WHERE done = 0 AND due_at IS NOT NULL "
                "ORDER BY due_at ASC LIMIT 1").fetchone()
        return {
            "today": counts["today"], "overdue": counts["overdue"],
            "next": {"title": row["title"], "due_at": row["due_at"]}
            if row else None,
        }

    def search_todos(self, q: str, limit: int = 6) -> list:
        """全局搜索：标题/备注模糊匹配，未完成在前。"""
        q = (q or "").strip()
        if not q:
            return []
        cond, cond_args = like_all(("title", "notes"), q)
        with self._lock:
            rows = self._db.execute(
                f"SELECT * FROM todos WHERE {cond} "
                "ORDER BY done ASC, updated_at DESC LIMIT ?",
                (*cond_args, limit)).fetchall()
        return [self._todo_row(r) for r in rows]

    # ---------- 笔记 ----------

    @staticmethod
    def _note_word_count(body: str) -> int:
        return len(re.sub(r"\s", "", body or ""))

    @staticmethod
    def _note_row(row) -> dict:
        d = dict(row)
        d["pinned"] = bool(d.get("pinned"))
        d["deleted"] = d.get("deleted_at") is not None
        wc = d.get("word_count")
        if wc is None:
            d["word_count"] = Storage._note_word_count(d.get("body") or "")
        return d

    def _hlc_next(self) -> int:
        """混合逻辑钟：max(当前毫秒, 上次值+1)。本机时钟被 NTP 回拨也不会产生倒退的 rev_at。"""
        prev = 0
        try:
            row = self._db.execute(
                "SELECT value FROM sync_state WHERE key = 'hlc_last'").fetchone()
            if row:
                prev = int(row["value"] or 0)
        except (sqlite3.Error, ValueError):
            prev = 0
        val = max(now_ms(), prev + 1)
        self._db.execute(
            "INSERT INTO sync_state (key, value) VALUES ('hlc_last', ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (str(val),))
        return val

    def sync_device_id(self) -> str:
        """本机在同步空间的身份：主机名 + 随机尾巴，生成一次永久使用。
        每次本机写入都盖上它——空 device_id 在 LWW 平局（同一毫秒）裁决里
        必输给任何非空串，会导致"自己的写在自己的库里被静默丢掉"。"""
        v = self.get_sync_state("device_id")
        if v:
            return v
        import socket
        import uuid
        name = f"{socket.gethostname() or 'device'}-{uuid.uuid4().hex[:6]}"
        self.set_sync_state("device_id", name)
        return name

    def add_note(self, title: str = "", body: str = "", tags="", day: str = "",
                 pinned: bool = False, device_id: str = None, uid=None,
                 rev=None, rev_at=None, created_at=None, updated_at=None,
                 deleted_at=None) -> dict:
        """新建笔记。rev/rev_at/uid/device_id 参数供同步按远端原样落库；
        本地创建不用传（自动盖本机设备戳）。"""
        import uuid
        t = now_ms()
        if isinstance(tags, (list, tuple)):
            tags = ",".join(str(x).strip() for x in tags if str(x).strip())
        note_uid = uid or str(uuid.uuid4())
        if device_id is None:
            device_id = self.sync_device_id()
        with self._lock:
            if rev_at is None:
                rev_at = self._hlc_next()
            self._db.execute(
                "INSERT INTO notes (uid, title, body, tags, day, pinned, word_count, "
                "device_id, rev, rev_at, created_at, updated_at, deleted_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (note_uid, (title or "").strip()[:200], body or "",
                 (tags or "").strip()[:500], (day or "").strip(), 1 if pinned else 0,
                 self._note_word_count(body or ""), device_id or "",
                 rev if rev is not None else 1, rev_at,
                 created_at or t, updated_at or t, deleted_at))
            self._db.commit()
        return self.get_note(note_uid)

    def get_note(self, uid: str, row_by: str = "uid"):
        with self._lock:
            row = self._db.execute(
                "SELECT * FROM notes WHERE uid = ?", (uid,)).fetchone()
        return self._note_row(row) if row else None

    def update_note(self, uid: str, title=None, body=None, tags=None,
                    day=None, pinned=None) -> dict:
        """本地编辑：rev+1、rev_at 走混合逻辑钟。返回更新后的笔记，不存在返回 None。"""
        sets, args = [], []
        if title is not None:
            sets.append("title = ?")
            args.append(str(title).strip()[:200])
        if body is not None:
            sets.append("body = ?")
            args.append(str(body))
            sets.append("word_count = ?")
            args.append(self._note_word_count(str(body)))
        if tags is not None:
            t = ",".join(str(x).strip() for x in tags) if isinstance(tags, (list, tuple)) \
                else str(tags)
            sets.append("tags = ?")
            args.append(t.strip()[:500])
        if day is not None:
            sets.append("day = ?")
            args.append(str(day).strip())
        if pinned is not None:
            sets.append("pinned = ?")
            args.append(1 if pinned else 0)
        if not sets:
            return self.get_note(uid)
        with self._lock:
            rev_at = self._hlc_next()
            row = self._db.execute("SELECT rev FROM notes WHERE uid = ?", (uid,)).fetchone()
            if row is None:
                return None
            sets += ["rev = ?", "rev_at = ?", "updated_at = ?", "device_id = ?"]
            args += [row["rev"] + 1, rev_at, now_ms(), self.sync_device_id()]
            self._db.execute(f"UPDATE notes SET {', '.join(sets)} WHERE uid = ?",
                             (*args, uid))
            self._db.commit()
        return self.get_note(uid)

    def delete_note(self, uid: str):
        """删除 = 写墓碑（参与 LWW，同步到哪台都不会复活）。"""
        with self._lock:
            row = self._db.execute(
                "SELECT rev FROM notes WHERE uid = ? AND deleted_at IS NULL", (uid,)).fetchone()
            if row is None:
                return None
            rev_at = self._hlc_next()
            t = now_ms()
            self._db.execute(
                "UPDATE notes SET deleted_at = ?, rev = rev + 1, rev_at = ?, "
                "updated_at = ?, device_id = ? WHERE uid = ?",
                (t, rev_at, t, self.sync_device_id(), uid))
            # 附件跟着笔记一起走：不递减 refs 的话这些字节永远被当作还在用，回收不掉
            atts = self._db.execute(
                "SELECT sha256 FROM attachments "
                "WHERE note_uid = ? AND deleted_at IS NULL", (uid,)).fetchall()
            if atts:
                att_rev = self._hlc_next()
                self._db.execute(
                    "UPDATE attachments SET deleted_at = ?, rev_at = ?, device_id = ? "
                    "WHERE note_uid = ? AND deleted_at IS NULL",
                    (t, att_rev, self.sync_device_id(), uid))
                for a in atts:
                    self._blob_ref(a["sha256"], -1)
            self._db.commit()
        return self.get_note(uid)

    def _note_filters(self, view: str, q: str, tag: str, args: list) -> str:
        conds = []
        view = view or "all"
        if view == "today":
            import datetime as _dt
            start = int(_dt.datetime.combine(_dt.date.today(),
                                             _dt.time.min).timestamp() * 1000)
            conds.append("updated_at >= ?")
            args.append(start)
        elif view == "recent7":
            conds.append("updated_at >= ?")
            args.append(now_ms() - 7 * 86_400_000)
        if tag:
            # 标签独立于 view 生效：任意视图（全部/今天/近7天）下都可叠加标签筛选
            conds.append("(',' || tags || ',') LIKE ?")
            args.append(f"%,{tag},%")
        if q:
            cond, cond_args = like_all(("title", "body", "tags"), q)
            conds.append(cond)
            args.extend(cond_args)
        return (" AND " + " AND ".join(conds)) if conds else ""

    def notes(self, view: str = "all", q: str = None, tag: str = None,
              limit: int = 50, offset: int = 0) -> list:
        args: list = []
        where = self._note_filters(view, q, tag, args)
        with self._lock:
            rows = self._db.execute(
                f"SELECT * FROM notes WHERE deleted_at IS NULL{where} "
                "ORDER BY pinned DESC, updated_at DESC LIMIT ? OFFSET ?",
                (*args, max(1, int(limit)), max(0, int(offset)))).fetchall()
        return [self._note_row(r) for r in rows]

    def count_notes(self, view: str = "all", q: str = None, tag: str = None) -> int:
        args: list = []
        where = self._note_filters(view, q, tag, args)
        with self._lock:
            row = self._db.execute(
                f"SELECT COUNT(*) AS n FROM notes WHERE deleted_at IS NULL{where}",
                args).fetchone()
        return row["n"] if row else 0

    def note_file_counts(self) -> dict:
        """各笔记的非图片附件数（列表徽标用）：一条聚合查询替代逐篇 N+1。"""
        with self._lock:
            rows = self._db.execute(
                "SELECT note_uid, COUNT(*) AS n FROM attachments "
                "WHERE deleted_at IS NULL AND kind != 'image' "
                "GROUP BY note_uid").fetchall()
        return {r["note_uid"]: r["n"] for r in rows}

    def note_tags(self, limit: int = 50) -> list:
        """笔记标签清单（带使用数），按使用数降序。"""
        with self._lock:
            rows = self._db.execute(
                "SELECT tags FROM notes WHERE deleted_at IS NULL AND tags != ''").fetchall()
        counts: dict = {}
        for r in rows:
            for t in str(r["tags"] or "").split(","):
                t = t.strip()
                if t:
                    counts[t] = counts.get(t, 0) + 1
        out = [{"tag": k, "count": v} for k, v in counts.items()]
        out.sort(key=lambda x: (-x["count"], x["tag"]))
        return out[:limit]

    def search_notes(self, q: str, limit: int = 6) -> list:
        q = (q or "").strip()
        if not q:
            return []
        args: list = []
        cond, cond_args = like_all(("title", "body", "tags"), q)
        with self._lock:
            rows = self._db.execute(
                f"SELECT * FROM notes WHERE deleted_at IS NULL AND {cond} "
                "ORDER BY updated_at DESC LIMIT ?", (*cond_args, *args, limit)).fetchall()
        return [self._note_row(r) for r in rows]

    # ---------- 笔记附件 / 内容寻址 blob ----------

    def get_blob(self, sha256: str):
        with self._lock:
            row = self._db.execute(
                "SELECT * FROM blobs WHERE sha256 = ?", (sha256,)).fetchone()
        return dict(row) if row else None

    def ensure_blob(self, sha256: str, size=None, mime="", ext="",
                    rel_path="", download_state=None):
        """blob 行不存在则建（同步合并附件可能先于字节到达本机）；
        已存在则只补空缺的元数据，绝不覆盖本机的上传/下载状态。"""
        with self._lock:
            row = self._db.execute(
                "SELECT * FROM blobs WHERE sha256 = ?", (sha256,)).fetchone()
            if row is None:
                self._db.execute(
                    "INSERT INTO blobs (sha256, size, mime, ext, rel_path, download_state, "
                    "created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (sha256, int(size or 0), mime or "", ext or "", rel_path or "",
                     download_state or "missing", now_ms()))
                self._db.commit()
                return self.get_blob(sha256)
            fixes = {}
            if not row["size"] and size:
                fixes["size"] = int(size)
            if not row["mime"] and mime:
                fixes["mime"] = mime
            if not row["ext"] and ext:
                fixes["ext"] = ext
            if not row["rel_path"] and rel_path:
                fixes["rel_path"] = rel_path
            if fixes:
                self._db.execute(
                    f"UPDATE blobs SET {', '.join(k + ' = ?' for k in fixes)} WHERE sha256 = ?",
                    (*fixes.values(), sha256))
                self._db.commit()
                return self.get_blob(sha256)
            return dict(row)

    def set_blob_upload(self, sha256: str, state: str, error: str = None,
                        upload_id=None, part_size=None, parts_total=None,
                        remote_key=None):
        with self._lock:
            self._db.execute(
                "UPDATE blobs SET upload_state = ?, last_error = ?, upload_id = ?, "
                "part_size = ?, parts_total = ?, attempts = 0, next_at = 0, "
                "remote_key = COALESCE(?, remote_key) WHERE sha256 = ?",
                (state, error, upload_id, part_size, parts_total, remote_key, sha256))
            self._db.commit()

    def blobs_missing(self, limit: int = 500) -> list:
        """登记了但本地没有字节的 blob（合并远端快照后产生）。"""
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM blobs WHERE download_state = 'missing' LIMIT ?",
                (max(1, int(limit)),)).fetchall()
        return [dict(r) for r in rows]

    def blob_upload_fail(self, sha256: str, error: str):
        """上传失败：指数退避（30s 起，翻倍封顶 1h）。"""
        with self._lock:
            row = self._db.execute(
                "SELECT attempts FROM blobs WHERE sha256 = ?", (sha256,)).fetchone()
            attempts = (row["attempts"] + 1) if row else 1
            delay = min(30_000 * (2 ** min(attempts - 1, 8)), 3_600_000)
            self._db.execute(
                "UPDATE blobs SET upload_state = 'error', last_error = ?, attempts = ?, "
                "next_at = ? WHERE sha256 = ?", (error[:500], attempts, now_ms() + delay,
                                                 sha256))
            self._db.commit()

    def pending_upload_blobs(self) -> list:
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM blobs WHERE refs > 0 AND upload_state IN ('local', 'error') "
                "AND download_state = 'present' AND next_at <= ? ORDER BY size ASC",
                (now_ms(),)).fetchall()
        return [dict(r) for r in rows]

    def set_blob_download(self, sha256: str, state: str, error: str = None):
        with self._lock:
            self._db.execute(
                "UPDATE blobs SET download_state = ?, last_error = ? WHERE sha256 = ?",
                (state, error, sha256))
            self._db.commit()

    def blob_download_fail(self, sha256: str, error: str):
        with self._lock:
            row = self._db.execute(
                "SELECT attempts FROM blobs WHERE sha256 = ?", (sha256,)).fetchone()
            attempts = (row["attempts"] + 1) if row else 1
            delay = min(30_000 * (2 ** min(attempts - 1, 8)), 3_600_000)
            self._db.execute(
                "UPDATE blobs SET download_state = 'error', last_error = ?, attempts = ?, "
                "next_at = ? WHERE sha256 = ?", (error[:500], attempts, now_ms() + delay,
                                                 sha256))
            self._db.commit()

    def pending_download_blobs(self, limit: int = 10) -> list:
        """自动补拉队列：pending（图片小文件，也包含用户点了「拉取」的大图/视频）
        + 到了退避时间的 error（与上传队列同一套自动重试语义）。"""
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM blobs WHERE (download_state = 'pending' "
                "OR (download_state = 'error' AND next_at <= ?)) "
                "ORDER BY size ASC LIMIT ?", (now_ms(), max(1, int(limit)))).fetchall()
        return [dict(r) for r in rows]

    def requested_download_blobs(self, limit: int = 10) -> list:
        """历史遗留状态：8556c9b 之前用户点「拉取」写的是 requested，现在的
        request_blob_download 只置 pending。老库里可能还留着 requested 行，
        这个查询得继续跟着下载队列跑，别当死代码删。"""
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM blobs WHERE download_state = 'requested' "
                "ORDER BY size ASC LIMIT ?", (max(1, int(limit)),)).fetchall()
        return [dict(r) for r in rows]

    def request_blob_download(self, sha256: str) -> bool:
        with self._lock:
            cur = self._db.execute(
                "UPDATE blobs SET download_state = 'pending', next_at = 0 "
                "WHERE sha256 = ? AND download_state IN ('missing', 'error')", (sha256,))
            self._db.commit()
            return cur.rowcount > 0

    def blob_state_counts(self) -> dict:
        """设置页与笔记页的状态汇总：待传/待拉/已上云的数量与字节。

        待上传 = 本机有字节、还没上云（从云端合并来的"只有元数据"的行不算，
        它们没有字节可传，属于待拉取一侧，否则数字永远清不了零）。
        待拉取 = 已排队等待下载的（pending/requested；missing 是视频等需手动
        点拉取的，不算自动队列的债，在附件卡片上单独特效）。"""
        with self._lock:
            r1 = self._db.execute(
                "SELECT COUNT(*) AS n, COALESCE(SUM(size), 0) AS b FROM blobs "
                "WHERE refs > 0 AND upload_state IN ('local', 'error') "
                "AND download_state = 'present'").fetchone()
            r2 = self._db.execute(
                "SELECT COUNT(*) AS n, COALESCE(SUM(size), 0) AS b FROM blobs "
                "WHERE download_state IN ('pending', 'requested')").fetchone()
            r3 = self._db.execute(
                "SELECT COUNT(*) AS n FROM blobs WHERE upload_state = 'remote'").fetchone()
            r4 = self._db.execute("SELECT COUNT(*) AS n FROM blobs").fetchone()
        return {"to_upload": r1["n"], "to_upload_bytes": r1["b"],
                "to_download": r2["n"], "to_download_bytes": r2["b"],
                "remote_ok": r3["n"], "total": r4["n"]}

    def unreferenced_blobs(self) -> list:
        """refs 归零的 blob：附件或笔记删掉后留下的、还占着本机磁盘的孤儿。"""
        with self._lock:
            rows = self._db.execute(
                "SELECT sha256, size, rel_path FROM blobs "
                "WHERE refs <= 0 AND rel_path <> '' ORDER BY size DESC").fetchall()
        return [dict(r) for r in rows]

    def delete_blobs(self, shas: list) -> int:
        if not shas:
            return 0
        with self._lock:
            self._db.executemany("DELETE FROM blobs WHERE sha256 = ?",
                                 [(s,) for s in shas])
            self._db.commit()
        return len(shas)

    def note_attachments(self, uid: str, include_deleted: bool = False) -> list:
        """附件列表，联 blob 带上大小与上传/下载状态（前端卡片状态机用）。"""
        sql = ("SELECT a.*, b.size AS size, b.mime AS mime, "
               "b.upload_state AS upload_state, b.download_state AS download_state "
               "FROM attachments a LEFT JOIN blobs b ON b.sha256 = a.sha256 "
               "WHERE a.note_uid = ?")
        if not include_deleted:
            sql += " AND a.deleted_at IS NULL"
        sql += " ORDER BY a.position ASC, a.created_at ASC"
        with self._lock:
            rows = self._db.execute(sql, (uid,)).fetchall()
        return [dict(r) for r in rows]

    def get_attachment(self, aid: str):
        with self._lock:
            row = self._db.execute(
                "SELECT * FROM attachments WHERE id = ?", (aid,)).fetchone()
        return dict(row) if row else None

    def attachment_by_sha(self, uid: str, sha256: str):
        with self._lock:
            row = self._db.execute(
                "SELECT * FROM attachments WHERE note_uid = ? AND sha256 = ?",
                (uid, sha256)).fetchone()
        return dict(row) if row else None

    def _blob_ref(self, sha256: str, delta: int):
        self._db.execute("UPDATE blobs SET refs = MAX(0, refs + ?) WHERE sha256 = ?",
                         (delta, sha256))

    def add_attachment(self, note_uid: str, sha256: str, kind: str = "file",
                       name: str = "", caption: str = "", position: int = 0,
                       device_id: str = None, aid=None, rev_at=None,
                       created_at=None) -> dict:
        """挂附件。同一 (note_uid, sha256) 已存在（含墓碑）时直接返回既有行，refs 不重复加。"""
        import uuid
        t = now_ms()
        if device_id is None:
            device_id = self.sync_device_id()
        with self._lock:
            exist = self._db.execute(
                "SELECT * FROM attachments WHERE note_uid = ? AND sha256 = ?",
                (note_uid, sha256)).fetchone()
            if exist:
                if exist["deleted_at"] is not None:
                    # 复活：清墓碑并按一次本地写推进时钟
                    rev_at = rev_at or self._hlc_next()
                    self._db.execute(
                        "UPDATE attachments SET deleted_at = NULL, rev_at = ?, "
                        "device_id = ? WHERE id = ?", (rev_at, device_id, exist["id"]))
                    self._blob_ref(sha256, 1)
                    self._db.commit()
                    return self.get_attachment(exist["id"])
                return dict(exist)
            rev_at = rev_at or self._hlc_next()
            new_id = aid or str(uuid.uuid4())
            self._db.execute(
                "INSERT INTO attachments (id, note_uid, sha256, kind, name, caption, "
                "position, device_id, rev_at, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (new_id, note_uid, sha256, kind or "file",
                 (name or "")[:255], (caption or "")[:500], int(position or 0),
                 device_id or "", rev_at, created_at or t))
            self._blob_ref(sha256, 1)
            self._db.commit()
            return self.get_attachment(new_id)

    def update_attachment(self, aid: str, caption=None, position=None):
        with self._lock:
            row = self._db.execute(
                "SELECT * FROM attachments WHERE id = ? AND deleted_at IS NULL",
                (aid,)).fetchone()
            if row is None:
                return None
            sets, args = ["rev_at = ?", "device_id = ?"], [self._hlc_next(),
                                                           self.sync_device_id()]
            if caption is not None:
                sets.insert(0, "caption = ?")
                args.insert(0, str(caption)[:500])
            if position is not None:
                sets.insert(0, "position = ?")
                args.insert(0, int(position))
            self._db.execute(f"UPDATE attachments SET {', '.join(sets)} WHERE id = ?",
                             (*args, aid))
            self._db.commit()
        return self.get_attachment(aid)

    def delete_attachment(self, aid: str):
        with self._lock:
            row = self._db.execute(
                "SELECT * FROM attachments WHERE id = ? AND deleted_at IS NULL",
                (aid,)).fetchone()
            if row is None:
                return None
            self._db.execute(
                "UPDATE attachments SET deleted_at = ?, rev_at = ?, device_id = ? "
                "WHERE id = ?", (now_ms(), self._hlc_next(), self.sync_device_id(), aid))
            self._blob_ref(row["sha256"], -1)
            self._db.commit()
            return self.get_attachment(aid)

    # ---------- 同步：远端行落库 / 快照读取 / 游标 ----------

    def get_sync_state(self, key: str, default=None):
        with self._lock:
            row = self._db.execute(
                "SELECT value FROM sync_state WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else default

    def set_sync_state(self, key: str, value):
        with self._lock:
            self._db.execute(
                "INSERT INTO sync_state (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, str(value)))
            self._db.commit()

    def apply_remote_note(self, row: dict) -> str:
        """远端笔记按原样落库（保留它的 rev/rev_at，后续比较才稳定）。
        返回 'applied'。调用方保证已经过 merge_rows 判定。"""
        t = row.get("updated_at") or row.get("rev_at") or now_ms()
        with self._lock:
            self._db.execute(
                "INSERT INTO notes (uid, title, body, tags, day, pinned, word_count, "
                "device_id, rev, rev_at, created_at, updated_at, deleted_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(uid) DO UPDATE SET title = excluded.title, "
                "body = excluded.body, tags = excluded.tags, day = excluded.day, "
                "pinned = excluded.pinned, word_count = excluded.word_count, "
                "device_id = excluded.device_id, rev = excluded.rev, "
                "rev_at = excluded.rev_at, updated_at = excluded.updated_at, "
                "deleted_at = excluded.deleted_at",
                (row["uid"], row.get("title") or "", row.get("body") or "",
                 row.get("tags") or "", row.get("day") or "",
                 1 if row.get("pinned") else 0, self._note_word_count(row.get("body") or ""),
                 row.get("device_id") or "", int(row.get("rev") or 1),
                 int(row.get("rev_at") or 0), int(row.get("created_at") or t), t,
                 row.get("deleted_at")))
            self._db.commit()
        return "applied"

    def apply_remote_attachment(self, row: dict) -> str:
        """远端附件按 (note_uid, sha256) 键合并，LWW 取 rev_at 新者。"""
        key_sha = row.get("sha256") or ""
        note_uid = row.get("note_uid") or ""
        if not key_sha or not note_uid:
            return "unchanged"
        remote_alive = row.get("deleted_at") is None
        with self._lock:
            local = self._db.execute(
                "SELECT * FROM attachments WHERE note_uid = ? AND sha256 = ?",
                (note_uid, key_sha)).fetchone()
            if local is None:
                if not remote_alive:
                    return "unchanged"  # 远端墓碑、本地从来没有：不必留痕
                import uuid
                aid = row.get("id") or str(uuid.uuid4())
                clash = self._db.execute(
                    "SELECT 1 FROM attachments WHERE id = ?", (aid,)).fetchone()
                if clash:
                    aid = str(uuid.uuid4())  # id 撞了（几乎不可能）换新 id，键才是身份
                self.ensure_blob(key_sha, size=row.get("size"),
                                 mime=row.get("mime") or "", ext=row.get("ext") or "")
                self._db.execute(
                    "INSERT INTO attachments (id, note_uid, sha256, kind, name, caption, "
                    "position, device_id, rev_at, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (aid, note_uid, key_sha, row.get("kind") or "file",
                     row.get("name") or "", row.get("caption") or "",
                     int(row.get("position") or 0), row.get("device_id") or "",
                     int(row.get("rev_at") or 0),
                     int(row.get("created_at") or now_ms())))
                self._blob_ref(key_sha, 1)
                self._db.commit()
                return "added"
            if int(row.get("rev_at") or 0) <= int(local["rev_at"] or 0):
                return "unchanged"
            # 远端更新：应用内容；活跃状态变化要修 refs
            if bool(local["deleted_at"] is None) != remote_alive:
                self._blob_ref(key_sha, 1 if remote_alive else -1)
            self._db.execute(
                "UPDATE attachments SET kind = ?, name = ?, caption = ?, position = ?, "
                "device_id = ?, rev_at = ?, deleted_at = ? WHERE id = ?",
                (row.get("kind") or "file", row.get("name") or "",
                 row.get("caption") or "", int(row.get("position") or 0),
                 row.get("device_id") or "", int(row.get("rev_at") or 0),
                 row.get("deleted_at"), local["id"]))
            self.ensure_blob(key_sha, size=row.get("size"))
            self._db.commit()
            return "tombstoned" if not remote_alive else "updated"

    def merge_remote_blobs(self, rows: list) -> int:
        """快照里的 blob 元数据：INSERT OR IGNORE，本机的上传/下载状态不动。"""
        added = 0
        with self._lock:
            for r in rows:
                sha = r.get("sha256") or ""
                if not sha:
                    continue
                cur = self._db.execute(
                    "SELECT 1 FROM blobs WHERE sha256 = ?", (sha,)).fetchone()
                if cur:
                    continue
                self._db.execute(
                    "INSERT INTO blobs (sha256, size, mime, ext, download_state, created_at) "
                    "VALUES (?, ?, ?, ?, 'missing', ?)",
                    (sha, int(r.get("size") or 0), r.get("mime") or "",
                     r.get("ext") or "", now_ms()))
                added += 1
            self._db.commit()
        return added

    def snapshot_rows(self) -> dict:
        """全量快照行：笔记含墓碑，附件含墓碑，blob 只带元数据。"""
        with self._lock:
            notes = [dict(r) for r in self._db.execute(
                "SELECT uid, title, body, tags, day, pinned, device_id, rev, rev_at, "
                "created_at, updated_at, deleted_at FROM notes").fetchall()]
            atts = [dict(r) for r in self._db.execute(
                "SELECT a.id, a.note_uid, a.sha256, a.kind, a.name, a.caption, "
                "a.position, a.device_id, a.rev_at, a.created_at, a.deleted_at, "
                "b.size, b.mime, b.ext FROM attachments a "
                "LEFT JOIN blobs b ON b.sha256 = a.sha256").fetchall()]
            blobs = [dict(r) for r in self._db.execute(
                "SELECT sha256, size, mime, ext FROM blobs").fetchall()]
        return {"notes": notes, "attachments": atts, "blobs": blobs}

    # ---------- 笔记版本（冲突副本） ----------

    def add_note_revision(self, note: dict, reason: str = "conflict") -> int:
        with self._lock:
            cur = self._db.execute(
                "INSERT INTO note_revisions (note_uid, title, body, tags, day, rev, rev_at, "
                "device_id, reason, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (note.get("uid") or "", note.get("title") or "", note.get("body") or "",
                 note.get("tags") or "", note.get("day") or "",
                 int(note.get("rev") or 0), int(note.get("rev_at") or 0),
                 note.get("device_id") or "", reason, now_ms()))
            # 每篇上限 20 条，超出删最旧
            self._db.execute(
                "DELETE FROM note_revisions WHERE note_uid = ? AND id NOT IN ("
                "SELECT id FROM note_revisions WHERE note_uid = ? "
                "ORDER BY created_at DESC, id DESC LIMIT 20)",
                (note.get("uid") or "", note.get("uid") or ""))
            self._db.commit()
            return cur.lastrowid

    def note_revisions(self, uid: str, limit: int = 20) -> list:
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM note_revisions WHERE note_uid = ? "
                "ORDER BY created_at DESC, id DESC LIMIT ?",
                (uid, max(1, int(limit)))).fetchall()
        return [dict(r) for r in rows]

    def all_note_revisions(self, limit: int = 50) -> list:
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM note_revisions ORDER BY created_at DESC, id DESC LIMIT ?",
                (max(1, int(limit)),)).fetchall()
        return [dict(r) for r in rows]

    def get_note_revision(self, rid: int):
        with self._lock:
            row = self._db.execute(
                "SELECT * FROM note_revisions WHERE id = ?", (rid,)).fetchone()
        return dict(row) if row else None

    def restore_note_revision(self, rid: int):
        """把旧版本内容恢复为一次新的本地编辑（rev/rev_at 继续走本机时钟）。"""
        rev = self.get_note_revision(rid)
        if not rev:
            return None
        return self.update_note(rev["note_uid"], title=rev["title"], body=rev["body"],
                                tags=rev["tags"], day=rev["day"])


def next_repeat_due(repeat: str, base_ms: int) -> int:
    """重复任务的下一次截止时间。base 取原截止时刻（无截止由调用方传当前时刻）。"""
    import calendar
    import datetime
    dt = datetime.datetime.fromtimestamp(base_ms / 1000)
    if repeat == "daily":
        dt += datetime.timedelta(days=1)
    elif repeat == "weekly":
        dt += datetime.timedelta(days=7)
    elif repeat == "weekdays":
        dt += datetime.timedelta(days=1)
        while dt.weekday() >= 5:  # 5=周六 6=周日
            dt += datetime.timedelta(days=1)
    elif repeat == "monthly":
        y, m = (dt.year + 1, 1) if dt.month == 12 else (dt.year, dt.month + 1)
        dt = dt.replace(year=y, month=m, day=min(dt.day, calendar.monthrange(y, m)[1]))
    else:
        return base_ms
    return int(dt.timestamp() * 1000)
