# 日迹伴侣（Daymark Companion）原生 Android 端设计方案

> 本文档为日迹（Daymark / `vigil`）原生 Android 客户端的开发设计蓝图，采用 **Kotlin + Jetpack Compose** 构建，与电脑端通过局域网 / 自定义远程地址互联，纯自用免上架安装（自签名 APK）。

---

## 1. 产品定位与设计原则

### 1.1 与现有「手机传文件（网页版）」的关系
- **双轨共存，互不取代**：
  - 电脑端现有的网页版「手机传文件」（`vigil/lan_share.py`）继续保留，适合临时借用他人手机或免装 App 扫码即用；
  - 原生 Android App（`android/`）面向**本人主力手机长期使用**，主打**一次配对永久免扫码、Android 系统分享直达、后台稳健续传、桌面小组件、以及随身调用日迹核心能力**。
- **做减法，不照搬桌面端**：
  - 专注手机端高频、碎片化、顺手的操作（分享捕获、传文件、剪贴板、拍照 OCR、待办打卡、收件箱、AI 问答、轻量遥控）；
  - **不做**桌面重交互工具（图片精修、音视频剪辑、PDF 复杂编排、SSH 分屏终端、代码对比、抓包）。

### 1.2 核心体验目标
1. **零摩擦连接**：首次扫码配对后永久记住，打开 App 自动发现电脑并秒连；电脑插有线网、手机连 Wi-Fi、电脑开 Clash TUN 均可直连。
2. **一秒捕获**：在微信、小红书、浏览器、相册等任意 App 中点系统「分享 → 日迹」，一步送到电脑。
3. **离线不丢**：出门没连上电脑时照常记待办 / 收件 / 日报，回家连回网络自动补同步。
4. **安全收敛**：默认不暴露电脑敏感凭据与任意磁盘写权限，所有高敏感扩展项均默认关闭、显式授权后才启用。

---

## 2. 整体架构与互联协议

### 2.1 系统架构

```mermaid
flowchart LR
  subgraph Phone["Android 原生端 (Kotlin + Compose)"]
    UI["Compose UI (4 Tab + Share Sheet + Widget)"]
    LocalDB["Room 离线队列 & 缓存"]
    Worker["WorkManager 后台传文件 / 同步"]
    SecStore["EncryptedSharedPreferences (设备密钥)"]
    UI --> LocalDB
    UI --> Worker
    Worker --> SecStore
  end

  subgraph Net["连接层 (自动切换)"]
    UDP["局域网 UDP 自动发现"]
    LAN["局域网直连 (避开 Clash TUN)"]
    WAN["备用远程地址 (Tailscale / Frp / HTTPS)"]
  end

  subgraph PC["电脑端日迹 (Python)"]
    Bridge["vigil/mobile_bridge.py (独立固定端口 18689)"]
    Auth["设备 Token + HMAC-SHA256 防重放鉴权"]
    Services["现有业务层 (收件箱 / 待办 / 日报 / 笔记 / OCR / Copilot / 剪贴板)"]
    DB["SQLite (vigil.db + mobile_devices 表)"]
    Bridge --> Auth --> Services --> DB
  end

  Phone --> Net --> Bridge
```

### 2.2 一次配对与鉴权协议
1. **常驻独立端口**：
   - 电脑端提供独立「手机伴侣」服务（默认固定端口 `18689`，监听 `0.0.0.0`，可在设置中调整端口或一键关闭）。
   - 复用 `vigil/lan_share.py` 的 `lan_network_info()`，自动避开 Clash TUN（`198.18.0.0/15`）、WSL/Docker/VMware 等虚拟网卡，优先播报物理局域网 IP。
2. **扫码配对流程**：
   - 电脑端点击「添加手机设备」，生成一次性配对二维码（有效期 3 分钟），包含：`{ host, port, pair_code, pc_name, fingerprint }`。
   - 手机扫码后向 `POST /mobile/v1/pair` 提交 `{ pair_code, device_name, device_model, app_version }`。
   - 电脑端校验通过后生成 `device_id` + 32 字节随机 `device_secret`：
     - 电脑端将 `device_secret` 经 `vigil/secrets.py`（Windows DPAPI）加密存入 `mobile_devices` 表；
     - 手机端将 `device_id`、`device_secret` 与电脑端点列表存入 `EncryptedSharedPreferences`。
   - 电脑端可随时查看已配对设备清单，支持**一键撤销**（删表记录后该设备所有请求立即返回 `401`）。
3. **请求签名（防重放）**：
   - 每次请求携带请求头：
     - `X-Daymark-Device: <device_id>`
     - `X-Daymark-Ts: <unix_timestamp_sec>`
     - `X-Daymark-Nonce: <16位随机串>`
     - `X-Daymark-Sign: HMAC-SHA256(device_secret, METHOD + "\n" + PATH + "\n" + TS + "\n" + NONCE + "\n" + BODY_SHA256)`
   - 电脑端校验时间戳误差（`±120s`）与短期 Nonce 缓存，防局域网抓包重放。
   - 大文件流式上传接口使用独立一次性 `upload_ticket`（先签名换短时票据，再流式上传，避免把大文件全文读进内存算 hash）。

### 2.3 自动发现与多端点切换
- **UDP 局域网发现**：电脑端在伴侣服务开启时监听 UDP `18688`；手机发送探测广播后，电脑回复 `{ pc_id, pc_name, ip, port }`，路由器更换 DHCP IP 时手机自动更新，无需重配。
- **多端点回退策略**：每台电脑支持保存多个地址：
  1. 主地址：局域网 IP（由 UDP 发现自动维护）；
  2. 备用地址：用户可选填 Tailscale IP（`100.x.x.x`）、ZeroTier 或自建 HTTPS 反向代理域名。
  - 请求时优先探测主地址（超时 800ms），不可达时自动无缝切到备用地址。

### 2.4 离线暂存队列
- 在断网或电脑关机时，手机端新建的**待办、收件箱、日报、待发送文字**会先写入本地 Room 数据库（附带 `client_id` UUID）。
- 检测到电脑恢复在线后，由 `WorkManager` 按创建顺序自动补发；电脑端按 `client_id` 做幂等去重，绝不重复写入。

### 2.5 安全边界分级

| 安全级别 | 能力范围 | 默认策略 |
| --- | --- | --- |
| **默认开放（配对即可用）** | 传文件（限定收件/共享目录）、双向剪贴板、收件箱、待办、日报/开发日志、笔记只读搜索、拍照 OCR、电脑打开链接、系统状态 | 配对后可用 |
| **受控开关（电脑端显式勾选才开放）** | 电脑锁屏/熄屏/媒体控制、远程截屏查看、自动化手动触发、授权目录只读浏览、AI Copilot 问答 | 默认关闭或逐项开关 |
| **高敏生物识别（双闸门保护）** | 密码库单条 2FA（TOTP）动态码查询 | 默认关闭；仅当「电脑端显式开启 + 电脑密码库已解锁 + 手机端指纹验证通过」同时满足时临时返回 6 位动态码，不落盘、不开放明文密码 |
| **永久禁止** | 密码库明文导出、SSH 私钥读取、系统目录/任意磁盘写入与删除、修改电脑敏感设置 | 服务端硬拦截 |

---

## 3. 完整功能清单与分期路线图

### V1｜首个可装机可用版（核心互联 + 每日高频）

| 编号 | 模块 | 功能要点 |
| --- | --- | --- |
| **M1** | **配对与连接底座** | 原生相机扫码永久配对、UDP 自动发现、多端点（局域网 + 远程备用）切换、实时延迟指示、离线暂存队列与自动补同步 |
| **M2** | **系统级「分享」菜单** | 注册 `ACTION_SEND` / `ACTION_SEND_MULTIPLE`，在微信、相册、小红书、浏览器等任意 App 点「分享 → 日迹伴侣」，弹出轻量底部卡片一键选目标：电脑收件目录 / 统一收件箱 / 电脑剪贴板 / 新建待办 / 记日报 |
| **M3** | **双向高速文件传输** | **发给电脑**：多选文件/相册原图/大视频流式上传，带前台服务与通知栏实时进度/速率、取消与重试；<br>**从电脑收**：查看电脑共享清单，一键下载到 `Download/Daymark`（支持 HTTP `Range` 断点续传）并调用系统打开 |
| **M4** | **双向剪贴板 & 开链接** | 拉取电脑最近剪贴板一键复制；一键推送手机剪贴板给电脑；「推链接给电脑」直接调用电脑默认浏览器打开 |
| **M5** | **拍照直连电脑 OCR / 翻译** | 手机拍照或选图 → 传给电脑本地 RapidOCR 离线识别（可选触发翻译与排版）→ 识别文字回显手机可复制，同时一键写入电脑剪贴板 / 存笔记 / 存收件箱 |
| **M6** | **手机新截图自动同步（可开关）** | 监听系统相册 `Screenshots` 目录新增图片（需用户显式开启），局域网在线时自动静默推一张到电脑剪贴板 / 收件箱，适合写文档贴手机图 |
| **M7** | **无线扫码枪** | 手机扫描二维码或条形码，结果直达电脑剪贴板或直接在电脑浏览器打开 |
| **M8** | **今日待办 & 收件箱 & 日报速记** | 查看今日/逾期/即将到来待办并左滑打卡、支持 `#标签` / `!高` 快捷新建；查看与处理电脑统一收件箱（转待办/归档/删除）；随时补记一条今日日报 |
| **M9** | **电脑轻量遥控** | 电脑端开关授权后支持：一键锁屏、熄屏、音量加减/静音、播放/暂停/切歌（媒体键） |

### V2｜随身日迹工作台（效率深化）

| 编号 | 模块 | 功能要点 |
| --- | --- | --- |
| **M10** | **笔记与开发日志查阅** | 浏览与全文搜索电脑端 Markdown 笔记、历史日报与开发日志（原生渲染标题/列表/代码块/图片），支持收藏离线缓存 |
| **M11** | **桌面小组件 & 下拉快捷磁贴** | **Glance 桌面小组件**：今日待办打卡卡 + 倒数日卡；<br>**Quick Settings Tile**：下拉通知栏一键「发剪贴板到电脑」或「拍图 OCR」 |
| **M12** | **随身 AI 知识库问答** | 复用电脑端全局 AI Copilot 与 12 源本地知识库（笔记/开发日志/收件箱/Git 提交/SSH 巡检），手机端零配置 API Key，支持流式输出与引用查看 |
| **M13** | **文件直通电脑工具流水线** | 上传图片/PDF/音视频时附带「下一步动作」，自动入队电脑图片工作台 / PDF 工具 / 收件箱 |
| **M14** | **语音速记 + AI 分流** | 按住语音输入（Android 语音识别或录音上传），可选交由电脑端规则/AI 自动分流成待办、收件箱或日报 |
| **M15** | **状态看板与实时告警通知** | 手机查看电脑 CPU/内存/磁盘、后台媒体任务（图片/视频/PDF）进度与站点监控状态；任务完成、待办到期或站点故障时推送到手机系统通知栏 |

### V3｜运维与进阶扩展（按需选装）

| 编号 | 模块 | 功能要点 |
| --- | --- | --- |
| **M16** | **远程看一眼电脑画面** | 电脑端授权后，手机点一下回传当前桌面低清缩略图（确认编译/导出/下载是否跑完） |
| **M17** | **局域网远程开机（WOL）** | 向电脑有线网卡 MAC 地址发送 Wake-on-LAN 魔术包，实现局域网一键唤醒 |
| **M18** | **自动化任务遥控** | 查看常用自动化任务列表、手机一键手动触发并查看最近执行结果 |
| **M19** | **授权目录只读浏览** | 只读浏览电脑端显式加入白名单的文件夹（如桌面/下载）并按需拉取单文件 |
| **M20** | **指纹查 2FA 动态码** | 双闸门保护下临时查看单条 6 位 TOTP 验证码，不存本地、不暴露密码明文 |

---

## 4. App 信息架构与 UI 规范

### 4.1 页面结构
- **主壳（底部 4 Tab，Material 3 NavigationBar）**：
  1. **互传（首页）**：顶栏电脑连接状态胶囊（在线/延迟/切换设备）+ 4 个大热区快捷按钮（传文件 / 拍图 OCR / 发剪贴板 / 扫条码）+ 活跃传输队列 + 电脑共享文件与最近剪贴板。
  2. **待办**：顶部筛选（今日 / 逾期 / 即将到来 / 已完成）+ 左滑打卡列表 + 右下角快捷新增 FAB。
  3. **记录**：顶部分段切换（收件箱 / 日报 / 日志与笔记）+ 搜索栏 + 快捷速记入口。
  4. **更多**：遥控面板（锁屏/媒体/打开链接/WOL）、电脑状态与后台任务、截图自动同步开关、离线队列、已配对电脑与网络设置。
- **独立系统分享窗口（`ShareReceiverActivity`）**：
  - 透明背景 + `ModalBottomSheet`，不打断当前 App 上下文；
  - 顶部预览即将发送的内容（文字摘要或图片缩略图/文件数），下方 5 个一键目标按钮，点完自动提交并关闭。

### 4.2 视觉与交互规范
- **风格定位**：Operate 工具模式——克制、清晰、高扫描效率，对齐日迹桌面端设计语言。
- **配色与主题**：支持跟随系统浅/深色 + 动态取色关闭时使用日迹品牌蓝 `#2563EB`（深色 `#3B82F6`）、中性浅灰表面 `#F4F5F8` / `#121316`、语义绿/橙/红状态色。
- **图标与排版**：全量采用 Material Symbols / 统一线宽 Vector Drawable（不使用 Emoji 充当图标）；文件大小、速度、倒计时与延迟使用 `tabular-nums` 等宽数字。
- **动效节制**：状态切换与弹窗过渡控制在 `150–240ms` ease-out，点击带轻微触觉反馈（`HapticFeedback`），遵循系统「移除动画」无障碍设置。

---

## 5. 电脑端新增模块与接口契约

### 5.1 电脑端代码落点（遵循 `AGENTS.md` 分层）

| 文件 | 职责 |
| --- | --- |
| `vigil/storage/schema.py` | 新增 `mobile_devices` 表（`id, device_id, name, model, secret_enc, permissions_json, last_ip, last_seen_at, created_at`） |
| `vigil/storage/mobile.py` | `mobile_devices` CRUD（密钥统一走 `vigil/secrets.py` DPAPI 加密，对外视图绝不返回明文） |
| `vigil/mobile_bridge.py` | 独立 HTTP 服务（固定端口 `18689`，复用 `_QuietLanServer`）、UDP 发现广播应答器（`18688`）、配对码管理、HMAC-SHA256 鉴权、分流调用各领域模块 |
| `vigil/api/mobile.py` + `vigil/api/__init__.py` | 电脑前端管理接口（启停伴侣服务、生成配对二维码、已配对设备列表、权限开关配置、撤销设备） |
| `frontend/src/pages/MSharePage.jsx` | 保留现有免装网页模式，新增「**App 永久配对**」页签/入口（设备管理、权限开关、配对二维码） |

### 5.2 手机端通信接口（`/mobile/v1/*`）

| 分组 | 接口 | 说明 |
| --- | --- | --- |
| **配对与健康** | `GET /mobile/v1/ping` | 返回电脑名、版本、延迟测试（无敏感信息） |
| | `POST /mobile/v1/pair` | 配对码换取长期 `device_id` + `device_secret` |
| | `GET /mobile/v1/status` | 当前设备权限、电脑在线状态、待办/收件未读计数、共享文件数 |
| **文件互传** | `POST /mobile/v1/files/upload-ticket` | 换取一次性流式上传票据（支持附带 `next_action`） |
| | `POST /mobile/v1/files/upload` | 流式 multipart 上传（磁盘预检、中断清理、防覆盖去重） |
| | `GET /mobile/v1/files/shared` | 电脑端共享清单 |
| | `GET /mobile/v1/files/download/<idx>` | 流式下载，支持 `Accept-Ranges` / `206` 断点续传 |
| **剪贴板与快发** | `GET /mobile/v1/clipboard` | 拉取电脑最近安全剪贴板（过滤敏感凭据） |
| | `POST /mobile/v1/clipboard` | 写入电脑剪贴板 |
| | `POST /mobile/v1/open-url` | 在电脑默认浏览器打开指定 `http/https` 链接 |
| **拍照 OCR** | `POST /mobile/v1/ocr` | 上传单张图片 → 电脑本地 RapidOCR 识别（可选翻译 / 自动写入剪贴板或笔记） |
| **待办与记录** | `GET /mobile/v1/todos` · `POST /mobile/v1/todos` · `POST /mobile/v1/todos/<id>/toggle` | 今日/逾期/即将到来待办查询、快捷新建（支持 `client_id` 幂等）、打卡 |
| | `GET /mobile/v1/inbox` · `POST /mobile/v1/inbox` · `POST /mobile/v1/inbox/<id>/action` | 统一收件箱读写与转待办/归档/删除 |
| | `POST /mobile/v1/daily` · `GET /mobile/v1/devlog` | 日报速记与开发日志查看 |
| | `GET /mobile/v1/notes` · `GET /mobile/v1/notes/<uid>` | V2：笔记搜索与只读正文 |
| **遥控与扩展** | `POST /mobile/v1/remote` | 受控遥控动作（`lock` / `screen_off` / `media_play_pause` / `media_next` / `media_prev` / `vol_up` / `vol_down` / `vol_mute`） |
| | `POST /mobile/v1/ai/chat` | V2：复用电脑 Copilot 知识库问答（SSE 流式） |
| | `GET /mobile/v1/events` | V2：SSE 长连接推送站点告警、待办提醒、后台任务完成事件 |

---

## 6. Android 工程目录结构（`android/`）

```text
android/
├── settings.gradle.kts
├── build.gradle.kts
├── gradle.properties
└── app/
    ├── build.gradle.kts                    # Kotlin 2.x + Compose BOM + Material 3 + Room + OkHttp
    └── src/main/
        ├── AndroidManifest.xml             # 主 Activity + ShareReceiverActivity + 前台传输服务 + 权限声明
        └── java/com/daymark/companion/
            ├── DaymarkApp.kt               # Application 初始化（DI / 通知渠道 / WorkManager）
            ├── MainActivity.kt             # 主界面（4 Tab 导航）
            ├── ShareReceiverActivity.kt    # 系统「分享」底部卡片 Activity
            ├── core/
            │   ├── crypto/Signer.kt        # HMAC-SHA256 签名与 Nonce
            │   ├── store/DeviceStore.kt    # EncryptedSharedPreferences 持久化已配对电脑
            │   ├── net/ApiClient.kt        # OkHttp 客户端 + 多端点故障自动切换
            │   ├── net/LanDiscovery.kt     # UDP 局域网自动发现
            │   ├── db/OfflineQueueDb.kt    # Room 离线队列与缓存
            │   └── sync/SyncWorker.kt      # WorkManager 断网重连自动补传
            ├── service/
            │   ├── TransferService.kt      # 前台服务：大文件上传/下载通知栏进度与取消
            │   └── ScreenshotObserver.kt   # ContentObserver：新截图自动同步（可选开关）
            ├── ui/
            │   ├── theme/Theme.kt          # 日迹配色令牌 + 浅/深色自适应
            │   ├── transfer/               # 互传首页（文件队列 / 剪贴板 / OCR / 扫码枪）
            │   ├── todo/                   # 今日待办页
            │   ├── records/                # 收件箱 / 日报 / 日志与笔记页
            │   ├── remote/                 # 电脑遥控与设置页
            │   └── pair/                   # 原生相机扫码配对页
            └── widget/                     # V2：Glance 桌面小组件 + Quick Settings Tile
```

---

## 7. 构建、签名与安装方案（免上架自用）

### 7.1 两种编译方式（可同时具备）
1. **本机轻量命令行构建（不装 Android Studio）**：
   - 安装 **OpenJDK 17**（Eclipse Temurin / Microsoft Build of OpenJDK）+ **Android Command-Line Tools**（仅拉取 `platform-tools`、`platforms;android-35`、`build-tools;35.0.0`，总占用约 350MB）。
   - 在 `android/` 目录执行 `.\gradlew.bat assembleRelease` 直接产出已签名的 `daymark-companion-release.apk`。
2. **GitHub Actions 云端自动构建（可选）**：
   - 新增 `.github/workflows/android-apk.yml`，当 `android/` 有变更或手动触发时自动编出 APK 上传为 Workflow Artifact / Release 附件。

### 7.2 固定私有签名（保证后续覆盖升级不丢数据）
- 首次构建前用 `keytool` 生成一把专属 `daymark-release.jks`，**存放在本机数据目录或仓库外（绝不提交到 Git）**，通过 `android/signing.properties`（加入 `.gitignore`）读取签名参数。
- 以后每次迭代更新 APK，直接用电脑端「手机传文件」传给手机点覆盖安装，已配对电脑、离线缓存和所有设置均完整保留。

---

## 8. 开发里程碑与验收标准

| 阶段 | 目标 | 核心交付 | 验收标准 |
| --- | --- | --- | --- |
| **Phase 1：后端伴侣底座** | 电脑端具备永久配对与移动端 API | `mobile_devices` 表、`vigil/mobile_bridge.py`、`vigil/api/mobile.py`、单元测试、电脑端「App 配对」管理面板 | 单元测试全绿；HMAC 鉴权与防重放、撤销设备、Clash TUN 下 UDP 发现、文件流式上传/Range 下载均实测通过 |
| **Phase 2：Android V1 骨架 + 配对 + 互传** | 产出首个可装机实测 APK | `android/` 工程、扫码永久配对、UDP 自动发现、系统「分享 → 日迹」、双向文件/剪贴板、拍照 OCR、无线扫码枪 | 在真机安装 APK；开着 Clash TUN 扫码一次成功，重启后自动秒连；微信分享图片/文字直达电脑；大文件后台传完不中断 |
| **Phase 3：Android V1 待办 + 收件箱 + 遥控 + 截图同步** | 覆盖每日高频效率闭环 | 今日待办打卡/新建、收件箱处理、日报速记、离线暂存补同步、新截图自动同步、锁屏/媒体遥控 | 断网记待办重连后自动同步无重复；手机截屏自动同步电脑；锁屏与媒体键响应及时 |
| **Phase 4：Android V2 工作台** | 随身完整日迹伴侣 | 笔记/开发日志搜索、Glance 桌面小组件、下拉快捷磁贴、随身 AI Copilot 问答、监控与后台任务告警通知 | 小组件正常打卡刷新；AI 问答流式输出并带本地知识库引用；站点故障弹手机通知 |

---

## 9. 开工前待确认

文档已就绪，开始写代码前只需你确认最后 2 点：
1. **构建方式**：先在本地装轻量 **JDK 17 + Android Command-Line Tools** 直接本地编出 APK，还是先配 **GitHub Actions**（或两个一起配）？
2. **启动范围**：按上面的 **Phase 1 → Phase 2 → Phase 3**（先交付完整 V1 安装包给你真机体验，再做 V2）推进，是否符合你的节奏？
