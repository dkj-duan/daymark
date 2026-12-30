# 日迹 Daymark · 技术文档（架构与目录）

> 面向：接手这份代码的人、二次开发者、排障值班。
> 范围：后端（Python 标准库 HTTP 服务 + SQLite）与前端（React 桌面应用）整体结构；
> 不展开具体业务算法与提示词。
> 配套阅读：用户视角看 [README](../README.md)，跨模块联动与高效工作流看 [WORKFLOWS.md](WORKFLOWS.md)，开发约定与硬规矩看 [AGENTS.md](../AGENTS.md)，
> **每个子系统怎么做见 [SUBSYSTEMS.md](SUBSYSTEMS.md)**（子系统技术详解）。
> 约定：本文所有路径相对仓库根；行号会随代码漂移，一律以**符号名**为准。

---

## 1. 系统定位与边界

- **本地优先、单人 Windows 工具**：所有数据落在本机 SQLite 单文件；云同步只服务「多设备」，不是多租户服务。
- **两种运行形态**：
  - 浏览器模式：`python vigil.py` 起一个 `http://127.0.0.1:8686` 的标准库 HTTP 服务；
  - 桌面模式：`python vigil.py --desktop` 用 pywebview（Windows 走 Edge WebView2）开原生窗口 + 托盘 + 全局热键。
- **能力可降级**：第三方库（OCR、图像处理、PDF、OSS、SSH…）一律 `try-import`，缺包时对应功能降级，**主路径不挂**。
- **数据不出本机**：只有用户自己配的 OSS 桶会被写入；密钥在存储边界用 Windows DPAPI 加密。

---

## 2. 运行时拓扑

```text
桌面壳 (pywebview) ────────┐
浏览器 http://127.0.0.1:8686 ─┼─→ VigilApp  (vigil/app.py, ThreadingHTTPServer)
小窗 / 启动器（独立入口）─────┘        │
                                          ├─ Api        路由表 + 各域 Mixin (vigil/api/*)
                                          ├─ Storage    SQLite 单连接 + RLock (vigil/storage/*)
                                          ├─ Scheduler  定时循环 + 线程池 + 防重 (vigil/scheduler.py)
                                          └─ Notifier   桌面卡片 / Webhook / 邮件 (vigil/notify.py)

前端：React 18 + Ant Design 5 + Vite
      构建产物落在 vigil/static/，由后端直接静态托管
```

- HTTP 层是标准库 `http.server.ThreadingHTTPServer`（`vigil/app.py`），没有 Flask/Django。
- API 分发在 `vigil/api/__init__.py` 的**显式路由表**里，每条对应一个域 Mixin 的方法。
- 前端是 **hash 路由的单页应用**（`frontend/src/lib/routes.js`），11 个 Vite 入口：主应用 + 10 个小窗（启动器 / 剪贴板 / 待办 / SSH / IP / 搜索 / 通知 / OCR 面板 / 快速预览 / 钉图）。

---

## 3. 分层与依赖方向

```text
入口            vigil.py / desktop.py
  │
  ▼
HTTP 分发       vigil/app.py（静态 / 流式 / JSON / 访问密码 / 跨站）
  │
  ▼
API 门面        vigil/api/__init__.py（路由表 + Api 组装）
  │             vigil/api/<域>.py（每域一个 Mixin：report / notes / ssh / …）
  ▼
领域模块        reports / report_period / report_llm / notes / sync / checker / scheduler / …
  │
  ▼
持久化 / 工具    vigil/storage/<域>.py（每域一个 Mixin）· vigil/tools/*（重依赖工具）
```

硬规矩（违反即架构腐烂）：

1. **依赖单向**：领域层不得 import `api/` 或 `desktop/`；同包内用 `.`，跨包用绝对导入或 `..`。
2. **门面不改名**：`vigil.api` / `vigil.desktop` / `vigil.storage` 必须继续可导入（测试与 `mock.patch("vigil.x.y")` 依赖字符串目标）。
3. **可选依赖不提到模块顶层**：否则「缺包即整链挂」。
4. **路径推算单源**：一律走 `vigil/paths.py`（`repo_root()` / `app_dir()` / `static_dir()` / `models_dir()`），禁止自己数 `__file__` 层数。
5. **同一件事只允许一种实现**：新概念先全仓 `grep`，发现第二处就合并到第一处。

---

## 4. 后端目录（`vigil/`）

### 4.1 入口与运行时

| 路径 | 职责 | 关键点 |
| --- | --- | --- |
| `vigil.py` | 浏览器模式入口 | 组装 Storage / Scheduler / Notifier / VigilApp，起 HTTP 服务 |
| `desktop.py` | 桌面模式入口（薄壳） | 实际实现见 `vigil/desktop/` |
| `vigil/app.py` | HTTP 分发 | 静态托管、API 分发、访问密码会话、状态徽章、跨站校验 |
| `vigil/web_pages.py` | 小窗 / 徽章 HTML | 各小窗页面的 HTML 生成 |
| `vigil/web_streams.py` | 裸字节流 | 上传、Range、文件预览、用户内容安全头 |
| `vigil/paths.py` | 路径唯一真源 | 打包态（frozen）与源码态统一 |
| `vigil/net.py` | 出网代理 | 每次请求前刷新代理快照，避免「先开程序后开代理」失效 |
| `vigil/deps.py` | 可选依赖探测 | 统一 try-import 与「缺什么」提示 |
| `vigil/secrets.py` | 敏感字段加密 | Windows DPAPI（当前用户 + 本机），存储边界加解密 |
| `vigil/vigil_logging.py` | 日志 | 落 `data/logs/`，密钥不进日志 |

### 4.2 API 层（`vigil/api/`）

- `__init__.py`：**路由表**（`self.routes`，每项是「方法 + 正则 + handler」），`Api.handle(method, path, query, body) -> (status, dict)`。
- `common.py`：`ApiError`、HTTP 方法与区间常量、通用钳制函数。
- `auth.py`：访问密码（PBKDF2 + Cookie 会话），`/api/passwords` 只允许回环访问。
- 其余按域一个文件一个 Mixin：`report.py` / `devlog.py` / `notes.py` / `ssh.py` / `files.py` / `auto.py` / `trending.py` / `proxy.py` / `life.py` / `countdowns.py` / `passwords.py` / `json_tools.py` / `ai.py` / `settings.py`（配合 `settings_domains.py` / `settings_avatar.py`）…

### 4.3 报告域（本次改造重点，单独说明）

| 路径 | 职责 | 唯一口径 |
| --- | --- | --- |
| `vigil/report_period.py` | 周期数学 | 周=周一日期、月=`YYYY-MM`、季=`YYYY-Qn`、年=`YYYY`；区间/归一化/上一期/下级周期全在这里 |
| `vigil/reports_build.py` | 采集与日/周构建 | git 提交收集、范围过滤、日报/周报模板、HTML 渲染 |
| `vigil/reports_periodic.py` | 月/季/年构建 | 分层汇总（季报引用 3 份月报、年报引用 4 份季报）、确定性摘要、覆盖元数据 |
| `vigil/reports_prompts.py` | 提示词与样例 | 每类报告的 system prompt 与内置 few-shot 样例（只放数据） |
| `vigil/report_llm.py` | 每类 AI 配置解析 | `report.llm_by_kind[kind]` / `devlog.llm` 与 legacy `report.llm` 的合并与归一化 |
| `vigil/reports.py` | LLM 调用 + 编排 | `llm_call` / `llm_polish` / `llm_refine` / `generate()`；**LLM 函数必须留在这里**，测试按 `mock.patch("vigil.reports.X")` 打桩 |
| `vigil/report_auto.py` | 自动生成编排 | 周/月/季/年的到点判定、补跑、去重（无数据不造空归档） |
| `vigil/devlog.py` | 开发日志 | 提醒、草稿骨架、成文指令与日志自己的 AI 配置 |

### 4.4 其它领域模块

`notes.py`（笔记）、`note_export.py`、`note_links.py`、`inbox.py`（统一收件箱）、`ai_context.py`（跨模块上下文聚合）、
`sync.py`（OSS / WebDAV 云同步）+ `cloud.py` + `cloud_webdav.py`、`data_snapshots.py`（迁移与周备份）、`workspace_bundle.py`（工作区迁移包）、
`checker.py`（站点/端口探测）、`monitor_rules.py`、`ssl_renew.py`（SSH 联动证书探测/续签/Nginx 发现与故障快照）、`scheduler.py`（定时循环）、
`notify.py`（通知渠道）、`auto_engine.py`（门面与执行期）+ `auto_executors.py`（确定性 I/O 与本地/Shell/脚本/HTTP/通知/落库执行器）+ `auto_compile.py`（AI 图编译/自愈/对话编排）+ `auto_graph.py` + `auto_tools.py` + `auto_sql.py`（自动化节点图、免 SQL 预设、工作区/项目/只读工具面）、
`file_index.py`（本地文件索引）、`peek.py`（Quick Look 预览列表与授权）、`passwords.py`（AES-GCM 密码库、安全体检与 CSV/加密备份）、
`launcher.py` + `launcher_content.py`（全局启动器）、`pinyin_text.py`（拼音工具）、`json_utils.py`、
`trending.py` / `trending_search.py` / `github_repos.py` / `github_workspace.py` / `github_workspace_ext.py`（GitHub 热榜与个人仓库全栈工作台）、`life.py`（人生进度）、`countdowns.py`（倒数日）、
`clipboard.py` + `clipboard_merge.py`、`ocr_format.py` + `ocr_notes.py`、`memory_tools.py`、`record_tools/`、`media_tasks.py`、
`history_qa.py` + `history_attachments.py`（全局 AI 12 源本地检索与附件/多模态解析）、`global_copilot.py`（全局 AI 查证与审批执行）、
`hotkey.py`、`autostart.py`、`updater.py`、`ip_tools.py`、`ports.py`、`ssh_tools.py` + `ssh_transfer.py` + `ssh_ai_agent.py`（SSH AI 安全协作操控）、
`cal_tools.py`、`translate.py`、`context_budget.py`（长会话上下文压缩）、
`lan_share.py`（手机传文件）+ `lan_transfer.py`（局域网设备直传）、`process_mgr.py`，以及 `vigil/tools/*`（图片 / 视频 / 音频 / 源分离 / OCR 与 `ocr_draw.py` 标注渲染 / 全格式预览门面 `preview_extra.py` 与 `preview_{common,docs,archive,media}.py` / 文件管理门面 `file_manager.py` 与 `fm_{rename,clipboard,dupes}.py` / PDF / 对比 / JSON / 网络抓包 `proxy_*.py` / 像素化 / 拼豆等重依赖工具）。

### 4.5 存储层（`vigil/storage/`）

| 路径 | 职责 |
| --- | --- |
| `core.py` | `Storage` 组合类：单连接 + `RLock`、WAL、建表、**幂等迁移**（`_add_column` 补列）、独立索引库句柄 |
| `schema.py` | 主库全部表与 FTS 虚表定义（唯一真源） |
| `index_store.py` | **文件索引独立库** `file_index.db`：百万行索引不占主库全局锁 |
| `util.py` | 通用工具：作者过滤归一、时间戳、FTS 匹配、条件拼接 |
| `<域>.py` | 每域一个 Mixin：`report.py` / `notes.py` / `todo.py` / `ssh.py` / `trending.py` / `auto.py` / `files.py` / `passwords.py` / `countdowns.py` / `clipboard.py` / `upload.py` / `memory.py` / `monitor.py` / `cal.py` / `blobs.py` / `capture.py` / `launcher.py` / `proxy.py` / `lan.py` / `media_tasks.py` / `sync.py` / `stats.py` |

### 4.6 桌面壳（`vigil/desktop/`）

`win32.py`（DWM 主题 / 窗口行为）· `runtime.py`（pywebview 生命周期、托盘、热键）·
`feature_windows.py`（复用主窗口跑小窗）· `popup.py`（桌面通知卡片）· `jsapi.py`（前端 ↔ 原生桥）·
`ocr_panel.py`（识字结果小窗）· `peek_window.py`（Quick Look 快速预览小窗）· `pin_window.py`（WebView2 钉图窗）。

### 4.7 第三方边界

- `requirements.txt`：`jsonschema` / `lunar_python` / `segno` / `ezdxf` / `pypinyin` / `cryptography` / `comtypes`。
- `requirements-desktop.txt`：`pywebview` / `pystray` / `Pillow` / `oss2` / `pymupdf` / `pdf2docx` / `python-pptx` / `numpy` / `paramiko` / `opencv-contrib-python-headless` / `onnxruntime` / `rapidocr-onnxruntime` / `PyAudioWPatch` / `openpyxl` / `imageio-ffmpeg` …
- 规则：**每条依赖都必须 try-import + 降级**，缺包时页面给安装提示，主路径照常。

---

## 5. 前端目录（`frontend/`）

```text
frontend/
├── index.html + 10 个小窗 html（quick / clipboard / todo-quick / ssh-quick / ip-quick /
│                        search-quick / notify / ocr-panel / preview / pin）→ vite.config.js 的 input
├── scripts/
│   ├── build.mjs         构建入口：check-jsx → vite build → copy-vditor
│   └── check-jsx.mjs     JSX 门禁（TDZ、多余自闭合收尾等）
└── src/
    ├── main.jsx          主应用入口
    ├── App.jsx           应用壳：会话、路由、守卫、页面装配（按页 lazy）
    ├── lib/              与业务无关的前端基础设施
    │   ├── routes.js     路由唯一真源：PAGES / NAV_GROUPS / TOOLBOX_GROUPS / parseHashRoute
    │   ├── reportPeriod.js  周期展示口径（与后端 report_period 对齐）
    │   ├── launcherInstant.js  启动器本地 0ms 即时工具（算术/时间戳/色值/快捷前缀）
    │   ├── api.js        fetch 封装（含未授权处理）
    │   ├── aiErrors.js   统一 AI HTTP/429 限流报错翻译（配合 AiErrorBox.jsx）
    │   ├── markdown.jsx  Markdown 渲染（lowlight / mermaid）
    │   ├── search.jsx    搜索高亮组件
    │   └── ui.jsx        通用 UI（骨架屏 / 空态 / 返回顶部 / 加载占位）
    ├── pages/            页面组件（每个页面自持状态；ImagesPage/FilesPage/NotesTab/SshPage 等大页已按子目录拆薄）
    ├── features/         域内逻辑与组件：notes / ssh / files / json / life / reports /
    │                     compare / todo / passwords / trending / inbox / media / ai / …
    ├── components/       跨页复用组件（PageHead / SideNav / TopBar / TiptapEditor / SegTabs /
    │                     AiContextPicker / AiErrorBox / PromptSnippetPicker / GlobalDropOverlay / ShortcutsModal / …）
    ├── styles/           样式与设计令牌：base.css（令牌）/ dark.css（暗色）/ 各域 css（ssh.css 与 notes.css 已按功能域拆为 @import 子文件）
    ├── hooks/            自定义 hook
    └── entries/          10 个小窗的独立入口
```

前端没有全局状态库：**页面自己持有状态，跨页/深链需要的状态写进 hash**（如 `#/records?tab=daily&day=…`、`#/reports?kind=monthly&period=2026-10`）。

### 5.1 页面地图（`routes.js` 的 `PAGES` / `NAV_GROUPS` / `TOOLBOX_GROUPS`）

| 分组 | 路由 | 页面 | 职责 |
| --- | --- | --- | --- |
| 日常 | `#/` | 首页 | 仪表盘：轨迹、待办、倒数日、快捷入口 |
| | `#/inbox` | 收件 | 统一收件箱：暂存速记、剪贴板与 OCR，转笔记/待办/日报 |
| | `#/records?tab=daily\|devlog` | 记录 | 日报（随手记 + Git 提交）与开发日志 |
| | `#/reports?kind=&period=` | 报告 | 周/月/季/年报：左报告库 + 中工作台 + 右 AI 精修 |
| | `#/todo` | 待办 | 优先级 / 标签 / 重复 / 提醒 |
| | `#/notes` | 笔记 | 三段式 Markdown 笔记工作台 |
| 工作台 | `#/git` | 仓库 | Git 项目（工作/个人分类）与提交流 |
| | `#/trending` | 热榜 | GitHub Trending 五口径 + AI 解读 |
| | `#/auto` | 自动 | 自动化节点图与运行历史 |
| | `#/media-tasks` | 任务 | 后台任务中心：音视频与 PDF 任务进度/取消/重试/清理 |
| | `#/ssh` | 终端 | SSH 会话 / SFTP / 转发 / AI 助手 |
| | `#/sites` | 站点 | HTTP / TCP / Ping 监听与告警 |
| | `#/toolbox` | 工具 | 工具箱首页（卡片由 `TOOLBOX_GROUPS` 派生） |
| 工具箱内页 | `#/images` `#/videos` `#/audio` `#/compare` `#/devtools` `#/pdftools` `#/pdf2cad` `#/qr` `#/files` `#/json` `#/passwords` `#/proxy` `#/ip` `#/ports` `#/mshare` `#/lan` `#/clipboard` `#/countdown` `#/life` `#/decision` `#/upload` `#/screenshot` `#/record` `#/memory` | — | 低频工具页（统一在工具箱内，不进侧栏） |
| 底部 | `#/settings?section=` | 设置 | 分组设置页（AI 设置只登记厂商连接与模型目录；功能页配置自己的模型和生成参数） |
| | `#/changelog` | 更新日志 | 版本更新记录（顶栏历史图标进入） |
| | `#/about` | 关于 | 版本与开源信息 |

小窗与启动器是**独立 HTML 入口**（不在这张表里）：`#/` 之外由 `frontend/src/entries/*.jsx` 各自挂载，后端由 `vigil/web_pages.py` 提供兜底 HTML；其中 `quick`（`700×600` 启动器，含即时工具与多目标速记）、`search-quick`（`1180×760` 全盘搜索双栏实时预览）、`ssh-quick`（多标签终端 + SFTP 抽屉 + AI 运维 + 遥测）、`todo-quick` 与 `clipboard`（`localStorage` SWR 瞬时首屏）均通过 `desktop/feature_windows.py` 隐藏复用。

---

## 6. 关键数据流

### 6.1 周期报告生成（手动与自动共用一条链）

```text
report_entries（+ report_projects.category）
   │  范围过滤：work（默认）/ all / custom+project_ids
   ▼
reports_build._scope_entries        未归属条目始终保留
   ▼
reports_periodic.build_periodic_report
   ├─ 月报：原始条目按项目聚合（确定性 cap，超出显式标注）
   ├─ 季报：优先引用 3 份「范围一致」的月报 → 缺失/不一致回退原始摘要
   └─ 年报：优先引用 4 份季报 → 同上
   ▼
模板填充：{{range}} {{overview}} {{work}} {{todos}} {{monitor}} {{trend}}
   ▼
reports.llm_polish
   ├─ system prompt：reports_prompts.SYSTEM_BASE[kind]（每类不同）
   ├─ 每类 AI 配置：report_llm.report_kind_llm_config(kind)
   └─ few-shot：每类 examples，未配置时用该类内置样例
   ▼
storage.save_report(..., meta=…)   meta 记 scope / coverage / source / build_source
```

范围规则（产品口径，写代码前先确认）：

- 自动报告固定 `work`：工作项目 + 未归属项目的手动记录；**个人项目不进自动报告**。
- 手动生成可 `custom` 勾选任意项目（含个人）；未归属记录始终计入。
- 已删除项目遗留的条目按「未归属」处理，不丢内容。

### 6.2 自动调度

```text
Scheduler._loop（TICK 0.5s）
 ├─ 每 3s   reload()                同步内存态与数据库配置
 ├─ 每 30s  待办到期提醒检查
 ├─ 每 60s  报告自动生成检查 ──→ report_auto.auto_generate_reports()
 └─ 每 300s git 提交收集（站点探测按各监听器自己的间隔）
```

`report_auto` 只做「到点判定 + 补跑 + 去重」：日/周/月/季/年各按自己的周期口径取「上一完整周期」；生成走 6.1 同一链；已有存档不覆盖；没有数据的周期不造空归档。

### 6.3 设置五步契约（新增设置项必走）

1. `vigil/settings_contract.py` 的 `DEFAULTS` 补默认值（嵌套写进对应 domain）；
2. 需要进 UI 的加进对应 `*_view` / `get_settings` 返回；
3. 可写的在 `vigil/api/settings.py` 的 `save_settings` / `_save_*` 接字段并校验；
4. 前端面板 `frontend/src/pages/settings/panels/` + `settingsMeta.js` 分组；
5. 调用方用 `storage.get_setting(domain)`，缺字段回落 `DEFAULTS`，**不许各写一份魔法默认值**。

前端另有一条硬约束：`SettingsPage.doSave` 的 payload 是**手写字段清单**，不在清单里的字段前端根本不发（后端全绿也照样「保存后还是旧值」）。`tests/test_settings_payload.py` 用文本契约盯住这条。

### 6.4 前端 ↔ 后端

- JSON 接口：`Api.handle()` 返回 `(status, dict)`；参数不合法抛 `ApiError`，由 HTTP 层转成错误响应。
- 裸字节流（上传 / Range / 文件预览）走 `vigil/web_streams.py`，用户内容统一带 `X-Content-Type-Options: nosniff` + CSP sandbox。
- 静态资源缓存三档（`web_streams._static_cache_policy`）：
  - `index.html`：`no-store`（发版后必须立刻生效）；
  - 带 8 位内容 hash 的 `assets/*`：`max-age=31536000, immutable`；
  - 其余同名文件：`no-cache` + ETag/304。

---

## 7. 数据模型

### 7.1 主库（`data/vigil.db`，SQLite）

按域分组的表（表名即 `vigil/storage/schema.py` 里的真源）：

| 组 | 表 |
| --- | --- |
| 记录与报告 | `report_projects`（含 `category`）、`report_entries`、`reports`（含 `meta`）、`devlogs`、`notes`、`note_groups`、`note_revisions`、`note_visits`、`attachments`、`blobs` |
| 任务与自动化 | `auto_tasks`、`auto_runs`、`auto_chat_sessions`、`auto_chat_msgs`、`media_tasks` |
| 监控 | `monitors`、`monitor_expiry`、`heartbeats`、`incidents`、`cal_days`、`cal_meta` |
| 工具箱 | `clipboard_items`、`inbox_items`、`inbox_assets`、`todos`、`uploads`、`share_links`、`captures`、`screen_frames`、`activity_events`、`file_usage`、`launcher_usage`、`lan_peers`、`lan_transfers` |
| 远程与热榜 | `ssh_hosts`、`ssh_snips`、`ssh_ai_sessions`、`ssh_ai_messages`、`ssh_ai_memory`、`ssh_forwards`、`gh_trending`、`gh_favs`、`gh_desc_i18n`、`gh_read_repos`、`gh_starred_cache` |
| 其它 | `settings`、`sync_state`、`countdowns`、`password_vault`、`password_entries`、`proxy_rules`、`proxy_sessions` |

全文检索：`search_index`（日报条目 / 笔记 / 待办 / 剪贴板 / 开发日志 / 报告归档六类内容）、`memory_fts`。

### 7.2 独立索引库

`file_index.db`（`storage/index_store.py`）：文件索引与正文 FTS 独立存放、独立锁、独立 schema 版本；
索引是可重建缓存，**不进备份**，删库后由调度器自动重建。

### 7.3 敏感字段

`Storage.get_setting/set_setting` 是加解密边界：LLM API Key、SMTP 密码、GitHub Token、OSS AccessKey、SSH 密码/私钥口令等
以 `dpapi:v1:` 前缀密文落库；对外视图只给 `has_*` 标记。`tools/secrets_backup.py` 提供跨机备份导出/导入（可选依赖 `cryptography`）。

---

## 8. 前后端契约速查

### 8.1 报告相关接口

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/report/list?kind=&limit=&offset=&q=` | 归档列表 + `counts`（各类型数量）+ 每条的 `meta`/`label`/区间 |
| GET | `/api/report/view?kind=&period=&scope=&project_ids=` | 看报告；无存档则实时渲染草稿 |
| POST | `/api/report/generate` | `kind/period/scope/project_ids/use_llm/preview`，返回 `md/template_md/source/meta/llm_error` |
| POST | `/api/report/save` | 保存正文（带 `meta` 保留范围与覆盖信息） |
| POST | `/api/report/refine` | 对话式精修（`kind/period/instruction/preset/md/history`） |
| POST | `/api/report/send` | 邮件推送 |
| GET/POST/PUT/DELETE | `/api/report/projects[/{id}]` | Git 项目 CRUD，`category` ∈ `work\|personal` |
| GET | `/api/report/entries` | 条目检索（按日/区间/来源/项目/作者/关键词） |

### 8.2 页面注册七步（前端）

`frontend/src/lib/routes.js` 顶部注释即清单：

1. `pages/` 建页面组件；
2. `PAGES` 注册 hash / label / icon；
3. 进侧栏的加进 `NAV_GROUPS`（或 `BOTTOM_NAV_EXTRA`），工具页进 `TOOLBOX_GROUPS`；
4. `parseHashRoute` 补分支（**旧链接做重定向，别删**）；
5. `App.jsx` 加 lazy import + 渲染分支（+ `fit` 白名单）；
6. `launcher.py` 的 `ACTIONS` 加一条 + `CommandPalette.jsx` 加 `go-*` 条目（两张手写清单，漏一条就搜不到）；
7. `AboutPage.jsx` 功能全景补一行，README 同步。

---

## 9. 任务与并发模型

- `Scheduler` 单线程循环 + 线程池执行长任务；报告/监控/同步各自有防重状态（`_report_fired`、单飞锁、任务级 inflight）。
- 长任务一律走 job：状态可查、归属可辨（`meta` 带 `kind`/uid）、支持停止（停止只置标志，任务在轮次边界收尾，不硬砍）。
- `Storage` 是**单连接 + RLock**：长查询会排队；文件索引这类大体量数据另开库（见 7.2）。
- 桌面退出纪律：托盘退出 / 应用内更新 / 无托盘关窗，**都先关功能小窗**（`force_close_popups`），再关主窗，最后硬退出兜底；否则 pywebview 不会返回，进程残留。

---

## 10. 质量门禁

| 门禁 | 位置 | 说明 |
| --- | --- | --- |
| 文件规模 | 全仓 | 单文件目标 ~800 行；新建超线即打回，存量只许变少 |
| 异常纪律 | 全仓 | 禁止裸 `except Exception` + `pass`；降级必须留痕（写日志 / 回执 / 界面提示） |
| 默认值单源 | `settings_contract.py` | 不在调用点写魔法默认值 |
| 注释规范 | 全仓 | 写「为什么」，不写「是什么」；踩过的坑必须写清 |
| 前端构建门禁 | `frontend/scripts/check-jsx.mjs` | TDZ 引用、多余自闭合收尾等；`npm run build` 先跑它 |
| 后端测试 | `tests/`（模块化 `unittest` 套件） | `python -m unittest tests.test_xxx` 按域跑；跨域或发布前跑全量 |
| 前端契约 | `tests/test_frontend_registry.py` / `test_settings_payload.py` | 前端没有运行器，用**文本契约**锁住注册与 payload |
| 真实回归 | 手工 | GUI 改动要真机走查；`check-jsx` 过了不代表渲染对了 |

---

## 11. 构建与发布

```text
前端：cd frontend && npm run build
      → check-jsx 门禁 → vite build（路由级代码分割）→ 复制 vditor
      → 产物写入 vigil/static/（index.html + assets/*）

桌面：pack.cmd / build_desktop.bat / python tools/release.py
      → PyInstaller onedir（vigil_desktop.spec）+ 内嵌 Python 3.11
      → Inno Setup 打包（installer/vigil.iss）；--lite 产出轻量包
      → update.json / update-lite.json / update-slim.json 分开发布通道
```

注意：

- 前端产物 **进 git**（`vigil/static/`），发版后必须连同 `index.html` 一起更新；`index.html` 是 `no-store`，其余带 hash 的产物长缓存。
- 打包为 onedir（一键 onefile 在 Windows 上有 `%TEMP%` DLL 竞态）。
- 三档打包：`slim` 精简包（`--slim`，只带 `yunet_face.onnx`，四个大模型支持应用内按需下载：`tools/vision_models.py` + `/api/images/models/*`）、`lite` 轻量包（`--lite`，带修补/抠图/清晰化，不含上色/人脸增强）、`full` 离线完整包（全部模型随包）；三档均只带单份 `imageio_ffmpeg` ffmpeg，人脸增强仅 `full` 自带；清单分别写 `update-slim.json` / `update-lite.json` / `update.json`（应用内自动更新只读 `update.json`）。

---

## 12. 扩展落点表

| 我要加… | 落点（按顺序） |
| --- | --- |
| 一个设置项 | `settings_contract.DEFAULTS` → `api/settings.py` 的 `_save_*` → 设置面板 → `SettingsPage.doSave` payload → 补 `test_settings_payload` 契约 |
| 一种新的报告周期 | `report_period.py`（格式/区间/上下级）→ `reports_periodic.py`（构建）→ `reports_prompts.py`（提示词与样例）→ `report_llm.REPORT_LLM_KINDS` → `report_auto.py`（自动生成）→ 设置面板加页签 → 前端 `reportPeriod.js` |
| 一个 API | `vigil/api/<域>.py` 加 Mixin 方法 → `api/__init__.py` 路由表加一行 |
| 一个页面 | 见 8.2 的七步 |
| 一张表 | `vigil/storage/schema.py` 加表 → 对应域 storage Mixin 加读写 → 需要检索就补 FTS 触发器 |
| 一列（老库） | `vigil/storage/core.py` 的 `_migrate` 里 `_add_column`（幂等，**绝不手改用户库**） |
| 一个工具 | `vigil/tools/<域>_tools.py` 业务 + `vigil/api/<域>.py` 路由 + `frontend/src/pages/` 页面 + `routes.js` 注册 + 工具箱卡片（`TOOLBOX_GROUPS` 是唯一真源） |
| 一个小窗 | `frontend/<name>.html` + `src/entries/<name>.jsx` + `vite.config.js` input + `vigil/web_pages.py` 页面 HTML + 桌面 `feature_windows.py` 复用 |

---

## 13. 已知边界

- SQLite 单连接：长事务会阻塞其它读写；大体量数据（文件索引）已拆独立库，其它域仍共用。
- 前端无自动化测试：靠文本契约 + 构建门禁 + 手工走查兜底。
- 云同步是「多设备」而非「多用户」：没有冲突合并算法，只有整块覆盖 + 设备级合并标记。
- 打包体积与可选依赖强相关：精简包已把五大视觉模型改为按需下载、ffmpeg 去重（仅人脸增强在精简包下关闭，其余有传统算法兜底或面板一键补装，不静默失败）。
- 报告的「个人项目」只影响**自动周期报告**；日报、开发日志仍包含全部项目（与产品口径一致）。

---

## 14. 术语

| 词 | 含义 |
| --- | --- |
| 日志（记录） | 日常随手记 / Git 提交的按天汇总，日报页 |
| 开发日志 | 按天成文的长篇 Markdown 日志，独立于报告 |
| 周期报告 | 周报 / 月报 / 季报 / 年报，产出与归档统一在「报告」菜单 |
| 范围（scope） | 一次报告包含哪些项目：`work` / `all` / `custom` |
| 覆盖（coverage） | 长周期报告引用了几份下级报告、哪几份回退了原始摘要 |
| 门面 | 保持对外导入路径稳定的聚合模块（`vigil.api` / `vigil.storage` …） |
| 小窗 | 独立 HTML 入口的轻量窗口（启动器、剪贴板、待办…） |

---

## 15. 文档地图

| 文档 | 面向 | 内容 |
| --- | --- | --- |
| [README.md](../README.md) | 用户 | 项目定位、核心特性、快速开始、快捷键与打包入口 |
| [WORKFLOWS.md](WORKFLOWS.md) | 用户 / 开发者 | **跨模块联动与高效工作流**：全站联动全景图、7 大闭环链路与底层交棒协议 |
| [AGENTS.md](../AGENTS.md) | 开发者 | 开发硬规矩、各域落点与踩坑记录（**改代码前必读**） |
| 本文 | 开发者 | 架构分层、目录、关键数据流、扩展落点 |
| [SUBSYSTEMS.md](SUBSYSTEMS.md) | 开发者 | **逐个子系统**：入口 / 后端 / 数据表 / 依赖 / 关键实现 / 坑 / 排查手册 |
