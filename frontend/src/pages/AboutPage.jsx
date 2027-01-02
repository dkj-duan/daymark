import React, { useEffect, useMemo, useState } from 'react';
import { App as AntApp, Button, Progress } from 'antd';
import {
  CloudDownloadOutlined, DownOutlined, InfoCircleOutlined, PauseCircleOutlined,
  ReloadOutlined, RocketOutlined, SafetyCertificateOutlined,
  DatabaseOutlined, CompassOutlined, ArrowRightOutlined,
} from '@ant-design/icons';
import PageHead from '../components/PageHead.jsx';
import {
  CHANNEL_LABEL,
  PACK_MODE_LABEL,
  cancelUpdateDownload,
  checkAppUpdate,
  fmtBytesShort,
  fmtEta,
  fmtSpeed,
  installAppUpdate,
  openUpdateModal,
  refreshUpdaterState,
  skipUpdateVersion,
  startUpdateDownload,
  useUpdater,
} from '../lib/updaterStore.js';
import '../styles/updater.css';

/* 功能全景：按域分组，直接展开（不再折叠藏起来）。
   描述与 README「功能总览」同口径；新增功能要同时补这里、README 与
   features/changelog/releases.js 的更新日志条目（三处是用户看到的发布面）。 */
const FEATURE_GROUPS = [
  ['记录与报告', [
    ['日报随手记', '首页与全局热键速记，支持主题、标签；首页日历回看每天做了什么'],
    ['今日收尾', '勾选随手记、Git 提交、完成待办、当天收件，以及当日屏幕活动时长 Top 应用与站点监控异常，生成含来源链接的草稿并直接保存到当日开发日志（与「记录 → 开发日志」双向同源，支持一键复制正文、直达查看、AI 精修、自动暂存草稿、可选定时收尾提醒和待办顺延）'],
    ['日报 / 开发日志', '7 天快跳带快速回看；日报支持内联速记、来源筛选与便签/列表双视图，自动汇总记录、Git 提交与完成待办；开发日志配右侧「当日素材」一键插入栏与字数底栏，可选 AI 成文，并支持「批量补写空缺」扫描近期遗漏日期一键按日补齐'],
    ['周报 / 月报 / 季报 / 年报', '自动汇总上一完整周期，支持正文原位手动编辑（Ctrl+S）、归档快筛、纯文本/.md/存笔记/邮件导出与当期进度条；AI 精修支持一键开启、双击直跑与多轮历史；个人项目不进自动报告，手动生成可自选范围'],
    ['Git 项目工作台', '本地仓库实时分支与工作区状态、批量扫描导入、上传人过滤与历史清理；支持近一年热力图、提交 Diff 预览和 AI 总结。全局「项目视角」打通全站：待办、笔记、开发日志、监控站点与 SSH 主机均可打上同一项目标签并按项目筛选，项目视图一站汇总本周投入工时（7 天分布）、代码提交、GitHub 实时 PR/Issue、关联待办、调研笔记、开发日志、线上站点状态与 SSH 服务器（一键直连终端）。关联保存在当前设备'],
    ['自动化任务', '一句话描述需求，AI 先探测真实表/文件/仓库/接口再编译成 14 类节点图（新增 SSH 远端命令节点，复用 ProxyJump 与密码库）；支持同波次分支并发执行、单节点「调试跳过」透传上游、运行中一键手动停止与任务级最大超时保护；可视化 {{ }} 变量选择器支持上游节点、内置变量、{{event.json.*}} 与密码库凭据 {{vault.*}}（内存注入自动脱敏）；调度支持每天/工作日/每周/间隔/5 字段 Cron（实时中文解读+未来 5 次预览）/DPAPI 加密本机 Webhook/链式/事件触发及「仅状态变化」告警降噪（失败去重+恢复通知）；内置 8 大分类模板、任务克隆与脱敏 JSON 导入导出、历史弹窗就地 AI 根因诊断/失败续跑/两次产出行级 Diff 对比，画布升级分组拖拽节点库、橡皮筋连线预览、悬停删线、邻接聚光灯、SVG 实时流光粒子、耗时胶囊、8px 对齐辅助线、一键拓扑整理、小地图及卡片迷你拓扑链与 10 次运行状态柱条'],
    ['GitHub 热榜', '今日 / 本周 / 本月（官方 Trending）+ 新贵 + AI 主题五口径 × 语言筛选；卡片/紧凑双视图、语言色点、描述一键翻译（原文/双语/中文）、多维排序与过时项目自动折叠隐藏（可配置超过 N 个月未更新自动收起，覆盖热门榜单/AI 找项目/我的收藏）、二次筛选与屏蔽/订阅提醒；新增「社区热榜」（Hacker News / Show HN / Hugging Face 论文与 Spaces，支持站内嵌套讨论阅读、AI 讨论口碑提炼与一键入收件箱）、「寻宝雷达」（配置长期需求目标、最低 Star、活跃门槛与排除词，按日/周定时巡检去重并推送收件箱与桌面通知，点击雷达卡片可筛选发现记录，支持在当前页搜索、查看未读和按星标或活跃度排序）及「Agent 项目评测」（支持静态深查 / 本地 Docker / 已有 SSH 测试机沙盒，自选关注项与自定义测试重点，自动输出 Markdown 评测报告并存为调研笔记或关联试用待办）；AI 找项目支持综合/新锐/活跃/找替代品四模式、多路并发召回与自动放宽、Token 优先 GraphQL 富信息检索（活跃推送/Release/协议）、AI 语义精排与一句话推荐理由、检索条件微调及卡片一键找类似；右侧 README 预览抽屉支持流式 AI 解读与追问、星标趋势、多项目对比及账号真 Star / Fork / Watch 联动；进阶收藏夹、导出简报并转笔记或待办。「我的仓库」读取超时可重试，提供跨仓库待办总览与未读通知中心（一键已读）、仅我拥有/含协作切换、API 配额指示、Fork 同步上游、建改模板与设置、文件浏览器（模糊快搜/图片预览/提交前 Diff/笔记导入/AI 优化 README）、提交与分支管理、Issues/PR 全生命周期（全库搜索/标签里程碑指派人筛选/基于真实 Compare 的 AI 起草 PR/待办互推/行内评论/合并删分支）、Release 流式大附件上传（≤2GB）与自动说明、Actions 日志预览与 AI 诊断、洞察与流量（14 天浏览克隆/最新 Stargazers 含精确 Star 时间/52 周热力图/语言/来源/贡献者）及可选定时巡检新 Star / Issue / PR 弹桌面喜报卡片'],
  ]],
  ['笔记与待办', [
    ['Markdown 笔记', '清爽三栏工作台（加载时显示列表与正文骨架屏，支持「笔记 / 分组目录」双视图、一键全折/全展与折叠记忆、分组重命名、列表快捷置顶/移动与上次打开笔记自动恢复 + 编辑 + 宽屏大纲），支持斜杠插入、输入 [[ 实时联想插入双链笔记与鼠标悬停预览摘要、内置可自定义笔记模板库（排障复盘/周会纪要/需求评审/架构决策 ADR，支持 {{date}} 占位符与当前笔记存模板）、基于 Apache ECharts 5 的交互式「知识关联图谱」（星图力导向与环形脉络双布局、分组星群聚合、标签桥接、防标签重叠、邻接聚光灯、图例筛选与 2x PNG 导出）、选区格式、篇内查找、代码高亮、Mermaid 预览、本机草稿恢复、回收站、批量导出和跨设备同步'],
    ['待办与提醒', '双栏桌面待办工作台：智能快速捕捉（支持 #标签 与 !高/!低 语法及内联截止预设）、右侧原位实时编辑与今日专注概览（7 天趋势图/标签墙）、可交互子任务、多维排序、批量整理、一键顺延/撤销与转笔记/日报，到点桌面弹窗与 Webhook、邮件提醒'],
    ['倒数日', '纪念日与倒数日卡片墙支持选择、预览、更换和移除封面，保存后生效。可查看剩余天数，设置到点提醒，并通过 OSS 在多设备间同步。'],
  ]],
  ['AI 创作', [
    ['多场景 AI', '报告润色 / 笔记助手 / 收件箱归类 / SSH 运维 / GitHub 仓库 / 自动化编排，多厂商模型连接按场景独立配置，设置页提供全站调用用量统计与跨场景 Prompt 片段库，全站统一支持 10 类只读 @ 上下文引用（含笔记正文与关键词精准召回）与一键模板插入；带记忆的长会话自动压成摘要'],
  ]],
  ['运维与监控', [
    ['SSH 终端', '多会话分屏终端支持外部堡垒机 / SSH 客户端直连（兼容 PuTTY / Xshell / OpenSSH / MobaXterm 模板与 Windows ssh:// 协议注册，单实例安全交棒、凭据仅存后端内存，内置 L1 双连接 / L2 单连接多 Channel 复用 / L3 纯终端降级三级通道，可在设置 → SSH 与堡垒机中测试解析与调节兼容开关），以及跳板机（ProxyJump / direct-tcpip）、~/.ssh/config 批量导入、直连引用密码库条目（不拷贝明文）、环境标签（生产/预发/测试/开发）防误操作红条、断线指数退避自动重连、终端 cwd 与 SFTP 自动跟随、脱敏排障日志导出/自动落盘、快捷命令 {{var}} 变量模板与多机并发派发、跨机 SFTP 配置 Diff 与后台异步大文件流式直传（速率/ETA/停滞提示与 .daymark-part 原子落盘）、远端日志实时尾随（tail -F 关键词过滤/告警着色/问 AI）与只读远端搜索、终端右键智能识别（URL/IP/路径/端口）、输出搜索、专注模式、分屏广播输入与日志关键词高亮着色；SFTP 支持文件与文件夹上传、逐文件进度与远端文本在线编辑（历史快照、内联 Diff 与一键回滚）；批量多机只读巡检支持手动并发与定时自动巡检；内置 Docker / Systemd 服务可视化面板；提供端口转发与双模式 AI 运维助手（Ctrl+Shift+A 秒开/收起，收起时角标提醒）；热键快捷终端（Ctrl+Alt+S）同步支持多会话标签与实时遥测'],
    ['网站与端口监听', 'HTTP / TCP / Ping 探测，故障防抖告警与恢复通知；支持分组筛选、批量检查/暂停/静默/设分组、克隆监控、维护静默窗口、SSH Nginx 站点发现批量导入、P50/P95/P99 延迟分位与只读故障快照、故障一键带现场快照直达 SSH AI 排障或抓包发包器调试；HTTPS 证书提供 120 天到期时间轴与共用证书标注，并支持绑定 SSH 主机自动探测（Certbot / acme.sh / Caddy / 1Panel / 宝塔及 Nginx 源站路径）、一键试运行与续期、源站/线上双端对比、站内流式 AI 诊断、安全下发 Hook/Cron、DPAPI 加密 Webhook 回传与续签记录；本机端口占用排查'],
  ]],
  ['工具箱', [
    ['截图 OCR 与屏幕录制', '窗口快选、框选标注（含重做/多行文字/微调）、取色、离线识字（本地模型空闲两分钟后释放）、多引擎极速原位翻译（有道/百度/腾讯/Google/AI，国内直连）、WebView2 硬件加速钉图、自动滚动长截图，截图工具条、钉图右键菜单与截图页均支持一键「问 AI」直接拉起助手分析截图。可全屏 / 窗口 / 区域录制，录完在文件库回看裁剪、定位、移入回收站或一键「下一步」发往视频/音频工具、对象存储与局域网/手机快传'],
    ['图片 / 视频 / 音频', '图片使用分级预览和可撤回的磁盘编辑配方。处理和保存可选当前、已选或全部，支持压缩样图、直接全尺寸导出及 ZIP，后台导出时可继续编辑。草稿最近使用后保留 24 小时，默认上限 2 GiB，可在存储设置调整。支持原图对比与可按需下载模型的 AI 增强。视频支持压缩预设、倍速、静音和共享抽帧的磁盘胶片条。音频可在磁盘波形生成期间流式试听，放大后可在全段波形导航条拖动当前视窗。支持多轨混音、人声分离和降噪。任务详情显示逐文件体积、失败原因与失败项重试。'],
    ['文档处理', 'PDF 工具集（5 组 20 工具：整理/转换/压缩提取/标识/安全属性）、PDF 转 CAD、内容对比（文本/代码并排与统一双视图、忽略空白与大小写、Excel/PDF 只看差异、图片缩放与棋盘底纹、目录路径搜索与一键导出/存笔记）'],
    ['文件与传输', '文件库 OSS 批量队列直传、粘贴/拖拽上传、二维码与 Markdown 分享、手机局域网伴侣（支持原生 Android App「日迹伴侣」每次重新进入播放约 0.5 秒随主题变化的简约开屏动画、一次扫码永久配对、UDP 自动发现、SSE 毫秒级实时数据推送、站点/待办/媒体完成即时告警与 AI 逐字真流式输出（单次聚合首页 + Gzip 压缩，后台自动断连省电）、聚合今日待办/倒数日/电脑监控/待整理收件/最近笔记与 AI 语音速记的首页工作台、系统分享直达与文件直通电脑图片/PDF/音视频工作台（点击桌面弹窗直开工作台预载文件）、语音速记 AI/规则智能分流、双向文件与 HTTP Range 断点续传下载、双向剪贴板/电脑开链接、拍照本地 OCR、截图自动同步、无线扫码枪、离线待办/收件箱/日报幂等补传、Markdown 笔记搜索/内嵌图片大图预览与离线收藏、随身 AI 知识库问答与历史会话双向同步及原生表格渲染、电脑状态/站点监控/媒体任务看板与告警通知、今日待办与倒数日双桌面小组件及下拉快捷磁贴、受控电脑遥控/画面预览/远程开机 WOL、受控自动化任务遥控、受控授权目录只读白名单浏览与断点拉取，以及指纹/锁屏保护与防截屏的 2FA 动态码实时查看；同时保留免装网页伴侣页，自动避开 Clash/TUN 虚拟网卡、多网卡切换与一键防火墙放行）、电脑之间局域网直传（配对一次长期有效，重启不用重新配对）、二维码生成与识别'],
    ['文件管理', '任意目录浏览与整理：自适应全能快速预览（覆盖图片 EXIF / HEIC / 单反 RAW / SVG 图码双切、非浏览器音视频 FFmpeg 流探测与 3×2 关键帧缩略图、PDF / EPUB / XPS / CBZ 分页、Office 新旧全家桶 .docx/.xlsx/.pptx/.xls/.ods/.odt/.odp/.rtf/.doc、SQLite 数据库只读浏览、Parquet 列式表、字体实时样张、SSL 证书检查、EML/MSG 邮件、Jupyter Notebook、HTML 沙箱与 Diff 高亮、DXF 分图层矢量图纸、3D 模型 .stl/.obj/.glb/.gltf、压缩包含 JAR/APK/WHL/7Z/RAR 虚拟目录浏览、GBK 中文名解码与包内文件直通全套插件预览、CHM 帮助文档章节阅读、PDF 整页/适宽/滚轮缩放拖拽旋转、文件夹速览与二进制 Hex/PE 解析，空格 Quick Look / 文件页 / 秒搜小窗同步生效）、双栏实时预览本地索引秒搜（Ctrl+Alt+F，名称 / 拼音 / 语法，按批增量扫描降低内存占用）、磁盘缓存缩略图与大目录虚拟滚动、选中打包为 ZIP、后台进度与可取消复制/移动/解压、外部拖放导入与轻文本就地编辑、模板 / 正则 / AI 批量重命名（混合模板、EXIF 拍摄日期、Vision 自动分批、局部微调、失败重试、恢复初稿与两阶段链式/互换无损改名）、查重智能保留策略与一键批量清理 / 大文件 / 实时目录占用分析，删除进回收站，一键发去各媒体工具'],
    ['JSON 处理', '本地 JSON 工作台：格式化 / 压缩 / 校验（含 JSONC 注释与尾逗号）、懒加载树视图与就地改值、JSONPath 查询、YAML / CSV / TS / JSON Schema / JSONL 转换、按路径结构对比与批量处理；重复键与大整数精度会点名提醒，超大文件走本地流式处理，文件不上传'],
    ['开发者离线工具台', '零网络依赖的一站式开发辅助台：Base64 / URL / Unicode / HTML 实时双向编解码、JWT 离线解析与过期倒计时、正则实验室（实时高亮 / 捕获组明细 / 替换预览 / 常用预设）、Cron 表达式中文语义翻译与未来 10 次触发预览（联动自动化与 SSH 定时巡检）、文本/文件拖入 MD5 / SHA / HMAC 哈希校验、UUID / ULID / 随机密钥生成与 HEX / RGB / HSL 色值及 WCAG 对比度转换'],
    ['密码管理', '主密码解锁的本地密码库：AES-256-GCM 加密保存账号 / 密码 / 网址 / 备注与自定义扩展字段，支持常用收藏、TOTP 两步验证（2FA）实时动态码、独立强密码/易记短语生成器、剪贴板 30 秒自动清空、本地安全体检（弱口令/复用/超 180 天未更新与 SSH 主机联动凭据风险标注）、Chrome/Edge/Bitwarden CSV 导入与加密备份导出/恢复；数据仅存本机、不上传，忘记主密码无法恢复'],
    ['网络抓包', '基于 mitmproxy 的 HTTP/HTTPS/WebSocket/SSE 代理抓包工作台：一键系统代理接管与自愈、上游代理/Clash TUN 适配、全量/白名单/透传三种 HTTPS 解密热切换、CA 证书一键信任与手机扫码引导、来源进程反查、本地 Mock / 远程转发 / 改写 / 实时断点 / 弱网模拟、发包器增强（多套环境变量 {{var}}、cURL 双向导入/导出与响应断言规则）、Diff 对比、AI 脱敏诊断、HAR 导入导出与会话归档；支持一键转站点监控、写入笔记/收件箱或创建自动化 HTTP 任务'],
    ['IP 工具', '内网 / 国内与国外双出口（分流可见）/ 8 站延迟 / DNS 出口，点 IP 复制（热键 Ctrl+Alt+I）'],
    ['屏幕记忆', '后台截存画面可搜「看过的任何东西」，时间追踪自动写进日报'],
    ['决策器', '抛硬币（两面文案自己写）、掷骰子（1~6 颗）、转盘（选项随填随转）；3D 动画与音效全部本地合成，不联网、不落库'],
    ['人生进度', '一年一格的点阵轴 + 今天 / 本周 / 本月 / 本年四条节奏，出生日期可按公历或农历录入，另有农历生日、退休倒计时、页头改头像昵称与一开就转暖色的「紧迫感模式」；整页一屏放得下，只读本地设置、不联网'],
  ]],
  ['效率入口', [
    ['全局热键', '主面板 H · 速记 D · 剪贴板 V · 待办 T · 截图 Shift+S · 录制 R · SSH S（均可改）；仅 SSH 终端小窗保持常驻，其余小窗点击外部自动收起'],
    ['剪贴板小窗', 'SWR 秒开与紧凑横向图文卡片，支持 Alt+1~9 极速粘贴、点击缩略图放大预览、悬停快捷置顶/存收件箱；主历史页支持 API Key / JWT / 私钥等敏感凭据自动脱敏与一键清理，以及可复用 {{var}} 变量模板库；多选支持按顺序合并粘贴、存笔记/收件箱，选中 2 条文本或 2 张图一键直达内容对比'],
    ['统一收件箱', '收集截图识字、剪贴板、速记以及抓包/监控/终端/热榜/自动化/局域网/手机传文件等来源捕获内容，详情支持多格式智能排版阅读（自动识别并美化 Markdown 富文本、JSON 语法着色与美化复制、报错日志行级着色、CSV/TSV 表格、KV 键值表、代码高亮与可点击链接，可一键切换原文或指定视图），内置零延迟本地规则智能分流推荐（报错堆栈/URL/待办/倒数关键词一键转排障笔记/问 AI/加站点监控/转待办）以及单条与批量 AI 预审归类摘要，可单条或批量合并为笔记、转待办、转日报/倒数日、归档或删除'],
    ['工具箱聚合台', '双栏分组导航、星标置顶收藏、最近使用、卡片/紧凑切换，按 / 快速搜索并实时显示实际全局热键与 FFmpeg/mitmproxy/OCR/本地模型依赖就绪状态'],
    ['后台任务中心', '查看图片、音频、视频和 PDF 的处理进度，重试任务、下载结果、一键「下一步」发往图片/音频/视频/PDF/对比/收件箱流水线或清理历史记录'],
    ['启动器 / 命令面板', 'uTools 式聚合启动器（Ctrl+Alt+D，内置即时计算/时间戳/色值预览、> / t / i 快捷前缀、收件箱/SSH/本机文件索引与密码库已解锁秒复制密码及 2FA 动态码、剪贴板识别预览与多目标速记）、顶栏统一搜索与增强命令面板（Ctrl+K，覆盖自动化任务与本机索引文件）、Ctrl+/ 与 Shift+? 快捷键总览及全局热键冲突检测、侧栏实时角标与顶栏运行中任务胶囊、全局文件拖放真实带文件分流、独立小窗与主窗实时同步总线、桌面提醒卡片就地动作与通知中心专注免打扰（录屏自动静默）'],
    ['全局 AI Copilot 与历史知识问答', '右下角无框日迹 Logo 与 Ctrl+Shift+L 随时呼出：右侧常驻可调宽对话栏 + 宽屏多会话双形态（SQLite 持久化保存会话与轻量截图缩略图，自动迁移旧本地会话、纳入备份并支持 Ctrl+K 全站搜索历史问答，支持置顶/导出 Markdown 与平滑开合动效），跨页面持久不中断；支持 12 源本机知识库，每轮重新检索，仅展示正文明确标注且对应本轮资料的引用，旧会话保留检索快照（含按项目过滤、同义词扩展、PDF/Word/Excel 抽取，屏蔽 .env/密码库/SSH 凭据）与「纯对话」一键切换；内置 9 类只读实时查证工具（本机端口监听、今日/近期提交与待办统计、站点监控与证书到期、项目/笔记分组、倒数日、SSH 巡检记录、自动化任务列表与二次深搜）与 7 类「带审批确认卡片」的安全写操作（批量建待办、存笔记到指定分组、存收件箱、记日报、标记待办完成、新建倒数日、手动触发自动化任务，勾选微调并确认后才落库执行），并支持自动附带当前页正文、截图/钉图一键问 AI、Ctrl+V 粘贴截图与拖入临时文档分析（支持多模态视觉与纯文本模型本机 OCR 自动降级）、/ 斜杠指令、个人长期记忆、代码块一键复制与正文 [1] 角标悬停预览'],
    ['工作区迁移', '按 ID 合并模型连接，保留本机独有的连接和自动同步开关。服务地址或账号冲突时，保留本机凭据及对应配置。SSH 凭据还原须唯一匹配地址、端口和用户名，缺少端口的旧记录会跳过。'],
    ['存储与本地模型中心', '在「设置 → 存储与备份」进行存储空间体检与一键瘦身：汇总 vigil.db、屏幕记忆、录屏、AI 模型权重与本地备份占用并估算数据库碎片与可安全释放体积，支持一键安全瘦身（清临时缓存/清旧备份/SQLite VACUUM 压缩主库与索引库）、按需清理过期屏幕记忆与剪贴板图（均进回收站）、校验恢复滚动备份及集中管理本地 ONNX 模型'],
    ['更新日志', '首次进入页面时显示骨架屏，后续切回有缓存的页面以工具卡同款轻盈上浮动画入场；右上角历史图标随时打开：从 1.0 到当前版本的功能与修复按版本归档，发版后有新版本会亮红点提醒；支持多通道（精简/轻量/完整）自动感知与「接收测试版（Beta）更新」开关（同时比对 dev 与 master SemVer 版本平滑升级）、Gitee/GitHub 双源断点续传下载、SHA-256 校验与一键静默重启更新；「设置 → 外观与启动」支持 8 套浅/深色配色一键切换，主窗切换深浅色时从点击处圆形展开，快捷小窗实时同步'],
    ['通知渠道', '桌面提醒弹窗、钉钉 / 飞书 / 企业微信 / Discord / Slack Webhook、SMTP 邮件'],
  ]],
];

/* 关于：版本与更新中心 / 功能全景 */
export default function AboutPage({ version }) {
  const { message } = AntApp.useApp();
  const st = useUpdater();
  const [groupFilter, setGroupFilter] = useState('全部');
  const [expandedAll, setExpandedAll] = useState(false);
  const [openItems, setOpenItems] = useState(() => new Set());

  useEffect(() => {
    refreshUpdaterState();
  }, []);

  const totalFeatures = useMemo(
    () => FEATURE_GROUPS.reduce((sum, [, items]) => sum + items.length, 0),
    [],
  );
  const visibleGroups = useMemo(
    () => (groupFilter === '全部'
      ? FEATURE_GROUPS
      : FEATURE_GROUPS.filter(([g]) => g === groupFilter)),
    [groupFilter],
  );
  const toggleItem = (key) => {
    setOpenItems((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  };

  const info = st.last_check;
  const dl = st.download || {};
  const hasUpdate = !!info?.has_update;
  const isDownloading = dl.status === 'downloading';
  const isReady = dl.status === 'done' && !!dl.path;
  const isCancelled = dl.status === 'cancelled';
  const isError = dl.status === 'error';
  const defaultMode = st.config?.install_mode === 'wizard' ? 'wizard' : 'silent';
  const packLabel = PACK_MODE_LABEL[st.pack_mode] || st.pack_mode_label || '源码运行';
  const chLabel = CHANNEL_LABEL[st.channel] || st.channel || '精简版';

  const onCheck = async () => {
    const res = await checkAppUpdate({ manual: true });
    if (res?.ok && !res.has_update) {
      message.success(`当前已是 ${chLabel} 最新版本 v${res.current || version}`);
    } else if (res && !res.ok) {
      message.error(res.error || '检查更新失败');
    }
  };

  const onDownload = async () => {
    try {
      await startUpdateDownload();
    } catch (e) {
      message.error(e.message || '启动下载失败');
    }
  };

  const onCancel = async () => {
    try {
      await cancelUpdateDownload();
      message.info('已暂停下载');
    } catch (e) {
      message.error(e.message || '取消失败');
    }
  };

  const onInstall = async (mode) => {
    const useMode = mode || defaultMode;
    try {
      await installAppUpdate(useMode);
      message.loading({
        content: useMode === 'silent'
          ? '正在退出并静默安装更新，完成后将自动重启日迹…'
          : '正在退出并打开安装向导…',
        duration: 0,
      });
    } catch (e) {
      message.error(e.message || '启动安装失败');
    }
  };

  return (
    <div className="about-page page-enter">
      <PageHead
        icon={<InfoCircleOutlined />}
        title="关于"
        sub="留下每天的轨迹 · 本地优先的效率工具箱"
      />

      <div className="card about-hero-card">
        <div className="about-hero-top">
          <div className="about-ver-tags">
            <span className="about-ver-num">v{version || st.current || '…'}</span>
            <span className="about-meta-pill">{packLabel}</span>
            <span className="about-meta-pill is-primary">通道：{chLabel}</span>
            {st.config?.include_prerelease ? (
              <span className="about-meta-pill is-purple">测试版通道</span>
            ) : null}
            {info && !hasUpdate && !st.checking ? (
              <span className="about-meta-pill is-ok"><i aria-hidden="true" />已是最新</span>
            ) : null}
          </div>
          <div className="about-ver-actions">
            <Button
              size="small"
              icon={<ReloadOutlined />}
              loading={st.checking}
              onClick={onCheck}
            >
              检查更新
            </Button>
            <Button
              size="small"
              type="text"
              onClick={() => openUpdateModal({ check: false })}
            >
              更新详情
            </Button>
            <a className="about-log-link" href="#/changelog">
              更新日志 <ArrowRightOutlined />
            </a>
          </div>
        </div>

        {(hasUpdate || isDownloading || isReady || st.checkError) ? (
          <div className={`about-upd-banner${isReady ? ' is-ready' : st.checkError || isError ? ' is-err' : ''}`}>
            <div className="about-upd-top">
              <span className="about-upd-title">
                <RocketOutlined />
                {st.checkError
                  ? st.checkError
                  : isReady
                    ? `新版本 v${dl.version || info?.latest} 已下载并校验通过`
                    : isDownloading
                      ? `正在下载 v${dl.version || info?.latest}（${dl.percent || 0}%）`
                      : `发现${info?.is_prerelease ? '测试版' : '新版本'} v${info?.latest}${info?.size > 0 ? ` · ${fmtBytesShort(info.size)}` : ''}`}
              </span>
              <div className="about-upd-btns">
                {isDownloading ? (
                  <Button size="small" icon={<PauseCircleOutlined />} onClick={onCancel}>暂停</Button>
                ) : isReady ? (
                  <>
                    <Button
                      size="small"
                      type="primary"
                      icon={<RocketOutlined />}
                      loading={st.installing || dl.status === 'installing'}
                      onClick={() => onInstall(st.is_frozen ? defaultMode : 'wizard')}
                    >
                      {st.is_frozen && defaultMode === 'silent' ? '重启并更新' : '运行安装向导'}
                    </Button>
                    {st.is_frozen ? (
                      <Button size="small" onClick={() => onInstall(defaultMode === 'silent' ? 'wizard' : 'silent')}>
                        {defaultMode === 'silent' ? '安装向导' : '静默升级'}
                      </Button>
                    ) : null}
                  </>
                ) : hasUpdate && info?.url && info?.sha256 ? (
                  <>
                    <Button size="small" type="primary" icon={<CloudDownloadOutlined />} onClick={onDownload}>
                      {isCancelled && (dl.downloaded || 0) > 0 ? '继续下载' : '下载更新'}
                    </Button>
                    {!info.skipped ? (
                      <Button
                        size="small"
                        type="text"
                        onClick={async () => {
                          await skipUpdateVersion(info.latest);
                          message.success(`已跳过 v${info.latest} 提醒`);
                        }}
                      >
                        跳过此版
                      </Button>
                    ) : null}
                  </>
                ) : null}
              </div>
            </div>

            {hasUpdate && info?.notes && !st.checkError ? (
              <div className="about-upd-notes">{info.notes}</div>
            ) : null}

            {(isDownloading || isCancelled || isError) ? (
              <div>
                <Progress
                  percent={dl.percent || 0}
                  showInfo={false}
                  size="small"
                  status={isError ? 'exception' : isDownloading ? 'active' : 'normal'}
                />
                <div className="upd-progress-meta">
                  <span>
                    {dl.total > 0
                      ? `${fmtBytesShort(dl.downloaded)} / ${fmtBytesShort(dl.total)}`
                      : dl.downloaded > 0 ? fmtBytesShort(dl.downloaded) : ''}
                  </span>
                  <span>
                    {[fmtSpeed(dl.speed_bps), fmtEta(dl.eta_sec)].filter(Boolean).join(' · ')}
                  </span>
                </div>
                {isError && dl.error ? <div className="upd-progress-err">{dl.error}</div> : null}
              </div>
            ) : null}
          </div>
        ) : null}

        <div className="about-pillars">
          <div className="about-pillar">
            <CompassOutlined className="about-pillar-ico" aria-hidden="true" />
            <div>
              <div className="about-pillar-k">定位</div>
              <div className="about-pillar-v">本地优先的日报周报 + 笔记待办 + AI 创作与运维工具箱</div>
            </div>
          </div>
          <div className="about-pillar">
            <DatabaseOutlined className="about-pillar-ico" aria-hidden="true" />
            <div>
              <div className="about-pillar-k">数据存储</div>
              <div className="about-pillar-v">全部数据保存在本机（SQLite），不上传任何服务器</div>
            </div>
          </div>
          <div className="about-pillar">
            <SafetyCertificateOutlined className="about-pillar-ico" aria-hidden="true" />
            <div>
              <div className="about-pillar-k">隐私与同步</div>
              <div className="about-pillar-v">不采集任何使用数据；云同步仅经你自己的 OSS / WebDAV 存储，密钥只存本机</div>
            </div>
          </div>
        </div>
      </div>

      <section className="about-feat-wrap" aria-label="功能全景">
        <div className="about-feat-bar">
          <div className="about-feat-head">
            <span className="about-feat-title">功能全景</span>
            <span className="about-feat-count">{FEATURE_GROUPS.length} 大域 · {totalFeatures} 项能力</span>
          </div>
          <div className="about-feat-controls">
            <div className="about-filter-track" role="tablist" aria-label="按域筛选">
              {['全部', ...FEATURE_GROUPS.map(([g]) => g)].map((g) => (
                <button
                  key={g}
                  type="button"
                  role="tab"
                  aria-selected={groupFilter === g}
                  className={`about-filter-btn${groupFilter === g ? ' is-active' : ''}`}
                  onClick={() => setGroupFilter(g)}
                >
                  {g}
                </button>
              ))}
            </div>
            <button
              type="button"
              className="about-expand-btn"
              onClick={() => {
                setExpandedAll((v) => !v);
                setOpenItems(new Set());
              }}
            >
              {expandedAll ? '精简概览' : '展开全文'}
            </button>
          </div>
        </div>

        <div className="about-feat-groups">
          {visibleGroups.map(([group, items]) => (
            <div key={group} className="about-feat-section">
              <div className="about-feat-group-head">
                <span className="about-feat-group-name">{group}</span>
                <span className="about-feat-group-count">{items.length}</span>
              </div>
              <div className="card about-feat-card">
                <div className="about-feat-grid">
                  {items.map(([name, desc]) => {
                    const key = `${group}:${name}`;
                    const isLong = desc.length > 92;
                    const isOpen = expandedAll || openItems.has(key);
                    return (
                      <div
                        key={name}
                        className={`about-feat-item${isLong ? ' is-expandable' : ''}${isOpen ? ' is-open' : ''}`}
                        onClick={isLong && !expandedAll ? () => toggleItem(key) : undefined}
                      >
                        <div className="about-feat-item-head">
                          <b>{name}</b>
                          {isLong && !expandedAll && (
                            <DownOutlined className={`about-feat-chev${isOpen ? ' is-open' : ''}`} aria-hidden="true" />
                          )}
                        </div>
                        <span className={isLong && !isOpen ? 'is-clamped' : ''}>{desc}</span>
                      </div>
                    );
                  })}
                </div>
              </div>
            </div>
          ))}
        </div>
      </section>
    </div>
  );
}
