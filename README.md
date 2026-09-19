# Vigil · 哨兵 — 本地服务监控面板

一个自托管的服务监控面板（自托管 Uptime Kuma 的精简版）：把你在乎的服务、网站、端口监控起来，挂了弹 Windows 通知、发 Webhook，恢复后自动告诉你。

后端 **纯 Python 标准库零依赖**，前端 **React 18 + Ant Design 5**（Vite 构建，浅色主题，产物已预构建在 `vigil/static/`）。

```
python vigil.py        # 后端零依赖，直接运行
```

![仪表盘](docs/screenshot-dashboard.png)

## 为什么是 Vigil

- **后端零依赖**：只用 Python 3.10+ 标准库（SQLite / http.server / asyncio 线程池），没有 pip install。
- **前端现代栈**：React 18 + Ant Design 5 + Vite。仓库已包含构建产物，**不装 Node 也能直接跑**；要改前端再 `npm install && npm run build`。
- **数据全在本地**：SQLite 单文件存储（`data/vigil.db`），不经过任何第三方。
- **告警闭环**：连续失败 N 次才判故障（防抖）→ 记录故障事件 → Windows Toast / 钉钉 / 飞书 / 企业微信 / Discord / Slack / 邮件 → 恢复时再发一条带故障时长的通知。
- **界面简约、信息明了**：antd 表格一屏看清所有监控的状态/延迟/在线率/趋势，详情走侧滑抽屉。

## 功能一览

| 能力 | 说明 |
| --- | --- |
| HTTP(S) 检查 | 方法 / 请求头 / 请求体、期望状态码（如 `200-299,301`）、响应关键词（可反转）、跟随重定向、忽略自签证书、**TLS 证书剩余天数** |
| TCP 检查 | `主机:端口` 连通性 |
| Ping 检查 | 调用系统 ping（尽力而为） |
| 状态机 | `正常 / 缓慢（超过降级阈值）/ 故障 / 已暂停`，连续失败 N 次才判故障 |
| 通知 | Windows Toast、Webhook（钉钉/飞书/企业微信/Discord/Slack/通用 JSON）、SMTP 邮件，可按监控开关 |
| 界面 | 「日报助手」浅色设计：首页工作台（问候横幅、随手记、周边自动生成、Git 记录、网站监听、今日概览）、日报/Git/监听独立页面、详情抽屉（延迟曲线、心跳色带、故障历史） |
| 状态徽章 | `/badge/<id>.svg`、`/badge.svg`（总体），可直接嵌进 README |
| 桌面模式 | 原生窗口 + 托盘常驻（关窗不退出），全局热键速记 |
| 日报/周报 | 全局热键速记、本地 git 仓库提交自动收集、模板汇总 + 可选 LLM 润色、定时生成 + 邮件发送 |
| 数据保留 | 心跳历史自动清理（默认 30 天，可配），故障事件永久保留 |
| 安全 | 默认只监听 127.0.0.1；可在设置里开启访问密码（PBKDF2 + Cookie 会话） |

## 快速开始

```bash
python vigil.py                  # 打开 http://127.0.0.1:8686
python vigil.py --port 9000      # 换端口
python vigil.py --host 0.0.0.0   # 对局域网开放（建议先在设置里开启访问密码）
python vigil.py --data-dir D:/vigil-data
python vigil.py --desktop      # 桌面模式：原生窗口 + 托盘常驻 + 全局热键
```

桌面模式依赖（可选）：`pip install -r requirements-desktop.txt`；打包单文件 exe：`build_desktop.bat`。

首次进入是空面板：点 **「帮我加几个示例」** 一键体验（会添加 Vigil 自身的 TCP 检查、百度首页，以及一个**故意指向空端口的监控**，等它连续失败两次即可看到完整的故障告警效果——包括桌面 Toast 弹窗）。

![详情抽屉](docs/screenshot-detail.png)

## 前端开发（可选）

只有要改界面时才需要 Node.js ≥ 18：

```bash
cd frontend
npm install        # 安装依赖（React / antd / Vite）
npm run dev        # 开发模式：http://localhost:5173，已代理 /api 到 8686
npm run build      # 构建产物输出到 vigil/static/，python vigil.py 直接生效
```

## 典型用法

- **盯着你的开发依赖**：数据库、Redis、消息队列、内网网关……挂了立刻知道，而不是等报错堆栈。
- **盯线上接口**：加关键词检查（比如必须包含 `"code":0`），接口返回 200 但内容异常也能抓到。
- **盯证书**：HTTPS 监控自动解析证书剩余天数，详情页直接显示，快过期一目了然。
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
GET    /api/overview                     # 仪表盘聚合数据
GET    /api/monitors                     # 监控列表
POST   /api/monitors                     # 创建（JSON：name/type/target/config）
PUT    /api/monitors/{id}                # 更新
DELETE /api/monitors/{id}                # 删除（连同历史）
POST   /api/monitors/{id}/pause|resume|check
GET    /api/monitors/{id}/heartbeats?range=1h|24h|7d
GET    /api/monitors/{id}/beats?limit=100
GET    /api/incidents?monitor_id=&limit=
POST   /api/test                         # 只测一次，不落库（表单"测试"按钮）
GET/POST /api/settings                   # 通知渠道 / 保留天数 / 访问密码
POST   /api/notify/test                  # 向所有已启用渠道发测试通知
```

示例：

```bash
curl -X POST http://127.0.0.1:8686/api/monitors \
  -H "Content-Type: application/json" \
  -d '{"name":"生产网关","type":"http","target":"https://gw.example.com/health",
       "config":{"interval":30,"expected":"200-299","keyword":"\"code\":0","retries":3}}'
```

## 项目结构

```
vigil.py                # 入口 CLI（后端零依赖）
vigil/
├── storage.py          # SQLite 持久层（监控/心跳/事件/设置，WAL）
├── checker.py          # HTTP / TCP / Ping 检查器（超时强制、重定向、证书解析）
├── scheduler.py        # 调度循环 + 线程池 + 防抖状态机 + 事件与通知触发
├── notify.py           # Windows Toast(PowerShell) / Webhook / SMTP
├── api.py              # REST 路由与参数校验
├── app.py              # HTTP 服务：静态资源 / 会话 / 状态页 / 徽章
└── static/             # 前端构建产物（React + antd，已预构建，无需 Node）
frontend/               # 前端源码（Vite + React 18 + Ant Design 5）
├── src/
│   ├── App.jsx         # 根组件：顶栏 / 登录门 / 轮询 / hash 路由
│   ├── Dashboard.jsx   # 仪表盘：KPI 概览 + 监控表格 + 事件时间线
│   ├── MonitorDrawer.jsx   # 详情抽屉：统计 / 延迟曲线 / 心跳带 / 故障历史
│   ├── MonitorFormModal.jsx # 添加/编辑监控（带连通性测试）
│   ├── SettingsModal.jsx   # 通知渠道 / 数据保留 / 访问密码
│   └── charts.js       # 手写 SVG 图表（平滑曲线 / 渐变面积 / 心跳色带）
└── vite.config.js      # 构建输出到 ../vigil/static，dev 代理 /api
tests/                  # 47 个单元/集成测试（python -m unittest discover -s tests）
data/                   # 运行时生成：vigil.db
```

## 设计说明（给会读源码的你）

- **防抖状态机**：失败先攒计数（心跳仍如实记录每次失败），达到阈值才切 `down` 并开故障事件；任意一次成功立即恢复并关闭事件。服务重启后如果还有未关闭的故障事件，监控直接以 `down` 态恢复，保证"恢复通知"不丢。
- **检查并发**：单个调度线程只负责按 `next_run` 到期投递，检查在 12 线程池里执行；`inflight` 集合防止慢目标堆叠。
- **图表降采样**：7 天原始心跳可能上万点，接口按 300 桶聚合（延迟取均值、状态取最坏）；图表为手写 SVG（平滑贝塞尔 + 渐变面积），不引图表库。
- **通知隔离**：通知失败永不影响监控主流程，逐渠道返回结果（设置里的"发送测试通知"能直接看每个渠道的成败）。

## 已知边界

- Ping 依赖系统 `ping` 命令解析输出，属于尽力而为；精确探测请用 TCP 类型。
- 访问密码的会话存在内存里，重启服务后需重新登录。
- 邮箱授权码明文存本地 SQLite（本工具定位是单机自用，请勿把 data 目录提交进仓库）。

---

MIT License.
