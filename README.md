# 日迹 Daymark — 本地优先的日报周报与个人效率工具

留下每天的轨迹。日迹（Daymark）是一个跑在你自己电脑上的「日报/周报 + 待办 + Git 项目 + 网站监听」工具：

- **写日报不用回忆**：工作内容随手记、Git 仓库提交自动收集，到点自动汇总成日报/周报，可选用大模型润色，一键复制或邮件发送；
- **顺手盯服务**：把你关心的网站、端口监控起来，挂了弹 Windows 通知、发 Webhook，恢复后自动告诉你；
- **Windows 桌面端**：原生窗口 + 托盘常驻 + 全局热键速记，还能打包成双击安装的安装包。

后端 **纯 Python 标准库零依赖**，前端 **React 18 + Ant Design 5**，数据 **SQLite 单文件全在本地**，不经过任何第三方。

> 代码包名与数据目录仍为 `vigil`（兼容已部署数据）；对外展示名为 **日迹 Daymark**。

```
python vigil.py          # 零依赖直接运行，打开 http://127.0.0.1:8686
python vigil.py --desktop  # 或用桌面模式：原生窗口 + 托盘常驻
```

![首页工作台](docs/screenshot-home.png)

## 为什么是日迹

- **后端零依赖**：只用 Python 3.10+ 标准库（SQLite / http.server / 线程池），没有 pip install。
- **数据全在本地**：SQLite 单文件，桌面模式落 `%APPDATA%/vigil`，可随时换目录迁移，不经过任何云。
- **日报闭环**：随手记 + Git 提交 + 服务运行情况自动汇总；模板为底，LLM 润色失败自动回落，到点自动生成、可自动发信。
- **告警闭环**：连续失败 N 次才判故障（防抖）→ 记录故障事件 → Windows Toast / Webhook / 邮件 → 恢复时再发一条带故障时长的通知。
- **桌面体验**：原生窗口、托盘常驻（关窗不退出）、全局热键速记（默认 `Ctrl+Alt+D`）、单实例、端口记忆；一条命令打包安装包。

## 功能一览

| 能力 | 说明 |
| --- | --- |
| 日报随手记 | 首页快速记录今天做了什么；全局热键（默认 `Ctrl+Alt+D`）随时召唤速记小窗，支持标签 |
| 待办事项 | 完整待办管理：优先级 / 标签 / 置顶 / 子任务 / 截止时间，到点自动弹 Windows 系统通知，并可走 Webhook、邮件；支持每天 / 每周 / 工作日 / 每月重复（完成即滚动到下一次），热键小窗顶部显示今日概览；完成项自动写入日报/周报 |
| 周月回顾 | 首页「本周回顾」统计工作记录 / Git 提交 / 完成待办 / 故障事件，并按天展示活跃度曲线 |
| 导出归档 | 设置中一键导出 JSON（完整业务数据，密钥脱敏）或 Markdown 摘要，便于本地备份 |
| 命令面板 | `Ctrl+K` 或顶栏闪电按钮：搜索待办/日报/笔记/剪贴板/项目，并快速跳转页面与操作 |
| 笔记与云同步 | 「记录」页的笔记标签：vditor 所见即所得 Markdown 编辑、1.5 秒自动保存、图片/视频附件（粘贴/拖入/原生选文件，内容寻址去重）。附件经你自己的阿里云 OSS 桶跨设备同步：推自动（有改动 ≥5 分钟）、拉手动，小图自动补拉、视频点「拉取」才下载；并发编辑自动保留冲突副本，每周全库备份兜底 |
| 通知中心 | 顶栏时间线：网站异常/恢复、日报周报生成、待办提醒与逾期，点击直达相关页面 |
| AI 对话精修 | 周报页支持预设指令（压缩/补成果/拆结构/润色）与自定义要求，确认后保存到存档 |
| Git 提交收集 | 监听本地 git 仓库（桌面端可用原生文件夹选择器），每 5 分钟自动同步，按 commit hash 去重，按天归入日报 |
| 日报/周报生成 | 到点自动汇总（默认日报 22:00、周报周六 18:00，可在设置中改为周一～周日任意一天）：工作记录 + 代码提交 + 服务运行情况（故障事件与在线率）；周报支持自定义模板与占位符 |
| LLM 智能润色 | OpenAI 兼容协议，内置 DeepSeek / 智谱 GLM / 通义千问 / 小米 MiMo / 自定义预设；API Key 掩码保存，连通性一键测试，润色失败自动回落模板 |
| 邮件推送 | 生成即发信（SMTP，SSL/STARTTLS），内置品牌化 Markdown→HTML 排版 |
| 网站监听 | HTTP(S)（方法/请求头/请求体、期望状态码段、响应关键词、TLS 证书剩余天数）、TCP、Ping 三种检查 |
| 状态机 | `正常 / 缓慢（超过降级阈值）/ 故障 / 已暂停`，连续失败 N 次才判故障，重启后故障态不丢 |
| 通知渠道 | Windows Toast、Webhook（钉钉/飞书/企业微信/Discord/Slack/通用 JSON，最多 10 个）、SMTP 邮件，可按站点开关 |
| 桌面模式 | 原生窗口 + 托盘常驻、三个功能热键小窗（速记 `Ctrl+Alt+D` / 剪贴板 `Ctrl+Alt+V` / 待办 `Ctrl+Alt+T`，均可在设置中改）、单实例、端口记忆、数据目录在线迁移 |
| 剪贴板历史 | 桌面模式自动记录复制过的文字 / 图片 / 文件（含视频，只记路径）；`Ctrl+Alt+V` 或双击 Ctrl 呼出小窗点击即再复制；可置顶收藏，默认保留 7 天自动清理 |
| 安装包 | `build_desktop.bat` 一键产出 Inno Setup 安装包（快捷方式/卸载器/可选开机自启） |
| 状态徽章 | `/badge/<id>.svg`、`/badge.svg`（总体），可直接嵌进 README |
| 安全 | 默认只监听 127.0.0.1；可在设置里开启访问密码（PBKDF2 + Cookie 会话） |

## 界面速览

**日报**：便签卡片按日归档，手动记录与 Git 提交分组展示。

![日报](docs/screenshot-daily.png)

**Git 项目**：本地仓库提交自动收集、按天分组，随手回顾每段代码是什么时候写的。

![Git 项目](docs/screenshot-git.png)

**剪贴板历史**：电脑上复制过的内容自动进历史，热键呼出小窗、点击即再复制。

![剪贴板历史](docs/screenshot-clipboard.png)

**周报**：本周记录一键汇总成 Markdown，支持复制与生成记录归档。

![周报](docs/screenshot-generate.png)

**网站监听**：HTTP / TCP / Ping 三种检查，正常/缓慢/故障一目了然。

![网站监听](docs/screenshot-sites.png)

**监听详情**：在线率统计、延迟曲线、心跳色带、监控配置。

![监听详情](docs/screenshot-detail.png)

**设置**：基础 / 数据存储 / 日报周报 / LLM 智能润色 / 通知 / 安全，六组设置一目了然。

![设置](docs/screenshot-settings.png)

## 快速开始

```bash
# CLI 模式（零依赖）：后端 + 自动开浏览器
python vigil.py
python vigil.py --port 9000
python vigil.py --host 0.0.0.0   # 对局域网开放（建议先在设置里开启访问密码）
python vigil.py --data-dir D:/vigil-data

# 桌面模式：原生窗口 + 托盘常驻 + 全局热键
pip install -r requirements-desktop.txt
python vigil.py --desktop        # 等价 python desktop.py
```

首次进入是空面板：点 **「帮我加几个示例」** 一键添加示例监控（含一个故意指向空端口的监控，等它连续失败两次即可看到完整告警效果）；再到 **Git 项目** 页添加你的本地仓库，提交就会自动进日报。

### 打包 Windows 安装包

`build_desktop.bat` 是一条流水线（前端 → PyInstaller → Inno Setup），产出：

| 产物 | 说明 |
| --- | --- |
| `dist/Vigil/` | 程序目录（Vigil.exe + 运行库），目录模式运行、无临时解压 |
| `dist/VigilSetup-<版本>.exe` | 安装包：快捷方式、卸载器、开机自启选项、应用图标与版本信息 |

```bash
# 一次性准备
pip install pyinstaller -r requirements-desktop.txt
winget install -e --id JRSoftware.InnoSetup   # 只验证 PyInstaller 产物可跳过这一步

build_desktop.bat
```

要点：per-user 安装无需管理员权限；用户数据在 `%APPDATA%\vigil`，升级/卸载都不动它；老系统缺 WebView2 运行时时安装器会自动引导安装；未签名，首次运行有 SmartScreen 提示。

### 发布新版本（应用内检查更新）

```bash
# 安装包上传 Gitee Release（标签 v<版本>，附件名 VigilSetup-<版本>.exe）后：
python tools/make_manifest.py dist/VigilSetup-<版本>.exe --notes "本次更新说明"
# 生成带 sha256 的 update.json，随仓库提交推送，应用内「检查更新」即指向新版本
```

清单里的 sha256 用于升级包完整性校验，请确认 Release 附件与本地构建是同一次产物。

## 前端开发（可选）

只有要改界面时才需要 Node.js ≥ 18：

```bash
cd frontend
npm install        # 安装依赖（React / antd / Vite）
npm run dev        # 开发模式：http://localhost:5173，已代理 /api 到 8686
npm run build      # 构建产物输出到 vigil/static/，python vigil.py 直接生效
```

## 典型用法

- **给自己写日报**：干活时随手记两条（或用热键速记），代码提交自动收集，晚上 22:00 自动出日报——再也不用周五下午回忆这周干了什么。
- **周报汇报**：周五 18:00 自动汇总本周记录，一键复制进邮件/文档；接一个 LLM 厂商可以让措辞更像"汇报"。
- **盯着你的开发依赖**：数据库、Redis、消息队列、内网网关……挂了立刻知道，而不是等报错堆栈。
- **盯线上接口**：加关键词检查（比如必须包含 `"code":0`），接口返回 200 但内容异常也能抓到。
- **盯证书**：HTTPS 监控自动解析证书剩余天数，详情页直接显示。
- **给团队看**：README 里嵌 `![status](http://你的机器:8686/badge/1.svg)` 状态徽章。

## HTTP 监控配置示例

| 字段 | 示例值 | 说明 |
| --- | --- | --- |
| 目标 | `https://api.example.com/health` | 不带协议会自动补 `http://` |
| 请求方法 | `POST` | 带 Body 时自动补 `Content-Type: application/json` |
| 期望状态码 | `200-299` | 支持逗号分隔多段：`200-299,301`；`any` 放行全部 |
| 响应关键词 | `"status":"ok"` | 响应体里必须包含（反转则变成"包含即故障"） |
| 降级阈值 | `1500` ms | 超过算"缓慢"（黄色），仍算在线 |
| 连续失败几次判故障 | `2` | 防抖，避免网络抖动误报 |

## REST API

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

# 日报 / 周报
GET|POST /api/report/entries                 # 日报条目（day/source/tags/q 过滤 + 分页）
PUT|DELETE /api/report/entries/{id}
GET|POST /api/report/projects                # Git 监听项目
POST   /api/report/projects/{id}/sync        # 立即同步该仓库提交
GET    /api/report/list?kind=daily|weekly    # 已生成报告
GET    /api/report/view?kind=&period=        # 查看报告（无存档则实时渲染草稿）
POST   /api/report/generate                  # 生成（LLM 润色失败自动回落模板）
POST   /api/report/send                      # 生成并发送邮件
GET    /api/report/llm/providers             # LLM 厂商预设
POST   /api/report/llm/test                  # LLM 连通性测试

# 系统
GET|POST /api/settings                       # 通知/保留天数/访问密码/日报配置/LLM
POST   /api/notify/test                      # 向所有已启用渠道发测试通知
GET    /api/home                             # 首页聚合
GET    /api/search?q=                        # 全局搜索（条目/项目/监控）
GET|POST /api/data-dir，/api/data-dir/move   # 数据目录查看与在线迁移
POST   /api/login                            # 访问密码登录（PBKDF2 + Cookie 会话）
```

## 项目结构

```
vigil.py                # 入口 CLI（--desktop 进入桌面模式）
desktop.py              # 桌面端独立入口
vigil/
├── storage.py          # SQLite 持久层（监控/心跳/事件/日报/笔记/附件/同步游标，WAL）
├── checker.py          # HTTP / TCP / Ping 检查器（超时强制、重定向、证书解析）
├── scheduler.py        # 调度循环 + 线程池 + 防抖状态机 + 日报/周报定时生成 + 同步单飞线程 + 每周备份
├── reports.py          # 日报/周报：Git 收集、模板汇总、LLM 润色、邮件推送
├── notes.py            # 笔记附件摄取：流式 sha256、魔数嗅探、内容寻址存储（notes/files/）
├── cloud.py            # 云对象存储薄封装（oss2）+ provider 注册表 + 错误翻译
├── sync.py             # 跨设备同步：gzip 快照 push/pull、LWW 合并（纯函数）、附件上传/下载队列
├── notify.py           # Windows Toast(PowerShell) / Webhook / SMTP
├── api.py              # REST 路由与参数校验
├── app.py              # HTTP 服务：静态资源 / 会话 / 徽章
├── desktop.py          # 桌面模式：pywebview 窗口 + 托盘 + 三功能热键小窗/单实例/端口记忆/数据迁移
├── hotkey.py           # 全局热键 + 三功能小窗注册表（Windows 原生 RegisterHotKey，纯标准库）
├── clipboard.py        # 剪贴板历史：监听线程 + 三类内容捕获 + 写回剪贴板
└── static/             # 前端构建产物（已预构建，无需 Node）
frontend/               # 前端源码（Vite + React 18 + Ant Design 5）
└── src/pages/          # 首页 / 日报 / 周报 / 剪贴板 / Git 项目 / 网站监听 / 端口 / 待办 / 设置 / 关于
installer/vigil.iss     # Inno Setup 安装包脚本
tools/make_icon.py      # 应用图标生成（assets/vigil.ico）
build_desktop.bat       # 打包流水线：前端 → 单文件 exe → 安装包
tests/                  # 单元/集成测试（python -m unittest discover -s tests）
```

## 设计说明（给会读源码的你）

- **防抖状态机**：失败先攒计数（心跳仍如实记录每次失败），达到阈值才切 `down` 并开故障事件；任意一次成功立即恢复并关闭事件。服务重启后如果还有未关闭的故障事件，监控直接以 `down` 态恢复，保证"恢复通知"不丢。
- **检查并发**：单个调度线程只负责按 `next_run` 到期投递，检查在 12 线程池里执行；`inflight` 集合防止慢目标堆叠。
- **Git 提交去重**：`git log --all` 首次全量、之后按时间增量，按 commit hash 唯一索引，重复同步不会产生重复条目；每 5 分钟自动同步。
- **报告双保险**：模板汇总为底，LLM 润色失败（超时/欠费/网络）自动回落模板文本——大模型挂了也不会丢日报。
- **图表降采样**：7 天原始心跳可能上万点，接口按 300 桶聚合（延迟取均值、状态取最坏）；图表为手写 SVG（平滑贝塞尔 + 渐变面积），不引图表库。
- **通知隔离**：通知失败永不影响监控主流程，逐渠道返回结果（设置里的"发送测试通知"能直接看每个渠道的成败）。
- **笔记同步的合并语义**：每台设备只写自己那一个云端快照对象（无并发写冲突），全量 gzip 快照不做增量日志；合并胜出 = `max(rev_at, device_id)`（LWW），`rev_at` 是混合逻辑钟，本机时钟回拨不会倒退；跨设备 2 分钟内的互写判并发冲突，本地被覆盖的版本进 `note_revisions`（每篇 20 条）可恢复；删除是墓碑且永不清理。`merge_rows` 是不碰 storage 的纯函数，表驱动测试覆盖。附件内容寻址（sha256），同图两台各传一次只占云端一份；未完成分片靠退避重试 + 控制台生命周期规则兜底。

## 已知边界

- Ping 依赖系统 `ping` 命令解析输出，属于尽力而为；精确探测请用 TCP 类型。
- 访问密码的会话存在内存里，重启服务后需重新登录。
- 邮箱授权码、LLM API Key 与云同步 AccessKey 明文存本地 SQLite（本工具定位是单机自用，请勿把数据目录提交进仓库；日志侧已做打码）。
- 云同步走你自己的阿里云 OSS 桶：标准存储约 ¥0.12/GB/月，**外网下行约 ¥0.5/GB 才是大头**——这正是"视频不自动拉、大图手动拉"的原因。
- Windows 安装包未签名，首次运行会有 SmartScreen 提示（「仍要运行」即可）。

---

MIT License.
