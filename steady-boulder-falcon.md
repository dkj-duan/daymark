# 笔记 + 图片/视频 + 阿里云 OSS 跨设备同步

## Context（为什么做）

用户要把自己的**笔记**做进「日迹 Daymark」，支持插入图片和视频，并且要能**跨设备**：在另一台电脑上装好软件后，把这台电脑写的笔记和图片视频拿过去。他已有阿里云 OSS 桶。

调研结论：**可行**，而且比预想的省事——他同意后端引入依赖，于是直接用阿里云官方 SDK `oss2`，签名、分片、断点续传、重试全部白送，省掉本项目风险最高的约 500 行自研签名/分片代码。真正需要自己写的只剩**同步语义**（谁覆盖谁、删除怎么传播、冲突怎么兜底），这部分是纯业务逻辑，约 400 行且可完全离线测试。

现有代码里已经有一套可直接复用的附件闭环（数据目录子目录 + DB 存相对路径 + 路径穿越防护 + 专用 GET 回字节），笔记附件不必另造一套。

## 已确认的决策

| 项 | 决定 |
|---|---|
| 云 | 阿里云 OSS 首发（`oss2` SDK）；provider 做成注册表，之后加 COS/S3 只多一个 adapter |
| 加密 | 私有读写桶 + 云端 SSE，不做端到端加密（标准库无 AES，代价不划算） |
| 编辑器 | 前端引入 `vditor`（Markdown 原生、IR 即时渲染所见即所得、自带上传 handler 钩子） |
| 触发 | **推自动、拉手动**：有改动且距上次 ≥5 分钟自动上传快照；图片自动补拉（≤20MB），视频只列「待下载」，点了才拉（外网下行 ≈¥0.5/GB 是大头） |
| 交付目标 | 一步到位含视频分片同步（下述阶段 0→1→2 全做完） |
| UI 位置 | 「记录」页第 4 个标签，不新开导航项（符合既有偏好：同类功能并入现有页） |

## 架构

### 云上对象布局（每台设备只写自己那一个对象）

```
daymark/<space_id>/v1/meta.json                  # 空间元信息 + format 版本
daymark/<space_id>/v1/devices/<device_id>.json   # 该设备全量快照（gzip），唯一写入权归该设备
daymark/<space_id>/v1/files/<sha[:2]>/<sha[2:4]>/<sha>   # 内容寻址附件，无扩展名
```

这个形状是方案的关键，三个决定性好处：
1. **无并发写冲突**：每台设备只覆盖自己的对象，不需要锁、CAS 或云上数据库。
2. **无游标 bug**：全量快照（1000 篇 ≈ 2MB，gzip 后 200–400KB）不做增量日志，就没有"日志截断/游标回退/事件重放"这一整类事故。
3. **新装即恢复**：第二台机器填 AK/SK + 桶 + region → 后端 LIST `daymark/` 自动发现已有 `space_id` → 逐个 GET 设备快照 → 合并。**不需要 QR 码、不导出配置文件。**

### 数据模型（`vigil/storage.py` 的 `SCHEMA` 新增，一次把同步列留齐）

- `notes`：**`uid TEXT PRIMARY KEY`（uuid4，跨设备身份，必须第一天就定对——SQLite 改不了主键）**、`title/body/tags/day/pinned/word_count`、`device_id`、`rev`、`rev_at`（混合逻辑钟：`max(now_ms, 上一 rev_at+1)`）、`created_at/updated_at`、`deleted_at`（非空即墓碑）。
- `blobs`：`sha256 PRIMARY KEY`、`size/mime/ext/rel_path/remote_key`、`upload_state`(local|uploading|remote|error)、`download_state`(present|pending|missing|error)、`upload_id/part_size/parts_total`（断点续传）、`attempts/next_at/last_error`、`refs`（引用计数）。
- `attachments`：`id TEXT PK` + `note_uid/sha256/kind(image|video|file)/caption/position`，`UNIQUE(note_uid, sha256)` 用 `CREATE UNIQUE INDEX IF NOT EXISTS`（`_migrate` 加不了约束，只能这样预留）。
- `note_revisions`：冲突或被覆盖前的旧版本快照，每篇上限 20 条。
- `sync_state(key,value)`：**刻意不放 `settings`**——`set_setting` 是整值覆盖，设置页保存和后台同步线程写同一个 key 会互相踩掉游标。

迁移：新表靠每次启动的 `executescript(SCHEMA)` 自动出现在老库上，无需额外动作；给 `_migrate()` 补一个 `_rebuild_table()` 样板备用。

### 合并语义

按 `uid` 分组，胜出 = `max((rev_at, device_id))`（LWW）。规则：
- `rev_at` 用混合逻辑钟，本机时钟被 NTP 回拨也不会把新写"退回"到旧写之前。
- 跨设备 `|Δrev_at| ≤ 120s` 且内容不同 → 判并发冲突：远端为准落库，**本地那版写进 `note_revisions`**，顶栏提示"检测到 1 处冲突，已保留旧版本 → 查看/恢复"。
- 删除是一次普通写（墓碑参与同一 LWW 比较），**墓碑永不清理**（一行几十字节，换掉"离线机器复活已删笔记"这个经典坑）。
- 快照 `format` 高于本机支持 → 拒绝写入并提示升级，防旧版把新字段丢了再推回去。
- 不做字段级合并、不上 CRDT/OT：单人多设备 + 1.5s 自动保存使真实并发窗口极小，冲突副本已是这个代价下的最优折中。
- 附件：sha256 命中即跳过（`object_exists` HEAD），重复传同一张图永远零流量。

### 附件通路（不加 multipart 解析器）

- 主路径：`PUT /api/notes/file?note=<uid>&name=<显示名>`，body 就是文件裸字节 → 在 `_read_json` **之前**分流，1MiB 块写入 `notes/tmp/`。必须处理 `Content-Length` 缺失（回 411）与超限（413 + `close_connection=True`）——否则 keep-alive 下未读完的 body 会打乱下一个请求解析，表现成偶发 400/挂住。
- 桌面端另给一条零拷贝路径：`window.pywebview.api.pick_note_files()` 原生多选对话框 → `add_note_files(paths)` **起后台线程**（桥方法跑在 JS 线程上，同步做 hash+上传会让窗口假死）→ 直接读磁盘，2GB 视频不多拷一次。
- 入库统一走同一个 `ingest_file()`：流式 sha256（4MB 块）→ 命中则只 `refs++` → `os.replace` 落到 `notes/files/<aa>/<bb>/<sha>.<ext>` → 建 blob + attachment 行 → 唤醒同步线程。
- 分片上传交给 `oss2.resumable_upload`（自带分片、并发、断点续传、进度回调）；进度状态照 `api.py:1415-1443` 的 `_update_state` + `/api/sync/progress` 轮询样板，`percent` **按字节算**（按文件数的话一个 2GB 视频会让进度条卡死）。
- 单文件上限默认 2GiB；能播的格式（MP4/H.264、WebM）内嵌 `<video>`，播不了的显示文件信息 + "用系统播放器打开"（走原生桥 `os.startfile`，WebView2 里 `<a download>` 静默不落盘）。
- **`GET /api/notes/file/<sha>` 必须实现 `Range`/`206`**：现在 `app.py` 完全不支持 Range，WebView2 拖进度条会发 Range 请求拿到 200 全量，表现成"拖动就重头下载"——必然会被当成业务 bug 报上来。约 40 行。缓存头用 `private, max-age=31536000, immutable` + `ETag: <sha>`（内容寻址可永久缓存，别照抄 `_clipboard_image` 的 `no-store`）。

### 凭证与安全

- `settings('sync')` 存 provider/region/bucket/prefix/space_id/mode + `access_key_id`/`access_key_secret`；`get_settings` 照 `api.py:458-468` 掩码成 `has_ak`/`has_sk`，写回照"缺键不动、None 清除、非空覆盖"。**AK/SK 永不下发前端，云请求全在后端。**
- `vigil_logging.py:20-22` 的 `_SECRET_RE` 要**重写而不只是补字段**：现正则要求值被引号包住，`access_key_secret=LTAI...`、`Authorization: OSS ...` 这类无引号形态完全不脱敏；同时补 `access_key_id/secret_key/security_token/signature/authorization/space_id`，并加一条 URL 签名参数脱敏。同步模块约定只 log `方法+path+status+<Code>`，不 log 整个 headers。
- 设置页帮助文案要写清：用**子账号**、只授 `daymark/<space_id>/*` 前缀的 Put/Get/Delete/List 权限，别用主账号 AK。
- **提醒他在 OSS 控制台加一条生命周期规则：7 天未完成的分片自动 abort**——未完成分片是长期计费的，代码里也提供"清理未完成上传"。
- 误删保护：远端对象只在用户手动点"清理云端"时才删；每周 `Storage.backup_to(<data_dir>/backups/)` 留 4 份；"解除同步"与"清空云端"是两个不同措辞的按钮，后者要输入 `daymark` 确认。

### 顺带必修的既有坑

`api.py:1357-1395 move_data_dir` 只迁 SQLite，`clipboard/`、`avatars/` 留在原目录。笔记附件落在 `<data_dir>/notes/` 后，这个坑会从"剪贴板历史丢了"升级成"用户手写的笔记图片失联"。在阶段 0 一起修（复制这几个子目录并校验）。

## 实施阶段

### 阶段 0 · 本地笔记与附件（不连云）
`vigil/storage.py`（新表 + CRUD）、新建 `vigil/notes.py`、`vigil/api.py`（`/api/notes*` 路由与 handler）、`vigil/app.py`（`/api/notes/file` GET+206+嗅探、流式 PUT 分支）、`vigil/desktop.py`（原生选文件/打开文件桥）、新建 `frontend/src/pages/NotesTab.jsx`、改 `RecordsPage.jsx`（第 4 标签 + `TABS/SEARCH_LABEL/SEARCH_SOURCE` + 该标签隐藏日期导航换成"全部/今天/近7天/标签"）、`App.jsx`（`parseHash` 加 `#/notes` 映射、`gotoItem`、`search-sec` 加笔记分组）、`CommandPalette.jsx`、`app.css`、新建 `tests/test_notes.py`。约 1700 行。
**验收**：能建/编辑/自动保存/删除；图片视频能插能看能拖进度；全局搜索与命令面板命中并 `focus` 精准跳转；换数据目录后附件不失联。

### 阶段 1 · OSS 快照同步 + 一键恢复
新建 `vigil/cloud.py`（`oss2` 薄封装 + provider 注册表 + `(值,错误)` 返回约定，照 `reports.py:357` 风格）、新建 `vigil/sync.py`（快照构建/gzip/解析/`merge_rows()` 纯函数/LWW/冲突副本/墓碑）、`api.py`（`/api/sync/push|pull|status|progress` + `_save_sync_settings`）、`scheduler.py`（`SYNC_CHECK_EVERY` + 单飞锁 + **独立线程**，长任务不挤占探测 worker）、`vigil_logging.py`（脱敏重写）、`SettingsPage.jsx`（数据与隐私分区内嵌可见的云同步区块，**不塞进默认收起的 Collapse**）、新建 `tests/test_sync.py`、`tests/test_cloud.py`。约 1500 行（比自研签名版省约 600 行）。
**验收**：两个 `--data-dir` 实例 + 一个真桶，A 写 B 拉能看到；断网时编辑不受阻、位点不前进、恢复后补齐；403 明确提示"AK 权限/region/桶名"。

### 阶段 2 · 附件跨设备（含视频）
`cloud.py`（`resumable_upload`/`object_exists`/按需下载 + sha256 校验）、`sync.py`（推队列 + 退避 `next_at`、图片自动补拉 ≤20MB、视频登记 pending 手动拉、写 `.part` → 校验 → `os.replace`）、`NotesTab.jsx`（附件卡片状态机：待传/上传中%/已同步/云端仅/待下载 N 个 X GB）、`tests/test_attachments.py`。约 1300 行。
**验收**：杀进程后重传能续；同图两台各传一次只占一份；B 端点开视频才下载且能拖；下载后字节 sha256 与源一致。

## 复用的现成能力（不要另造）

| 需求 | 复用点 |
|---|---|
| 附件落盘 + 相对路径 + 越界防护 | `clipboard.py:48-53 clipboard_file_abspath`（提成通用 `safe_abspath`，两处共用） |
| 回字节 + 魔数嗅探 Content-Type | `app.py:445-464 _profile_avatar` |
| 后台带进度的任务 | `api.py:1415-1443` 的 `_update_state` + `/api/update/progress` 轮询 |
| 重试退避 | `updater.py:46-71` |
| 设置分组读写与密钥掩码 | `devlog.py:55/68` 的 `settings()/normalize_settings()` 最短样板 + `api.py:458-468,781-785` |
| 周期后台任务注册 | `scheduler.py:72-78,92-97,146-180` |
| 编辑器与自动保存手感 | `pages/DevlogPage.jsx`（1.5s 防抖、脏值守卫、Markdown 工具条） |
| 标签页外壳/搜索/切页守卫 | `pages/RecordsPage.jsx` 的 `TABS/SEARCH_LABEL/SEARCH_SOURCE` + `setGuard/onProceed` |
| 高亮与精准跳转 | `search.jsx` 的 `Hi/splitMarks/markHtml` + `hl`/`focus` 参数约定（跳转只带 `focus`+`hl`，不带 `q`） |
| 导出含笔记 | `storage.py:1313 export_bundle` 加 notes/attachments/blobs，`settings` 段不带 `sync` |
| 测试风格 | `tests/test_devlog.py`（临时库 + 假 Notifier + monkeypatch 外呼） |

## 验证

- **同步合并**：`merge_rows(local, remote) -> plan` 做成不依赖 storage 的纯函数，表驱动测：后删赢、先删后写复活、120s 内判冲突并生成 `note_revisions`、`format` 不兼容拒收、同设备重放幂等。这是本方案唯一"错了会丢用户数据"的地方，测试密度要最高。
- **云端交互不真连**：新建 `tests/fixture_cloud.py`，把 `cloud.py` 的 `put_object/get_object/object_exists/list/delete/resumable_upload` 换成内存字典实现（并支持注入 403/503/URLError 测退避）。**不引入 moto**（要 pip、且只 mock S3，对 OSS 差异一无所知，是假绿灯）。
- **一次真连冒烟（必须）**：拿他真实的桶跑一遍 push/pull/分片/断点续传，这是 `oss2` 之外唯一无法自动化的验证。
- **双设备回归**：`tests/test_sync_two_way.py` 用同一份 fixture 云 + 两个临时数据目录 + 两个 `device_id`，走完"写→推→拉→两边改→冲突→删→断网"，这条链路长期留着。
- **前端**：`python vigil.py --data-dir ./tmp-notes --no-browser --port 8899` + 浏览器实测；改完 `npm run build` 后**必须用 `?cb=<ts>` 绕缓存**（构建产物入库，已多次因此看到旧包）。桌面端原生对话框这条只能他自己跑一次验收。
- **性能出实测数字**：1000 篇快照的 JSON/gzip 字节数与 push/pull 毫秒；500MB 视频 hash 耗时与上传 MB/s；`GET /api/notes` 在 1k 行下的毫秒。
- 全量 `python -m unittest discover -s tests` 保持绿（当前 213 个）。

## 风险

1. **丢数据**（最高）：LWW 静默覆盖 → 冲突副本 + 每周 DB 备份 + 墓碑永不云删。
2. **`Storage` 单连接 RLock 全串行**：分片并发只在小事务里写库，**持锁期间绝不做网络 I/O**，hash 阶段完全脱离锁。
3. **`_read_json` 的静默 `{}`**：流式分支必须自己处理缺 `Content-Length` 与错误路径关连接。
4. **`uid` 主键不可回改**：阶段 0 定错，阶段 1 就得重建表（那时他本机已有真实笔记）。
5. **`oss2` 进打包**：`requirements-desktop.txt` 新增 `oss2`（会带 requests/crcmod 等），`vigil_desktop.spec` 可能要补 hidden imports；CLI 模式下 `oss2` 缺失时云同步降级为不可用并提示安装（照 Pillow 的可选 import 先例）。
6. **成本**：标准存储约 ¥0.12/GB/月，**外网下行约 ¥0.5/GB 才是大头**——这正是"视频不自动拉"的理由；实施前请他按现价复核。
7. **HEVC/特殊格式**：WebView2 播不了的（mkv/avi/flv/rmvb、iPhone HEVC-in-MOV）走"系统播放器打开"，不做 ffmpeg 转码。

## 实施前还需他确认的小项（不阻塞开工，可边做边定）

1. 视频总量与单文件上限（决定流量费量级与是否加"仅 Wi-Fi 拉视频"开关）。
2. 笔记要不要作为素材进日报/周报与开发日志的 AI 总结（按"提示词透明"规则，得先把喂给模型的素材和提示词讲清楚）。
3. 要不要把 `devlogs / report_entries / todos` 一起纳入同步（引擎已具备，快照多带几张表即可；剪贴板历史隐私敏感，默认关）。
4. 是否只有 2 台设备、要不要手机/公网只读访问（一旦要公网访问，现在这套本地密码模型得重做，成本另算）。
