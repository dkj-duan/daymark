"""SQLite 持久层：监控配置、心跳历史、故障事件与全局设置。

约定：
- 所有时间字段均为 Unix 毫秒时间戳；
- 心跳状态：0=故障 1=正常 2=降级（慢但可用）；
- 线程安全：单连接 + 可重入锁串行化所有访问（本工具读写频率很低，足够）。
"""
import json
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


def like_all(cols: tuple, q: str) -> tuple:
    """多关键词模糊匹配的 SQL 片段：按空格拆词，词之间 AND、词内命中任意列即可。

    这样 "日志 搜索" 能命中「开发日志的搜索功能」，比整串 %q% 更符合
    随手输两三个词的搜法；SQLite 的 LIKE 对 ASCII 大小写不敏感，中文按字匹配。
    返回 ("(a LIKE ? OR b LIKE ?) AND (...)", [参数...])，无关键词时返回 ("", [])。
    """
    tokens = [t for t in str(q or "").split() if t]
    if not tokens:
        return "", []
    one = "(" + " OR ".join(f"{c} LIKE ?" for c in cols) + ")"
    conds = " AND ".join([one] * len(tokens))
    args = [f"%{t}%" for t in tokens for _ in cols]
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
               " substr(content, 1, 160) AS excerpt FROM devlogs WHERE 1=1")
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
        return [dict(r) for r in rows]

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
                # 重复任务：滚动截止时间，保持未完成并重置提醒
                base = row["due_at"] or t
                self._db.execute(
                    "UPDATE todos SET due_at = ?, done = 0, reminded = 0, "
                    "completed_at = NULL, updated_at = ? WHERE id = ?",
                    (next_repeat_due(row["repeat"], base), t, tid))
            elif row["done"]:
                self._db.execute(
                    "UPDATE todos SET done = 0, completed_at = NULL, updated_at = ? "
                    "WHERE id = ?", (t, tid))
            else:
                self._db.execute(
                    "UPDATE todos SET done = 1, completed_at = ?, reminded = 1, "
                    "updated_at = ? WHERE id = ?", (t, t, tid))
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
