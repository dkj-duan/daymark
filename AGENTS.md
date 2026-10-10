# AGENTS.md — 日迹 Daymark / vigil 开发约定

给后续迭代者（人和 Agent）看的「新代码放哪、怎么加」速查。架构总览见 `README.md`。

## 项目定位（改代码前先对齐）

- **本地优先、单人 Windows 工具**：后端尽量纯标准库；可选能力（桌面/ONNX/FFmpeg/oss2）必须可降级，主路径不因可选能力挂掉。
- 数据在本地 SQLite 单文件；云端只做多设备同步，不是多租户服务。
- 对外名「日迹 Daymark」，包名/数据目录仍是 `vigil`。

## 分层与新代码落点

```
入口 vigil.py / desktop.py
  → vigil/app.py        HTTP 分发（静态/流式/JSON + 跨站/密码）
  → vigil/api.py        路由表 + Api 组装（各域 Mixin）
  → vigil/api_*.py      某域的 HTTP handler
  → 领域模块            reports / notes / sync / checker / …
  → vigil/storage*.py   SQLite + 文件
  → vigil/scheduler.py  定时任务与监控状态机
```

| 要加什么 | 放哪 |
| --- | --- |
| 新 REST 接口 | 对应域 `api_*.py` 的 Mixin 方法 + 在 `api.py` 的 `routes` 加一行正则 |
| 新定时任务 | `scheduler.py` 的 `_loop` 周期表（写清间隔与防重） |
| 新业务表 | `storage_schema.py` 的 SCHEMA + 对应 `storage_*.py`；全文检索补 FTS 触发器 |
| 新设置项 | **先改 `settings_contract.py`**（见下节），再接到 `api_settings` 与前端面板 |
| 新前端页面 | `frontend/src/pages/` + `routes.js` 注册 + `App.jsx` lazy/渲染分支 |
| 新设置面板 | `frontend/src/pages/settings/panels/` + `settingsMeta.js` 分组 |
| 新热键小窗 | 参照 `quick.jsx` / `desktop_feature_windows.py` 的隐藏复用模式 |
| 图片/视频工具 | 业务在 `image_tools.py` / `video_tools.py`，HTTP 在 `api_images.py` / `api_video.py` |

**别放错：**

- `api_settings.py` 只管设置读写、头像、通知测试——图片处理在 `api_images.py`。
- `App.jsx` 只做壳（会话/路由/守卫/页面装配）；侧栏 `SideNav.jsx`、顶栏 `TopBar.jsx`、路由表 `routes.js` 已拆出，别再塞回去。
- 同步游标/设备信息在 `sync_state` 表，**不要**放进 `settings`（`set_setting` 是整值覆盖，会互相踩）。

## 设置契约（`vigil/settings_contract.py`）

一项设置的固定五步：

1. `DEFAULTS` 补默认值（有嵌套写进对应 domain）；
2. 需要进 UI 的，加进对应 `*_view` / `get_settings` 返回；
3. 可写的，在 `api_settings.save_settings` / `_save_*` 接字段并校验；
4. 前端面板 `pages/settings/panels/`，分类 `settingsMeta.js`；
5. 调用方用 `storage.get_setting(domain)`，缺字段回落 `DEFAULTS`，**不要**各自写死魔法默认值。

敏感字段（API Key、SMTP 密码）在 view 里抹成 `has_*` 标记，明文永不回前端。

## 前端约定

- 多页入口：主应用 + `quick` / `clipboard` / `todo-quick` / `notify` 四个小窗；小窗**优先** `window.pywebview.api.*`，浏览器降级 `fetch /api/*`。
- 路由是自研 hash（`routes.js`）。旧链接要在 `parseHashRoute` 里做重定向，别直接删。
- 构建产物落到 `vigil/static/`；改界面后跑 `cd frontend && npm run build`，纯后端使用不依赖 Node。
- `.js` 文件里不要写 JSX（用 `createElement`，见 `routes.js` / `settingsMeta.js`）；`.jsx` 才可以用 JSX。
- 样式：`styles/base.css` 设计令牌（CSS 变量）+ antd 主题 token（`util.js`）。
- 按钮语义配色（全站统一，别自创）：页面主操作 `type="primary"`；卡片头/行内轻操作（刷新/编辑/展开）`type="text"` + `size="small"`；**破坏性操作（删除/清空/停止/移除）一律 `danger`**——实体按钮 `default+danger`、行内小操作 `text+danger`、确认弹窗用 `okButtonProps={{ danger: true }}`。「刷新」两档是约定不是漂移：工具栏用 default，卡片头用 text。
- 小说工作台是「三栏写作台」布局（`NovelWorkspace` 的 `.nwx`）：左 232px=作品章节（书籍卡＋章节列＋「作品总览」入口与全局健康卡），中=写作区（章头操作行＋格式工具栏＋纸面正文＋AI 局部修改结果卡 `.nwx-air`＋底栏状态），右 328px=AI 助手（`NovelSessionChat` 常驻全高）。AI 局部改写结果卡渲染在纸面内（原文 vs 修改后 + 接受/拒绝/重新生成，接受与拒绝都回传偏好反馈）；章头操作行＝「写整章」`primary` ＋ 审查/存档/改动 ＋「更多」菜单（批量生成/批量重写/自动续写/全书审读/结构复盘/改动历史/导出 TXT）＋「AI 修改」＋「保存」。
- **小说工作台只有一套「看 + 改」界面：作品总览面板** `NovelBookPanel`（Modal，页签＝健康/总纲/人设/剧情/时间线/章纲/细纲/存档）。左栏入口、AI 变更条、AI 通知卡、右栏对话里的「去查看」**全部**用 `openBook(tab)` 落到这里（`DRAWER_TAB_TO_BOOK` 收口页签名）；每块的画法与写路径在 `NovelBookViews.jsx`（`BibleCard`/`BibleEditForm`/`CardForm`/`SynopsisView`/`VolumePlanView`/`LazyInput`），编辑一律 LazyInput 失焦保存或用嵌套小弹窗。**旧的右侧设定抽屉 `NovelSidePanel` 与其 `.nv-side`/`.nv-tabs`/`.nv-tabbody` 样式已删除，不要再引入第二套查看/编辑界面。**
- **AI 助手只有一个入口：对话框。** 现成能力做成「斜杠指令表」——在输入框里打 `/` 弹出，↑↓ 选、Enter 执行（`NovelSessionChat` + `CommandBar` 的 `onKeyDown` 透传）。指令表由 `NovelWorkspace` 的 `commands` 传入，**每一条都必须对应 `novels_agent` 里真实的工具**，没有工具支撑的功能不许加（不做假入口、不铺一片按钮）。命令条的液体填充与面板同色会看不见，故 `.nws-inputbar .cmd-root` 照 SSH 助手同一招垫一块 `--surface-3` 凹槽。
- 改这块先读这段；旧 `.nw-rail`/`.nw-body`/`.nw-ai-fab`/`.nw-ai-panel`（已随 `NovelAiDock` 删除）样式是遗留件，别再往回改。

## 后端约定

- **零/可选依赖**：核心不 import 第三方；桌面/ONNX/oss2/FFmpeg 按需 `import` 并降级。
- HTTP 层是标准库 `BaseHTTPRequestHandler`；JSON 走 `Api.handle`，裸字节流（上传/Range）走 `web_streams.py`。
- 路由表是显式列表（`api.py` `self.routes`），handler 签名 `(match, query, body) -> (status, dict)`，参数错抛 `ApiError`。
- Storage 单连接 + `RLock`，新代码不要开多连接；写路径经 Mixin 方法，别绕过。
- 密钥不进日志（`vigil_logging` 的 `_RedactFilter`）；webhook 只允许 `http(s)://`。
- 可选能力缺失时给中文可执行提示（该装什么），不要抛英文栈给用户。

## 测试

- `python -m unittest discover -s tests`（仓库根目录）。
- 改到哪块就跑哪块：`test_api` / `test_storage` / `test_sync*` / `test_scheduler` / `test_image_tools` …
- Win32/GUI 用 Fake 对象隔离（见 `test_clipboard_auto_paste`、`test_foreground`）；**不要**在测试里杀真进程、弹真窗。
- 新增设置/路由时补一条契约测试，防止前后端形状漂移。

## 打包与发布（很少动）

- PyInstaller **onedir**（onefile 有 `%TEMP%` DLL 竞态，别改成 onefile）。
- 版本与 `update.json` 走 `tools/release.py`；ONNX 模型不进 git，见 `models/NOTICE.md`。

## 已知可选依赖基线

开发机缺 `oss2` / ONNX 时，`test_cloud`、`test_remove_watermark`、部分桌面小窗用例会挂——这是环境缺包，不是回归。跑全量前先心里有数。
