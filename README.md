# 日迹 Daymark — 本地优先的日报周报与个人效率工具箱

留下每天的轨迹。日迹（Daymark）是一个跑在你自己电脑上的「日报/周报 + 笔记 + 待办 + 工具箱 + 网站监听」工具：

- **写日报不用回忆**：工作内容随手记、Git 仓库提交自动收集，到点自动汇总成日报/周报，可选用大模型润色，一键复制或邮件发送；
- **笔记跨设备**：vditor 所见即所得 Markdown，图片/视频附件内容寻址去重，经你自己的阿里云 OSS 桶同步到所有设备；
- **低频工具收进工具箱**：截图 OCR（微信式框选 + 标注 + 离线识字 + 钉桌面）、图片批量处理与 AI 增强、视频处理、文本/文档/图片对比、端口占用排查、大文件直传文件库、屏幕记忆（截存可搜 + 时间追踪）——一张卡片一个工具；
- **顺手盯服务**：把你关心的网站、端口监控起来，挂了弹桌面提醒、发 Webhook，恢复后自动告诉你；
- **Windows 桌面端**：原生窗口 + 托盘常驻 + 全局热键速记/呼出/自由截图，应用内自更新，还能打包成双击安装的安装包。

后端 **纯 Python 标准库零依赖**，前端 **React 18 + Ant Design 5**（路由级代码分割，主包 gzip 65KB），数据 **SQLite 单文件全在本地**，不经过任何第三方。

> **English (brief):** Daymark is a local-first daily/weekly report & personal productivity toolbox for Windows — work log + notes + todos + Git commit collection + screenshot OCR + image/video tools + file library + clipboard history + service monitoring. Pure-stdlib Python backend, React UI, SQLite storage on your machine. Contributions welcome via [CONTRIBUTING.md](CONTRIBUTING.md).

> 代码包名与数据目录仍为 `vigil`（兼容已部署数据）；对外展示名为 **日迹 Daymark**。

```bash
python vigil.py            # 零依赖直接运行，打开 http://127.0.0.1:8686
python vigil.py --desktop  # 桌面模式：原生窗口 + 托盘常驻 + 全局热键
```

![首页工作台](docs/screenshots/home.png)

## 目录

- [功能总览](#功能总览)
- [界面速览](#界面速览)
- [本地启动](#本地启动)
- [调试](#调试)
- [打包与发布](#打包与发布)
- [REST API](#rest-api)
- [项目结构](#项目结构)
- [设计说明](#设计说明)
- [已知边界](#已知边界)
- [开源与贡献](#开源与贡献)

## 功能总览

### 记录与报告

- **日报随手记**：首页快速记录今天做了什么，支持标题与标签；全局热键（默认 `Ctrl+Alt+D`）召唤**全局启动器**——uTools 式聚合搜索：本机应用（开始菜单/桌面快捷方式，回车启动）、笔记/待办/日报/剪贴板/文件库内容直达，输入一句话回车即速记入库，也可一键新建待办、暂停/恢复屏幕记忆。
- **日报/周报自动生成**：到点自动汇总工作记录 + Git 提交 + 服务运行情况（故障事件与在线率）。默认日报每天 22:00、周报每周五 18:00，可在设置里改成周一～周日任意一天与任意时刻；自动生成的周报周期是**上一完整周**（周一～周日）。周报支持 5 套预设模板与自定义占位符（`{{range}}/{{overview}}/{{work}}/{{todos}}/{{monitor}}`）。
- **开发日志**：按天成文的长篇 Markdown 日志（`今日完成 / 进行中 / 问题与风险 / 明日计划` 四段结构），一键从当天的工作记录、Git 提交、完成待办里生成结构化草稿，配置了 LLM 再润色成文（失败自动回落模板），每天到点提醒补写。
- **Git 提交收集**：监听本地 git 仓库（桌面端可用原生文件夹选择器），每 5 分钟自动同步，按 commit hash 去重，按天归入日报；支持按上传人过滤。
- **AI 对话精修**：周报页支持预设指令（压缩/补成果/拆结构/润色）与自定义要求，确认后保存到存档。
- **LLM 智能润色**：OpenAI 兼容协议，内置 DeepSeek / 智谱 GLM / 通义千问 / 小米 MiMo / 自定义预设；API Key 掩码保存，连通性一键测试，润色带结构校验（跑偏自动重试并回落模板）——大模型挂了也不会丢日报。日报固定走模板不进 LLM。
- **邮件推送**：生成即发信（SMTP，SSL/STARTTLS），内置品牌化 Markdown→HTML 排版。

### 笔记与知识

- **Markdown 笔记**：vditor 所见即所得，双页结构（卡片列表 + 全屏编辑/预览），1.5 秒自动保存、标签筛选、全文搜索（命中词描色跳转）。
- **图片/视频附件**：粘贴/拖入/原生选文件皆可，流式 sha256 内容寻址存储（同图多设备只占云端一份）；视频用系统播放器直接打开，绕开浏览器解码问题。
- **版本历史**：并发编辑自动保留冲突副本，每篇可查最近 20 条修订并一键恢复。
- **云同步**：附件与笔记经你自己的阿里云 OSS 桶跨设备同步——推自动（有改动 ≥5 分钟，最小间隔 60s 节流）、拉手动，小图自动补拉、视频点「拉取」才下载（省流量费）；每周全库备份兜底。

### 待办与提醒

- **待办事项**：全宽单栏舞台（捕捉条 + 下划线页签 + 粘性日期头），优先级 / 标签 / 置顶 / 子任务 / 截止时间，按「已逾期 / 今天 / 稍后」分组；支持每天 / 每周 / 工作日 / **每月**重复（月度任务完成即滚动，月末 31 号防漂移）；完成项自动写入日报/周报。
- **到点提醒**：Windows 桌面右上角弹提醒卡片（不抢键盘焦点），未装桌面端时回退系统 Toast，并可走 Webhook、邮件。

### 工具箱（低频工具集中收纳）

![工具箱](docs/screenshots/toolbox.png)

- **截图 OCR**（微信式自由截图）：
  - `F1`（可在设置改）或工具箱进入，全屏压暗、亮区框选，8 手柄缩放、区内拖动、区外重框；
  - 悬浮工具条：矩形 / 椭圆 / 箭头 / 画笔 / 马赛克 / 文字标注 + 红黄蓝色板 + 撤销，标注随导出烙进成图；
  - **识字**：RapidOCR（PaddleOCR 模型 + onnxruntime）离线识别，中英效果远好于系统引擎；未安装时页内一键安装（走国内 pip 镜像链，模型随包）；
  - **钉到桌面**：无边框置顶悬浮，拖动移位、双击 / 右键 / Esc 关闭；
  - 从页面发起的框选完成后，截图与识别文字自动回传页面，可编辑后复制。
- **图片处理**：批量压缩 / 转格式 / 修尺寸 / 水印 / 变换 / 圆角 / 拼接，ZIP 或另存；**AI 增强**——去水印（框选水印区域）、物体消除（涂抹路人/杂物/电线）、旧照修复（划痕/折痕/污渍）、人像抠图，LaMa 本地推理。
- **视频处理**（需 FFmpeg，页内一键安装）：压缩、时长/画面裁剪、转格式、改尺寸、旋转翻转、封面、GIF、音频提取、抽帧。
- **内容对比**：文本/粘贴对比（行级对齐 + 行内字符级高亮、变更导航、相同行折叠、只看差异），图片对比（并排 / 差异热区 / 滑块混合三视图、差异像素占比）；docx（原文样式预览）/ xlsx（网格）/ pptx / pdf（逐页位图）自动抽取进同一 diff 引擎；对比引擎纯标准库。
- **PDF 转 CAD**：矢量 PDF 图纸（CAD 软件导出）还原为可编辑 DXF——贝塞尔曲线最小二乘拟合还原圆/圆弧（微米级精度，不是打散成折线）、TrueType 文字还原为可编辑 TEXT 实体（编码不可靠自动转几何）、颜色/线宽/虚线映射为图层与线型、单位换算（mm/cm/inch/pt）、首页预览与实体统计；扫描件/图片型 PDF 明确识别并拒绝（不硬转垃圾）；结果文件本机保留 1 小时自动清理。
- **端口监听**：进程管理器式界面——树形折叠、CPU/内存/监听端口/连接列，一键扫描本机 TCP LISTEN，找到占用端口的进程并结束它。
- **文件上传（文件库）**：软件商店式页面——列表/网格双视图、分类筛选、在线预览（文本/docx/pdf）、删除连云端对象一起删；大文件直传你自己的阿里云 OSS（流式落盘 → 分片上传 → 全局进度浮层），**上传前先设置名称/类型/描述**；记录跨设备同步，可生成自定义时效的签名分享链接。
- **剪贴板历史**：桌面模式自动记录复制过的文字 / 图片 / 文件（含视频，只记路径）；热键（默认 `Ctrl+Alt+V` 或双击 Ctrl）呼出小窗，点击即再复制并关窗后自动粘回原输入处；可置顶收藏，默认保留 7 天自动清理。
- **屏幕记忆**（本地版「看过即可搜」，**截存与时间追踪默认都关闭**，在设置里按需开启）：
  - 后台默认每 2 分钟静默截一帧（画面没变不存档，dhash 感知去重），RapidOCR 异步识别画面文字入全文索引；
  - 搜索你看过的任何东西：页面文字、窗口标题、应用名，命中出缩略图与上下文，点开看整帧与识别文本；
  - **时间追踪**：记录前台应用与窗口标题（默认每 2 分钟采样一次），生成 24 小时分布（按应用分色堆叠）、应用排行、近 7 天趋势，并自动写进日报/周报的「时间分布」段；
  - 隐私可控：数据只存本机不参与云同步；一键暂停、按进程名排除应用（密码管理器/银行客户端）、图片与文字分开设保留期（**默认全部只留 1 天自动清理**）、页面一键清空；空闲（无键鼠输入）自动跳过；
  - **打游戏不掉帧**：前台是全屏窗口或游戏平台（Steam/Epic/WeGame 等）进程时自动跳过该帧文字识别，画面照存、标题照搜（可在设置关闭）。
- **命令面板**：`Ctrl+K` 或顶栏闪电按钮（组合键可配），全局搜索待办/日报/笔记/剪贴板/Git/网站/端口/文件，直达页面与操作。

### 网站监听

- **三种检查**：HTTP(S)（方法/请求头/请求体、期望状态码段、响应关键词、TLS 证书剩余天数）、TCP、Ping。
- **状态机**：`正常 / 缓慢（超过降级阈值）/ 故障 / 已暂停`，连续失败 N 次才判故障（防抖），重启后故障态不丢。
- **告警闭环**：判故障 → 记录故障事件 → Windows Toast / 桌面卡片 / Webhook / 邮件 → 恢复时再发一条带故障时长的通知。
- **通知渠道**：Webhook（钉钉/飞书/企业微信/Discord/Slack/通用 JSON，最多 10 个）、SMTP 邮件，可按站点开关；逐渠道返回发送结果。
- **状态徽章**：`/badge/<id>.svg`、`/badge.svg`（总体），可直接嵌进 README。

### 桌面端

- **原生窗口**：pywebview + Edge WebView2 渲染，单实例、端口记忆（重启后窗口地址不变）。
- **托盘常驻**：关闭窗口 = 隐藏到托盘，监控继续；托盘菜单直达各功能小窗与退出。
- **开屏动画**：「点阵聚形」粒子聚成「日迹」二字，逐点组合淡入。
- **全局热键**（均可在设置中改，支持双击修饰键如 `double-ctrl`）：

| 热键 | 功能 |
| --- | --- |
| `Ctrl+Alt+H` | 呼出 / 隐藏主面板 |
| `Ctrl+Alt+D` | 全局启动器（搜应用 / 笔记 / 待办，回车速记） |
| `Ctrl+Alt+V` | 剪贴板历史小窗 |
| `Ctrl+Alt+T` | 今日待办小窗 |
| `Ctrl+Alt+K` | 命令面板 |
| `Ctrl+Alt+S`（默认） | 自由截图（框选 / 标注 / 识字 / 钉桌面） |

- **应用内自更新**：启动时检查 update.json，有新版在「关于」页一键下载（带进度条、sha256 校验），点「立即安装」退出并拉起安装向导。
- **开机自启**：设置里开关，写 HKCU Run 注册表键（默认打开主窗口），与安装器选项互通。
- **安装包**：`build_desktop.bat` 一键产出 Inno Setup 安装包（快捷方式/卸载器/可选开机自启，per-user 免管理员）。

### 数据与安全

- **导出归档**：设置中一键导出 JSON（完整业务数据，密钥脱敏）或 Markdown 摘要。
- **数据目录在线迁移**：设置里更换数据目录，数据自动搬过去。
- **安全**：默认只监听 `127.0.0.1`；对局域网开放时建议开启访问密码（PBKDF2 + Cookie 会话）；设置契约统一声明敏感字段并全链路打码。

## 界面速览

**记录 · 日报**：便签卡片按日归档，手动记录与 Git 提交分组展示，右上角切换「开发日志 / 周报」。

![日报](docs/screenshots/daily.png)

**记录 · 开发日志**：从当天素材一键成文，四段结构，LLM 可润色。

![开发日志](docs/screenshots/devlog.png)

**记录 · 周报**：本周记录与提交按项目归纳成 Markdown，AI 精修、复制、纯文本、邮件一站直达。

![周报](docs/screenshots/generate.png)

**笔记**：卡片列表 + 全屏编辑双页结构，vditor 所见即所得，标签与自动保存。

![笔记列表](docs/screenshots/notes.png)

![笔记编辑](docs/screenshots/notes-editor.png)

**待办**：全宽单栏舞台，已逾期 / 今天 / 稍后分组，优先级、标签、重复规则一目了然。

![待办](docs/screenshots/todo.png)

**剪贴板历史**：复制过的内容自动进历史，点击即再复制。

![剪贴板历史](docs/screenshots/clipboard.png)

**剪贴板小窗**：`Ctrl+Alt+V` 或双击 Ctrl 呼出的热键小窗。

![剪贴板小窗](docs/screenshots/clipboard-popup.png)

**Git 项目**：本地仓库提交自动收集、按天分组，随手回顾每段代码是什么时候写的。

![Git 项目](docs/screenshots/git.png)

**网站监听**：HTTP / TCP / Ping 三种检查，正常/缓慢/故障一目了然。

![网站监听](docs/screenshots/sites.png)

**监听详情**：在线率统计、延迟曲线、心跳色带、监控配置。

![监听详情](docs/screenshots/detail.png)

**端口监听**：进程管理器式界面，树形折叠 + 监听端口标注，找到占用端口的进程并结束它。

![端口监听](docs/screenshots/ports.png)

**图片处理**：批量管线 + AI 增强（去水印 / 物体消除 / 旧照修复 / 人像抠图）。

![图片处理](docs/screenshots/images.png)

**视频处理**（需 FFmpeg）：压缩、裁剪、转格式、封面、GIF、音频提取、抽帧。

![视频处理](docs/screenshots/videos.png)

**内容对比**：文本 / 图片 / docx / xlsx / pptx / pdf 一站对比。

![内容对比](docs/screenshots/compare.png)

**文件库**：大文件直传你自己的 OSS 桶，双视图 + 分类筛选 + 分享链接。

![文件库](docs/screenshots/upload.png)

**截图 OCR**：微信式框选截图，离线识别文字，可钉到桌面置顶。

![截图 OCR](docs/screenshots/screenshot.png)

**设置**：个人资料 / 外观 / 全局热键 / 日报周报 / AI 润色 / 开发日志 / 剪贴板 / 通知渠道 / 邮件 / 数据与隐私 / 安全，分组管理。

![设置](docs/screenshots/settings.png)

## 本地启动

### 环境要求

| 场景 | 要求 |
| --- | --- |
| CLI 模式（浏览器使用） | Python 3.10+，核心**尽量零第三方依赖** |
| 前端开发 | Node.js ≥ 18（只在改界面时需要） |
| 桌面模式 | 上面的 Python + `pip install -r requirements-desktop.txt`（pywebview / pystray / Pillow / oss2 / rapidocr 等） |
| 视频处理（可选） | 系统 **FFmpeg**（PATH 或 imageio-ffmpeg）；无则页内引导，一键安装自动走国内 pip 镜像（清华/阿里云），无需代理 |
| 打包安装包 | 再加 pyinstaller 与 Inno Setup 6（见[打包与发布](#打包与发布)） |

桌面模式渲染依赖 **Edge WebView2 运行时**（Win10/11 一般自带；没有时安装器会自动引导安装）。

### CLI 模式（零依赖）

```bash
python vigil.py                    # 默认 127.0.0.1:8686，自动开浏览器
python vigil.py --port 9000        # 指定端口
python vigil.py --host 0.0.0.0     # 对局域网开放（建议先在设置里开启访问密码）
python vigil.py --data-dir D:/vigil-data   # 指定数据目录（默认 ./data）
python vigil.py --no-browser       # 启动时不自动打开浏览器
```

首次进入是空面板：点 **「帮我加几个示例」** 一键添加示例监控（含一个故意指向空端口的监控，等它连续失败两次即可看到完整告警效果）；再到 **Git 项目** 页添加你的本地仓库，提交就会自动进日报。

### 前端开发模式（热更新）

前端是 Vite 多页应用（主应用 + 速记/剪贴板/待办/提醒四个热键小窗页），路由级代码分割（每页一个 chunk）：

```bash
# 终端 1：后端 API（8686）
python vigil.py

# 终端 2：前端开发服务器（5173，/api /status /badge 已代理到 8686）
cd frontend
npm install
npm run dev
```

浏览器打开 <http://localhost:5173> 即可边改边看，React 热更新，DevTools 随便用。

> `npm run build` 会把产物直接输出到 `vigil/static/`，`python vigil.py` 立即生效——仓库里已预构建，纯后端使用不需要 Node。

### 桌面模式（原生窗口 + 托盘 + 热键）

```bash
pip install -r requirements-desktop.txt

python desktop.py            # 独立入口，等价于 python vigil.py --desktop
python vigil.py --desktop    # 同上
python desktop.py --tray     # 启动即隐藏到托盘（可选；开机自启默认打开主窗口）
```

数据目录默认 `%APPDATA%/vigil`（旧版数据在程序目录 `data/` 下会自动迁移）；在设置里更换过目录则读 `%APPDATA%\vigil\data_location.txt` 标记。

桌面端行为要点：

- **关闭窗口 = 隐藏到托盘**，监控/提醒继续跑；托盘菜单「退出」才真正停止；
- **端口自动挑选并记忆**在数据目录 `port.txt`，重启后窗口地址不变；
- **单实例锁**：数据目录下 `desktop.lock`，重复启动直接退出（Inno Setup 安装器也靠命名互斥体检测运行中实例）。

### 数据都在哪

```
<data-dir>/
├── vigil.db          # 全部业务数据（SQLite，WAL 模式）
├── port.txt          # 桌面端记住的端口
├── desktop.lock      # 单实例锁
├── logs/vigil.log    # 运行日志
├── clipboard/        # 剪贴板图片
├── bin/              # ffmpeg.exe（一键安装的 pip 路线装完复制进来，不跟 Python 环境走）
├── images/           # 图片处理另存（默认 daymark-images-日期/）
├── videos/           # 视频处理另存（需 FFmpeg）
└── notes/files/      # 笔记附件（按 sha256 内容寻址）
```

## 调试

### 日志

所有运行日志落在 **数据目录 `logs/vigil.log`**（同时输出到 stderr）。打包成 windowed exe 后没有控制台，这个文件是唯一的排查入口——桌面端启动日志会直接打印它的位置：

```
grep "热键\|桌面\|ERROR" /d/软件/Vigil/data/logs/vigil.log
```

### 前端调试

1. **浏览器调试（推荐）**：桌面端本质是本地 HTTP 服务 + WebView2，桌面端跑起来后直接用浏览器打开 `http://127.0.0.1:<端口>`（端口看数据目录 `port.txt`），就是同一个界面，浏览器 DevTools 全套可用。开发模式走 [5173 热更新](#前端开发模式热更新)。
2. **WebView2 内调试**：把 `vigil/desktop.py` 末尾的 `wv.start(gui=None)` 临时改成 `wv.start(gui=None, debug=True)`，pywebview 会启用 WebView2 DevTools（窗口内右键 → 检查）。
3. **热键小窗页面**也是普通 Vite 入口（`quick.html` / `clipboard.html` / `todo-quick.html` / `notify.html`），浏览器直接访问 `/static/clipboard.html` 即可调（数据自动降级走 HTTP 接口）。

### 后端调试

- 纯标准库 HTTP 服务（`http.server` 线程池），直接在 `vigil/api.py` 的 `Api.handle` 打断点/加日志即可；路由表在 `Api.__init__` 里集中注册。
- 调度器、通知、同步都在后台线程，日志里按 `vigil.scheduler` / `vigil.notify` / `vigil.sync` 等 logger 名过滤。

### 跑测试

标准库 unittest，无需装任何东西：

```bash
python -m unittest discover -s tests        # 全量
python -m unittest tests.test_storage       # 单模块
python -m unittest tests.test_sync_two_way  # 双向同步合并语义
```

测试自带 HTTP/云存储 fixture，全部跑临时目录，**不会碰你的真实数据目录**。

### 已知的坑

- **构建前端必须用 `npm run build`**，不要直接 `npx vite build`——vite 的 `emptyOutDir` 会先清空 `vigil/static/`，把预置的 vditor 静态资源一起清掉；`npm run build` 里的 `copy-vditor.mjs` 负责把它恢复回来。
- **测试别碰全局状态**：写测试时一律用 fixture 临时目录，不要读写真实数据目录/注册表标记（有过血泪教训）。
- 热键没反应先看日志里有没有「热键注册失败（可能被其他程序占用）」——`RegisterHotKey` 是系统级注册，被别的软件占了就注册不上，换个组合键即可。
- 改了热键/设置不生效：设置保存后会热重载热键监听，若仍旧，看日志确认新组合键是否注册成功。

## 打包与发布

### 一条流水线打包 Windows 安装包

前置（一次性）：

```bash
pip install pyinstaller -r requirements-desktop.txt
winget install -e --id JRSoftware.InnoSetup   # 只验证 PyInstaller 产物可跳过
```

然后：

```bash
build_desktop.bat          # 完整包：全部 AI 模型随包（安装包 ~1.3GB）
build_desktop_lite.bat     # 轻量包：剔除旧照修复的上色(436MB)与人脸增强(325MB)
                           # 模型，安装包小约 760MB；旧照修复仍可用（LaMa 修
                           # 损伤，无人脸增强），上色模型可在应用内按需下载补装
```

两个脚本走同一条流水线（PyInstaller spec 读 `VIGIL_PACK_MODE` 环境变量区分）。

它是三步流水线，失败即停：

1. `cd frontend && npm run build` — 构建前端到 `vigil/static/`；
2. `python -m PyInstaller vigil_desktop.spec --noconfirm` — 打包程序目录；
3. 自动找 Inno Setup 6 的 `ISCC.exe` 编译安装包（找不到会跳过并提示）。

| 产物 | 说明 |
| --- | --- |
| `dist/Vigil/` | 程序目录（Vigil.exe + 运行库），目录模式运行、无临时解压 |
| `dist/VigilSetup-<版本>.exe` | 安装包：快捷方式、卸载器、开机自启选项、应用图标与版本信息 |

版本号取自 `vigil/__init__.py` 的 `__version__`（当前 2.0.9）。

模型分发分两类：`models/*.onnx`（去水印/修复/抠图/上色 AI 模型）不入 git，发布前放到仓库 `models/` 目录，spec 按文件存在与否条件打包、缺失自动降级；**RapidOCR 识别模型随 pip 包自带**，装了依赖就自动进安装包。**录屏/视频 FFmpeg**：构建环境装了 `imageio-ffmpeg` 时，spec 会把自带的 `ffmpeg.exe` 打进包内 `bin/`，目标机开箱可录；**扬声器采集** `PyAudioWPatch` 一并收包，缺包会在构建日志里告警。

安装包要点：per-user 安装无需管理员权限；用户数据在 `%APPDATA%\vigil`，升级/卸载都不动它；老系统缺 WebView2 运行时时安装器自动下载微软官方引导器；未签名，首次运行有 SmartScreen 提示（「仍要运行」即可）。

### 发布新版本（应用内检查更新）

推荐一条命令（改版本号 → 打包 → 生成 update.json）：

```bash
python tools/release.py 2.0.9 --notes "修复xxx，新增yyy"
python tools/release.py 2.0.9 --dry-run   # 只打印将执行的步骤
```

手动等价流程：

```bash
# 1. 改 vigil/__init__.py 的 __version__，然后跑 build_desktop.bat
# 2. 生成带 sha256 的 update.json
python tools/make_manifest.py dist/VigilSetup-<版本>.exe --notes "本次更新说明"
# 3. Gitee 发发行版：标签 v<版本>，附件上传 dist/VigilSetup-<版本>.exe
# 4. 确认附件就位后，提交并推送 update.json 与版本号改动
```

> 顺序不能反：update.json 一推出去，所有已装应用立刻能看到新版本并开始下载，附件没传好就是 404。清单里的 sha256 用于升级包完整性校验，请确认 Release 附件与本地构建是同一次产物。

## REST API

所有接口 JSON 进出，`Api.handle(method, path, query, body)` 集中分发：

```
# 监控
GET    /api/overview                        # 仪表盘聚合（状态/延迟/在线率/spark/事件）
GET|POST /api/monitors                       # 监控列表 / 创建
PUT|DELETE /api/monitors/{id}                # 更新 / 删除（连同历史）
POST   /api/monitors/{id}/pause|resume|check
GET    /api/monitors/{id}/heartbeats?range=1h|24h|7d
GET    /api/incidents?monitor_id=&limit=     # 故障事件
POST   /api/test                             # 只测一次，不落库（表单"测试"按钮）
POST   /api/seed                             # 一键添加示例监控
GET    /badge/<id>.svg · /badge.svg          # 状态徽章

# 日报 / 周报 / 开发日志
GET|POST /api/report/entries                 # 日报条目（day/source/tags/q 过滤 + 分页）
PUT|DELETE /api/report/entries/{id}
GET|POST /api/report/projects                # Git 监听项目
POST   /api/report/projects/{id}/sync        # 立即同步该仓库提交
GET    /api/report/list?kind=daily|weekly    # 已生成报告
GET    /api/report/view?kind=&period=        # 查看报告（无存档则实时渲染草稿）
POST   /api/report/generate|refine|save|send
GET    /api/report/llm/providers             # LLM 厂商预设
POST   /api/report/llm/test                  # LLM 连通性测试
GET|POST /api/devlog · POST /api/devlog/auto # 开发日志读写 / 一键成文
GET    /api/devlog/month                     # 按月归档

# 笔记 / 同步
GET|POST /api/notes · GET|PUT|DELETE /api/notes/{uid}
GET    /api/notes/{uid}/revisions            # 版本历史
POST   /api/notes/{uid}/revisions/{rev}/restore
GET|POST /api/notes/tags                     # 标签
POST   /api/notes/att/{uid}/fetch            # 拉取云端附件
GET    /api/notes/blobs/orphans · POST .../purge
GET|POST /api/sync/status|push|pull|discover|clean-cloud · GET /api/sync/progress

# 待办 / 剪贴板 / 端口 / 图片 / 视频
GET|POST /api/todos · PUT|DELETE /api/todos/{id}
POST   /api/todos/{id}/toggle|pin · POST /api/todos/clear-done
GET    /api/clipboard/list · POST /api/clipboard/clear
POST   /api/clipboard/{id}/copy|pin · DELETE /api/clipboard/{id}
GET    /api/ports · POST /api/ports/kill     # 进程/端口扫描 / 结束进程
POST   /api/images/process                   # 批量图片：压缩/转格式/缩放/水印/变换/合并 → ZIP 或另存
GET    /api/images/cv/status · POST /api/images/cv/install   # 去水印依赖探测 / 一键安装
GET    /api/videos/ffmpeg                    # FFmpeg 探测
POST   /api/videos/probe · POST /api/videos/process  # 视频路径处理（需 FFmpeg）

# 内容对比
POST   /api/compare/text                     # 文本 diff（{text} 或 {path} 两种源）
POST   /api/compare/image                    # 图片像素 diff（{path} × 2）
GET    /api/compare/file/<hash>/diff.png     # 差异热区图（落盘缓存）

# 截图 OCR（工具箱 → 截图 OCR）
GET    /api/ocr/status                       # 引擎探测（rapidocr/winocr/系统 OCR）
POST   /api/ocr/capture                      # 截全屏（可选区域）+ 顺带 OCR
POST   /api/ocr/image                        # base64 图片 OCR
POST   /api/ocr/pin · POST /api/ocr/pin/close # 钉图到桌面 / 关闭全部钉图
POST   /api/ocr/snip                         # 自由框选（长轮询，完成后返回截图+文字）
POST   /api/ocr/install                      # 一键安装本地识别引擎（镜像链）

# 文件上传（工具箱 → 文件库）
GET    /api/upload/config                    # 配置门禁（未配云同步/缺 oss2 时给引导文案）
POST   /api/upload/file?name=…               # 裸字节流式接收 → 起后台上传任务（app.py 前置分支）
GET    /api/upload/progress?job=…            # 单任务进度（running/done/error/cancelled）
POST   /api/upload/cancel                    # 取消后台上传任务
GET    /api/uploads                          # 文件库列表（上传历史，落库持久化）
DELETE /api/uploads/<id>                     # 删除记录（done 状态连云端对象一起删）
POST   /api/uploads/<id>/share               # 生成自定义时效签名分享链接

# 系统
GET|POST /api/settings                       # 全部设置
GET|POST /api/home · GET /api/search?q=      # 首页聚合 / 全局搜索
GET    /api/notices/timeline                 # 通知中心时间线
GET|POST /api/data-dir · POST /api/data-dir/move   # 数据目录查看与在线迁移
POST   /api/app/restart                      # 应用重启
GET    /api/update/check|progress · POST /api/update/download|install
POST   /api/profile/avatar · DELETE ...      # 头像上传/删除
GET|POST /api/export · POST /api/export/save # 导出 JSON / Markdown
POST   /api/notify/test                      # 向所有已启用渠道发测试通知
POST   /api/login                            # 访问密码登录（PBKDF2 + Cookie 会话）
```

## 项目结构

```
vigil.py                # CLI 入口（--desktop 进入桌面模式）
desktop.py              # 桌面端独立入口
vigil/
├── __init__.py         # 版本号 __version__
├── app.py              # HTTP 服务：跨站防护 / 会话 / 静态资源 / 流式路由前置
├── api.py              # REST 路由门面（域实现在 api_*.py Mixin）
├── api_*.py            # 按域拆分：monitor/report/todo/notes/clipboard/compare/
│                       #   video/upload/sync/app/settings/images/ocr/auth/common
├── settings_contract.py # 设置契约：各域默认值 / 前端形状 / 敏感字段脱敏的唯一来源
├── storage.py          # SQLite 持久层门面（域实现在 storage_*.py Mixin，WAL）
├── storage_*.py        # 持久层按域拆分：schema/util 基础件 + core 组合 +
│                       #   monitor/report/clipboard/todo/stats/notes/blobs/sync/upload 域 Mixin
├── checker.py          # HTTP / TCP / Ping 检查器（超时强制、重定向、证书解析）
├── scheduler.py        # 调度循环 + 线程池 + 防抖状态机 + 报告定时生成 + 同步单飞线程 + 每周备份
├── reports.py          # 日报/周报：Git 收集、模板汇总、LLM 润色（结构校验）、邮件推送
├── devlog.py           # 开发日志：素材成文、LLM 润色、到点提醒
├── notes.py            # 笔记附件摄取：流式 sha256、魔数嗅探、内容寻址存储（notes/files/）
├── cloud.py            # 云对象存储薄封装（oss2）+ provider 注册表 + 错误翻译
├── sync.py             # 跨设备同步：gzip 快照 push/pull、LWW 合并（纯函数）、附件队列
├── notify.py           # Windows Toast(PowerShell) / Webhook / SMTP 分发
├── desktop_popup.py    # 桌面提醒弹窗：右上角卡片堆叠（不抢焦点，10 秒自毁）
├── clipboard.py        # 剪贴板历史：监听线程 + 三类内容捕获 + 写回剪贴板
├── ports.py            # 本机 TCP LISTEN 扫描 + 结束占用进程（netstat/taskkill）
├── image_tools.py      # 图片处理管线（Pillow）+ 去水印修补（OpenCV/LaMa 可选）
├── video_tools.py      # 视频处理：FFmpeg 探测与参数构建（可选外部依赖）
├── compare.py          # 对比引擎：文本行级+行内字符级 diff、图片像素差分（纯标准库）
├── colorizer/restorer/face_restorer/lama/cutout.py  # 可选 ONNX AI 引擎族
├── ocr_tools.py        # 截图 OCR：RapidOCR→winocr→系统 OCR 引擎链 +
│                       #   微信式框选遮罩（标注/工具条/钉图，tkinter）
├── hotkey.py           # 全局热键（Windows 原生 RegisterHotKey，纯标准库）+ 功能小窗注册表
├── desktop.py          # 桌面模式装配门面：run_desktop 主流程 + 托盘图标 +
│                       #   re-export 历史导入路径
├── desktop_runtime.py  # 桌面基座：数据目录定位、单实例锁、端口挑选（无 GUI 依赖）
├── desktop_win32.py    # Win32 辅助：句柄、前台抢焦点、置顶居中、关窗自动粘贴
├── desktop_feature_windows.py  # 热键小窗与主面板唤起（隐藏复用状态机）
├── desktop_jsapi.py    # window.pywebview.api 桥：速记/剪贴板/待办/附件/对话框
├── web_streams.py      # 流式路由 Mixin：视频 Range、裸字节上传、文件下载
├── autostart.py        # 开机自启（HKCU Run 注册表键）
├── updater.py          # 应用自更新：检查 update.json → 下载（sha256 校验）→ 安装向导
└── static/             # 前端构建产物（已预构建，无需 Node）
frontend/               # 前端源码（Vite + React 18 + Ant Design 5，路由级代码分割）
├── index.html          # 主应用（首页/记录/笔记/待办/工具箱/Git/监听/端口/设置…）
├── quick|clipboard|todo-quick|notify.html  # 四个热键小窗 / 提醒卡片入口
└── src/
    ├── routes.js       # 路由表 + hash 解析（App.jsx 只剩壳）
    ├── SideNav.jsx · TopBar.jsx  # 侧栏导航 / 顶栏（全局搜索 + 通知中心）
    └── pages/          # 页面组件（upload/ images/ settings/ 等按域分子目录）
installer/vigil.iss     # Inno Setup 安装包脚本（含 WebView2 引导安装）
tools/
├── release.py          # 一键发布：改版本号 → 打包 → 生成 update.json
├── make_manifest.py    # 生成带 sha256 的 update.json
└── make_icon.py        # 应用图标生成（assets/vigil.ico）
build_desktop.bat       # 打包流水线：前端 → PyInstaller → Inno Setup
tests/                  # 单元/集成测试（unittest，自带 fixture，跑临时目录）
```

## 设计说明（给会读源码的你）

- **防抖状态机**：失败先攒计数（心跳仍如实记录每次失败），达到阈值才切 `down` 并开故障事件；任意一次成功立即恢复并关闭事件。服务重启后如果还有未关闭的故障事件，监控直接以 `down` 态恢复，保证"恢复通知"不丢。
- **检查并发**：单个调度线程只负责按 `next_run` 到期投递，检查在 12 线程池里执行；`inflight` 集合防止慢目标堆叠。
- **Git 提交去重**：`git log --all` 首次全量、之后按时间增量，按 commit hash 唯一索引（NULL 项目桶防重），重复同步不会产生重复条目。
- **全文检索**：`search_index`（FTS5）统一索引日报条目/笔记/待办/剪贴板/开发日志/存档报告六类内容。索引侧逐字符切分（unicode61 默认把整串中文当一个 token，拆成单字后查询侧包成短语，才得到与 LIKE 一致的子串语义）；同步靠建表触发器，任何写路径（含 sync 的裸 SQL）行改即重索引；查询词带标点时回落 LIKE 字面匹配，SQLite 未编入 FTS5 模块时整体降级 LIKE，不拖垮启动。
- **报告双保险**：模板汇总为底，LLM 润色带结构校验（日期锚点/章节保留率），跑偏自动带纠错提示重试一次，仍失败回落模板文本。
- **OCR 引擎链**：rapidocr（模型随包，离线）→ winocr → pytesseract → Windows.Media.OCR 兜底。系统 OCR 在部分机器上"引擎可建但识别恒空"，所以主引擎必须是自带模型的 RapidOCR；引擎按可用性动态探测，页内一键安装走镜像链。
- **截图遮罩（tkinter）**：全屏截图打底 + 暗化图层 + 选区亮块双图层叠加；tkinter 颜色不支持 8 位 alpha、PhotoImage 必须显式绑 master（跨线程 `_default_root` 陷阱）、工具条重画要全量登记删除——这三条都有源码级测试锁定。框选经 API 发起时是长轮询，用户点「确认」后截图与文字一并回传页面。
- **设置契约**：`settings_contract.py` 是设置项默认值/前端形状/敏感字段脱敏的唯一来源；读写副作用（热键热重载等）仍留在 api_settings。
- **图表降采样**：7 天原始心跳可能上万点，接口按 300 桶聚合（延迟取均值、状态取最坏）；图表为手写 SVG（平滑贝塞尔 + 渐变面积），不引图表库。
- **通知隔离**：通知失败永不影响监控主流程，逐渠道返回结果（设置里的"发送测试通知"能直接看每个渠道的成败）。
- **桌面小窗隐藏复用**：pywebview 的 destroy 会连 WebView2 控制器一起拆掉，下次呼出要全额重建（进程 + 渲染 + 首帧）——小窗关闭走"隐藏"，超时才真销毁；最小化的主面板唤回必须走 UI 线程恢复 `WindowState`，跨线程 `ShowWindow(SW_RESTORE)` 只能恢复窗框，WebView2 已停帧，出来就是白屏。
- **笔记同步的合并语义**：每台设备只写自己那一个云端快照对象（无并发写冲突），全量 gzip 快照不做增量日志；合并胜出 = `max(rev_at, device_id)`（LWW），`rev_at` 是混合逻辑钟（HLC），本机时钟回拨不会倒退，uploads 时间戳同机制；跨设备 2 分钟内的互写判并发冲突，本地被覆盖的版本进 `note_revisions`（每篇 20 条）可恢复；删除是墓碑且永不清理。`merge_rows` 是不碰 storage 的纯函数，表驱动测试覆盖。附件内容寻址（sha256），同图两台各传一次只占云端一份。

## 已知边界

- Ping 依赖系统 `ping` 命令解析输出，属于尽力而为；精确探测请用 TCP 类型。
- 访问密码的会话存在内存里，重启服务后需重新登录。
- 邮箱授权码、LLM API Key 与云同步 AccessKey 明文存本地 SQLite（本工具定位是单机自用，请勿把数据目录提交进仓库；日志与导出侧已做打码）。
- 云同步走你自己的阿里云 OSS 桶：标准存储约 ¥0.12/GB/月，**外网下行约 ¥0.5/GB 才是大头**——这正是"视频不自动拉、大图手动拉"的原因。
- 截图框选支持多显示器（抓的是整个虚拟桌面）；**混合 DPI**（两块屏缩放比例不同）时副屏选区可能有偏移，同缩放比例无碍。
- Windows 安装包未签名，首次运行会有 SmartScreen 提示（「仍要运行」即可）。
- **平台**：深度集成 Windows（托盘、全局热键、剪贴板、WebView2）。其它系统可跑 CLI + 浏览器模式，但桌面体验不保证。
- **可选依赖**：云同步需 `oss2`；截图识字推荐 rapidocr（页内一键安装）；图片 AI / 视频工具需 OpenCV、ONNX、FFmpeg 等。缺包时功能降级并提示安装，**全量测试在缺包环境应显示为 skip 而不是 fail**。

## 开源与贡献

- 本项目以 [MIT License](LICENSE) 开源。欢迎 Issue / PR，流程见 [CONTRIBUTING.md](CONTRIBUTING.md)；漏洞请按 [SECURITY.md](SECURITY.md) 私下报告。
- 架构与「新代码放哪」见 [AGENTS.md](AGENTS.md)。
- **Fork 说明**：应用内自动更新与上色模型清单默认指向本仓库的 Gitee 地址（`update.json` / `colorize.manifest.json`）。Fork 后请改为自己的发布源，否则会拉到上游安装包。
- CI：`.github/workflows/ci.yml`（unittest 多版本 + 前端 build）。

---

MIT License.
