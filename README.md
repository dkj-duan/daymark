# 日迹 Daymark

**本地优先、单人桌面效率工具箱 —— 集工作记录与周期报告、Markdown 笔记、待办清单、Git 追踪、SSH 运维、站点监控与 20+ 离线工具于一体。**

> **Daymark** is a local-first Windows desktop & web productivity suite built with a **Python standard-library backend**, **SQLite local storage**, and a **React 18 + Ant Design 5** frontend. Optional heavy capabilities (OCR, media processing, SSH, PDF, packet capture) degrade gracefully when dependencies are not installed.

![Python](https://img.shields.io/badge/Python-3.10%2B-blue)
![Frontend](https://img.shields.io/badge/React-18%20%2B%20AntD%205-1677ff)
![Storage](https://img.shields.io/badge/Storage-SQLite%20(Local--First)-0f766e)
![Platform](https://img.shields.io/badge/Platform-Windows%20Desktop%20%7C%20Web-475569)
![License](https://img.shields.io/badge/License-MIT-green)

> 代码包名与本地数据目录仍沿用 `vigil`（兼容已有历史数据），对外应用名为 **日迹 Daymark**。

![首页工作台](docs/screenshots/home.png)

---

## 核心特性

- **今日收尾**：从首页勾选随手记、Git 提交、完成待办、当天收件，以及当日屏幕活动时长 Top 应用与站点监控异常，生成带来源链接的草稿并直接保存到当日**开发日志**（与「记录 → 开发日志」双向同源，支持一键复制发群、直达开发日志、AI 精修、自动暂存草稿、可选下班前定时收尾提醒及到期未完待办顺延明天）。
- **记录与周期报告**：随手记与本地 Git 提交自动收集，按天生成日报（7 天快跳带、内联速记、来源筛选与便签/列表双视图）与开发日志（右侧当日素材一键插入、字数底栏与「批量补写空缺」按日后台补齐历史遗漏日志），定期汇总周报、月报、季报与年报（支持正文原位手动编辑、归档快筛、多格式导出/存笔记与当期进度条）；支持多厂商大模型连接（26 家预设与模型列表本地缓存）、全站 AI 调用用量统计与跨场景 Prompt 片段库、全站 10 类只读 `@` 上下文（含笔记正文与关键词精准召回）、对话精修（一键开启/双击直跑/多轮历史）、增强版自动化节点编排（14 类节点含**远端 SSH 执行节点**、分组拖拽节点库与先探后编对话、波次自动并行执行与节点调试跳过、任务级最大超时与运行中一键手动停止、5 字段 **Cron 定时**实时中文解读与未来 5 次预览、DPAPI 加密**本机 Webhook 触发器**、**密码库凭据变量 `{{vault.*}}`** 内存注入与自动脱敏、可视化 `{{ }}` 变量选择器、零 Token 规则分支/数据处理/批量循环、事件驱动触发、**告警降噪（仅状态变化+恢复通知）**、8 大分类模板与任务克隆/JSON 导入导出、历史记录内联 AI 根因诊断/失败续跑/上次产出 Diff 对比，以及橡皮筋连线、节点聚光灯、SVG 实时数据流粒子、耗时胶囊、一键拓扑整理、8px 对齐辅助线与小地图导航）与邮件推送。
- **知识管理与跨端同步**：TipTap 所见即所得 Markdown 笔记（加载时显示列表与正文骨架屏，支持「笔记 / 分组目录」双视图、智能折叠记忆、分组重命名、上次阅读笔记自动恢复、代码高亮、Mermaid 图表、输入 `[[` 实时联想插入双链笔记与鼠标悬停预览摘要、内置可自定义笔记模板库、基于 Apache ECharts 5 的交互式「知识关联图谱」（支持星图力导向与环形脉络双布局、分组星群聚合、标签桥接、防标签重叠、邻接聚光灯与 2x PNG 导出）、版本历史、回收站与导出），搭配统一收件箱（支持多源捕获、**多格式智能排版阅读**自动识别并渲染 Markdown/JSON 语法着色/报错日志高亮/CSV·TSV 表格/KV 键值表/代码高亮与一键切换原文、**本地零延迟智能分流推荐**自动识别报错堆栈/URL/待办与倒数关键词一键转排障笔记/问 AI/加站点监控/转待办、独立 AI 模型配置、单条与批量 AI 预审归类、批量合并为笔记/转待办/归档与删除）、支持待整理收件卡与 `/todo /inbox` 前缀速记的首页工作台、双栏待办工作台（`#标签`/`!高` 智能速记、0ms 乐观打卡与跨小窗实时同步、原位实时编辑与子任务勾选、批量整理、多维排序、撤销完成与一键转笔记/日报）、倒数日（支持选择、预览、更换和移除封面，保存后生效）与跨模块当日时间线；设置页内置存储空间体检与一键瘦身（临时缓存清理、旧备份清理、SQLite 碎片估算与双库 VACUUM 压缩、滚动保留多份本地备份）与统一本地 ONNX 模型下载/清理中心；支持阿里云 OSS 或 WebDAV（坚果云 / Nextcloud / Alist）多设备同步（含待办 LWW 完整状态同步）与工作区配置迁移包。
- **开发与运维工作台**：
  - **Git 项目与全局项目视角**：本地仓库多仓监听、实时工作区状态、52 周活跃热力图、逐文件 Diff 抽屉与 AI 提交总结。**全局「项目视角」打通全站**：在待办、笔记、开发日志、监控站点与 SSH 主机页均可打上同一项目标签并按项目筛选；切入项目工作台（扁平无嵌套画布）即可一站总览该项目的**本周投入工时（屏幕活动 + 提交估算及 7 天分布）、代码提交、GitHub 实时 PR/Issue、关联待办、调研笔记、开发日志、线上站点实时状态与对应 SSH 服务器（一键直连终端）**。项目关联保存在当前设备。
  - **GitHub 热榜**：工作台读取超时可重试，多榜单筛选、趋势对比、详情/README 预览、AI 解读与关键词订阅提醒，并支持在详情抽屉**真实 Star/Unstar、一键 Fork 与 Watch 订阅**。**AI 找项目**支持综合推荐 / 新锐潜力 / 近期活跃 / 找替代品四模式、2~3 路并发召回与自动放宽、授权 Token 优先走 GraphQL 富信息检索（带活跃推送/Release/协议/关注数）、AI 语义精排与一句话推荐理由、检索条件可视化微调及卡片一键「找类似」。「我的仓库」升级为完整双栏工作台：支持跨仓库待办总览、仅我拥有/含协作与组织切换、API 配额指示、Fork 一键同步上游、创建模板与设置管理（Topics/可见性/默认分支/功能开关），内置**文件浏览器与在线编辑提交**（全局模糊快搜、图片预览、提交前 Diff 预览、日迹笔记导入与 AI 优化 README 直提）、**提交历史与分支管理**、**Issues & PR 全生命周期**（全库 Search 搜索、里程碑/指派人/标签筛选、基于真实 Compare 提交/Diff 的 AI 起草 PR、待办互推、评论编辑删除、表情回应、Diff 行内评论与合并删分支）、**Release 流式大附件上传（≤2GB）与自动说明**、**Actions 工作流查看/失败日志预览与 AI 诊断/重跑/触发**、**洞察与流量页签**（14 天浏览/克隆、最新 Stargazers 含精确 Star 时间、52 周热力图、语言占比、热门来源与贡献者）、跨仓库未读通知中心（一键标为已读），以及可选定时巡检新 Star / Issue / PR 入收件箱并弹桌面喜报卡片。
  - **SSH 终端**：多会话分屏终端（支持**外部堡垒机 / SSH 客户端直连**——兼容 `PuTTY` / `Xshell` / `OpenSSH` / `MobaXterm` 模板与 `ssh://` 协议注册，单实例随机 token 安全交棒、凭据仅存后端内存；内置 **L1 双连接 / L2 单连接多 Channel 复用 / L3 纯终端降级** 三级自适应通道，并可在「设置 → SSH 与堡垒机」测试参数解析与兼容老算法；支持**跳板机 ProxyJump / Bastion** 多跳 `direct-tcpip` 隧道、**`~/.ssh/config` 扫描批量导入**、**直连引用本地密码库凭据**不拷贝明文密码、**环境标签防误操作** `生产/预发/测试/开发` 与生产红条提醒、**断线指数退避自动重连**、**终端 `cwd` 与 SFTP 目录联动跟随**、**脱敏排障日志导出/自动落盘记录**、**快捷命令 `{{var}}` 变量模板与多机并发派发**、**跨机 SFTP 配置 Diff 与后台异步大文件流式直传**（实时速率/ETA/停滞提示、`.daymark-part` 原子重命名与中途取消自动清理）、**远端日志实时尾随（`tail -F` 关键词过滤/告警着色/一键问 AI）与只读远端搜索（`find`/`grep`）**、**终端右键智能识别** URL/IP/路径/端口、**分屏广播输入**同步向多台活跃终端敲命令与**终端日志关键词高亮着色**，自动高亮 `ERROR/WARN/502/OOM` 并智能避让 `vim/htop`）、SFTP 传输与在线编辑（保存前自动留存配置文件快照，支持内联逐行 Diff、一键交棒「内容对比」页与可逆一键回滚）、端口转发、**批量多机只读巡检与定时自动巡检**（支持按分组/已连接手动并发巡检，亦可接入调度器按每日时刻或固定间隔后台自动巡检，磁盘/内存超阈值或 Docker 容器退出/服务异常时自动弹桌面告警、入收件箱并触发 `ssh.inspect.alert`，保留 30 次巡检历史；自定义命令严格只读白名单校验，支持复制 Markdown 报告与 AI 总结）、**Docker 容器 / Systemd 服务可视化面板**（独立「服务」页签，一键看脱敏日志、发给 AI 诊断，重启/启停/重载均走风险分级与确认保护）、AI 运维助手（支持 `Ctrl+Shift+A` 秒开/收起与后台完成角标提醒，统一日迹 AI 视觉，支持截图/本地文件粘贴与多模态本机 OCR 自动降级，「顾问 / 安全协作操控」双模式：只读排查自动跑、变更与高危操作审批卡片、写前 Diff 与 `.daymark-bak-*` 自动备份、敏感输出脱敏与一键停止接管）与多标签快捷终端小窗（支持输出搜索、侧滑 SFTP 抽屉、拖放直传、AI 诊断与底部实时遥测）。
  - **站点与端口监控**：HTTP / JSON / TCP / Ping / SSL / WHOIS 探测、故障告警（桌面卡片 / Webhook / 邮件）、分组筛选与批量操作/克隆/维护静默窗口、**SSH Nginx 站点自动发现与批量导入**、120 天证书到期时间轴与共用证书标注、延迟 `P50 / P95 / P99` 分位统计与只读故障快照、**故障一键带现场快照直达 SSH AI 排障与抓包发包器调试**、**SSH 联动证书续签（自动探测 Certbot / acme.sh / Caddy / 1Panel / 宝塔及 Nginx 源站路径、试运行、一键续期与源站/线上双端对比、站内流式 AI 诊断、Hook/Cron 安全下发、DPAPI 加密 Webhook 回传与续签记录）**与本机端口进程排查。
- **本地离线工具箱（20+ 工具）**：工具箱聚合台实时显示 FFmpeg / mitmproxy / RapidOCR / 本地模型依赖就绪状态；包含截图 OCR（标注、多引擎原位翻译、WebView2 桌面钉图，截图工具条/钉图右键/截图页均支持**一键「问 AI」**直达全局或 SSH 助手分析）、屏幕录制（录屏库支持预览裁剪与一键「下一步」发往视频/音频/对象存储/快传）与屏幕记忆、图片/视频/音频工作台、PDF 工具集与 PDF 转 CAD、文件管理与全格式快速预览（覆盖图片 EXIF / HEIC / 单反 RAW / SVG 图码双切、非浏览器音视频 FFmpeg 流探测与多帧缩略图、PDF / EPUB / XPS / CBZ 分页、Office 新旧全家桶 `.docx`/`.xlsx`/`.pptx`/`.xls`/`.ods`/`.odt`/`.odp`/`.rtf`/`.doc`、SQLite 数据库只读浏览、Parquet 列式表、字体实时样张、SSL 证书检查、EML/MSG 邮件、Jupyter Notebook、HTML 沙箱与 Diff 高亮、DXF 分图层矢量图纸、3D 模型 `.stl`/`.obj`/`.glb`/`.gltf`、压缩包含 JAR/APK/WHL/7Z/RAR 虚拟目录层层进入、GBK 中文名解码与包内文件直通全套插件在线预览、CHM 帮助文档章节阅读、PDF 整页适屏/滚轮缩放/拖拽旋转、文件夹速览与二进制 Hex/PE 解析；空格 Quick Look、文件管理与双栏全盘秒搜三处同步生效；支持磁盘缓存缩略图与大目录虚拟滚动、选中打包为 ZIP、后台进度/可取消复制移动解压、外部文件拖入导入、轻文本就地编辑、检视栏实时目录统计与媒体元数据、AI 批量重命名（混合模板、EXIF 拍摄日期、Vision 自动分批、局部微调与失败重试、两阶段链式/互换无损改名）、以及重复文件智能保留策略与一键批量清理）、JSON 工作台、AES-256-GCM 本地密码库（`#/passwords`，支持常用收藏、TOTP 两步验证 2FA 实时动态码、自定义加密字段、独立强密码/短语生成器、原生剪贴板 30 秒自动清空、本地安全体检与 **SSH 主机凭据联动风险标注**、Chrome/Edge/Bitwarden CSV 导入与加密备份导出/恢复）、网络抓包（mitmproxy，发包器内置多套**环境变量 `{{var}}`**、**cURL 双向导入/导出**、**响应断言规则**，支持一键转监控/收件箱/笔记/自动化任务）、剪贴板历史（支持**敏感 API Key / JWT / 私钥自动脱敏预览与一键清理**以及可复用 **`{{var}}` 变量模板库**）、内容对比（并排/统一双视图、忽略空白与大小写、Excel/PDF 仅看差异、图片缩放与棋盘底纹、目录路径搜索，支持剪贴板小窗多选 2 条文本或 2 张图一键直达对比）、局域网互传、IP 诊断、二维码、决策器与人生进度等。
  - **媒体工作台**。图片保留原文件和编辑配方，队列直接生成小缩略图，画布按需加载预览。处理和保存可选当前、已选或全部。压缩可先看一张样图，再按当前参数直接后台保存，导出时可继续编辑。任务详情列出原体积、导出体积和错误，支持只重试失败项。草稿自最近一次使用起保留 24 小时，默认上限 2 GiB，可在「设置 → 存储与备份」调整或在工作台清空。视频胶片条共享抽帧与磁盘缩略图。音频可在生成磁盘波形缓存期间流式试听，长音频放大后可在全段波形导航条拖动当前视窗。
- **桌面原生体验**：基于 pywebview + Edge WebView2，首次进入页面时显示骨架屏，后续切回有缓存的页面以工具卡同款轻盈上浮动画入场，支持 8 套浅/深色配色主题一键切换（主窗切换深浅色时从点击处圆形展开，快捷小窗实时同步）、系统托盘常驻、全局热键秒开小窗（仅 SSH 终端小窗保持常驻，其余小窗点击外部自动收起；启动器内置即时计算/时间戳/色值、快捷前缀、收件箱/SSH/本机索引文件与密码库已解锁秒复制密码和 2FA 动态码；剪贴板紧凑图文卡与 `Alt+1~9` 速贴；待办 0ms 乐观打卡与跨窗总线实时同步；文件搜索双栏实时预览；多标签 SSH 快捷终端）、桌面提醒卡片就地可执行动作（待办完成/推迟 1h、故障直达 SSH 排障）、手机局域网伴侣（自动避开 Clash/TUN 等虚拟网卡、多网卡切换与一键防火墙放行、会话续期、双向文件传输与灯箱预览、手机三标签极简伴侣页 + 双向文字/剪贴板同步）、顶栏统一搜索与增强命令面板（覆盖自动化任务与本机索引文件，支持 `> ` 原地速记与无跳转快捷指令）、`Ctrl+/` / `Shift+?` 快捷键总览与全局热键冲突检测、侧栏实时状态角标与顶栏任务胶囊、全局文件拖放真实交棒（直传工作台/收件箱/导入笔记）、通知中心分类筛选与专注免打扰（录屏自动静默）、DPAPI 本地密钥加密（含翻译引擎密钥）与主流应用内自更新（按精简/轻量/完整安装包档位自动匹配通道、Gitee/GitHub 双源断点续传下载、SHA-256 校验、顶栏轻量胶囊/托盘/关于页多入口协同与一键静默重启升级）。

全盘文件索引按批增量扫描，扫描收尾会清理临时表。截图识字的本地模型空闲两分钟后自动释放。

<details open>
<summary>界面预览（v2.4.4 核心页面截图，点击可折叠）</summary>

<table>
  <tr>
    <th width="50%" align="center">笔记编辑（双视图分组目录 + TipTap）</th>
    <th width="50%" align="center">Git 项目工作台</th>
  </tr>
  <tr>
    <td align="center"><img src="./docs/screenshots/notes-editor.png" alt="笔记编辑" width="100%" /></td>
    <td align="center"><img src="./docs/screenshots/git.png" alt="Git 项目" width="100%" /></td>
  </tr>
  <tr>
    <th width="50%" align="center">周期报告（进度条 + 原位编辑 + AI 精修）</th>
    <th width="50%" align="center">双栏待办工作台</th>
  </tr>
  <tr>
    <td align="center"><img src="./docs/screenshots/reports.png" alt="周期报告" width="100%" /></td>
    <td align="center"><img src="./docs/screenshots/todo.png" alt="待办工作台" width="100%" /></td>
  </tr>
  <tr>
    <th width="50%" align="center">工具箱（依赖就绪状态点）</th>
    <th width="50%" align="center">站点与证书监控（SSH 导入与自动续签）</th>
  </tr>
  <tr>
    <td align="center"><img src="./docs/screenshots/toolbox.png" alt="工具箱" width="100%" /></td>
    <td align="center"><img src="./docs/screenshots/sites.png" alt="站点监控" width="100%" /></td>
  </tr>
  <tr>
    <th width="50%" align="center">内容对比（并排 / 统一双视图重构）</th>
    <th width="50%" align="center">截图 OCR 与桌面钉图</th>
  </tr>
  <tr>
    <td align="center"><img src="./docs/screenshots/compare.png" alt="内容对比" width="100%" /></td>
    <td align="center"><img src="./docs/screenshots/screenshot.png" alt="截图 OCR" width="100%" /></td>
  </tr>
</table>

</details>

---

## 跨模块联动亮点

日迹的核心设计是让各个模块围绕 **「捕获 → 处理/排障 → 沉淀 → 复盘」** 自然衔接，而不只是独立工具的拼盘（完整全景图、操作路径与交棒协议见 **[跨模块联动与高效工作流指南](docs/WORKFLOWS.md)**）：

| 联动链路 | 典型用法 |
| --- | --- |
| **全局捕获 → 工具 / 收件箱 / 笔记** | `Ctrl+Alt+D` 启动器自动识别剪贴板/拖入的图片、JSON、CSV、文件分流到对应工具，支持 `>` / `t ` / `i ` 速记前缀；主窗任意页面拖入文件经 `/api/launcher/import` 带 `?in=` 真实交棒至工具台、统一收件箱或直接导入笔记 |
| **全站 `@` 上下文 + Prompt 片段库 + 全局 AI Copilot** | 笔记、自动化、SSH（主窗 + 小窗）、报告精修与 GitHub AI 均接入 10 类只读 `@` 上下文与跨场景 Prompt 片段复用；右下角无框日迹 Logo（`Ctrl+Shift+L`）提供右侧常驻可调宽对话栏 + 宽屏多会话沉浸模式（**SQLite 持久化留存会话与轻量截图缩略图、纳入备份并支持 `Ctrl+K` 全站检索历史问答**），融合 12 源本机知识库，每轮重新检索，仅展示正文明确标注且对应本轮资料的引用，旧会话保留检索快照（含 PDF/Word/Excel 抽取、同义词扩展与按项目过滤）、9 类只读实时工具查证（端口监听/今日提交与待办/站点证书到期/倒数日/SSH 巡检告警/自动化任务列表）与 7 类带勾选微调的写操作审批确认卡（批量建待办/指定分组存笔记/收件箱/日报/完成待办/新建倒数日/手动触发自动化，确认后才落库执行），支持当前页感知、截图/钉图一键问 AI、粘贴截图与拖入文档（支持多模态视觉与纯文本模型本机 OCR 自动降级）、`/` 指令与长期记忆，以及统一 AI `429` 限流与常见报错中文友好提示 |
| **开发者离线工具台（`#/devtools`）** | 零新依赖一站式开发工作台：Base64 / URL / Unicode / HTML 实时双向编解码、JWT 离线解析与过期倒计时、正则高亮实验室与捕获组表、Cron 中文语义翻译与未来 10 次触发预览（联动自动化/SSH 巡检）、文本与文件拖入算 MD5/SHA/HMAC、UUID/ULID/随机密钥生成及 HEX/RGB/HSL 色值与 WCAG 对比度转换 |
| **本地 Git ↔ GitHub 工作台 ↔ 笔记 / 待办** | `#/git` 识别远端一键直达 GitHub 工作台，概览反跳本地 Git；Issues ↔ 待办互推，基于真实 Compare Diff AI 起草 PR，提交总结一键预填 Release，日迹笔记直接提交为仓库文件，动态巡检自动进收件箱 |
| **站点监控 ↔ 网络抓包 ↔ SSH 终端** | 站点故障一键带只读现场快照直达 SSH AI 排障；目标 URL 一键送抓包发包器（抓包请求亦可一键转监控 / 进内容对比 / 建自动化 HTTP 节点）；SSH 自动发现 Nginx 批量导入并联动多生态 SSL 证书续签 |
| **剪贴板 / 文件搜索 / 媒体产物接力** | 剪贴板小窗多选 2 条文本或 2 张图**一键直达内容对比**，或图文合并存笔记；文件秒搜点击即实时预览并可一键发往工具台；后台任务中心与录屏库产物均支持「下一步 ▾」直转视频/音频/对象存储/快传，开录时自动静默桌面通知弹窗 |
| **多源事实 → 日报 / 开发日志 / 周期报告** | Git 提交、完成待办、屏幕记忆时间分布与监控故障自动汇总进入日报、开发日志右侧「当日素材」及分层周/月/季/年报，精修后可一键存为笔记并形成双向互链 |

---

## 快速开始

### 1. 环境准备

- **后端主路径**：Python **3.10+**（零强制第三方依赖，纯标准库即可启动 Web 模式；可选重依赖见 [requirements.txt](requirements.txt)）
- **桌面模式**：Windows 10/11（依赖 Edge WebView2 运行时，通常系统已内置）+ [requirements-desktop.txt](requirements-desktop.txt)
- **前端开发**（仅修改前端源码时需要）：Node.js **18+**（`vigil/static/` 已预构建，纯运行无需 Node）

### 2. 运行模式

```bash
# 方式 A：CLI / 浏览器模式（标准库直跑，自动打开 http://127.0.0.1:8686）
python vigil.py

# 常用启动参数
python vigil.py --port 9000 --data-dir ./my-data --no-browser
python vigil.py --host 0.0.0.0   # 局域网访问（建议先在「设置」中开启访问密码）

# 方式 B：Windows 桌面模式（原生窗口 + 托盘 + 全局热键）
pip install -r requirements-desktop.txt
python desktop.py                # 等价于 python vigil.py --desktop
```

### 3. 前端热更新开发

```bash
# 终端 1：启动后端服务（默认 8686）
python vigil.py --no-browser

# 终端 2：启动 Vite 开发服务器（5173，API 已代理至 8686）
cd frontend
npm install
npm run dev
```

修改前端后打包产物输出至 `vigil/static/`：

```bash
cd frontend && npm run build
```

---

## 常用全局快捷键（桌面模式）

可在应用「设置 → 热键」中自定义或停用：

| 默认快捷键 | 功能 |
| --- | --- |
| `Ctrl+Alt+H` | 呼出 / 隐藏主窗口 |
| `Ctrl+Alt+D` | 全局启动器（聚合检索、即时计算/时间戳/色值、内容智能分流与 `>`/`t `/`i ` 多目标速记） |
| `Ctrl+Alt+V` | 剪贴板历史小窗（支持双击 `Ctrl`、紧凑图文卡、`Alt+1~9` 速贴、双选一键内容对比与合并存笔记） |
| `Ctrl+Alt+T` | 今日待办小窗（SWR 秒开与 0ms 乐观打卡） |
| `Ctrl+Shift+S` | 截图 OCR（框选、标注、取色、原位翻译、敏感遮挡、长截图与桌面钉图） |
| `Ctrl+Alt+S` | 多标签快捷 SSH 终端小窗（输出搜索、侧滑 SFTP 抽屉、拖放直传、AI 诊断与底部遥测） |
| `Ctrl+Alt+R` | 屏幕录制开关（自动联动通知中心免打扰） |
| `Ctrl+Alt+I` | IP 与出口诊断小窗 |
| `Ctrl+Alt+F` | 全盘索引文件秒搜小窗（双栏全格式实时预览与一键工具交棒） |
| `Ctrl+K` / `Shift+?` | 应用内增强命令面板（支持 `> ` 速记与快捷指令） / 全站快捷键速查浮层 |

---

## 打包、测试与数据位置

### 打包 Windows 安装包

```bash
# 交互式打包向导（[1] 精简包默认 / [2] 轻量包 / [3] 离线完整包 / [4] 演练检查）
pack.cmd

# 或直接使用批处理脚本
build_desktop_slim.bat   # 精简包（约 142MB：仅人脸检测随包，其余大模型应用内按需下载）
build_desktop_lite.bat   # 轻量包（约 530MB：带 LaMa/抠图/清晰化，不含上色/人脸增强）
build_desktop.bat        # 离线完整包（全部 AI 模型随包，供无网络环境分发）
```

> 使用 PyInstaller + Inno Setup 6（`installer/vigil.iss`）。发版辅助脚本见 [tools/release.py](tools/release.py)，
> 三档对应参数与产物（各安装包内置 `pack_mode.txt`，应用内自动更新默认自动匹配同档位通道清单，也可在「设置 → 外观与启动」手动切换）：
> - 精简包：`--slim`（`VIGIL_PACK_MODE=slim`）→ `DaymarkSetup-slim-<版本>.exe` + `update-slim.json`；
> - 轻量包：`--lite`（`VIGIL_PACK_MODE=lite`）→ `DaymarkSetup-lite-<版本>.exe` + `update-lite.json`；
> - 离线完整包：默认 → `DaymarkSetup-<版本>.exe` + `update.json`。
>
> 三档均已去掉重复的 ffmpeg（仅保留 `imageio_ffmpeg` 单份）。精简包不随包的大模型可在「图片处理」
> 对应参数面板点击「下载模型」按需补装（LaMa 约 198 MB、抠图约 168 MB、清晰化约 64 MB、上色约 435 MB），
> 下载后校验 sha256 并落在 `<数据目录>/bin/`（多源回退：清单 → hf-mirror → huggingface.co）。

### 运行测试

```bash
# 运行全部单元测试（使用临时目录隔离，不触碰本地真实数据）
python -m unittest discover -s tests

# 运行指定测试模块
python -m unittest tests.test_storage
```

### 工作区迁移与凭据还原

在「设置 → 存储与备份」导入工作区迁移包时，模型连接按 ID 合并，本机独有的连接和自动同步开关会保留。服务地址或账号与本机凭据不匹配时，保留本机凭据及对应配置。

工作区迁移包只包含 SSH 主机信息。单独还原加密凭据备份时，地址、端口和用户名须在两端唯一匹配。旧备份中缺少端口的 SSH 记录会跳过，请从原设备重新导出。

### 数据目录

- **CLI 模式**：默认为当前工作目录下的 `./data`（可通过 `--data-dir` 指定）
- **桌面模式**：默认为 `%APPDATA%\vigil`（可在「设置 → 存储与备份」迁移目录）
- 核心业务数据全量保存在本地 `vigil.db`（SQLite WAL 模式），运行日志位于 `<data-dir>/logs/vigil.log`。
- 应用运行时每周备份主数据库 `vigil.db`，新备份成功后只保留最新一份，可在「设置 → 存储与备份」校验和恢复。附件、图片及录屏文件需单独备份。

---

## 项目文档

更详细的模块划分、REST 接口契约、存储设计及二次开发指南已拆分为独立技术文档：

- **[跨模块联动与高效工作流](docs/WORKFLOWS.md)** — 全站联动全景图、7 大跨模块业务闭环、典型用法与交棒协议速查
- **[架构与目录总览](docs/ARCHITECTURE.md)** — 分层依赖、前后端目录结构、核心数据流与扩展落点表
- **[子系统技术详解](docs/SUBSYSTEMS.md)** — 各业务域实现机制、性能设计、安全模型与排查手册
- **[开发约定](AGENTS.md)** · **[更新日志源码](frontend/src/features/changelog/releases.js)** · **[贡献指南](CONTRIBUTING.md)** · **[安全策略](SECURITY.md)**

---

## 声明与开源协议

- **许可证**：[MIT License](LICENSE)
- **Fork 提示**：应用内更新清单默认指向作者 Gitee 仓库，二次分发请修改 `update.json` / `update-lite.json` / `update-slim.json` 对应源地址。
- **第三方资源**：截图工具条图标使用 [Material Symbols](https://fonts.google.com/icons)（Apache-2.0），随包附带许可与修改声明（`frontend/public/fonts/`）。
