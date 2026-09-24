"""SQLite 表结构与心跳状态常量：纯常量无依赖，被存储层各域共用。"""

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
