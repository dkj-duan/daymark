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
    msg        TEXT NOT NULL DEFAULT '',
    info       TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_hb_monitor_time ON heartbeats (monitor_id, time);

-- 独立于心跳保留期，每个监控仅保留最近一次有效观测和上一次到期日。
CREATE TABLE IF NOT EXISTS monitor_expiry (
    monitor_id INTEGER PRIMARY KEY,
    observed_at INTEGER NOT NULL,
    data TEXT NOT NULL
);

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
    -- work | personal：个人项目不进自动周/月/季/年报，手动生成仍可选
    category   TEXT NOT NULL DEFAULT 'work',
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
-- ref 去重：SQLite 唯一索引把 NULL 当互不相等，project_id 为空时同一 ref
-- 可反复插入，需用 IFNULL(...,0) 把空项目收成同一桶。但老库里的重复
-- (NULL, ref) 行是合法用户数据（重复任务条目会重复插入），静态 DDL 直接建
-- 唯一索引会 IntegrityError 启动即崩——建索引因此收口在启动迁移
-- core._rebuild_entry_ref_index（先探测重复，无重复才建；绝不删行去重）。

CREATE TABLE IF NOT EXISTS reports (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    kind       TEXT NOT NULL,
    period     TEXT NOT NULL,
    content_md TEXT NOT NULL,
    -- 生成范围/覆盖情况/来源（JSON）：旧报告为空，前端显示「范围未记录」
    meta       TEXT NOT NULL DEFAULT '',
    created_at INTEGER NOT NULL,
    UNIQUE(kind, period)
);

CREATE TABLE IF NOT EXISTS daily_report_drafts (
    day        TEXT PRIMARY KEY,
    content_md TEXT NOT NULL,
    base_md    TEXT,
    revision   TEXT NOT NULL
);

-- 自动化任务：一条任务一行。
--   goal     用户最初那句自然语言需求（编译的输入，留档便于重新编排）
--   graph    节点图 JSON {nodes:[{id,type,title,x,y,params}],edges:[{id,from,to}]}
--            这是任务的**本体**：执行时严格按它跑，用户可在画布上改。
--   schedule/deliver/sources 为 JSON 文本，形状演进不改表结构。
CREATE TABLE IF NOT EXISTS auto_tasks (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL,
    goal        TEXT NOT NULL DEFAULT '',      -- 自然语言需求，编译成 graph 的输入
    graph       TEXT NOT NULL DEFAULT '{}',    -- 节点图 JSON（任务本体）
    sources     TEXT NOT NULL DEFAULT '[]',    -- 数据源清单 JSON（旧字段，保留兼容）
    schedule    TEXT NOT NULL DEFAULT '{}',    -- 调度 JSON
    deliver     TEXT NOT NULL DEFAULT '{}',    -- 投递配置 JSON
    enabled     INTEGER NOT NULL DEFAULT 1,
    last_run    INTEGER NOT NULL DEFAULT 0,
    last_status TEXT NOT NULL DEFAULT '',      -- ok / failed / running
    created_at  INTEGER NOT NULL,
    updated_at  INTEGER NOT NULL
);

-- 每次执行留痕：逐节点记录「这一步读了什么、产出了什么、花了多久」。
-- steps 是节点执行序列 JSON，前端据此画执行进度与排查。
CREATE TABLE IF NOT EXISTS auto_runs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id     INTEGER NOT NULL,
    trigger     TEXT NOT NULL DEFAULT 'schedule',  -- schedule / manual
    status      TEXT NOT NULL DEFAULT 'running',   -- running / ok / failed
    steps       TEXT NOT NULL DEFAULT '[]',        -- 步骤 JSON 数组
    output_md   TEXT NOT NULL DEFAULT '',          -- AI 产出的报告正文
    deliver_ok  INTEGER NOT NULL DEFAULT 0,
    deliver_msg TEXT NOT NULL DEFAULT '',
    error       TEXT NOT NULL DEFAULT '',
    started_at  INTEGER NOT NULL,
    finished_at INTEGER NOT NULL DEFAULT 0,
    node_outputs TEXT NOT NULL DEFAULT '{}'        -- 各节点完整产出 JSON（失败续跑复用）
);
CREATE INDEX IF NOT EXISTS idx_auto_runs_task ON auto_runs (task_id, started_at);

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
    repeat_dom   INTEGER NOT NULL DEFAULT 0, -- 月度目标日 1-31，0=随截止日
    pinned       INTEGER NOT NULL DEFAULT 0, -- 置顶
    source       TEXT NOT NULL DEFAULT 'manual', -- 来源（manual 等）
    source_note_uid TEXT NOT NULL DEFAULT '',     -- 从笔记创建时的来源，笔记可能已删除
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
    folder     TEXT NOT NULL DEFAULT '',         -- 分组名（空 = 未分组）
    day        TEXT NOT NULL DEFAULT '',         -- 归属日 YYYY-MM-DD（可空，笔记不必挂到某天）
    pinned     INTEGER NOT NULL DEFAULT 0,
    word_count INTEGER NOT NULL DEFAULT 0,
    device_id  TEXT NOT NULL DEFAULT '',         -- 最后一次写入来自哪台设备
    rev        INTEGER NOT NULL DEFAULT 1,
    rev_at     INTEGER NOT NULL DEFAULT 0,       -- 混合逻辑钟（毫秒）：本机写入单调递增
    ancestry   TEXT NOT NULL DEFAULT '[]',
    created_at INTEGER NOT NULL DEFAULT 0,
    updated_at INTEGER NOT NULL DEFAULT 0,
    deleted_at INTEGER                            -- 非空即墓碑；参与 LWW 且永不清理
);
CREATE INDEX IF NOT EXISTS idx_notes_updated ON notes (updated_at);

-- 本地 Git 项目与待办、笔记、开发日志、监控站点、SSH 主机的多对多关联。
-- 笔记放入回收站后保留关联，恢复后重新显示；任一端彻底删除时由触发器级联清理。
CREATE TABLE IF NOT EXISTS project_todo_links (
    project_id INTEGER NOT NULL,
    todo_id    INTEGER NOT NULL,
    PRIMARY KEY (project_id, todo_id)
);
CREATE INDEX IF NOT EXISTS idx_project_todo_target ON project_todo_links (todo_id);

CREATE TABLE IF NOT EXISTS project_note_links (
    project_id INTEGER NOT NULL,
    note_uid   TEXT NOT NULL,
    PRIMARY KEY (project_id, note_uid)
);
CREATE INDEX IF NOT EXISTS idx_project_note_target ON project_note_links (note_uid);

CREATE TABLE IF NOT EXISTS project_devlog_links (
    project_id INTEGER NOT NULL,
    devlog_day TEXT NOT NULL,
    PRIMARY KEY (project_id, devlog_day)
);
CREATE INDEX IF NOT EXISTS idx_project_devlog_target ON project_devlog_links (devlog_day);

CREATE TABLE IF NOT EXISTS project_monitor_links (
    project_id INTEGER NOT NULL,
    monitor_id INTEGER NOT NULL,
    PRIMARY KEY (project_id, monitor_id)
);
CREATE INDEX IF NOT EXISTS idx_project_monitor_target ON project_monitor_links (monitor_id);

CREATE TABLE IF NOT EXISTS project_ssh_links (
    project_id  INTEGER NOT NULL,
    ssh_host_id INTEGER NOT NULL,
    PRIMARY KEY (project_id, ssh_host_id)
);
CREATE INDEX IF NOT EXISTS idx_project_ssh_target ON project_ssh_links (ssh_host_id);

DROP TRIGGER IF EXISTS trg_project_links_delete;
CREATE TRIGGER IF NOT EXISTS trg_project_links_delete AFTER DELETE ON report_projects BEGIN
    DELETE FROM project_todo_links WHERE project_id = old.id;
    DELETE FROM project_note_links WHERE project_id = old.id;
    DELETE FROM project_devlog_links WHERE project_id = old.id;
    DELETE FROM project_monitor_links WHERE project_id = old.id;
    DELETE FROM project_ssh_links WHERE project_id = old.id;
END;
CREATE TRIGGER IF NOT EXISTS trg_project_todo_delete AFTER DELETE ON todos BEGIN
    DELETE FROM project_todo_links WHERE todo_id = old.id;
END;
CREATE TRIGGER IF NOT EXISTS trg_project_note_delete AFTER DELETE ON notes BEGIN
    DELETE FROM project_note_links WHERE note_uid = old.uid;
END;
CREATE TRIGGER IF NOT EXISTS trg_project_note_purge AFTER UPDATE OF deleted_at ON notes
WHEN new.deleted_at < 0 BEGIN
    DELETE FROM project_note_links WHERE note_uid = new.uid;
END;
CREATE TRIGGER IF NOT EXISTS trg_project_devlog_delete AFTER DELETE ON devlogs BEGIN
    DELETE FROM project_devlog_links WHERE devlog_day = old.day;
END;
CREATE TRIGGER IF NOT EXISTS trg_project_monitor_delete AFTER DELETE ON monitors BEGIN
    DELETE FROM project_monitor_links WHERE monitor_id = old.id;
END;

-- 最近访问属于当前设备的使用记录，不参与笔记同步和版本号。
CREATE TABLE IF NOT EXISTS note_visits (
    note_uid TEXT PRIMARY KEY,
    visited_at INTEGER NOT NULL
);

-- 笔记分组（平铺文件夹）：name 即身份，笔记用 notes.folder 引用。
-- 空分组也保留（用户可以先建组，再把笔记移进去）；删除分组时笔记移回未分组。
CREATE TABLE IF NOT EXISTS note_groups (
    name       TEXT PRIMARY KEY,
    created_at INTEGER NOT NULL DEFAULT 0
);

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

CREATE TABLE IF NOT EXISTS inbox_items (
    id          TEXT PRIMARY KEY,
    source      TEXT NOT NULL,
    source_ref  TEXT NOT NULL DEFAULT '',
    title       TEXT NOT NULL,
    body        TEXT NOT NULL DEFAULT '',
    state       TEXT NOT NULL DEFAULT 'pending',
    target_kind TEXT NOT NULL DEFAULT '',
    target_id   TEXT NOT NULL DEFAULT '',
    created_at  INTEGER NOT NULL,
    updated_at  INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_inbox_state_created ON inbox_items (state, created_at DESC, id);

CREATE TABLE IF NOT EXISTS inbox_assets (
    item_id  TEXT NOT NULL REFERENCES inbox_items(id),
    position INTEGER NOT NULL,
    sha256   TEXT NOT NULL REFERENCES blobs(sha256),
    name     TEXT NOT NULL,
    PRIMARY KEY (item_id, position)
);
CREATE INDEX IF NOT EXISTS idx_inbox_assets_sha ON inbox_assets (sha256);

CREATE TABLE IF NOT EXISTS media_tasks (
    id          TEXT PRIMARY KEY,
    kind        TEXT NOT NULL,
    tool        TEXT NOT NULL,
    request     TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'queued',
    percent     INTEGER NOT NULL DEFAULT 0,
    path        TEXT NOT NULL DEFAULT '',
    result      TEXT,
    error       TEXT,
    created_at  INTEGER NOT NULL,
    started_at  INTEGER,
    finished_at INTEGER,
    retry_id    TEXT
);
CREATE INDEX IF NOT EXISTS idx_media_tasks_created ON media_tasks (created_at DESC, id);
CREATE INDEX IF NOT EXISTS idx_media_tasks_status ON media_tasks (status, created_at DESC, id);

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
    folder     TEXT,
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

-- 文件库（工具箱 → OSS 上传记录）：任务状态落库，刷新即历史；
-- uploading 行若不在存活任务注册表里（应用重启），读取时归为 error
CREATE TABLE IF NOT EXISTS uploads (
    id         TEXT PRIMARY KEY,              -- 任务 id（uuid hex16）
    name       TEXT NOT NULL,                 -- 显示名（上传时可改；key 内嵌此名）
    desc       TEXT NOT NULL DEFAULT '',      -- 文件描述（上传时可填，≤300 字）
    type       TEXT NOT NULL DEFAULT '',      -- 类型 doc/img/video/zip/other（空=按扩展名推断）
    key        TEXT NOT NULL DEFAULT '',      -- OSS 对象键（完成后；不可变）
    size       INTEGER NOT NULL DEFAULT 0,    -- 总字节
    done       INTEGER NOT NULL DEFAULT 0,    -- 已传字节
    progress   INTEGER NOT NULL DEFAULT 0,    -- 0-100
    state      TEXT NOT NULL DEFAULT 'uploading', -- uploading/done/error/cancelled
    url        TEXT NOT NULL DEFAULT '',      -- 签名链接（24 小时）
    error      TEXT NOT NULL DEFAULT '',
    tmp        TEXT NOT NULL DEFAULT '',      -- 接收中的临时文件路径（崩溃后可清理）
    device_id  TEXT NOT NULL DEFAULT '',      -- 最后写入设备；远端拉来的行不参与本机 dirty
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL,
    deleted_at INTEGER NOT NULL DEFAULT 0   -- 删除墓碑（跨设备同步删除用，0=未删）
);
CREATE INDEX IF NOT EXISTS idx_uploads_created ON uploads (created_at);

-- 分享链接（限次/限时，挂在 uploads 上）。与 FTS 毫无关系，必须建在主
-- SCHEMA：曾寄居 FTS_SCHEMA 中段，无 FTS5 的环境 executescript 首句失败
-- 即中止整段，这张表连带不建，创建分享链接直接 no such table
-- （缺能力要降级，不是主路径挂掉——2026-10 存储层审查）。
CREATE TABLE IF NOT EXISTS share_links (
    token      TEXT PRIMARY KEY,
    upload_id  TEXT NOT NULL,
    max_visits INTEGER NOT NULL DEFAULT 0,  -- 0=不限次
    visits     INTEGER NOT NULL DEFAULT 0,
    expires_at INTEGER NOT NULL,            -- Unix 秒
    revoked    INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_share_upload ON share_links (upload_id);

-- 屏幕录制历史（工具箱 → 屏幕录制）：文件本体在用户选定目录，这里只记账
CREATE TABLE IF NOT EXISTS captures (
    id         TEXT PRIMARY KEY,              -- 文件名（含扩展名，同目录唯一）
    name       TEXT NOT NULL DEFAULT '',      -- 显示名（= 文件名）
    path       TEXT NOT NULL DEFAULT '',      -- mp4 绝对路径
    size       INTEGER NOT NULL DEFAULT 0,    -- 字节
    duration_ms INTEGER NOT NULL DEFAULT 0,   -- 时长
    mode       TEXT NOT NULL DEFAULT '',      -- screen/region
    created_at INTEGER NOT NULL,
    deleted_at INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_captures_created ON captures (created_at);

-- 屏幕记忆帧：后台静默截屏，一行一帧。text 是 OCR 识别文本（异步回填），
-- file 是数据目录内 JPEG 相对路径（过图片保留期后置空，行与文字仍在）。
-- 刻意不进全局 search_index：帧的量级是每天几千行，混进首页全局搜索
-- 会把其他域的结果挤没；检索走独立的 memory_fts。
CREATE TABLE IF NOT EXISTS screen_frames (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    ts         INTEGER NOT NULL,              -- 采集时刻（Unix ms）
    day        TEXT NOT NULL,                 -- YYYY-MM-DD（本地时区，按天过滤）
    app        TEXT NOT NULL DEFAULT '',      -- 前台进程名（如 chrome）
    title      TEXT NOT NULL DEFAULT '',      -- 前台窗口标题
    file       TEXT NOT NULL DEFAULT '',      -- JPEG 相对路径 memory/frames/...
    phash      TEXT NOT NULL DEFAULT '',      -- 感知哈希（16 位 hex，相邻帧去重）
    ocr_state  TEXT NOT NULL DEFAULT 'skip',  -- pending/done/skip/off/error
    text       TEXT NOT NULL DEFAULT '',      -- OCR 识别文本
    ocr_ms     INTEGER NOT NULL DEFAULT 0,    -- 识别耗时
    created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_frames_ts ON screen_frames (ts);
CREATE INDEX IF NOT EXISTS idx_frames_day ON screen_frames (day);

-- 时间追踪：前台窗口区间（进程+标题不变则合并成一段）。
-- seconds 冗余存储，聚合统计不用每行做减法；闲置/锁屏不产生区间。
CREATE TABLE IF NOT EXISTS activity_events (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    day        TEXT NOT NULL,                 -- YYYY-MM-DD（区间起点所在日）
    start_ts   INTEGER NOT NULL,
    end_ts     INTEGER NOT NULL,
    app        TEXT NOT NULL DEFAULT '',
    title      TEXT NOT NULL DEFAULT '',
    seconds    INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_activity_day ON activity_events (day);
CREATE INDEX IF NOT EXISTS idx_activity_ts ON activity_events (start_ts);

-- SSH 主机连接配置（本地单用户：凭据只落本地库，API 输出永不回传明文）。
-- auth_type: password | key。key 模式用 key_path 指向本地私钥文件。
CREATE TABLE IF NOT EXISTS ssh_hosts (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT NOT NULL DEFAULT '',
    host       TEXT NOT NULL,
    port       INTEGER NOT NULL DEFAULT 22,
    username   TEXT NOT NULL DEFAULT 'root',
    auth_type  TEXT NOT NULL DEFAULT 'password',
    password   TEXT NOT NULL DEFAULT '',
    key_path   TEXT NOT NULL DEFAULT '',
    key_passphrase TEXT NOT NULL DEFAULT '',
    host_key    TEXT NOT NULL DEFAULT '',   -- TOFU：首次连接记录的指纹
    group_name TEXT NOT NULL DEFAULT '',
    os         TEXT NOT NULL DEFAULT '',
    env_tag    TEXT NOT NULL DEFAULT '',    -- 生产/预发/测试/开发：''/prod/staging/test/dev
    jump_host_id INTEGER NOT NULL DEFAULT 0, -- ProxyJump 跳板机 ssh_hosts.id，0 = 直连
    vault_item_id TEXT NOT NULL DEFAULT '',  -- 可选：引用密码库条目 ID（不拷贝明文）
    created_at INTEGER NOT NULL,
    last_connected_at INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_ssh_hosts_last ON ssh_hosts (last_connected_at);
CREATE TRIGGER IF NOT EXISTS trg_project_ssh_delete AFTER DELETE ON ssh_hosts BEGIN
    DELETE FROM project_ssh_links WHERE ssh_host_id = old.id;
END;

-- SSH 快捷命令片段（一键发送到当前终端）
CREATE TABLE IF NOT EXISTS ssh_snips (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    name    TEXT NOT NULL DEFAULT '',
    command TEXT NOT NULL DEFAULT '',
    sort    INTEGER NOT NULL DEFAULT 0
);

-- SSH AI 运维助手聊天存档：按主机分组的多会话历史。
-- 只做回看，不参与生成（生成上下文仍由前端 /api/ssh/ai 的 history 传入）。
-- host_key：h<主机id> 或 user@host:port，未连接终端时为 ''。
CREATE TABLE IF NOT EXISTS ssh_ai_sessions (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    host_key   TEXT NOT NULL,
    host_label TEXT NOT NULL DEFAULT '',
    title      TEXT NOT NULL DEFAULT '',
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ssh_ai_sessions_host
    ON ssh_ai_sessions (host_key, updated_at);

CREATE TABLE IF NOT EXISTS ssh_ai_messages (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id INTEGER NOT NULL,
    role       TEXT NOT NULL,
    content    TEXT NOT NULL DEFAULT '',
    reasoning  TEXT NOT NULL DEFAULT '',
    error      INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ssh_ai_messages_session
    ON ssh_ai_messages (session_id, id);

-- SSH AI 记忆：主机画像（scope=host_key）与全局回答偏好（scope='*'）。
-- 每次问答自动拼进 system 的【主机画像与偏好】块；管理入口在 AI 面板。
CREATE TABLE IF NOT EXISTS ssh_ai_memory (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    scope      TEXT NOT NULL,              -- host_key 或 '*'（全局偏好）
    content    TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ssh_ai_memory_scope
    ON ssh_ai_memory (scope, updated_at);

-- SSH 端口转发配置（挂主机，重启仍在）；运行态在会话内存里，不落库。
CREATE TABLE IF NOT EXISTS ssh_forwards (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    host_key     TEXT NOT NULL,
    name         TEXT NOT NULL DEFAULT '',
    direction    TEXT NOT NULL DEFAULT 'L',
    public       INTEGER NOT NULL DEFAULT 0,
    listen_port  INTEGER NOT NULL,
    remote_host  TEXT NOT NULL,
    remote_port  INTEGER NOT NULL,
    created_at   INTEGER NOT NULL
);

-- 笔记自定义模板库（与 4 套内置模板并列展示，支持占位符展开）
CREATE TABLE IF NOT EXISTS note_templates (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL,
    category    TEXT NOT NULL DEFAULT '自定义',
    description TEXT NOT NULL DEFAULT '',
    folder      TEXT NOT NULL DEFAULT '',
    tags        TEXT NOT NULL DEFAULT '',
    body        TEXT NOT NULL DEFAULT '',
    created_at  INTEGER NOT NULL,
    updated_at  INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_note_templates_upd ON note_templates (updated_at DESC);

-- SSH 批量巡检历史记录（手动/定时自动巡检均落库留痕，保留最近 30 条）
CREATE TABLE IF NOT EXISTS ssh_inspect_runs (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    source       TEXT NOT NULL DEFAULT 'manual',
    preset       TEXT NOT NULL DEFAULT 'health',
    preset_label TEXT NOT NULL DEFAULT '',
    total        INTEGER NOT NULL DEFAULT 0,
    ok_count     INTEGER NOT NULL DEFAULT 0,
    warn_count   INTEGER NOT NULL DEFAULT 0,
    crit_count   INTEGER NOT NULL DEFAULT 0,
    err_count    INTEGER NOT NULL DEFAULT 0,
    elapsed_ms   INTEGER NOT NULL DEFAULT 0,
    summary      TEXT NOT NULL DEFAULT '',
    payload      TEXT NOT NULL DEFAULT '{}',
    created_at   INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ssh_inspect_runs_created ON ssh_inspect_runs (created_at DESC);

-- SFTP 在线编辑远端配置文件的修改前自动快照（支持一键 Diff 与回滚，单文件保留最近 20 份）
CREATE TABLE IF NOT EXISTS ssh_file_snapshots (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    host_key    TEXT NOT NULL,
    host_label  TEXT NOT NULL DEFAULT '',
    path        TEXT NOT NULL,
    content     TEXT NOT NULL DEFAULT '',
    size        INTEGER NOT NULL DEFAULT 0,
    sha256      TEXT NOT NULL DEFAULT '',
    note        TEXT NOT NULL DEFAULT '',
    created_at  INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ssh_file_snap_key_path
    ON ssh_file_snapshots (host_key, path, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_ssh_forwards_host ON ssh_forwards (host_key);

-- 日历：节假日/调休补班缓存（公共 API 按年拉取，见 cal_tools.ensure_year）。
-- 普通日不落行——无行即「普通班/周末」；只有节日放假日与补班上班日才写入。
CREATE TABLE IF NOT EXISTS cal_days (
    date        TEXT PRIMARY KEY,               -- YYYY-MM-DD
    day_type    TEXT NOT NULL DEFAULT 'work',   -- work=普通 | holiday=放假 | makeup=调休补班（上班）
    holiday     TEXT NOT NULL DEFAULT '',       -- 节日名（元旦/春节/初一…）
    target      TEXT NOT NULL DEFAULT '',       -- 补班所属节日（春节/国庆节…）
    wage        INTEGER NOT NULL DEFAULT 1,     -- 加薪倍数（1/2/3，信息性）
    source      TEXT NOT NULL DEFAULT '',       -- 数据来源（如 api:timor.tech）
    updated_at  INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_cal_days_date ON cal_days (date);

-- 日历抓取台账：year:YYYY=成功（永久缓存，绝不重复调公共 API）；
-- year:YYYY:fail=失败时间戳（30 分钟退避后再试）。
CREATE TABLE IF NOT EXISTS cal_meta (
    key        TEXT PRIMARY KEY,
    value      TEXT NOT NULL,
    updated_at INTEGER NOT NULL
);

-- 启动器最近使用（MRU）：execute 成功的 page/app 落一条，空查询首屏
-- 置顶 + 查询结果加权用。key = href（页面类）或 path（应用类），同键覆盖。
CREATE TABLE IF NOT EXISTS launcher_usage (
    key     TEXT PRIMARY KEY,
    kind    TEXT NOT NULL DEFAULT '',
    title   TEXT NOT NULL DEFAULT '',
    used_at INTEGER NOT NULL DEFAULT 0,
    hits    INTEGER NOT NULL DEFAULT 0
);

-- GitHub 热榜按天缓存：key = 'YYYY-MM-DD|scope'（scope = new 新贵榜 / top 总榜）。
-- 成功即缓存当天不重复打 API；payload = {items, summary, llm, fetched_at}。
CREATE TABLE IF NOT EXISTS gh_trending (
    key        TEXT PRIMARY KEY,
    payload    TEXT NOT NULL,
    fetched_at INTEGER NOT NULL
);

-- GitHub 项目收藏：热榜 / AI 找项目的结果都能收。repo 唯一（重复收藏 = 更新元数据）。
-- ai 存收藏时（或之后）生成的解读，收藏视图里直接看，不用重新花钱生成。
-- 同步元数据与笔记/倒数日同一套 LWW；repo 是跨设备身份（id 不参与同步），
-- 删除写墓碑（deleted_at 非空），否则离线设备复活时会把已删收藏推回来。
CREATE TABLE IF NOT EXISTS gh_favs (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    repo           TEXT NOT NULL UNIQUE,
    name           TEXT NOT NULL DEFAULT '',
    desc           TEXT NOT NULL DEFAULT '',
    url            TEXT NOT NULL DEFAULT '',
    stars          INTEGER NOT NULL DEFAULT 0,
    lang           TEXT NOT NULL DEFAULT '',
    topics         TEXT NOT NULL DEFAULT '[]',
    ai             TEXT NOT NULL DEFAULT '',
    tags           TEXT NOT NULL DEFAULT '[]',
    note           TEXT NOT NULL DEFAULT '',
    status         TEXT NOT NULL DEFAULT '',
    latest_release TEXT NOT NULL DEFAULT '',
    release_at     TEXT NOT NULL DEFAULT '',
    pushed_at      TEXT NOT NULL DEFAULT '',
    created_at     INTEGER NOT NULL,
    device_id      TEXT NOT NULL DEFAULT '',
    rev            INTEGER NOT NULL DEFAULT 1,
    rev_at         INTEGER NOT NULL DEFAULT 0,
    updated_at     INTEGER NOT NULL DEFAULT 0,
    deleted_at     INTEGER
);

CREATE TABLE IF NOT EXISTS gh_radar_tasks (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    name             TEXT NOT NULL,
    goal             TEXT NOT NULL,
    mode             TEXT NOT NULL DEFAULT 'balanced',
    language         TEXT NOT NULL DEFAULT '',
    min_stars        INTEGER NOT NULL DEFAULT 50,
    max_stale_months INTEGER NOT NULL DEFAULT 12,
    exclude_keywords TEXT NOT NULL DEFAULT '[]',
    schedule         TEXT NOT NULL DEFAULT 'daily',
    run_time         TEXT NOT NULL DEFAULT '09:30',
    run_weekday      INTEGER NOT NULL DEFAULT 1,
    enabled          INTEGER NOT NULL DEFAULT 1,
    notify_inbox     INTEGER NOT NULL DEFAULT 1,
    notify_desktop   INTEGER NOT NULL DEFAULT 1,
    last_run_at      INTEGER NOT NULL DEFAULT 0,
    last_status      TEXT NOT NULL DEFAULT '',
    last_error       TEXT NOT NULL DEFAULT '',
    last_new_count   INTEGER NOT NULL DEFAULT 0,
    created_at       INTEGER NOT NULL,
    updated_at       INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS gh_radar_hits (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id    INTEGER NOT NULL,
    repo       TEXT NOT NULL COLLATE NOCASE,
    name       TEXT NOT NULL DEFAULT '',
    desc       TEXT NOT NULL DEFAULT '',
    url        TEXT NOT NULL DEFAULT '',
    stars      INTEGER NOT NULL DEFAULT 0,
    lang       TEXT NOT NULL DEFAULT '',
    pushed_at  TEXT NOT NULL DEFAULT '',
    reason     TEXT NOT NULL DEFAULT '',
    tag        TEXT NOT NULL DEFAULT '',
    seen       INTEGER NOT NULL DEFAULT 0,
    dismissed  INTEGER NOT NULL DEFAULT 0,
    found_at   INTEGER NOT NULL,
    UNIQUE(task_id, repo)
);
CREATE INDEX IF NOT EXISTS idx_gh_radar_hits_feed ON gh_radar_hits (dismissed, id DESC);
CREATE INDEX IF NOT EXISTS idx_gh_radar_hits_unread ON gh_radar_hits (task_id)
    WHERE seen = 0 AND dismissed = 0;

-- GitHub 项目评测历史与报告。
CREATE TABLE IF NOT EXISTS repo_eval_runs (
    id              TEXT PRIMARY KEY,
    repo            TEXT NOT NULL,
    mode            TEXT NOT NULL DEFAULT 'static',
    focus_json      TEXT NOT NULL DEFAULT '[]',
    custom_concerns TEXT NOT NULL DEFAULT '',
    ssh_host_id     TEXT NOT NULL DEFAULT '',
    status          TEXT NOT NULL DEFAULT 'queued',
    stage           TEXT NOT NULL DEFAULT '',
    progress        INTEGER NOT NULL DEFAULT 0,
    logs            TEXT NOT NULL DEFAULT '',
    report_md       TEXT NOT NULL DEFAULT '',
    verdict         TEXT NOT NULL DEFAULT '',
    score           INTEGER NOT NULL DEFAULT 0,
    note_uid        TEXT NOT NULL DEFAULT '',
    error           TEXT NOT NULL DEFAULT '',
    created_at      INTEGER NOT NULL,
    finished_at     INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_repo_eval_repo_created
    ON repo_eval_runs (repo COLLATE NOCASE, created_at DESC);

-- GitHub 热榜描述译文缓存（跨重启 0ms 瞬开、不重复耗翻译额度）
CREATE TABLE IF NOT EXISTS gh_desc_i18n (
    key        TEXT PRIMARY KEY,
    orig_text  TEXT NOT NULL DEFAULT '',
    translated TEXT NOT NULL DEFAULT '',
    engine     TEXT NOT NULL DEFAULT '',
    updated_at INTEGER NOT NULL
);

-- GitHub 热榜已读记录（点开详情/README 抽屉即记已读，列表微弱置灰）
CREATE TABLE IF NOT EXISTS gh_read_repos (
    repo    TEXT PRIMARY KEY,
    read_at INTEGER NOT NULL
);

-- GitHub 账号已 Star 仓库缓存（配 Token 同步后在热榜里直接标记「已 Star」）
CREATE TABLE IF NOT EXISTS gh_starred_cache (
    repo      TEXT PRIMARY KEY,
    synced_at INTEGER NOT NULL
);

-- 自动化任务的 AI 编排会话（flow-chat 落库）：一个任务一份「最近会话」，
-- task_id 可空 = 画布还没保存成任务（第一句话往往发生在那之前，之后随
-- auto_chat_touch 挂到任务上）。任务删除时级联清掉，不留孤儿会话。
CREATE TABLE IF NOT EXISTS auto_chat_sessions (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id    INTEGER,
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS auto_chat_msgs (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id INTEGER NOT NULL,
    role       TEXT NOT NULL,              -- user / assistant
    content    TEXT NOT NULL,
    applied    INTEGER NOT NULL DEFAULT 0, -- 这条回复是否更新了画布
    is_err     INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_auto_chat_msgs ON auto_chat_msgs (session_id, id);

-- 文件索引三表（file_index / file_fts / file_content_fts）2026-10 起搬去独立库
-- file_index.db（vigil/storage/index_store.py）：索引是可重建缓存，百万行与
-- 数 GB 内容 FTS 的维护不该占主库全局锁。老库的旧表由 Storage._migrate 清除。

-- 文件使用记录（搜索小窗「最近打开」+ 结果排序加权）：只记近期打开过的路径，
-- touch 时顺手裁剪到最近 500 条；不参与云同步（本机习惯数据）。
-- file_usage 主键必须与索引库 path_key 同口径（normcase 绝对路径），
-- file_index_query 查询时把这份 ≤500 行的记录镜像进独立库参与排序 JOIN。
CREATE TABLE IF NOT EXISTS file_usage (
    path_key TEXT PRIMARY KEY,
    path     TEXT NOT NULL DEFAULT '',
    used_at  INTEGER NOT NULL DEFAULT 0,
    hits     INTEGER NOT NULL DEFAULT 0
);

-- 倒数日 / 纪念日：倒数日算「还有 N 天」、纪念日算「已经 N 天」并每年循环提醒。
-- 封面走 blobs（cover_sha，内容寻址）→ 直接搭现成的 OSS 上传/下载队列；
-- rev_at/device_id/deleted_at 三件套让它参与与笔记同一套 LWW 同步。
CREATE TABLE IF NOT EXISTS countdowns (
    uid         TEXT PRIMARY KEY,
    title       TEXT NOT NULL DEFAULT '',
    day         TEXT NOT NULL DEFAULT '',          -- YYYY-MM-DD：倒数=目标日，纪念=起始日
    kind        TEXT NOT NULL DEFAULT 'countdown', -- countdown | anniversary
    note        TEXT NOT NULL DEFAULT '',
    cover_sha   TEXT NOT NULL DEFAULT '',          -- blobs.sha256，空 = 无封面
    remind      INTEGER NOT NULL DEFAULT 0,        -- 0 不提醒；1/2/3/7 = 提前 N 天
    remind_at   TEXT NOT NULL DEFAULT '09:00',     -- HH:MM
    reminded_on TEXT NOT NULL DEFAULT '',          -- 已提醒的触发日，防同一天重复推
    repeat      TEXT NOT NULL DEFAULT 'none',      -- none / week / month / year
    lunar       INTEGER NOT NULL DEFAULT 0,        -- 1 = 按农历重复（只对 repeat=year 有意义）
    lunar_m     INTEGER NOT NULL DEFAULT 0,        -- 农历月（闰月为负，lunar_python 约定）
    lunar_d     INTEGER NOT NULL DEFAULT 0,        -- 农历日
    sort        INTEGER NOT NULL DEFAULT 0,
    device_id   TEXT NOT NULL DEFAULT '',
    rev         INTEGER NOT NULL DEFAULT 1,
    rev_at      INTEGER NOT NULL DEFAULT 0,
    created_at  INTEGER NOT NULL DEFAULT 0,
    updated_at  INTEGER NOT NULL DEFAULT 0,
    deleted_at  INTEGER
);
CREATE INDEX IF NOT EXISTS idx_cd_day ON countdowns (day);

-- 密码库：单行元信息（salt/KDF/校验块）+ 条目密文。
-- 主密码永不落库；条目整体（标题/账号/密码/网址/备注/标签）由应用层 AES-GCM
-- 加密后只写 blob，未解锁时服务端也拿不到明文。新增表只走 CREATE IF NOT EXISTS。
CREATE TABLE IF NOT EXISTS password_vault (
    id         INTEGER PRIMARY KEY CHECK (id = 1),
    salt       TEXT NOT NULL,
    kdf        TEXT NOT NULL,
    check_blob TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS password_entries (
    id         TEXT PRIMARY KEY,
    blob       TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
);

-- 网络抓包规则：Map Local (Mock) / Map Remote / Rewrite / Breakpoint / Bypass。
CREATE TABLE IF NOT EXISTS proxy_rules (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL DEFAULT '',
    rule_type   TEXT NOT NULL DEFAULT 'map_local',
    enabled     INTEGER NOT NULL DEFAULT 1,
    match_mode  TEXT NOT NULL DEFAULT 'wildcard',
    pattern     TEXT NOT NULL DEFAULT '',
    methods     TEXT NOT NULL DEFAULT '[]',
    priority    INTEGER NOT NULL DEFAULT 0,
    config      TEXT NOT NULL DEFAULT '{}',
    created_at  INTEGER NOT NULL,
    updated_at  INTEGER NOT NULL
);

-- 网络抓包会话归档：保存重要调试会话（HAR JSON 文本）以便日后回看与对比。
CREATE TABLE IF NOT EXISTS proxy_sessions (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL DEFAULT '',
    note        TEXT NOT NULL DEFAULT '',
    flow_count  INTEGER NOT NULL DEFAULT 0,
    size_bytes  INTEGER NOT NULL DEFAULT 0,
    har_json    TEXT NOT NULL DEFAULT '{}',
    created_at  INTEGER NOT NULL
);

-- 局域网设备直传：配对设备（secret 是 DPAPI 加密的共享密钥，不进云同步）
-- 与传输流水（收发两个方向都记，便于页面回看）。
CREATE TABLE IF NOT EXISTS lan_peers (
    device_id  TEXT PRIMARY KEY,
    name       TEXT NOT NULL DEFAULT '',
    secret     TEXT NOT NULL DEFAULT '',
    last_ip    TEXT NOT NULL DEFAULT '',
    last_port  INTEGER NOT NULL DEFAULT 0,
    paired_at  INTEGER NOT NULL,
    last_seen  INTEGER NOT NULL,
    key_ver    INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS lan_transfers (
    id         TEXT PRIMARY KEY,
    direction  TEXT NOT NULL DEFAULT '',
    peer_id    TEXT NOT NULL DEFAULT '',
    peer_name  TEXT NOT NULL DEFAULT '',
    file_name  TEXT NOT NULL DEFAULT '',
    size       INTEGER NOT NULL DEFAULT 0,
    state      TEXT NOT NULL DEFAULT '',
    local_path TEXT NOT NULL DEFAULT '',
    error      TEXT NOT NULL DEFAULT '',
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_lan_transfers_created
    ON lan_transfers (created_at DESC);

-- 全站 AI 调用用量统计（记录场景、模型、耗时、成功态与 Token 估算/实测）
CREATE TABLE IF NOT EXISTS ai_usage (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    ts                INTEGER NOT NULL,
    scene             TEXT NOT NULL DEFAULT '',
    model             TEXT NOT NULL DEFAULT '',
    ok                INTEGER NOT NULL DEFAULT 1,
    ms                INTEGER NOT NULL DEFAULT 0,
    prompt_tokens     INTEGER NOT NULL DEFAULT 0,
    completion_tokens INTEGER NOT NULL DEFAULT 0,
    total_tokens      INTEGER NOT NULL DEFAULT 0,
    estimated         INTEGER NOT NULL DEFAULT 0,
    error             TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_ai_usage_ts
    ON ai_usage (ts DESC);

-- 全局 AI 对话会话与轮次（替代浏览器 localStorage，纳入自动备份与全站检索）
CREATE TABLE IF NOT EXISTS global_chat_sessions (
    id         TEXT PRIMARY KEY,
    title      TEXT NOT NULL DEFAULT '新对话',
    pinned     INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_global_chat_sessions_updated
    ON global_chat_sessions (pinned DESC, updated_at DESC);

CREATE TABLE IF NOT EXISTS global_chat_messages (
    id         TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES global_chat_sessions(id) ON DELETE CASCADE,
    seq        INTEGER NOT NULL DEFAULT 0,
    question   TEXT NOT NULL DEFAULT '',
    answer     TEXT NOT NULL DEFAULT '',
    reasoning  TEXT NOT NULL DEFAULT '',
    meta_json  TEXT NOT NULL DEFAULT '{}',
    created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_global_chat_messages_session
    ON global_chat_messages (session_id, seq ASC);

-- 手机伴侣（原生 Android App）：已配对设备与离线补传幂等记录（密钥 DPAPI 加密，不进云同步）
CREATE TABLE IF NOT EXISTS mobile_devices (
    device_id        TEXT PRIMARY KEY,
    name             TEXT NOT NULL DEFAULT '',
    model            TEXT NOT NULL DEFAULT '',
    app_version      TEXT NOT NULL DEFAULT '',
    secret_enc       TEXT NOT NULL DEFAULT '',
    permissions_json TEXT NOT NULL DEFAULT '{}',
    last_ip          TEXT NOT NULL DEFAULT '',
    last_seen_at     INTEGER NOT NULL DEFAULT 0,
    created_at       INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS mobile_idempotency (
    client_id    TEXT PRIMARY KEY,
    kind         TEXT NOT NULL DEFAULT '',
    result_json  TEXT NOT NULL DEFAULT '{}',
    created_at   INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_mobile_idempotency_created
    ON mobile_idempotency (created_at DESC);

-- 高频查询覆盖索引（仪表盘在线率、回顾统计、剪贴板去重、屏幕记忆 OCR 队列、附件下载队列）
CREATE INDEX IF NOT EXISTS idx_hb_time_mon_status
    ON heartbeats (time, monitor_id, status);
CREATE INDEX IF NOT EXISTS idx_todos_completed
    ON todos (done, completed_at);
CREATE INDEX IF NOT EXISTS idx_clip_hash
    ON clipboard_items (hash, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_frames_ocr_state
    ON screen_frames (ocr_state, id DESC);
CREATE INDEX IF NOT EXISTS idx_blobs_dl_state
    ON blobs (download_state, next_at);
"""

# FTS5 全文索引与同步触发器。单独成段：SQLite 没编入 FTS5 模块时主 SCHEMA
# 不能被它拖垮，由 storage_core 降级执行（搜索回落 LIKE）。
#
# - **本段只放虚拟表与触发器**：普通表（share_links / countdowns…）
#   一律住主 SCHEMA——无 FTS5 时 executescript 在首句就中止，寄居这里的表会
#   整批不建（share_links 曾因此 no such table，2026-10 存储层审查）
# - 列 kind/ref 只定位来源行不参与分词；title/body 存 fts_seg 后的逐字文本
# - 同步靠触发器：任何写路径（含 storage_sync 的裸 SQL）都会过这里，行改即重索引
# - DELETE 按 kind+ref 全表扫描：个人库规模下每次编辑几毫秒，不值得为此加映射表
# - notes 墓碑（deleted_at）刻意不进 UPDATE 触发列：索引保留原文，查询侧
#   join 过滤；这样 LWW 合并把笔记"复活"时无需重写索引也不会搜不到
FTS_SCHEMA = """
CREATE VIRTUAL TABLE IF NOT EXISTS search_index USING fts5(
    kind UNINDEXED,
    ref  UNINDEXED,
    title,
    body,
    tokenize = 'unicode61'
);

CREATE TRIGGER IF NOT EXISTS trg_sidx_entry_ai AFTER INSERT ON report_entries BEGIN
    INSERT INTO search_index (kind, ref, title, body) VALUES (
        'entry', CAST(new.id AS TEXT), fts_seg(new.title),
        fts_seg(new.content || ' ' || new.detail || ' ' || new.tags || ' ' || new.author));
END;
CREATE TRIGGER IF NOT EXISTS trg_sidx_entry_au
AFTER UPDATE OF title, content, detail, tags, author ON report_entries BEGIN
    DELETE FROM search_index WHERE kind = 'entry' AND ref = CAST(old.id AS TEXT);
    INSERT INTO search_index (kind, ref, title, body) VALUES (
        'entry', CAST(new.id AS TEXT), fts_seg(new.title),
        fts_seg(new.content || ' ' || new.detail || ' ' || new.tags || ' ' || new.author));
END;
CREATE TRIGGER IF NOT EXISTS trg_sidx_entry_ad AFTER DELETE ON report_entries BEGIN
    DELETE FROM search_index WHERE kind = 'entry' AND ref = CAST(old.id AS TEXT);
END;

CREATE TRIGGER IF NOT EXISTS trg_sidx_report_ai AFTER INSERT ON reports BEGIN
    INSERT INTO search_index (kind, ref, title, body) VALUES (
        'report', CAST(new.id AS TEXT), fts_seg(new.kind || ' ' || new.period),
        fts_seg(new.content_md));
END;
CREATE TRIGGER IF NOT EXISTS trg_sidx_report_au
AFTER UPDATE OF kind, period, content_md ON reports BEGIN
    DELETE FROM search_index WHERE kind = 'report' AND ref = CAST(old.id AS TEXT);
    INSERT INTO search_index (kind, ref, title, body) VALUES (
        'report', CAST(new.id AS TEXT), fts_seg(new.kind || ' ' || new.period),
        fts_seg(new.content_md));
END;
CREATE TRIGGER IF NOT EXISTS trg_sidx_report_ad AFTER DELETE ON reports BEGIN
    DELETE FROM search_index WHERE kind = 'report' AND ref = CAST(old.id AS TEXT);
END;

CREATE TRIGGER IF NOT EXISTS trg_sidx_devlog_ai AFTER INSERT ON devlogs BEGIN
    INSERT INTO search_index (kind, ref, title, body) VALUES (
        'devlog', CAST(new.id AS TEXT), fts_seg(new.title), fts_seg(new.content));
END;
CREATE TRIGGER IF NOT EXISTS trg_sidx_devlog_au
AFTER UPDATE OF title, content ON devlogs BEGIN
    DELETE FROM search_index WHERE kind = 'devlog' AND ref = CAST(old.id AS TEXT);
    INSERT INTO search_index (kind, ref, title, body) VALUES (
        'devlog', CAST(new.id AS TEXT), fts_seg(new.title), fts_seg(new.content));
END;
CREATE TRIGGER IF NOT EXISTS trg_sidx_devlog_ad AFTER DELETE ON devlogs BEGIN
    DELETE FROM search_index WHERE kind = 'devlog' AND ref = CAST(old.id AS TEXT);
END;

CREATE TRIGGER IF NOT EXISTS trg_sidx_clip_ai AFTER INSERT ON clipboard_items BEGIN
    INSERT INTO search_index (kind, ref, title, body) VALUES (
        'clip', CAST(new.id AS TEXT), fts_seg(new.text_preview), fts_seg(new.content));
END;
CREATE TRIGGER IF NOT EXISTS trg_sidx_clip_au
AFTER UPDATE OF content, text_preview ON clipboard_items BEGIN
    DELETE FROM search_index WHERE kind = 'clip' AND ref = CAST(old.id AS TEXT);
    INSERT INTO search_index (kind, ref, title, body) VALUES (
        'clip', CAST(new.id AS TEXT), fts_seg(new.text_preview), fts_seg(new.content));
END;
CREATE TRIGGER IF NOT EXISTS trg_sidx_clip_ad AFTER DELETE ON clipboard_items BEGIN
    DELETE FROM search_index WHERE kind = 'clip' AND ref = CAST(old.id AS TEXT);
END;

CREATE TRIGGER IF NOT EXISTS trg_sidx_todo_ai AFTER INSERT ON todos BEGIN
    INSERT INTO search_index (kind, ref, title, body) VALUES (
        'todo', CAST(new.id AS TEXT), fts_seg(new.title),
        fts_seg(new.notes || ' ' || new.tags));
END;
CREATE TRIGGER IF NOT EXISTS trg_sidx_todo_au
AFTER UPDATE OF title, notes, tags ON todos BEGIN
    DELETE FROM search_index WHERE kind = 'todo' AND ref = CAST(old.id AS TEXT);
    INSERT INTO search_index (kind, ref, title, body) VALUES (
        'todo', CAST(new.id AS TEXT), fts_seg(new.title),
        fts_seg(new.notes || ' ' || new.tags));
END;
CREATE TRIGGER IF NOT EXISTS trg_sidx_todo_ad AFTER DELETE ON todos BEGIN
    DELETE FROM search_index WHERE kind = 'todo' AND ref = CAST(old.id AS TEXT);
END;

CREATE TRIGGER IF NOT EXISTS trg_sidx_note_ai AFTER INSERT ON notes BEGIN
    INSERT INTO search_index (kind, ref, title, body) VALUES (
        'note', new.uid, fts_seg(new.title), fts_seg(new.body || ' ' || new.tags));
END;
CREATE TRIGGER IF NOT EXISTS trg_sidx_note_au
AFTER UPDATE OF title, body, tags ON notes BEGIN
    DELETE FROM search_index WHERE kind = 'note' AND ref = old.uid;
    INSERT INTO search_index (kind, ref, title, body) VALUES (
        'note', new.uid, fts_seg(new.title), fts_seg(new.body || ' ' || new.tags));
END;
CREATE TRIGGER IF NOT EXISTS trg_sidx_note_ad AFTER DELETE ON notes BEGIN
    DELETE FROM search_index WHERE kind = 'note' AND ref = old.uid;
END;

CREATE TRIGGER IF NOT EXISTS trg_sidx_inbox_ai AFTER INSERT ON inbox_items BEGIN
    INSERT INTO search_index (kind, ref, title, body) VALUES (
        'inbox', new.id, fts_seg(new.title), fts_seg(new.body));
END;
CREATE TRIGGER IF NOT EXISTS trg_sidx_inbox_au
AFTER UPDATE OF title, body ON inbox_items BEGIN
    DELETE FROM search_index WHERE kind = 'inbox' AND ref = old.id;
    INSERT INTO search_index (kind, ref, title, body) VALUES (
        'inbox', new.id, fts_seg(new.title), fts_seg(new.body));
END;
CREATE TRIGGER IF NOT EXISTS trg_sidx_inbox_ad AFTER DELETE ON inbox_items BEGIN
    DELETE FROM search_index WHERE kind = 'inbox' AND ref = old.id;
END;

-- 屏幕记忆全文索引（独立于 search_index，见 screen_frames 表注释）。
-- 同样靠触发器同步：OCR 异步回填 text 时 UPDATE 触发重索引。
CREATE VIRTUAL TABLE IF NOT EXISTS memory_fts USING fts5(
    ref  UNINDEXED,
    title,
    body,
    tokenize = 'unicode61'
);
CREATE TRIGGER IF NOT EXISTS trg_mfts_frame_ai AFTER INSERT ON screen_frames BEGIN
    INSERT INTO memory_fts (ref, title, body) VALUES (
        CAST(new.id AS TEXT), fts_seg(new.app || ' ' || new.title), fts_seg(new.text));
END;
CREATE TRIGGER IF NOT EXISTS trg_mfts_frame_au
AFTER UPDATE OF app, title, text ON screen_frames BEGIN
    DELETE FROM memory_fts WHERE ref = CAST(old.id AS TEXT);
    INSERT INTO memory_fts (ref, title, body) VALUES (
        CAST(new.id AS TEXT), fts_seg(new.app || ' ' || new.title), fts_seg(new.text));
END;
CREATE TRIGGER IF NOT EXISTS trg_mfts_frame_ad AFTER DELETE ON screen_frames BEGIN
    DELETE FROM memory_fts WHERE ref = CAST(old.id AS TEXT);
END;


"""
