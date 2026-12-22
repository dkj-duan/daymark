# 日迹 Daymark — 本地优先的日报周报与个人效率工具箱

留下每天的轨迹。日迹（Daymark）是一个跑在你自己电脑上的「日报/周报 + 笔记 + 待办 + SSH 运维 + 工具箱 + 网站监听」工具：

- **写日报不用回忆**：工作内容随手记、Git 仓库提交自动收集，到点自动汇总成日报、周报、月报、季报与年报，可选用大模型润色，一键复制或邮件发送；
- **笔记跨设备**：TipTap 所见即所得 Markdown（代码块语法高亮、Mermaid 流程图预览），图片/视频附件内容寻址去重，经你自己的阿里云 OSS 桶同步到所有设备；
- **SSH 一台管到底**：主机库与多会话终端（**同一台服务器可开多个窗口**）、SFTP（文件双击在线编辑、保存即写回；右键可用系统编辑器打开并自动回传；支持文件与文件夹上传，右上角浮动面板查看逐文件传输进度）、端口转发（-L/-R 隧道），AI 运维助手拿终端输出与整机诊断当上下文、命令卡一键发到终端，热键呼出无边框快捷终端；**未连接时直接铺已保存服务器列表**（分组 / 搜索 / 最近连接 / 在线状态，点主机即连），不再是一屏欢迎语；
- **低频工具收进工具箱**：截图 OCR（微信式框选 + 标注 + 离线识字 + 多引擎原位翻译 + WebView2 钉图）、图片 / 视频 / 音频处理（统一分类双栏工作台，图片支持非破坏式链式处理与撤回）、屏幕录制、文本/文档/图片对比、**JSON 处理（格式化 / 查询 / 转换 / 结构对比）**、PDF 工具集（5 组 20 工具）与 PDF 转 CAD、文件管理（任意目录浏览、自适应快速预览小窗、索引搜索与优化压缩进度、回收站删除、AI 批量重命名与空间分析）、密码管理（主密码 + AES-256-GCM 本地加密）、二维码、端口占用排查、大文件直传文件库、手机传文件、屏幕记忆（截存可搜 + 时间追踪）、决策器（抛硬币 / 掷骰子 / 转盘）、倒数日（纪念日 / 倒计时卡片墙）、人生进度（一年一格的点阵轴 + 今天/本周/本月/本年）——一张卡片一个工具；
- **站点监控**支持故障与恢复通知、证书和域名到期提醒，以及远程 Linux 的 Certbot 自动续签指引。
- **Windows 桌面端**：原生窗口 + 托盘常驻 + 全局热键速记/呼出/截图/录制，应用内自更新，还能打包成双击安装的安装包。

后端主路径只用 **Python 标准库**（JSON 校验、黄历、SSH、PDF/二维码等是可选能力，按需装包、缺包自动降级），前端 **React 18 + Ant Design 5**（路由级代码分割，主包 gzip 约 50KB），数据 **SQLite 单文件全在本地**，不经过任何第三方。

> **English (brief):** Daymark is a local-first daily/weekly report & personal productivity toolbox for Windows — work log + notes + todos + Git commit collection + SSH terminal with AI ops assistant + screenshot OCR + image/video/audio tools + file library + clipboard history + service monitoring. Standard-library Python core (optional deps degrade gracefully), React UI, SQLite storage on your machine. Contributions welcome via [CONTRIBUTING.md](CONTRIBUTING.md).

> 代码包名与数据目录仍为 `vigil`（兼容已部署数据）；对外展示名为 **日迹 Daymark**。

```bash
python vigil.py            # 标准库直跑，打开 http://127.0.0.1:8686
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
- [技术文档（架构与目录）](docs/ARCHITECTURE.md)
- [子系统技术详解](docs/SUBSYSTEMS.md)
- [设计说明](#设计说明给会读源码的你)
- [已知边界](#已知边界)
- [开源与贡献](#开源与贡献)

## 功能总览

### 记录与报告

- **日报随手记 / 启动器**：首页快速记录今天做了什么，支持标题与标签；全局热键（默认 `Ctrl+Alt+D`）召唤**全局启动器**——uTools 式聚合搜索：本机应用（开始菜单/桌面快捷方式，**支持拼音搜索**：输入「wx」「weixin」都能找到微信，回车启动）、笔记/待办/日报/剪贴板/文件库内容直达，输入一句话回车即速记入库，也可一键新建待办、暂停/恢复屏幕记忆。**启动器还会自动识别剪贴板与粘贴/拖入内容**：JSON / JSONL 直接出「JSON 处理」，截图图片出「图片处理 / 二维码识别」，资源管理器复制的文件按扩展名分流到图片 / 视频 / 音频 / PDF / 对比 / JSON；CSV 可一键转 JSON，代码可存笔记，URL 可打开或生成二维码；混合文件按工具分组，批量一次带走。**输入命中自动化任务的名称 / 需求描述 / 节点标题时，列表直接给出「运行自动化」**——回车即按任务的图开始执行，并跳到任务工作台看逐节点进度。
- **首页日历**：点首页日期徽章打开月历总览——休/班徽标、当天记录数与待办完成小点，右侧「当天做了什么 / 接下来要做什么」一眼回看；节假日与调休一次拉取即永久缓存在本地（之后不重复调 API），黄历（农历/干支/宜忌/节气）纯本地计算，缺包自动降级。
- **周期报告（独立菜单「报告」）**：周报 / 月报 / 季报 / 年报集中在一个工作台——左侧报告库按类型与周期归档，中间生成/预览/复制/邮件/AI 精修，右侧可随时打开精修面板；历史归档不再混在记录页。
  - 自动生成**上一完整周期**：周报按所选星期、月报次月 1 日、季报下季首日、年报次年 1 月 1 日；应用当时没开会在下次启动补跑，已有存档不覆盖，邮件沿用现有总开关。
  - 月/季/年各自有模板、生成时刻和环比段（`{{trend}}`）；**每类报告的 AI 连接、模型覆盖、文风、附加写作要求和参考样例也各自独立**，开发日志同样有自己的 AI 配置；季报优先引用 3 份范围一致的月报、年报引用 4 份季报，缺失时用原始记录摘要兜底，界面标出覆盖几份。
  - **Git 项目分「工作 / 个人」**：个人项目不进自动周期报告；手动生成时可勾选任意项目（含个人），未归属项目的手动记录始终计入。
  - 默认日报每天 22:00、周报每周五 18:00，均可在设置里改时刻；周报支持 5 套预设模板与自定义占位符（`{{range}}/{{overview}}/{{work}}/{{todos}}/{{monitor}}`）。
- **开发日志**：按天成文的长篇 Markdown 日志（`今日完成 / 进行中 / 问题与风险 / 明日计划` 四段结构），一键从当天的工作记录、Git 提交、完成待办里生成结构化草稿，配置了 LLM 再润色成文（失败自动回落模板），每天到点提醒补写。
- **Git 项目工作台**：监听本地 git 仓库（支持单选或**扫描目录批量导入**），每 5 分钟自动同步、按 commit hash 去重并按天归入日报；左侧栏实时展示**分支名 / 脏工作区 / 领先落后远端状态**，支持一键在资源管理器 / 终端 / VS Code / Cursor 打开；支持**上传人多选过滤与历史提交/Merge 清理**、**近一年提交热力图与类型分布**、**点击提交滑出 Diff 详情抽屉**、**单条提交一键转待办/存笔记**，以及对任意筛选范围一键 **AI 总结（Changelog / 站会播报 / 阶段总结 / 提测清单）**。
- **自动化任务**支持「今日待办」「下班小结」「每周复盘」「任务统计」四种模板，其中待办和统计无需配置模型。也可以直接输入「每周五下午五点半整理近期工作记录」，审核 AI 生成的流程、节点参数和建议时间，应用后自动保存。新建和复制的任务默认手动运行。开启调度后，请保持应用运行，周一至周五按本机日历计算，不区分法定节假日。
  - 在编排区按 `Enter` 讨论方案，按 `Ctrl+Enter` 生成候选流程。点「继续调整」可沿用候选流程继续改图。画布支持 `Ctrl+Z` 撤销和 `Ctrl+Shift+Z` 重做。
  - 点击「附件」或拖入文本文件，预览和删改摘录后发送。每轮最多 3 份，每份不超过 5 MB，日志取末尾 6000 字，其他文件取开头 6000 字。文件名与摘录发送给当前模型，回复可能引用文件内容。需要任务定期读取最新内容时，在「本地取数」节点指定文件路径。
  - 编排时可以暂停、继续或停止。暂停会暂缓应用读取模型输出，5 分钟内可以继续原请求，超时自动停止。服务商可能仍在生成或计费。停止编排不会中断已经运行的自动化任务。
  - 「检查流程」校验参数、试读本地 Git、文件或业务数据库。「立即运行」和「单步执行」会实际执行相应节点，包括命令、脚本、网络请求、文件写入和通知。运行记录可查看各步骤耗时、输出和错误。
- **GitHub 热榜**（与 Git 项目相邻的独立导航项）：**五个口径 × 语言筛选**——**今日榜 / 本周榜 / 本月榜**（GitHub 官方 Trending，按「近 N 天新增 star」排，**不限建库时间**）＋ 新贵榜（近 7 天新建）＋ AI 主题榜（`topic:llm`），语言可切 Python / TypeScript / Rust / Go / Java / JavaScript / C++。支持**卡片 / 紧凑表格双视图**（官方语言色圆点、排名升降与已读变淡）、**描述一键翻译**（原文 / 双语 / 中文，复用多引擎翻译并 SQLite 持久化缓存）、**榜内关键词筛选与排序**（仅新进榜 / 仅未读 / 隐藏存疑 / 隐藏已收藏 / 按新增星标或创建时间排序）、**屏蔽规则与关键词订阅提醒**（屏蔽仓库/作者/关键词可展开查看，调度器每日抓榜命中订阅词自动推通知）；**右侧全能详情抽屉**内嵌 README Markdown 实时预览、核心指标（Stars/Forks/Issues/Watchers/License/最新 Release）、**流式 AI 解读与追问**（支持思考过程折叠）、键盘 `←/→` 连刷；基于本地历史快照绘出**迷你趋势折线（Sparkline）**与 **2~4 个项目星标曲线对比**（零额外 API）；**进阶收藏夹**支持试用状态、自定义标签、个人备注、批量 Release 巡检与 **GitHub 账号已 Star 同步/导入**；支持一键**导出 Markdown 简报**、**存为调研笔记**与**加入试用待办**。按天缓存进本地库、可翻历史日期（只读），调度器默认 09:00 自动落榜，并给疑似刷星项打「数据存疑」标注（只标注不排除）。可在设置中一键 GitHub 设备授权或填 Token 提额。
- **AI 对话精修**：报告页支持预设指令（压缩/补成果/拆结构/润色）与自定义要求，周/月/季/年共用，确认后保存到存档。
- **LLM 智能润色**：OpenAI 兼容协议，内置 DeepSeek / 智谱 GLM / 通义千问 / 小米 MiMo / 自定义预设；API Key 掩码保存，连通性一键测试，润色带结构校验（跑偏自动重试并回落模板）——大模型挂了也不会丢日报。日报固定走模板不进 LLM。
- **邮件推送**：生成即发信（SMTP，SSL/STARTTLS），内置品牌化 Markdown→HTML 排版。

### 笔记与知识

- **Markdown 笔记**：TipTap 所见即所得，清爽三栏工作台（左侧合并搜索、分组/标签筛选与紧凑双行笔记列表，可拖拽调宽/收起 + 中间正文 + 宽屏大纲），支持创建分组、把笔记移到对应分组（空分组也保留）；1.5 秒自动保存、标签筛选、全文搜索与命中摘要，长列表可继续加载；代码块带 lowlight 语法着色与语言切换，标记为 mermaid 的代码块直接在下方渲染流程图；粘贴 Markdown 纯文本会自动识别标题 / 列表 / 代码块，不再整段当普通段落。
- **图片/视频附件**：粘贴/拖入/原生选文件皆可，流式 sha256 内容寻址存储（同图多设备只占云端一份）；视频用系统播放器直接打开，绕开浏览器解码问题。
- **版本历史**：并发编辑自动保留冲突副本；编辑页可并排查看最近 20 条修订并确认恢复。恢复前保存当前版本；若预览后笔记发生变化，需刷新比较后再恢复。
- **本机草稿**：编辑时保存未落库草稿，意外关闭后重新打开笔记可对照并恢复；已保存版本会先进入历史。草稿存于当前浏览器或桌面壳的本地存储，不参与云同步；存储不可用时页面会提示。
- **笔记关联**：编辑区可搜索并插入指向其他笔记的链接，按 Ctrl 点击打开；关联面板显示引用当前笔记的来源。链接以笔记 ID 定位，重命名不影响跳转；导出 ZIP 中有效链接转为相对 Markdown 路径。
- **快速打开与联动**：笔记页按 Ctrl+O 显示本机最近访问，可输入关键词搜索，按方向键和回车打开。笔记选区可创建带来源的待办，从待办详情返回笔记。截图 OCR 页和识字结果窗可把截图原图与编辑后的识别文字一起存为笔记。
- **笔记编辑**：正文空行输入 `/` 或点击左侧加号，可插入标题、任务列表、表格、图片等内容。选中文字时显示格式工具，Ctrl+K 编辑链接。通过「格式」可展开完整工具栏，Ctrl+S 立即保存。
- **篇内查找**：Ctrl+F 高亮正文匹配并显示计数，Enter 或 F3 跳到下一处，按住 Shift 反向跳转。
- **回收站**：删除的笔记可恢复，删除时仍属于笔记的附件不会被本机孤儿清理；恢复操作会同步到其他设备。此前已清理的附件需要重新从云端拉取，若云端也没有则无法恢复。
- **批量导出**：笔记页可将所有未删除笔记导出为 Markdown 和附件 ZIP，清单保留分组与标签；缺失的本地附件会列在清单中。导出是可取消的后台任务，压缩包暂存本机，超过 24 小时后会在下次导出时清理。
- **云同步**：笔记、附件与热榜收藏经你自己的阿里云 OSS 桶跨设备同步——推自动（有改动 ≥5 分钟，最小间隔 60s 节流）、拉手动，小图自动补拉、视频点「拉取」才下载（省流量费）；右上角常驻「云同步」按钮可在任意页面立即上传/拉取并查看进度；每周全库备份兜底。
- 正在编辑的笔记如果已被同步更新，保存时会校验版本并保留本机草稿，用户可对照并选择恢复；状态栏的「已保存到本机」不表示其他设备已经拉取。
- 同步冲突提醒会保留到用户逐条标记已处理；对应历史仍遵循每篇最多 20 条的保留上限。

### 待办与提醒

- **待办事项**：全宽单栏舞台（捕捉条 + 下划线页签 + 粘性日期头），优先级 / 标签 / 置顶 / 子任务 / 截止时间，按「已逾期 / 今天 / 稍后」分组；支持每天 / 每周 / 工作日 / **每月**重复（月度任务完成即滚动，月末 31 号防漂移）；完成项自动写入日报/周报。
- **到点提醒**：Windows 桌面右上角弹提醒卡片（不抢键盘焦点），未装桌面端时回退系统 Toast，并可走 Webhook、邮件。
- **倒数日**：纪念日 / 倒数日卡片墙（`#/countdown`）——封面图（内容寻址 blob，换设备自动补、不重复占空间）、「今天 / 即将到来 / 纪念日 / 已经过去」四组、今天到的金边高亮；支持**每周 / 每月 / 每年**循环（生日、发工资这类）与**农历**（复用日历模块的 lunar_python，缺包时界面禁用农历而非悄悄按公历算；闰月缺失回落非闰月，2/29 在平年落 2/28）；提醒支持当天或提前 1·2·7 天，循环条目每次发生都会提醒；数据与封面走同一套 OSS 多设备同步；首页侧栏常驻最近三个。

### 剪贴板与全局效率

- **统一收件箱**：截图识字、剪贴板历史和启动器速记都可以先存入收件箱。打开侧栏「收件」，即可查看原图和文字，转成笔记、待办或今日日报，也可以归档。
- **后台任务中心**：侧栏「任务」保留音频、视频和 PDF 处理记录。离开工具页后仍可查看进度、取消排队、重试失败或中断的任务。已结束的记录可以逐条删除，或按结束时间批量清理，输出文件会保留。浏览器使用原生下载，桌面端按工具配置保存结果并打开所在目录。
- **剪贴板历史**：桌面模式自动记录复制过的文字 / 图片 / 文件（含视频，只记路径）；热键（默认 `Ctrl+Alt+V` 或双击 Ctrl）呼出小窗，点击即再复制并关窗后自动粘回原输入处；可置顶收藏，默认保留 7 天自动清理。全量历史页从**工具箱首卡**进入（主侧栏不再直挂，顶栏搜索/命令面板/启动器直达不受影响）。
  - 小窗按需加载紧凑缩略图，右键「查看大图」可切换到原始尺寸。点击「多选」或按住 `Ctrl` 单击，按选择顺序「合并粘贴」或「合并存笔记」。保存笔记时，剪贴板里的位图会随笔记保存为附件。小窗被遮住时，再按热键可重新提到顶层。
- **命令面板**：`Ctrl+K` 或顶栏闪电按钮（组合键可配），全局搜索待办/日报/笔记/剪贴板/Git/网站/端口/文件，直达页面与操作。

### SSH 运维

- **主机库**支持收藏、最近连接、分组和已连接筛选。搜索框可组合输入主机名、用户名、地址和端口。已有连接时，点「主机库」可切换主机，原会话继续运行。
- **分屏与切换**。点「分屏」可选择另一个标签，或在同一主机新开会话。支持左右、上下、交换和单格放大。拖动分隔条调整比例，双击恢复平分。退出分屏保留两个会话。用 `Alt+1` 至 `Alt+9` 切换标签，双击标签改名，右键可复制会话或调整字号。命令栏草稿按会话独立保留，文件面板跟随选中的窗格。
- **主机与终端**：本地凭据库与多会话终端。Ctrl+Shift+F 搜索当前会话的输出，专注模式收起命令输入栏和工具面板。底部面板可拖动高度，提供信息、文件、命令和转发。SFTP 会按会话保留远程目录，支持文件与文件夹上传，右上角浮动面板显示逐文件传输进度；选中文件不改变文件列表布局。远端文件可在线编辑或下载，Ctrl+S 写回远端；远端文件发生变更时保留编辑内容并提示处理。
- **文件传输保护**：上传和远程编辑先写临时文件，支持时用原子替换。服务器不支持时先备份，替换失败会尝试恢复；若恢复受阻，错误提示会给出备份路径。下载完成并核对大小后才显示正式文件。大目录在后台扫描，超出单批上限会提示分批选择。
- **SFTP 文件管理**支持放大面板、收起目录树、前进后退和常用目录收藏。点击路径中的目录可直接跳转，点铅笔可输入路径。选中文件时可以从面板顶部下载，也可以右键复制完整路径。
- **AI 解读文件**。选中单个文本文件，点「AI 解读」预览开头最多 8 KB。检查并删除敏感内容后，选择解释内容、分析日志或检查配置，再点「发送到新对话」。只用确认后的片段和问题，默认不带终端输出、体检快照或之前的对话。自动遮盖仅能识别部分常见凭据，发送前请自行核对。
- **AI 运维助手**支持流式对话，可附带只读诊断快照和最近终端输出。回答中的 Bash 命令经过检查后可发送到终端或保存为快捷命令。对话按主机存档，输入草稿按 SSH 会话在页面内存中保留。
- **快捷终端小窗**：热键（默认 `Ctrl+Alt+S`，可改）呼出**无边框**终端小窗，多会话切换、字号调节、命令下拉与同一套 AI 条/命令卡，进来就用；
- 依赖 `paramiko`（页内一键安装；缺包时只影响 SSH，其余功能照常）。

### 工具箱（低频工具集中收纳）

![工具箱](docs/screenshots/toolbox.png)

- **双栏工具台**：左侧分组导航 + 置顶收藏与最近使用列表，右侧精选工作台与分类工具网格；按 `/` 快速搜索，支持「卡片 / 紧凑」双视图切换与星标置顶，卡片实时同步并显示「设置 → 热键」中启用的实际快捷键。
- **截图 OCR**（微信式自由截图）：
  - `Ctrl+Shift+S`（可在设置改）或工具箱进入，全屏压暗、亮区框选，8 手柄缩放、区内拖动、区外重框。**悬停快选**优先命中前景窗口，Chrome 等浏览器的独立正文区可以单独选择，桌面和任务栏处可选当前显示器。高亮时显示尺寸，单击确认选区，按住拖动则自由框选。
  - 双行悬浮工具条：矩形 / 椭圆 / 箭头 / 画笔 / 高亮 / 测距 / 序号 / 马赛克 / 文字 / 取色 + 撤销/钉住/识字/保存；第二行是 8 色板与文字小中大，每个工具独立配色；**线宽/笔刷可调**（矩形/椭圆/箭头/画笔/测距 2/3/4/6，马赛克 16/28/40，档位以圆点大小显示、不标数字；选中已有标注时直接改它），**再次点击已选中的工具可取消选择**；**高亮是聚光灯**（框选区域保持原样、其余整体压暗）；**马赛克是画笔涂抹**（带笔刷大小提示），不是拉矩形；
  - **取色**：工具条吸管或任意时刻按 `C` 进入，鼠标旁实时显示色块与 HEX / RGB（屏幕任意位置都能取，不必框选），单击复制 HEX、`Shift+单击`复制 RGB，`Esc` 先退出取色、再按才关遮罩；
  - 标注可编辑（微信手感）：点标注选中、拖动移动、Delete 删除；文字**在画布位置直接输入/编辑**（透明键控输入，不弹独立白框），点击别处或 Enter 提交、双击已有文字再编辑；
  - **识字**：RapidOCR（PaddleOCR 模型 + onnxruntime）离线识别，中英效果远好于系统引擎；未安装时页内一键安装（走国内 pip 镜像链，模型随包）；识别结果自动**合并 OCR 视觉折行并按句断行**（`ocr_text.py`），结果窗带字数统计，可编辑/翻译/复制；
  - **敏感信息遮挡**：可手动画不透明的深色矩形；也可用本地 OCR 辅助查找手机号、邮箱、IPv4 和身份证候选，确认后遮挡对应整行。识别可能漏检，分享前请自行检查。
  - **截图导出**：复制失败时，普通截图会尝试保存到用户图片目录下的 Daymark 文件夹并显示路径。两种方式都失败时保留选区，可重试或另存为。
  - **滚动长截图**：静止时降低采集频率，检测到输入或确认导出时恢复采集。框选后点击长截图，选区保持高亮并显示实时缩略预览。工具栏和普通截图共用样式，可手动滚动或在 Windows 下点「自动滚动」。完成时补采最后画面，可复制或保存。跳过重叠后可以回滚续拼，也可以按工具栏提示再次点击导出已拼接部分。固定页头和悬浮元素会尽量从重叠画面修补，可能残留的遮挡随导出结果在工具栏提示。为避免遗漏遮挡，长截图从未标注的原图开始。
  - **标注与快捷键**：矩形 / 椭圆 / 箭头 / 画笔 / 高亮 / 测距 / 序号 / 马赛克 / **多行文字** / 取色，支持 **`Ctrl+Z` 撤销、`Ctrl+Y` / `Ctrl+Shift+Z` 重做**、`Shift` 等比/水平垂直约束、方向键 1px/10px 微调；截图页支持 **`Ctrl+V` 粘贴识字、延迟 3s/5s 截图、自动二维码识别与会话历史**。
  - **多引擎原位翻译**：除 AI 翻译外，支持配置**有道 / 百度 / 腾讯 / Google Cloud** 翻译 Key（直连绕过国内系统代理，百毫秒级响应），带扫光过渡动画与注册引导入口；模型与语种可在设置中切换；
  - **钉到桌面**：优先走 **WebView2 硬件加速钉图窗**（Tk 兜底），无边框置顶悬浮，拖动移位、**以鼠标光标为锚点的流畅滚轮缩放**与抗锯齿右键菜单（复制/另存/OCR/透明度预设/重置 1:1/关闭）；**钉住的同时图片进系统剪贴板**（也进剪贴板历史），可直接粘到别的应用；
  - 从页面发起的框选完成后，截图与识别文字自动回传页面，可编辑后复制。
- **图片处理**（统一 `SegTabs` 分类 + 双栏工作台）：批量压缩 / 转格式 / 修尺寸 / 变换 / **调色滤镜（亮度/对比度/饱和度/锐度/模糊/黑白/怀旧/反色实时预览）** / 水印 / 圆角 / 补边留白 / 拼豆 / 像素图 / 拼接合并，以及 **AI 增强**（去水印、物体消除、旧照修复、人像抠图，LaMa 本地推理）。所有单图工具统一为**非破坏式链式处理**——点「应用」更新画布并记录历史步骤，可无限叠加多步、点击历史直跳、**`Ctrl+Z` 撤回 / `Ctrl+Shift+Z` 重做、随时滑动对比最初原图、一键恢复原图**，确认后再 **`Ctrl+S` 统一保存**；支持**预估输出体积**、**`Ctrl+V` 剪贴板粘贴**与预览缩放。
- **视频处理**（需 FFmpeg，页内一键安装；统一 `SegTabs` 分类 + 双栏工作台）：压缩、时长/画面裁剪、转格式、改尺寸、旋转翻转、封面、GIF、音频提取、抽帧、合并。内置**场景化压缩预设**（微信/QQ / 社交 1080p / 高清归档 / 极限瘦身）与**预估输出体积**，支持**不变调倍速（0.25×–4×）、静音导出与音量调整**（预览同步倍速/静音）；时间轴带**播放头指示线**，点击缩略帧跳播，支持 `Space` 播放/暂停、`I / O` 标记起止、`← / →` 快退快进。
- **音频处理**（走 FFmpeg，复用视频的探测与页内安装链；统一 `SegTabs` 分类 + 双栏工作台）：波形编辑（剪辑/淡入淡出/六段均衡/**不变调倍速 0.5×–2×、EBU R128 响度标准化 -16/-14/-23 LUFS、智能跳过长静音**、选区循环试听与 `Space`/`I`/`O`/`←/→` 快捷键）、格式转换（含**批量预设**与响度统一）、多轨合并（时间线拖动，重叠即混音）、**人声伴奏分离（本地 AI 源分离模型 HT-Demucs，首次用需下载 158MB 模型；音频不出本机）**、降噪三档；**网易云 `.ncm` 加密文件直接拖进来就行——自动解密后照常处理**（转码即得 mp3/flac）；先预览再保存。
- **屏幕录制**（需 FFmpeg）：全屏（多屏可选）/ 指定窗口 / 框选区域三种模式。教程、会议、游戏预设保留已选音源。可在录前检查保存目录、编码器和音源，手动试录 3 秒并回听。倒计时起录、悬浮条或页面控制（F9 暂停 / 继续，F10 停止并保存），可设置录满 1–1440 分钟后自动停止（默认关闭，暂停和倒计时不计时）、窗口移动自动跟踪；采集优先走 **DXGI 桌面复制**（实测 1080p30 满帧不掉帧，GPU 合成窗口也清楚；探测不可用自动回落 gdigrab），编码自动挑 NVENC / AMF / QSV（驱动不满足就回落 x264）；**分段落盘 + 采进程意外退出自动续录 + 磁盘不足提前收尾**，合并或校验失败会保留素材目录；普通录制收尾直接拷贝视频流。可选**鼠标跟随放大**（1.5× / 2× / 2.5×），点击后跟随移动，静止 2 秒后回到全景。悬浮条可临时开关，实际触发后由 OpenCV 和 FFmpeg 在保存时渲染；点击高亮 / 按键提示在录制时实时画在注解层上直接进成片；可同时录制系统声音和指定麦克风，页面显示实时预览、电平与采集异常（缺采集组件页内一键安装）。可从页面或悬浮条单独静音。悬浮条支持收起、贴边和拖动避让。点「画笔」标注，右键或 Esc 退出，右键悬浮条清空笔迹。录制结束可预览并另存选段。页面顶部页签「录制文件」是**录制文件库**——录过的成品按时间列出（时长 / 大小 / 采集方式），可直接播放、在资源管理器定位或删除（文件进回收站），不再只存在于「录制完成后自动打开的那个目录」里。
- **内容对比**：文本/粘贴对比（行级对齐 + 行内字符级高亮、变更导航、相同行折叠、只看差异），图片对比（并排 / 差异热区 / 滑块混合三视图、差异像素占比）；docx（原文样式预览）/ xlsx（网格）/ pptx / pdf（逐页位图）自动抽取进同一 diff 引擎；对比引擎纯标准库。
- **PDF 转 CAD**：矢量 PDF 图纸（CAD 软件导出）还原为可编辑 DXF——贝塞尔曲线最小二乘拟合还原圆/圆弧（微米级精度，不是打散成折线）、TrueType 文字还原为可编辑 TEXT 实体（编码不可靠自动转几何）、颜色/线宽/虚线映射为图层与线型、单位换算（mm/cm/inch/pt）、首页预览与实体统计；扫描件/图片型 PDF 明确识别并拒绝（不硬转垃圾）；结果文件本机保留 1 小时自动清理。
- **JSON 处理**（`#/json`）：本地 JSON 工作台——格式化 / 压缩 / 校验（支持 JSONC 注释与尾逗号）、懒加载树视图与就地改值、JSONPath 查询（递归下降 / 通配 / 切片 / 过滤）、YAML / CSV / TSV / TypeScript / JSON Schema / JSONL 转换、按路径的结构对比，以及批量格式化 / 压缩 / 校验与 ZIP 导出；**重复键**（`JSON.parse` 会静默覆盖）与超过 2^53 的**大整数精度**会点名提醒。超过 32MB 的本地文件切到流式模式：逐块读取、逐字符校验，格式化结果原子写到源文件旁边（自动避让同名，源文件不改动），**文件不上传、不联网**。文件页选中 JSON / JSONL 可一键「发去 JSON 处理」，多个文件自动进批量队列。
- **PDF 工具集**：**5 大分组、20 项工具**（整理 / 转换 / 压缩提取 / 标识 / 安全属性）：合并、拆分（按页码抽取 / 每页一份）、页面编辑、裁剪白边、压缩、转图片、提取文字、OCR 识别、加密 / 解密、真脱敏、属性清理、图片转 PDF、转 Word、转 PPT、转 Excel、转 Markdown、加水印、页码/页眉、签名盖章，全程本地处理（依赖可选 PyMuPDF，缺包给中文安装提示）——与 PDF 转 CAD 的分工：那是矢量图纸还原 DXF 的专用工具。
- **文件管理**：任意目录浏览与整理——左「常用位置（驱动器 / 桌面文档下载 / 书签）」+ 中列表两栏工作台；**预览是空格呼出的浮层弹窗**（不常驻、不自动；← → 切换、图片滚轮缩放、弹窗内可打开 / 定位 / 复制路径），覆盖图片 / 音视频 / 文本 / Markdown / PDF（按页渲染）/ **docx·pptx 原文样式渲染**（字体排版、表格、图片都在；失败或超大自动回退提取文本）/ **xlsx 工作表网格**（多表页签、行号 + 列标、长内容截断提示）/ zip 清单；**多选**（单击 / Ctrl 点选 / Shift 连选 / Ctrl+A 全选，Delete 键删除，**右键作用于整个选择**）、**文件剪贴板**（Ctrl+C / Ctrl+X / Ctrl+V 复制 / 剪切 / 粘贴文件本身，**与系统剪贴板互通**——复制后在资源管理器可直接粘贴、在资源管理器复制的文件也能粘进来；剪切行灰显、粘完自动刷新）、**行内改名**（选中后再单击名称即改，F2 或「重命名」按钮同效；没写后缀自动保留原后缀，多选取批量弹窗）、**右键菜单**（打开 / 预览 / 重命名 / 剪切复制粘贴 / 复制移动 / 删除 / 发去工具，与工具栏「更多」同一份；**搜索结果同样可多选**，选中后状态行原地出现 复制到… / 移动到… / 删除）；新建 / 复制 / 移动 / 删除（**进回收站可还原**，网络位置明确二次确认才永久删），重名自动加「 (2)」绝不覆盖；**本地搜索索引**（自建、纯本地）：横幅一键**全盘建立**（所有本地磁盘，默认跳过 Windows / AppData / Temp 等系统与缓存区，首扫几分钟、边扫边可搜）或自选常用目录，之后按名称 / **拼音首字母**（xmbg）/ 语法（`ext:pdf size:>10M mtime:>2026-01-01 path:下载 内容:预算`）秒搜，`内容:` 覆盖文本与代码类正文（每文件 64KB 上限；**按目录开关 + 总量预算**，新装默认关、预算 1GB——索引弹窗里逐根开关，库体积与预算用量可见），热键 `Ctrl+Alt+F` 呼出**搜索小窗**（输入即搜、Enter 打开、Ctrl+Enter 定位、Ctrl+C 复制路径、Tab/右键出动作面板可发去工具；空态显示最近打开与语法示例）；**批量重命名**（模板 `{name}_{n}` 编号 / 查找替换含正则 / **AI 批量重命名**：支持 `{date}_{ai}_{n:02d}` 混合模板、跨批风格一致、PPTX/XLSX/音视频上下文预览、后台进度与撤销、自定义预设）；**空间分析**（重复文件查重——保留一份其余进回收站、大文件榜、目录占用）；**索引优化压缩**展示 4 阶段实时进度；**快速预览小窗**按文件类型自适应尺寸，并优化大图直出速度；选中文件可一键**发去图片处理 / 音频处理 / 视频处理 / PDF 工具 / 二维码识别 / 内容对比**——**多选整批发去**，右键菜单**只显示与所选文件类型匹配的发去项**（图片文件不会出现音频/视频入口）；**「发去 PDF 工具」**（PDF 与图片都收，图片走「图片转 PDF」）**不自动跳转**：文件页右下角常驻卡显示「N 个 PDF · M 张图片」，点「去处理」才过去（跨目录慢慢收集，进页面即就位、图片自动落在图片转 PDF）；**「发去内容对比」按第一个空槽落位**（A/B 槽位本地留存，两份文件**可以从不同目录先后发去**）：单发后文件页出现**常驻小卡**「内容对比 1/2」提醒继续收集，凑齐后卡片变成「2/2 · A/B 已就位」并出现**「去对比」按钮点击直达**（自动落在图片 / 文本对应页签）；一次勾选两个则自动跳转；两格已满再发不覆盖；**退出对比页自动清空这对文件**、不留残影。
- **密码管理**（`#/passwords`）：主密码解锁的本地密码库——网站 / 账号 / 密码 / 网址 / 备注 / 标签整体用 **AES-256-GCM** 加密后存 SQLite（主密码经 scrypt 派生，**从不落库、不写日志**）；页面是**左侧条目 + 右侧详情**的保险库视图（按标签分组；切换条目会收起已显示的密码与备注）；列表只下发标题 / 账号 / 网址 / 标签与「是否有备注」标记，复制或查看密码时才请求明文、20 秒后自动隐藏，备注也要点开才读取；支持搜索、标签筛选、安全随机密码生成与一键复制、更换主密码（全部条目用新密钥重加密）。密钥只驻内存，空闲 10 分钟或离开页面自动锁定；**只允许本机回环访问**，局域网也读不到；忘记主密码无法恢复。缺少 `cryptography` 时明确提示安装，**绝不退化为明文保存**。工具箱 / 启动器 / 命令面板（Ctrl+K）都能直达。
- **网络抓包**（`#/proxy`，基于 `mitmproxy` 可选引擎，缺包支持页内一键安装）：完整 HTTP/1.1、HTTP/2、HTTPS 解密、WebSocket 与 SSE 代理抓包工作台。支持一键原子接管与崩溃自愈 Windows 系统代理（自动识别并串接 Clash/V2Ray 或走 Clash TUN 分流，退出/停用自动无损还原）、本机 CA 根证书一键信任/卸载与局域网手机扫码下载（`http://daymark.cert` / `http://mitm.it`），支持「全部解密 / 白名单仅解指定域名 / 暂不解密」热切换（零干扰日常上网）；基于 Win32 `GetExtendedTcpTable` 微秒级反查客户端来源进程；提供左侧域名/进程/归档三栏视图、多维与正则过滤、左右/上下可调分屏详情检视（Headers/Query/Cookies/JSON 格式化/图片预览/Hex/耗时瀑布/WebSocket 双向帧/Raw/AI 脱敏诊断）；内置完整调试规则引擎（本地 Mock/Map Local、远程转发/Map Remote、请求响应改写与一键 CORS、实时断点拦截编辑放行、SSL 透传名单）、弱网限速模拟、请求重放与自由发包器（Composer）、多语言代码复制（cURL/PowerShell/fetch/Axios/Python）、双请求 Diff 对比、标准 HAR 1.2 导入导出与 SQLite 会话归档。
- **端口监听**：进程管理器式界面——树形折叠、CPU/内存/监听端口/连接列，一键扫描本机 TCP LISTEN，找到占用端口的进程并结束它。
- **文件上传（文件库）**：列表/网格双视图、分类与异常筛选、多维排序、批量勾选管理删除；大文件直传你自己的阿里云 OSS（支持**多文件顺序队列上传**、页面拖拽与 `Ctrl+V` 粘贴上传、页内实时队列进度条与全局悬浮球），在线预览支持图片/视频/**音频**/PDF/文本及 `←/→` 切换，记录跨设备同步；分享弹窗支持 `1 小时 / 24 小时 / 7 天 / 30 天` 时效、**手机扫码二维码**以及一键复制直链 / Markdown 引用。
- **二维码**：生成文本 / 链接 / Wi-Fi 码，PNG 或 SVG（矢量印刷不糊）与可选纠错级别（依赖可选 segno）；识别支持选图 / 拖放 / 粘贴截图，一图可解多码（依赖 OpenCV）——两个能力独立降级、状态标签分别给一键安装。
- **手机传文件**：局域网直连不经云端——开启会话（默认 2 小时）才在临时端口起独立 HTTP 服务（与主应用隔离），手机扫码即可互传：上传单文件上限 500MB 落 `mobile-inbox/`，或下载电脑端显式共享的文件；会话到期即失效。
- **局域网传输**（电脑 ↔ 电脑，工具箱「网络与传输」）：配对码互认后把文件**直接推给同网段的另一台电脑**，全程不经过云端；文件从发送方磁盘直读、经 socket 流式送到接收方磁盘（不落中间、不 base64，单请求整传 + 1MB 大缓冲 + 关 Nagle）。**服务默认关闭**，页头开关随手开：关着时本机不监听任何端口、不响应任何外部请求；开启后监听一个**固定的**局域网端口（设置里可改），只暴露传输路径，**永不提供读取本机文件的能力**。配对用 6 位码（双方各自推导同一把 HMAC 密钥，密钥不经过网络），收件按来源设备分目录落盘并弹桌面提醒。**端口与配对码都是长期有效的**：配对一次后两边随便重启，配对关系都还在，不用重新配对（嫌凭据长期有效可在设置里一键重置配对码）。
- **IP 工具**：内网 / 公网归属与代理出口（双源比对）/ 8 站点并发延迟 / 各公共 DNS 看到的出口（不同即分流），点 IP 一键复制；页面 `#/ip` 与热键小窗（`Ctrl+Alt+I`）同一套面板。
- **屏幕记忆**（本地版「看过即可搜」，**截存与时间追踪默认都关闭**，在设置里按需开启）：
  - 后台默认每 2 分钟静默截一帧（画面没变不存档），可在设置中选择所有屏幕或仅当前窗口。RapidOCR 异步识别画面文字，空闲时补识别历史帧。
  - 搜索你看过的任何东西：页面文字、窗口标题、应用名，命中出缩略图与上下文，点开看整帧与识别文本；
  - **时间追踪**：记录前台应用与窗口标题（默认每 2 分钟采样一次），生成 24 小时分布（按应用分色堆叠）、应用排行、近 7 天趋势，并自动写进日报/周报的「时间分布」段；
  - 隐私可控：数据只存本机不参与云同步；一键暂停、按进程名排除应用（密码管理器/银行客户端）、图片与文字分开设保留期（**默认全部只留 1 天自动清理**）、页面一键清空；空闲（无键鼠输入）自动跳过；
  - **打游戏不掉帧**：前台是全屏窗口或游戏平台（Steam/Epic/WeGame 等）进程时自动跳过该帧文字识别，画面照存、标题照搜（可在设置关闭）。
- **决策器**：抛硬币 / 掷骰子 / 转盘三件老物件——硬币两面文案可以自己写（「去 / 不去」比「正 / 反」有用），骰子 1~6 颗逐颗错开落定，转盘选项随填随转、支持预设与打乱；3D 翻转与金属音效全在本地合成（Web Audio 现场生成，不带一个音频文件），**不联网、不写库**，统计只活在本次打开。页面 `#/decision`，工具箱 / 启动器 / 命令面板（Ctrl+K）都能直达。
- **人生进度**：把「活了多少」画成一条**一年一格**的点阵轴——过完的涂满、正在过的这一岁按年内进度涂半格、下一年描虚线、没来的留空，十年一刻度、退休处一根虚线刻痕；下面还有**今天 / 本周 / 本月 / 本年**四条节奏条（周一为一周始），以及下一次生日（含**农历**生日，复用日历模块的 lunar_python，缺包时那一行说明缺什么而非按公历糊过去）、退休倒计时（剩余天数与工作日数）、从「活过的天数」推出来的趣味统计。出生日期**可按公历或农历录入**（选农历就直填农历年·月·日，含闰月，后端反推公历存下来——人生轴仍只认公历那一份；**按农历录入的人，生日倒数与周岁都按农历生日算**，与倒数日同一套换算，紧迫感模式只换配色、不改口径）。页头的**个人信息弹窗**里一并改头像、昵称、生日、预期寿命、退休年龄、每周工作天数与**紧迫感模式**（一开：主数字换成还剩多少天、四条节奏与点阵轴转暖色、走得越多越红、时钟秒位转红、「还剩」提到「已过」前面）。台面中间是一张**走到秒的时钟**，四条节奏条与「今天还剩」**每秒实时走**（口径仍由后端给，前端只做加法）；每日一句可以点「换一句」从**一言**接口换一条（拉不到就静默回落本地句子，不影响离线可开）；点刷新有扫光与点阵轴重画动画，鼠标划过某一岁会戴高亮环并浮出「哪一年 · 过了没有」。整页**一屏放得下、不出滚动条**。所有参数存在本地 `life` / `profile` 设置域，**不联网**。页面 `#/life`，工具箱 / 启动器 / 命令面板（Ctrl+K）都能直达，首页侧栏常驻一条迷你人生进度。

### 站点监控

- **站点概览**提供网页、JSON 接口、TCP 端口、Ping 和 WHOIS 域名到期检查。可查看最近 30 次探测，切换 24 小时、7 天或 30 天可用率。
- **接口监控**建议指向只读健康检查地址。选择「接口」后默认要求返回有效 JSON。填写字段路径 `data.ready`、期望值 `true`，即可要求返回布尔值。字符串要带双引号，例如 `"ok"`。字段路径支持数组下标，如 `items.0.status`。试测使用相同规则，不写入心跳或触发通知。
- **端口监控**填写 `host:port` 或 `[IPv6]:port`。默认只检查 TCP 连接，直接提供 TLS 的服务可加验握手、主机名和证书有效期。普通 TCP 连通并不能确认业务请求成功。需要协议协商后再启用 TLS 的服务应使用专门的健康检查接口。
- **失败复查**可在正式故障前缩短检查间隔，默认沿用正常周期。探测超过预定时间、超时设置和 5 秒宽限仍无新结果时，界面会提示探测延迟。监控在本机运行，退出、休眠或断网时无法持续反映远程服务状态。可用率按实际采集到的样本统计。
- **故障记录**区分待确认、故障与恢复。连续失败达到设定次数才判定故障，重启保留未恢复事件。
- **证书与域名**按到期日排序，默认提前 30 天和 7 天提醒。HTTPS 跳转链只跟踪第一个 HTTPS 入口，检查失败时保留上次记录。监控域名注册到期时间需另建域名监控。
- **远程 Linux 自动续签**在「证书与域名 → 续签指引」选择 Nginx 或 Apache。在服务器核对 Certificate Name、定时任务和部署方式，按 [Certbot 指南](https://eff-certbot.readthedocs.io/en/stable/using.html#automated-renewals) 试运行。仅在缺少对应机制时安装指引中的 cron 任务或部署脚本。服务器自行续签，日迹运行时从外部复查到期日。使用 CDN 时此处验证的是边缘证书。请勿把 SSH 密码、DNS 令牌或私钥填入本机命令。
- **告警闭环**：判故障 → 记录故障事件 → Windows Toast / 桌面卡片 / Webhook / 邮件 → 恢复时再发一条带故障时长的通知。
- **通知渠道**：Webhook（钉钉/飞书/企业微信/Discord/Slack/通用 JSON，最多 10 个）、SMTP 邮件，可按站点开关；设置页可一键发送测试通知（使用当前页面配置，含尚未保存的改动），逐渠道返回结果。
- **状态徽章**：`/badge/<id>.svg`、`/badge.svg`（总体），可直接嵌进 README。

### 桌面端

- **原生窗口**：pywebview + Edge WebView2 渲染，主窗口标题栏跟随界面主题，点击左上角品牌可返回首页。支持单实例和端口记忆（重启后窗口地址不变）。
- **托盘常驻**：关闭窗口 = 隐藏到托盘，监控继续；托盘菜单直达各功能小窗与退出。
- **开屏动画**：「点阵聚形」粒子聚成「日迹」二字，逐点组合淡入。
- **全局热键**（均可在设置中改，支持双击修饰键如 `double-ctrl`）：

| 热键 | 功能 |
| --- | --- |
| `Ctrl+Alt+H` | 呼出 / 隐藏主面板 |
| `Ctrl+Alt+D` | 全局启动器（搜应用 / 笔记 / 待办，回车速记） |
| `Ctrl+Alt+V` | 剪贴板历史小窗 |
| `Ctrl+Alt+T` | 今日待办小窗 |
| `Ctrl+K` | 命令面板 |
| `Ctrl+Shift+S` | 自由截图（框选 / 标注 / 识字 / 钉桌面，默认已避开 `Ctrl+Alt+S`） |
| `Ctrl+Alt+S` | SSH 快捷终端（无边框小窗，连上即用） |
| `Ctrl+Alt+R` | 屏幕录制（开始上次参数 / 录制中再按停止） |
| `Ctrl+Alt+I` | IP 工具小窗（内网 / 公网 / 延迟 / DNS 出口） |
| `Ctrl+Alt+F` | 文件搜索小窗（本地索引即时搜索：名称 / 拼音 / 语法） |

- **应用内自更新**：启动时检查 update.json，有新版在「关于」页一键下载（带进度条、sha256 校验），点「立即安装」退出并拉起安装向导。
- **更新日志**：右上角历史图标打开 `#/changelog`——从 1.0 到当前版本的功能与修复按版本归档（最新版本概览、版本速览、按月时间线，标注当前版本与里程碑）；发版后有新版本会在右上角亮红点，进过页面即标记已读。
- **开机自启**：设置里开关，写 HKCU Run 注册表键（默认打开主窗口），与安装器选项互通。
- **安装包**：`build_desktop.bat` 一键产出 Inno Setup 安装包（快捷方式/卸载器/可选开机自启，per-user 免管理员）。

### 数据与安全

- **导出归档**：设置中一键导出 JSON（完整业务数据，密钥脱敏）或 Markdown 摘要。
- **数据目录与备份**：更换目录时，校验 SQLite 和本地文件后登记新目录，旧目录作为备份保留。周备份包含 SQLite 和本地资源，在「存储与备份」可查看完整性并恢复到空目录。
- **安全**：默认只监听 `127.0.0.1`；对局域网开放时建议开启访问密码（PBKDF2 + Cookie 会话）；设置契约统一声明敏感字段并全链路打码。

## 界面速览

**记录 · 日报**：便签卡片按日归档，手动记录与 Git 提交分组展示；记录页只保留「日报 / 开发日志」，周期报告已迁到独立菜单。

![日报](docs/screenshots/daily.png)

**记录 · 开发日志**：从当天素材一键成文，四段结构，LLM 可润色。

![开发日志](docs/screenshots/devlog.png)

**报告 · 周期报告**：周报 / 月报 / 季报 / 年报独立菜单；左侧报告库、中间生成与正文、右侧 AI 精修；范围可选工作项目或自选项目，个人项目默认不进自动报告。

![报告](docs/screenshots/generate.png)

**笔记**：左侧分组列表 + 右侧编辑双栏结构，TipTap 所见即所得，可创建分组并移动笔记；代码高亮与 Mermaid 流程图预览，标签与自动保存。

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

**网站监听**：HTTP / TCP / Ping / 域名（WHOIS 到期）四种检查，正常/缓慢/故障一目了然。

![网站监听](docs/screenshots/sites.png)

**监控详情**包含在线率、延迟曲线、心跳记录、到期日变化与监控配置。原有本机命令仅在确认后手动执行。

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

**设置**：通用 / 记录与报告（日报、开发日志、周期报告）/ AI 设置 / 内容 / 通知 / 数据，分组管理。AI 设置集中维护厂商连接与模型目录；SSH、笔记、热榜、翻译、自动化、报告和开发日志分别在自己的页面选择模型并设置思考模式与生成参数。

![设置](docs/screenshots/settings.png)

## 本地启动

### 环境要求

| 场景 | 要求 |
| --- | --- |
| CLI 模式（浏览器使用） | Python 3.10+，主路径**标准库直跑**；可选能力按需装包（`requirements.txt`，缺包自动降级、不拖垮主路径） |
| 前端开发 | Node.js ≥ 18（只在改界面时需要） |
| 桌面模式 | 上面的 Python + `pip install -r requirements-desktop.txt`（pywebview / pystray / Pillow / oss2 / rapidocr 等） |
| 视频处理（可选） | 系统 **FFmpeg**（PATH 或 imageio-ffmpeg）；无则页内引导，一键安装自动走国内 pip 镜像（清华/阿里云），无需代理 |
| 打包安装包 | 再加 pyinstaller 与 Inno Setup 6（见[打包与发布](#打包与发布)） |

桌面模式渲染依赖 **Edge WebView2 运行时**（Win10/11 一般自带；没有时安装器会自动引导安装）。

### CLI 模式（标准库直跑）

```bash
python vigil.py                    # 默认 127.0.0.1:8686，自动开浏览器
python vigil.py --port 9000        # 指定端口
python vigil.py --host 0.0.0.0     # 对局域网开放（建议先在设置里开启访问密码）
python vigil.py --data-dir D:/vigil-data   # 指定数据目录（默认 ./data）
python vigil.py --no-browser       # 启动时不自动打开浏览器
```

首次进入是空面板：点 **「帮我加几个示例」** 一键添加示例监控（含一个故意指向空端口的监控，等它连续失败两次即可看到完整告警效果）；再到 **Git 项目** 页添加你的本地仓库，提交就会自动进日报。

### 前端开发模式（热更新）

前端是 Vite 多页应用（主应用 + 10 个独立小窗页），路由级代码分割（每页一个 chunk）：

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
├── images/           # 图片处理另存（直接写入；同名自动加 -1）
├── videos/           # 视频处理另存（需 FFmpeg；直接写入）
├── audio/            # 音频处理保存（直接写入）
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
2. **WebView2 内调试**：把 `vigil/desktop/__init__.py` 末尾的 `wv.start(gui=None)` 临时改成 `wv.start(gui=None, debug=True)`，pywebview 会启用 WebView2 DevTools（窗口内右键 → 检查）。
3. **热键小窗页面**也是普通 Vite 入口（`quick.html` / `clipboard.html` / `todo-quick.html` / `notify.html` / `ssh-quick.html` / `ip-quick.html` / `search-quick.html` / `ocr-panel.html` / `preview.html` / `pin.html`），浏览器直接访问 `/static/clipboard.html` 即可调（数据自动降级走 HTTP 接口）。

### 后端调试

- 纯标准库 HTTP 服务（`http.server` 线程池），直接在 `vigil/api/__init__.py` 的 `Api.handle` 打断点/加日志即可；路由表在 `Api.__init__` 里集中注册。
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
- **开代理不用重启应用**：程序是常驻托盘的，出网前会重读一次 Windows 系统代理（[`vigil/net.py`](vigil/net.py)），所以「先开日迹、后开 Clash/系统代理」也能立刻走代理，日志里会有一行「出网代理已更新」。反过来说，**IP 工具页的「国内出口」是有意绕开代理的**——它测的就是直连出口，别当成 bug。

## 打包与发布

### 一条流水线打包 Windows 安装包

前置（一次性）：

```bash
pip install pyinstaller -r requirements-desktop.txt
winget install -e --id JRSoftware.InnoSetup   # 只验证 PyInstaller 产物可跳过
```

然后（推荐直接双击或运行 `pack.cmd`，交互选择完整包/轻量包与版本号；也可直接用下方脚本）：

```bash
pack.cmd                   # 交互式打包：可选完整包 / 轻量包 / 演练，支持输入版本号与更新说明
build_desktop.bat          # 完整包：全部 AI 模型随包（安装包 ~1.3GB）
build_desktop_lite.bat     # 轻量包：剔除旧照修复的上色(436MB)与人脸增强(325MB)
                           # 模型，安装包小约 760MB；旧照修复仍可用（LaMa 修
                           # 损伤，无人脸增强），上色模型可在应用内按需下载补装
```

两个脚本走同一条流水线（PyInstaller spec 读 `VIGIL_PACK_MODE` 环境变量区分）。

它是四步流水线，失败即停：

1. `cd frontend && npm run build` — 构建前端到 `vigil/static/`；
2. **独立 venv 装依赖**（`.venv-desktop`，每次打包都跑，走阿里云镜像）— `requirements-desktop.txt` + `requirements.txt`（jsonschema / lunar_python 这类基础可选依赖也在包内，漏装会静默降级）+ pyinstaller；
3. `python -m PyInstaller vigil_desktop.spec --noconfirm` — 打包程序目录；
4. 自动找 Inno Setup 6 的 `ISCC.exe` 编译安装包（找不到会跳过并提示）。

| 产物 | 说明 |
| --- | --- |
| `dist/Daymark/` | 程序目录（Daymark.exe + 运行库），目录模式运行、无临时解压 |
| `dist/DaymarkSetup-<版本>.exe` | 完整安装包：快捷方式、卸载器、开机自启选项、应用图标与版本信息 |
| `dist/DaymarkSetup-lite-<版本>.exe` | 轻量安装包（`release.py --lite`）：剔除上色/人脸增强模型 |

版本号取自 `vigil/__init__.py` 的 `__version__`。

模型分发分两类：`models/*.onnx`（去水印/修复/抠图/上色 AI 模型）不入 git，发布前放到仓库 `models/` 目录，spec 按文件存在与否条件打包、缺失自动降级；**RapidOCR 识别模型随 pip 包自带**，装了依赖就自动进安装包。**录屏/视频 FFmpeg**：构建环境装了 `imageio-ffmpeg` 时，spec 会把自带的 `ffmpeg.exe` 打进包内 `bin/`，目标机开箱可录；**扬声器采集** `PyAudioWPatch` 一并收包，缺包会在构建日志里告警。

安装包要点：per-user 安装无需管理员权限；用户数据在 `%APPDATA%\vigil`，升级/卸载都不动它；老系统缺 WebView2 运行时时安装器自动下载微软官方引导器；未签名，首次运行有 SmartScreen 提示（「仍要运行」即可）。

### 发布新版本（应用内检查更新）

推荐一条命令（改版本号 → 打包 → 生成 update.json）：

```bash
python tools/release.py 2.2.0 --notes "修复xxx，新增yyy"
python tools/release.py 2.2.0 --dry-run   # 只打印将执行的步骤
python tools/release.py 2.2.0 --lite      # 轻量包：独立安装包 + update-lite.json
```

`--lite` 产物是 `dist/DaymarkSetup-lite-<版本>.exe`，清单写入 `update-lite.json`；
它**不会改动 `update.json`**，所以应用内自动更新仍指向完整包。轻量包适合单独
分发或留档；如果希望已装用户自动切到轻量版，需要另做更新通道。

手动等价流程：

```bash
# 1. 改 vigil/__init__.py 的 __version__，然后跑 build_desktop.bat
# 2. 补更新日志：frontend/src/features/changelog/releases.js 最前面加当前版本条目，
#    同步 README「功能总览」与关于页功能全景（release.py 不会替你写）
# 3. 生成带 sha256 的 update.json
python tools/make_manifest.py dist/DaymarkSetup-<版本>.exe --notes "本次更新说明"
# 4. Gitee 发发行版：标签 v<版本>，附件上传 dist/DaymarkSetup-<版本>.exe
# 5. 确认附件就位后，提交并推送 update.json 与版本号改动
```

> 更新日志条目要写「用户看到的变化」，不要写提交号与内部重构；首条版本号必须与 `__version__` 一致（`tests/test_frontend_registry.py` 会校验）。

> 顺序不能反：update.json 一推出去，所有已装应用立刻能看到新版本并开始下载，附件没传好就是 404。清单里的 sha256 用于升级包完整性校验，请确认 Release 附件与本地构建是同一次产物。

## REST API

所有接口 JSON 进出，`Api.handle(method, path, query, body)` 集中分发：

```
# 监控
GET    /api/overview                        # 仪表盘聚合（状态/延迟/在线率/spark/事件）
GET|POST /api/monitors                       # 监控列表 / 创建
PUT|DELETE /api/monitors/{id}                # 更新 / 删除（连同历史）
POST   /api/monitors/{id}/pause|resume|check
POST   /api/monitors/{id}/renew              # 执行配置的续期命令，回执输出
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
GET    /api/report/list?kind=daily|weekly|monthly|quarterly|annual  # 归档 + counts/meta
GET    /api/report/view?kind=&period=&scope=&project_ids=  # 查看报告（无存档则实时渲染草稿）
POST   /api/report/generate                  # kind/period/scope/project_ids/use_llm/preview
POST   /api/report/generate|refine|save|send
GET    /api/report/llm/providers             # LLM 厂商预设
POST   /api/report/llm/test                  # LLM 连通性测试
GET|POST /api/devlog · POST /api/devlog/auto # 开发日志读写 / 一键成文
GET    /api/devlog/month                     # 按月归档

# 笔记 / 同步
GET|POST /api/notes · GET|PUT|DELETE /api/notes/{uid}
GET    /api/notes/trash · POST /api/notes/{uid}/trash/restore  # 回收站与恢复
POST   /api/notes/export · GET /api/notes/export/{job} · POST /api/notes/export/{job}/cancel · GET /api/notes/export/{job}/download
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
POST   /api/ocr/translate                    # AI 翻译一段文字（识别结果「翻译」按钮）
POST   /api/ocr/install                      # 一键安装本地识别引擎（镜像链）

# 文件上传（工具箱 → 文件库）
GET    /api/upload/config                    # 配置门禁（未配云同步/缺 oss2 时给引导文案）
POST   /api/upload/file?name=…               # 裸字节流式接收 → 起后台上传任务（app.py 前置分支）
GET    /api/upload/progress?job=…            # 单任务进度（running/done/error/cancelled）
POST   /api/upload/cancel                    # 取消后台上传任务
GET    /api/uploads                          # 文件库列表（上传历史，落库持久化）
DELETE /api/uploads/<id>                     # 删除记录（done 状态连云端对象一起删）
POST   /api/uploads/<id>/share               # 生成自定义时效签名分享链接

# 首页日历 / 启动器
GET    /api/calendar/month · /api/calendar/day        # 月历（节假日/班次/小点）· 单日「做了什么/要做什么」
GET    /api/launcher/search · POST /api/launcher/exec # 全局启动器：搜本机应用与内容、回车启动
GET    /api/launcher/clipboard                        # 启动器：识别系统剪贴板（文本/图片/文件）
POST   /api/launcher/detect · POST /api/launcher/import # 粘贴/拖入内容识别、文件落临时目录

GET    /api/hotkeys/status                            # 各功能热键注册状态

# 屏幕录制 / 屏幕记忆
GET    /api/record/config|monitors|windows|status|list
POST   /api/record/start|stop|delete|reveal|install-speaker
GET    /api/memory/status|search|apps|frame/{id}|activity/day|activity/range
POST   /api/memory/pause|clear

# SSH 运维
GET    /api/ssh/status|hosts|output|output/multi|info|snips|stats|sessions|forwards
POST   /api/ssh/host/save|host/delete|connect|input|resize|close|install
POST   /api/ssh/forward/save|delete|start|stop · GET /api/ssh/forward/status
GET    /api/ssh/sftp/list · POST /api/ssh/sftp/download|upload
POST   /api/ssh/ai · GET /api/ssh/ai/result|sessions|memory|context|session/messages
POST   /api/ssh/ai/session/save|delete · /api/ssh/ai/memory/save|memory/delete
POST   /api/ssh/check-command|run-capture

# AI 任务流（笔记等场景共用的 job 模型；SSH AI 走 /api/ssh/ai）
GET    /api/ai/status · POST /api/ai/chat|chat/stop · GET /api/ai/chat/result

# 工具箱新增（音频 / PDF / 二维码 / 手机传文件）
POST   /api/audio/probe|process|save|extract · GET /api/audio/progress
GET    /api/pdfs/status|progress · POST /api/pdfs/install|process|save|thumbs
GET    /api/pdf2cad/status · POST /api/pdf2cad/convert|preview|install|save|downgrade
GET    /api/qr/status · POST /api/qr/install|generate|decode|save
GET    /api/lan/status · POST /api/lan/start|stop|shared/add|shared/remove|received/delete

# 文件管理（流式预览走 /api/files/raw 与 /api/files/pdf-page，Range / 按页渲染）
GET    /api/files/list|info|text|table|xlsx|archive|zip · POST /api/files/mkdir|rename|copy|move|delete|open|reveal
POST   /api/files/rename-plan|rename-apply                  # 批量重命名：预览 / 应用
GET    /api/files/clipboard · POST /api/files/clipboard       # 系统剪贴板读写（CF_HDROP，与资源管理器互通）
GET    /api/files/search?q=ext:pdf%20size:%3E10M            # 本地索引搜索（名称/拼音/语法）
GET    /api/files/index/status · POST /api/files/index/start|stop|cfg   # 索引：单飞任务 + 目录/间隔/内容开关
POST   /api/files/dupes/scan|dupes/stop · GET /api/files/dupes/status   # 查重（大小→部分哈希→全量哈希）
GET    /api/files/large · POST /api/files/dirsize                        # 大文件榜 / 目录占用

# GitHub 热榜（当天缓存，refresh=1 强制重抓；口径与语言的真源是 trending._SCOPE_SPECS/LANGS，清单随接口回传）
# scope：hot|week|month 走官方 Trending 页（HTML），new|ai 走 Search API
GET    /api/trending?scope=hot|week|month|new|ai&lang=Python&date=YYYY-MM-DD&refresh=1
POST   /api/trending/item-summarize {scope, lang?, date?, repo, regen?}  # 单项解读写回 items[i].ai

# IP 工具（两条只读探测）
GET    /api/ip/info                              # 内网 + 公网归属/代理出口 + DNS 出口
GET    /api/ip/latency                           # 8 站点并发 TCP 握手计时（约 0~4s）

# 进程与杂项
GET    /api/processes|processes/detail|processes/icons · POST /api/processes/kill
GET    /api/devlogs · DELETE /api/devlogs/{id}         # 开发日志列表 / 删单篇（单篇读写仍是 /api/devlog）
GET    /api/report/authors                            # 日报条目按上传人
POST   /api/compare/dirs                              # 目录对比

# 系统
GET|POST /api/settings                       # 全部设置
GET|POST /api/home · GET /api/search?q=      # 首页聚合 / 全局搜索
GET    /api/notices/timeline                 # 通知中心时间线
GET /api/data-dir · POST /api/data-dir/move        # 查看数据目录与迁移
GET /api/data-dir/backups · GET /api/data-dir/backups/check?id=…
POST /api/data-dir/backups/restore                 # 校验并恢复到空目录
GET|POST /api/inbox · GET /api/inbox/{id}
POST /api/inbox/{id}/convert|archive · POST /api/ocr/save-inbox
POST   /api/app/restart                      # 应用重启
GET    /api/update/check|progress · POST /api/update/download|install
POST   /api/profile/avatar · DELETE ...      # 头像上传/删除
GET|POST /api/export · POST /api/export/save # 导出 JSON / Markdown
POST   /api/notify/test                      # 向所有已启用渠道发测试通知
POST   /api/login                            # 访问密码登录（PBKDF2 + Cookie 会话）
```

## 项目结构

> 分层、依赖方向、关键数据流与「加个功能该改哪」的落点表，见 **[技术文档（架构与目录）](docs/ARCHITECTURE.md)**；
> 每个子系统（SSH、自动化、笔记、录屏、OCR、文件索引…）的实现细节见 **[子系统技术详解](docs/SUBSYSTEMS.md)**。

```
vigil.py                # CLI 入口（--desktop 进入桌面模式）
desktop.py              # 桌面端独立入口
vigil/
├── __init__.py         # 版本号 __version__
├── paths.py            # 资源路径唯一真源：仓库根 / 打包根 / 静态与模型目录（别再自己数 __file__ 层数）
├── app.py              # HTTP 服务：静态资源、API 分发、访问密码会话、状态徽章
├── settings_contract.py # 设置契约：默认值 / 前端可见形状 / 敏感字段脱敏的唯一来源
├── context_budget.py   # 会话上下文预算与自动压缩：所有带会话记忆的 AI 链共用这一套
├── scheduler.py        # 调度循环 + 线程池 + 防抖状态机 + 报告定时生成 + 同步单飞线程 + 每周备份
├── reports.py          # 周期报告：LLM 润色层 + 生成编排
├── reports_build.py    # 报告构建层：git 提交收集、日报/周报/HTML
├── reports_periodic.py # 月/季/年分层汇总、范围元数据与缺口摘要
├── reports_prompts.py  # 周/月/季/年 system prompt 与 few-shot 样例
├── report_llm.py       # 每类报告 / 开发日志的 AI 配置解析与归一化
├── report_period.py    # 周/月/季/年周期解析、区间、环比与下级周期（唯一口径）
├── report_auto.py      # 自动周期报告的到点判定、补跑与去重编排
├── devlog.py           # 开发日志：按天成文的长篇 Markdown 日志
├── checker.py          # 检查器：HTTP / TCP / Ping 一次探测（纯标准库）
├── ssh_tools.py        # SSH 会话管理：paramiko 连接 / 终端通道 / SFTP
├── cal_tools.py        # 日历公共数据：节假日/调休抓取缓存 + 黄历本地计算
├── record_tools/       # 屏幕录制：采集链调度 / 分段守护 / 悬浮条与注解层 / 收尾合成
│   （采集源与 ffmpeg 参数组装在 tools/record_capture.py：桌面复制优先 + 编码器实测探测）
├── trending.py         # GitHub 热门项目：按天抓取 + 本地缓存 + 单项 LLM 解读
├── translate.py        # AI 翻译：识字结果窗「翻译」等一次性翻译的唯一实现
├── ip_tools.py         # IP 工具：内网 / 公网归属 / 站点延迟 / DNS 出口探测
├── notes.py            # 笔记附件：内容寻址存储（sha256 即身份）与摄取流水线
├── cloud.py            # 云对象存储接入：oss2 薄封装 + provider 注册表
├── sync.py             # 跨设备同步：快照 push / pull + LWW 合并 + 附件队列
├── notify.py           # 通知渠道：Windows Toast / Webhook（钉钉/飞书/企微/Discord/Slack）/ SMTP
├── clipboard.py        # 剪贴板历史：后台监听 + 写回剪贴板
├── ports.py            # 本机 TCP LISTEN 端口扫描与「关闭端口」
├── process_mgr.py      # 本机进程管理：进程列表 + TCP 连接聚合 + 结束进程
├── launcher.py         # 全局启动器（uTools 式）：聚合搜索 + 动作执行
├── launcher_content.py # 启动器内容识别：剪贴板快照 / 文本类型 / 文件分组 / 本地暂存
├── hotkey.py           # 全局热键（Windows 原生 RegisterHotKey，纯标准库）
├── memory_tools.py     # 屏幕记忆 + 自动时间追踪（memory 域的采集侧）
├── lan_share.py        # 手机传文件（LocalSend 极简版）：局域网二维码握手 + 浏览器收发
├── lan_transfer.py     # 局域网设备直传：配对码互认 + HMAC 签名 + 流式推送（独立端口，用时开）
├── autostart.py        # 开机自启动：读写 HKCU Run 注册表键
├── updater.py          # 应用自更新：检查更新清单 → 下载 → 安装向导
├── deps.py             # 可选依赖自助安装：pip 镜像链统一入口
├── vigil_logging.py    # 统一日志装配：stderr + 数据目录下的轮转文件
├── web_pages.py        # 小窗兜底页与状态徽章：构建产物缺失时的内联 HTML、SVG 徽章
├── web_streams.py      # HTTP 流式/文件路由：视频 Range、裸字节上传、附件、头像、静态资源
│
├── api/                # ① REST 层：路由门面 + 38 个域 Mixin（共 41 个文件，含 __init__ / common / auth）
│   ├── __init__.py     #   路由表 routes + Api 组装（原 api.py）
│   ├── common.py       #   ApiError / MONITOR_TYPES / RANGES 等共享件
│   └── *.py            #   monitor/report/todo/notes/note_exports/inbox/clipboard/compare/
│                       #   video/upload/sync/app/settings/images/ocr/auth/ssh/calendar/
│                       #   record/memory/media_tasks/jobs/audio/ai/pdfs/pdf2cad/qr/lan/
│                       #   trending/ip/home/launcher/devlog/files/json_tools/passwords/
│                       #   countdowns/life —— 每域一个 Mixin
│
├── storage/            # ② SQLite 持久层（WAL）
│   ├── __init__.py     #   门面：组装 Storage + 历史导出名（原 storage.py）
│   ├── schema.py       #   DDL（含 FTS 触发器）    ├── util.py  # 时间/过滤/分词基础件
│   ├── core.py         #   连接、迁移、RLock、_execute
│   ├── index_store.py  #   独立文件索引库 file_index.db
│   └── *.py            #   auto/monitor/report/clipboard/inbox/todo/countdowns/stats/
│                       #   notes/note_lineage/blobs/sync/upload/ssh/cal/memory/
│                       #   media_tasks/capture/launcher/trending/files/lan/passwords 域 Mixin
│
├── tools/              # ③ 重依赖工具（缺包即降级，主路径不受影响）
│   ├── image_tools.py  #   图片处理管线（Pillow）+ 去水印修补（OpenCV/LaMa 可选）
│   ├── video_tools.py  #   视频处理：FFmpeg 探测与参数构建
│   ├── audio_tools.py  #   音频处理
│   ├── compare.py      #   对比引擎：文本行级+行内字符级 diff、图片像素差分（纯标准库）
│   ├── pdf_tools.py    #   PDF 转 Word/PPT        ├── pdf2cad.py  # PDF → DXF/DWG
│   ├── ocr_tools.py    #   截图 OCR：RapidOCR→winocr→系统引擎链 + 微信式框选遮罩
│   ├── snip_loop.py    #   截图遮罩事件循环：连按取消、首帧超时与空闲等待
│   ├── ocr_text.py     #   OCR 结果排版：合并视觉折行 + 按句断行（纯函数）
│   ├── snip_annot.py   #   截图标注几何模型：命中/包围盒/位移/文字收尾（纯函数）
│   ├── snip_toolbar.py #   截图双行工具条：圆角/阴影/图标/色板/字号（PIL 纯函数）
│   ├── snip_windows.py #   截图窗口快选：可见窗口枚举 + Z 序命中（复用录屏）
│   ├── snip_preview.py #   截图遮罩暗化与大选区预览位图复用
│   ├── snip_scroll_toolbar.py # 长截图工具栏与状态提示，复用普通截图渲染
│   ├── qr_tools.py     #   二维码生成 / 识别
│   └── *.py            #   colorizer/restorer/face_restorer/lama/cutout/perler/pixelate
│                       #   —— 可选 ONNX AI 引擎族
│
├── desktop/            # ④ 桌面壳（pywebview）
│   ├── __init__.py     #   run_desktop 主流程 + 托盘 + re-export（原 desktop.py）
│   ├── runtime.py      #   数据目录定位、单实例锁、端口挑选（无 GUI 依赖）
│   ├── win32.py        #   Win32 辅助：句柄、前台抢焦点、置顶居中、关窗自动粘贴
│   ├── feature_windows.py # 热键小窗与主面板唤起（隐藏复用状态机）
│   ├── popup.py        #   桌面提醒弹窗：右上角卡片堆叠（不抢焦点，10 秒自毁）
│   ├── jsapi.py        #   window.pywebview.api 桥：速记/剪贴板/待办/附件/对话框
│   ├── ocr_panel.py    #   识别结果小窗
│   ├── peek_window.py  #   Quick Look 快速预览小窗
│   └── pin_window.py   #   WebView2 硬件加速钉图窗
│
└── static/             # 前端构建产物（已预构建，无需 Node）
frontend/               # 前端源码（Vite + React 18 + Ant Design 5，路由级代码分割）
├── index.html          # 主应用（首页/记录/笔记/待办/工具箱/Git/监听/端口/设置…）
├── quick|clipboard|todo-quick|ssh-quick|ip-quick|search-quick|notify|ocr-panel|preview|pin.html  # 小窗与提醒卡片入口
├── vite.config.js      # 多页构建表（11 个入口：主应用 + 10 个小窗）
└── src/
    ├── main.jsx · App.jsx  # 壳：会话 / 路由 / 守卫 / 页面装配
    ├── entries/        # 各 HTML 入口的挂载点（10 个小窗）
    ├── lib/            # api.js · routes.js · reportPeriod.js · ui.jsx · util.js · charts.js · markdown.jsx · search.jsx
    ├── components/     # 通用组件（54 个）
    ├── pages/          # 页面组件（57 个顶层页面，含子目录共 141 个文件）
    ├── features/       # 域内逻辑：ssh/（终端主题·命令守卫·片段）· reports/（报告库·工作台·范围选择）· changelog/（全量版本更新日志数据，页面唯一来源）
    ├── hooks/          # 复用 hooks
    └── styles/         # 样式与设计令牌（68 个）
installer/vigil.iss     # Inno Setup 安装包脚本（含 WebView2 引导安装）
tools/
├── release.py          # 一键发布：改版本号 → 打包 → 生成 update.json / update-lite.json
├── pack_interactive.py # 交互式打包入口（由 pack.cmd 调用）
├── make_manifest.py    # 生成带 sha256 的 update.json / update-lite.json
├── verify_package_version.ps1  # 校验桌面程序与安装包版本号
└── secrets_backup.py   # 敏感配置跨机迁移（导出/导入）
```

## 设计说明（给会读源码的你）

- **防抖状态机**：失败先攒计数（心跳仍如实记录每次失败），达到阈值才切 `down` 并开故障事件；任意一次成功立即恢复并关闭事件。服务重启后如果还有未关闭的故障事件，监控直接以 `down` 态恢复，保证"恢复通知"不丢。
- **到期提醒去重**：证书/域名按「到期日 + 档位」记账（`expiry_fired` 落设置表），30 天档与 7 天档各发一次；到期日一变（续费/续签成功）就重新开始计——否则续过一次，明年就永久静音了。WHOIS 查询失败（限流、注册局格式没覆盖）记 `degraded` 而不是 `down`：查不到不等于域名出事，判成故障会让这个监控变成误报机器。
- **续期命令**：命令由用户自己在监控配置里填，只在点「立即续期」时以当前用户身份执行（`subprocess` + 超时连进程树一起杀），输出原样回执到界面并记日志；服务端不生成也不改写命令内容。
- **检查并发**：单个调度线程只负责按 `next_run` 到期投递，检查在 12 线程池里执行；`inflight` 集合防止慢目标堆叠。
- **Git 提交去重**：`git log --all` 首次全量、之后按时间增量，按 commit hash 唯一索引（NULL 项目桶防重），重复同步不会产生重复条目。
- **全文检索**：`search_index`（FTS5）统一索引日报条目/笔记/待办/剪贴板/开发日志/存档报告六类内容。索引侧逐字符切分（unicode61 默认把整串中文当一个 token，拆成单字后查询侧包成短语，才得到与 LIKE 一致的子串语义）；同步靠建表触发器，任何写路径（含 sync 的裸 SQL）行改即重索引；查询词带标点时回落 LIKE 字面匹配，SQLite 未编入 FTS5 模块时整体降级 LIKE，不拖垮启动。
- **报告双保险**：模板汇总为底，LLM 润色带结构校验（日期锚点/章节保留率），跑偏自动带纠错提示重试一次，仍失败回落模板文本。
- **OCR 引擎链**：rapidocr（模型随包，离线）→ winocr → pytesseract → Windows.Media.OCR 兜底。系统 OCR 在部分机器上"引擎可建但识别恒空"，所以主引擎必须是自带模型的 RapidOCR；引擎按可用性动态探测，页内一键安装走镜像链。
- **截图遮罩（tkinter + PIL）**：全屏截图打底 + 暗化图层 + 选区亮块双图层叠加；取色吸管从原始截图（未压暗）取像素，浮标跟随鼠标显示 HEX / RGB；工具条视觉（双行：主条 + 上下文色板 / 文字小中大；浅色圆角、阴影、抗锯齿图标、hover/选中态、DPI 缩放）由 `snip_toolbar.py` 用 PIL 超采样渲染，Tk 只负责贴图与命中盒接线——别再退回 Tk 原语硬画。tkinter 颜色不支持 8 位 alpha、PhotoImage 必须显式绑 master（跨线程 `_default_root` 陷阱）、工具条重画要全量登记删除——这三条都有源码级测试锁定。框选经 API 发起时是长轮询，用户点「确认」后截图与文字一并回传页面。标注几何判定（命中/包围盒/位移/文字收尾策略）收在 `snip_annot.py` 纯函数里，遮罩只做事件接线——文字输入失焦即提交（点别处/确认/保存前都先落盘，只有 Esc 丢弃）。
- **设置契约**：`settings_contract.py` 是设置项默认值/前端形状/敏感字段脱敏的唯一来源；读写副作用（热键热重载等）仍留在 `vigil/api/settings.py`。
- **长会话自动压缩**：SSH AI、自动化编排、报告精修三条带记忆的链每轮都要把历史一起发出去，越聊越长迟早撞模型上下文上限。`context_budget.py` 是唯一实现：按 UTF-8 字节粗估 token，越过各功能页 AI 设置中的压缩临界就把**最早**的若干轮压成一段中文摘要拼进 system（近期原文保底留住），滚动 memo 只压新滑出去的那几轮；摘要失败退回直接截断并写日志。旧的全局窗口值仍可覆盖模型窗口；未设置覆盖值时按模型目录的上下文窗口计算。临界留 0 表示按上下文窗口 80% 自动压缩。设置入口在 SSH、自动化和报告页面各自的模型设置弹层。
- **图表降采样**：7 天原始心跳可能上万点，接口按 300 桶聚合（延迟取均值、状态取最坏）；图表为手写 SVG（平滑贝塞尔 + 渐变面积），不引图表库。
- **日历数据两级来源**：节假日/调休走年度接口且**成功即永久缓存**（`cal_days`/`cal_meta`），之后只读本地、失败退避 30 分钟、不预取明年——不会每次都调 API；黄历（农历/干支/宜忌/节气）由 `lunar_python` 纯本地算，缺包只降级为「公历 + 节假日」。
- **通知隔离**：通知失败永不影响监控主流程，逐渠道返回结果（设置里的"发送测试通知"能直接看每个渠道的成败）。
- **桌面小窗隐藏复用**：pywebview 的 destroy 会连 WebView2 控制器一起拆掉，下次呼出要全额重建（进程 + 渲染 + 首帧）——小窗关闭走"隐藏"，隐藏超过 3 分钟才真销毁（每个隐藏窗是一个 60~130MB 的 WebView2 渲染器，闲置必须回收）；最小化的主面板唤回必须走 UI 线程恢复 `WindowState`，跨线程 `ShowWindow(SW_RESTORE)` 只能恢复窗框，WebView2 已停帧，出来就是白屏。
- **笔记同步的合并语义**：每台设备写自己的全量 gzip 快照，按 `max(rev_at, device_id)` 决定胜出版本。较新的远端改动覆盖本机内容前，会先保存本机旧版（每篇最多 20 条）。拉取只查远端快照涉及的记录。附件按 SHA-256 去重。
- **本地备份**：每周保留最近四份快照，包含数据库和本地文件。可在「设置 → 存储与备份」校验文件、查看原来就已缺失的附件，再恢复到一个空目录。

## 已知边界

- Ping 依赖系统 `ping` 命令解析输出，属于尽力而为；精确探测请用 TCP 类型。
- 访问密码的会话存在内存里，重启服务后需重新登录。
- 邮箱授权码、LLM API Key、GitHub Token 与云同步 AccessKey 在 Windows 下经 **DPAPI 加密**（`dpapi:v1:`）后落库 SQLite（非 Windows 或 DPAPI 不可用环境回退明文；换用户/换机器需重填）；密码管理库使用 **scrypt + AES-256-GCM** 且仅允许本机回环访问。仍请勿把数据目录提交进仓库，日志与导出侧已做脱敏。
- 云同步走你自己的阿里云 OSS 桶：标准存储约 ¥0.12/GB/月，**外网下行约 ¥0.5/GB 才是大头**——这正是"视频不自动拉、大图手动拉"的原因。
- 截图框选支持多显示器（抓的是整个虚拟桌面），混合 DPI（两块屏缩放比例不同）也可正常选区。
- Windows 安装包未签名，首次运行会有 SmartScreen 提示（「仍要运行」即可）。
- **平台**：深度集成 Windows（托盘、全局热键、剪贴板、WebView2）。其它系统可跑 CLI + 浏览器模式，但桌面体验不保证。
- **可选依赖**：云同步需 `oss2`；截图识字推荐 `rapidocr`（页内一键安装）；图片 AI / 视频 / 录制 / 音频需 OpenCV、ONNX、FFmpeg 等；SSH 需 `paramiko`；PDF 工具集需 `PyMuPDF`；二维码生成需 `segno`、识别需 OpenCV；黄历需 `lunar_python`；JSON 结构校验可装 `jsonschema`。缺包时功能降级并提示安装，**全量测试在缺包环境应显示为 skip 而不是 fail**。

## 开源与贡献

- 本项目以 [MIT License](LICENSE) 开源。欢迎 Issue / PR，流程见 [CONTRIBUTING.md](CONTRIBUTING.md)；漏洞请按 [SECURITY.md](SECURITY.md) 私下报告。
- 架构与「新代码放哪」见 [AGENTS.md](AGENTS.md)。
- **Fork 说明**：应用内自动更新与上色模型清单默认指向本仓库的 Gitee 地址（`update.json` / `colorize.manifest.json`）。Fork 后请改为自己的发布源，否则会拉到上游安装包。
- CI：`.github/workflows/ci.yml`（unittest 多版本 + 前端 build）。
- **图标**：截图工具条使用 [Material Symbols](https://fonts.google.com/icons)（Apache-2.0）子集；字体、许可证与修改声明随包：`frontend/public/fonts/snip-icons.ttf` / `LICENSE-material-symbols.txt` / `NOTICE-material-symbols.txt`（构建后复制到 `vigil/static/fonts/`）。

---

MIT License.
