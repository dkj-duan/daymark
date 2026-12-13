# AGENTS.md — 日迹 Daymark / vigil 开发约定

给后续迭代者（人和 Agent）看的「新代码放哪、怎么写、怎么加」速查。架构总览见 `README.md`，
分层/目录/关键数据流/扩展落点表见 [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md)（技术文档），
各子系统的实现细节见 [`docs/SUBSYSTEMS.md`](docs/SUBSYSTEMS.md)（子系统技术详解）。

**动手写代码前先读「开发规则」一节**——那是代码质量 / 设计模式 / 架构演进的硬要求；本节其余部分是各域的落点与形状细节。

## 项目定位（改代码前先对齐）

- **本地优先、单人 Windows 工具**：主路径尽量少依赖（好装、好排查），但**不再禁止第三方库**——引入前说清用途，并保证「缺这个包时主路径照样能跑」（可选能力一律 try-import + 降级，见后端约定）。
- 数据在本地 SQLite 单文件；云端只做多设备同步，不是多租户服务。
- 对外名「日迹 Daymark」，包名/数据目录仍是 `vigil`。

## 分层与新代码落点

```
入口 vigil.py / desktop.py
  → vigil/app.py          HTTP 分发（静态/流式/JSON + 跨站/密码）
  → vigil/api/            路由门面（__init__.py）+ 各域 handler（api/*.py Mixin）
  → 领域模块              reports / notes / sync / checker / scheduler / …
  → vigil/tools/          重依赖工具（图片/视频/音频/OCR/PDF/二维码/AI 引擎）
  → vigil/desktop/        桌面壳（__init__.py 即原 desktop.py）
  → vigil/storage/        SQLite + 文件（__init__.py 即原 storage.py 门面）
  → vigil/paths.py        资源路径唯一真源（仓库根 / 打包根 / 模型目录）
```

**目录约定（2026-10 整理）**：域实现收进同名子包，**门面模块名保持不变**——`vigil.api` / `vigil.desktop` / `vigil.storage` 都仍是合法导入路径（`from vigil.storage import Storage` 全部照旧）。跨域引用一律绝对导入或 `..`，同包内用 `.`。新增域模块时**别把可选依赖的 import 提到模块顶层**（缺包即降级是硬约束）。

| 要加什么      | 放哪                                                                                            |
| --------- | --------------------------------------------------------------------------------------------- |
| 新 REST 接口 | 对应域 `vigil/api/<域>.py` 的 Mixin 方法 + 在 `vigil/api/__init__.py` 的 `routes` 加一行正则                |
| 新定时任务     | `scheduler.py` 的 `_loop` 周期表（写清间隔与防重）                                                         |
| 新业务表      | `vigil/storage/schema.py` 的 SCHEMA + 对应 `vigil/storage/<域>.py`；全文检索补 FTS 触发器                  |
| 新设置项      | **先改 `settings_contract.py`**（见下节），再接到 `vigil/api/settings.py` 与前端面板                          |
| 新前端页面     | `frontend/src/pages/` + `frontend/src/lib/routes.js` 注册 + `App.jsx` lazy/渲染分支                 |
| 新设置面板     | `frontend/src/pages/settings/panels/` + `settingsMeta.js` 分组                                  |
| 新通用组件     | `frontend/src/components/`；域内逻辑放 `frontend/src/features/<域>/`；设计令牌在 `frontend/src/styles/`    |
| 新热键小窗     | 参照 `frontend/src/entries/quick.jsx` / `vigil/desktop/feature_windows.py` 的隐藏复用模式              |
| 图片/视频工具   | 业务在 `vigil/tools/image_tools.py` / `video_tools.py`，HTTP 在 `vigil/api/images.py` / `video.py` |

**别放错：**

- `vigil/api/settings.py` 只管设置读写、头像、通知测试——图片处理在 `vigil/api/images.py`。
- `App.jsx` 只做壳（会话/路由/守卫/页面装配）；侧栏 `components/SideNav.jsx`、顶栏 `components/TopBar.jsx`、路由表 `lib/routes.js` 已拆出，别再塞回去。
- 同步游标/设备信息在 `sync_state` 表，**不要**放进 `settings`（`set_setting` 是整值覆盖，会互相踩）。
- **别改门面模块名**：`vigil.api` / `vigil.desktop` / `vigil.storage` 必须继续可导入——测试与 `mock.patch("…")` 的字符串目标大量依赖它；把域实现挪进子包时，门面要留在原位（或做成包的 `__init__.py`）。

## 开发规则（代码质量 / 设计模式 / 架构演进）

> 这一节管「**怎么写**」；新代码放哪见上节，各域的具体形状见下节。
>   
> 规则对**新代码与正在改动的代码**生效；存量不达标不是你的错，但**别在旁边继续堆**。

### 三条底线

1. **先读再写**：动手前读 `README.md` 架构章 + 本文件对应节 + 相邻实现。新概念先全仓 `grep` 一遍——**同一件事只允许一种实现**（`_resolve_chapter` 都是这种"唯一实现"，别再写第二个）。
2. **改动必须可验证**：有相关测试就跑（见「测试」节）；**没有就先补特征测试**（固定输入 → 快照输出）再动逻辑。"我跑了一遍看着没问题"不算验证。
3. **一次一件事**：重构与功能改动分开提交；**文件搬家/改名与逻辑修改分开**。混在一起，出问题就无法回滚。

### 代码质量硬指标（可检查，不是口号）

| 项     | 目标   | 超了怎么办                                                             |
| ----- | ---- | ----------------------------------------------------------------- |
| 单函数行数 | ~60  | 按「取数 → 计算 → 落库」拆三段                                                |
| 单文件行数 | ~800 | 按域拆子包/兄弟模块，**保留门面转发层**（方法见 `docs/REFACTOR_LOG_2026-10-14.md` 第四节） |
| 缩进层级  | ≤4   | 用早返回（early return）压平，别用嵌套 `if` 堆塔                                 |
| 函数参数  | ~6   | 收成一个 dict / 上下文对象（`cfg`、`ctx` 这种）                                 |

- **禁止裸 `except`**：`except Exception` 必须跟具体处理（降级 / 重试 / 转换）**并写日志**，不许 `pass` 吞掉。存量 **348 处 `except Exception:`（其中 77 处紧跟 `pass`）**是历史债，**新代码不许再加**。
- **禁止静默失败**：降级、跳过、解析失败都要留痕——写日志，或经回执/接口告诉用户（参照下文的「收尾降级不许静默」「前端轮询失败不许静默」）。**用户看不见的失败 = 迟早变成"玄学 bug"。**
- **默认值单源**：不许在调用点写死魔法默认值，一律 `settings_contract.DEFAULTS` + `storage.get_setting(domain)` 回落（见「设置契约」）。
- **命名**：模块名 = 域；函数名 = 动词短语；布尔用 `is_` / `has_` / `should_`；内部用 `_` 前缀。**别用 `data` / `info` / `tmp` 这类无信息词**。
- **注释写"为什么"**：代码说"是什么"，注释说"为什么这么写"。反直觉的取舍、踩过的坑、外部约束（厂商行为 / Win32 限制 / 浏览器怪癖）必须写清——本文件里那些「真实反馈」「踩过一次」就是范例。
- **新模块头写 docstring**：职责 + 依赖方向 + 可选依赖（缺包时的降级点）。

### 存量债务盘点与「只减不增」口径（2026-10-19）

基线数字（复查命令见本节末）：后端 **63,512 行 / 2,850 个函数**、**22 个文件 >800 行**、
**45 个函数 >100 行**（最大 `tools/ocr_tools.py::_snip_overlay` **1263 行**）、
**348 处 `except Exception` 其中 77 处紧跟 `pass`**。

存量不还债，但**不许再添**：新文件超 800 行、新函数超 100 行、新写的吞异常 `pass`，
review 时直接打回——这几个数字只允许往下走。碰到下面这些已知坑，按对应口径处理：

| 已知问题 | 现状 | 动它时的口径 |
| --- | --- | --- |
| **后台任务状态** | 音频、视频、PDF 共用 `media_tasks.MediaTaskRunner` 与 SQLite 状态；图片、临时传输和笔记导出共用 `api/jobs.py` | 媒体任务通过统一队列提交，保留历史、排队取消和重试链。临时任务从终态开始计算保留期；新入口复用现有队列或注册表。 |
| **同名不同义的工具函数** | `_clamp_int` 三套口径（`api/common` 走 `_clamp`、`settings_contract` 收 `"3.7"`、`tools/perler` 只收 `int`）；`_clip` 的 `limit=0` 含义各不同。合计约 140 个调用点 | **不许为了「去重」直接合并**——会悄悄改边界行为（`"3.7"`、`None`、`0`）。要合就先写特征测试把边界钉死，再逐个换调用点；新代码按层取用：API 层 `api/common._clamp_int`、设置层 `settings_contract._clamp_int`，别跨层 import |
| **巨型 Tk 闭包** | `SnipTool._snip_overlay` 1263 行，十几个嵌套函数共享同一批局部状态（canvas / 选区 / 标注 / 悬浮窗 photo 引用）；`tests/test_ocr_tools.py` 有 5 条用例**读源码文本**断言（`inspect.getsource` + `src.index("def layout_toolbar")`） | **不做整体重构**。只允许「抽纯函数」：工具条布局计算、命中判定、文本断句这类不碰 Tk 的数学先搬出去（可单测）；Tk 管线与闭包状态不动——它没有无头测试，改完只能手点，而截图是高频功能。动了内部结构必须同步那 5 条源码契约 |
| **源码文本断言** | 除截图外，`test_net_proxy.InstallTest.test_entrypoints_call_install`、`test_paths` 的「包内不许数层数」、`test_auto_engine.ChildConsoleGuardTest` 也是这种写法 | 这是**故意**的：安全 / 性能 / 架构契约没法跑行为断言时才读源码。新增此类用例必须在 docstring 写清「为什么不能跑行为断言」+ 锁的是哪几个关键字；能跑行为就别读源码。移动被断言函数时，记得一起改这些用例，否则是「代码对、测试红」 |

提交前自查（这几条都是机器可查的，别靠肉眼）：

```bash
# 超过 800 行的文件（新增的不许出现，存量只许变少）
find vigil -name "*.py" -not -path "*/__pycache__/*" | xargs wc -l | awk '$1>800 && $2!="total"'
# 吞异常的 pass（新代码不许再加）
grep -rn -A1 "except Exception:" --include=*.py vigil/ | grep -c "pass$"
# 子进程是否都戴了 CREATE_NO_WINDOW（AST 守卫，已自动化）
python -m unittest tests.test_auto_engine.ChildConsoleGuardTest
```

### 设计模式：沿用现有的，不要另起一套

**判据：引入新抽象之前，先问「现有的哪个模式装得下它」。** 本项目已成型的模式：

| 模式                                 | 项目里的落点                                                                                 | 新增时怎么做                                           |
| ---------------------------------- | -------------------------------------------------------------------------------------- | ------------------------------------------------ |
| **门面 Facade**                      | `vigil.api` / `vigil.desktop` / `vigil.storage` 的 `__init__.py`       | 子包内部随便重组，**门面导出名不动**                             |
| **Mixin 组合**                       | `vigil/api/*.py`、`vigil/storage/*.py` 每域一个 Mixin                                       | 新域 = 加一个 Mixin + `api/__init__.py` 的 `routes` 一行 |
| **注册表 Registry**                   | `_THINK_SPECS`、`_JSON_MODE_PROVIDERS`、`TOOL_REGISTRY`、`_VIDEO_MIME`、`launcher.ACTIONS` | 新能力 = **加表项**，不改主流程（`if` 分支四处扩散就是没用好它）           |
| **适配器 + 降级 Adapter / Null Object** | 可选依赖 `try: import … except ImportError:` → 内置实现或跳过；`deps.py` 统一安装入口                    | 新可选能力**必须能降级**，主路径不许挂                            |
| **策略 Strategy**                    | `settings_contract.llm_config(storage, scene)` 按场景取配置         | 差异收进配置表，别散成 `if provider == …`                   |
| **模板方法 Template Method**           | `run_chapter_flow` / `run_generation_action` 的编排骨架 + 注入 `reporter` / `should_stop`     | 新流程复用骨架，靠注入点定制                                   |
| **契约测试 Contract**                  | `BLOCKING_TYPES`、settings payload 的文本契约测试                                              | 跨前后端的形状**必须**补一条                                 |
| **单飞 / 幂等 Single-flight**          | `_AUTO_REVIEW_TIMERS` 防抖、`sync` 单飞线程、`_migrate()` 幂等迁移                                 | 定时 / 可重复触发的逻辑一律做防重                               |

**反模式（明确禁止）**：

- **为模式而模式**：只有一个实现、且看不到第二个出现迹象时，不要提前抽接口 / 工厂 / 基类。**抽象的成本必须由第二个具体需求来偿还。**
- **同一件事两套写法**：出现第二套就必须合并成一套（历史上 `.set-mini-btn`、`LegacySidePanel`、`.ai-changebar` 都是这么删掉的）。
- **循环依赖**：领域层不许 import `api/` 或 `desktop/`；同包内用 `.`，跨包用绝对导入或 `..`。
- **把可选依赖提到模块顶层**：`import numpy` 这类放函数内或 try-import，否则缺包即整链挂（见「已知可选依赖基线」）。

### 架构健壮性 / 可持续演进

- **依赖方向单向**：入口 → `app.py` → `api/` → 领域模块 → `storage/` / `tools/`。反向引用是架构腐烂的起点。
- **路径推算单源（`vigil/paths.py`）**：定位仓库根 / 打包根 / 资源与模型目录**一律走 `paths`**（`repo_root()` / `app_dir()` / `static_dir()` / `assets_dir()` / `models_dir()` / `model_dirs()`），**不许**在自己文件里写 `os.path.dirname(os.path.dirname(os.path.abspath(__file__)))` 数层数。2026-10 重构搬模块（`vigil/desktop.py` → `vigil/desktop/__init__.py`、`vigil/colorizer.py` → `vigil/tools/colorizer.py`、`vigil/desktop_runtime.py` → `vigil/desktop/runtime.py`）时，`__file__` 深了一层，**托盘图标、6 个 ONNX 模型（`models/*.onnx`）、旧数据迁移**全部静默失效——因为都有「找不到就降级」的兜底，不报错只丢功能。守卫在 `tests/test_paths.py`（含「包内不许自己数层数」的架构守卫）。
- **数据库演进**：新表进 `vigil/storage/schema.py` 的 SCHEMA（全文检索补 FTS 触发器）；改列走 `_migrate()` **幂等**迁移，**绝不手改用户库**。两条 2026-10 收口：① **FTS_SCHEMA 只放虚拟表与触发器**——普通表（share_links / countdowns…）一律在主 SCHEMA，`executescript` 遇 FTS5 缺编会在首句中止整段，普通表寄居在里面等于「无 FTS5 就不建表」（share_links 曾因此整功能挂掉）；② **`idx_entry_ref` 唯一索引由启动迁移 `_rebuild_entry_ref_index` 探测后建**（静态 DDL 不再建）：有重复 (NULL, ref) 行时保留旧索引 + WARNING 继续启动（老库「重复任务条目」合法存在，不许删用户数据去重，也不许让 IntegrityError 逸出 `Storage.__init__`——迁移必须幂等、失败不留坏库）。
- **设置演进**：五步契约走全（见下节），漏一步 = 用户保存了也不生效。
- **接口演进**：REST 路由是显式表，新增就加一行；**破坏性变更保留旧路径或做重定向**（前端同理，见 `parseHashRoute` 的旧链接重定向）。
- **并发**：`Storage` 单连接 + `RLock`，不许开多连接；长任务一律走 job（带 `meta` 归属 + 停止标志），**不要新开裸线程**。
- **可观测**：长任务状态要可查询（`/gen-status`、`batch-status`）；轮询失败不许静默。
- **文档同步**：改目录结构 / 模块名 / 约定 → **同步改 `AGENTS.md` + `README.md`**。2026-10 目录重构的教训：代码搬完文档没跟上，读者照着旧路径找不到文件。
- **第三方依赖**：引入前说清用途 → 写进 `requirements.txt` / `requirements-desktop.txt` → 保证缺包可降级。
- **出网代理唯一真源 `vigil/net.py`（`install()` 必须由入口调用）**：`urllib.request` 的全局 opener 在**第一次出网**时把 `getproxies()` 的结果拷进 `ProxyHandler`（`self.proxies = proxies`），之后注册表怎么变都不看——这就是「先开程序、后开代理 → 不走代理、必须关掉重开」的根因（2026-10-17 真实反馈，用户是常驻托盘的桌面端，这场景是常态）。`net.install()` 把 `urllib.request.urlopen` 换成「每请求先 `refresh()`：重读注册表，与上次快照不同才重建 opener」，因此**新链一律直接 `urlopen` 就行，别自己读 `getproxies()`、也别把代理塞进某个 Session 缓存**；两个入口（`vigil.py`、`vigil/desktop.run_desktop`）都要调它，漏一个那条链就退回老毛病（`tests/test_net_proxy.py::InstallTest` 用文本契约钉住）。**例外是故意的**：`ip_tools._DIRECT_OPENER` 显式 `ProxyHandler({})`，因为它要测的是「国内直连出口」，不能被代理接管——`socket` 直连同理。读不到注册表时返回 None 表示「别改现状」＋WARNING，**不能当成「没有代理」**（那会把走代理的请求改成直连，比不刷新更糟）；本机 / `ProxyOverride` 的直连判定走 `net._is_local_host` + `proxy_bypass`，由 `_BypassHandler` 排在 `ProxyHandler` 前把命中的请求按直连重装填（**不能** `set_proxy(None, None)`：host 置空会抛 `URLError('no host given')`）。**2026-10-19 补一刀：光有 `_BypassHandler` 不够**——`ProxyHandler.proxy_open` 自己还会再判一次 bypass，用的是 stdlib `proxy_bypass()`（Windows 只认注册表 ProxyOverride，用户没配 `127.*` 就是没配），会把刚还原成直连的本机请求重新套上代理。所以 opener 里装的是 `_VigilProxyHandler`（覆写 `proxy_open` 走模块级 `proxy_bypass`：先认本机，再问 ProxyOverride/no_proxy）；**换回原生 `urllib.request.ProxyHandler` 会让系统代理挂掉时本机请求被塞给死端口**（WinError 10061，局域网共享与自更新回环全断，2026-10-19 实测复现），契约在 `tests/test_net_proxy.ProxyHandlerBypassTest`。
- **Tk 悬浮层坐标系**：录制区域 `rect` 是 **Win32 屏幕坐标**（原点=主屏左上角，副屏在主屏左/上时为负），而 Toplevel 的 `wm geometry()` **也是屏幕坐标**——直接用，**别减虚拟原点 vx/vy**；只有 `place()`（父窗口**相对**坐标）才需要折算。2026-10 就因为多减一次，双屏（副屏在主屏左侧，vx=-1920）下红框被推到 x=1920..3840、控制条到 x=3636，而虚拟桌面只到 x=1920——窗口 `IsWindowVisible` 仍是 True，屏幕上却什么都没有，用户看到的是「录屏时没有红框、没有计时和停止按钮」。几何计算走 `record_tools._border_geometry` / `_bar_screen_pos`（纯函数，`tests/test_record_tools.OverlayGeometryTest` 锁住）。
- **后台线程 Tk 窗口的收尾纪律（截图/钉图/录制）**：这些窗口都在 `threading.Thread` 里 `tk.Tk()`。Tk 控件/绑定/闭包很容易残留引用环（文字编辑器把 `(win, entry, commit)` 存进 `st`、`commit` 闭包又引用 `st`，就是典型一环），`root.destroy()` 只删 Tcl 命令、不保证 Python 环都断干净。环一旦被**别的线程**的 cyclic GC 回收，`_tkinter` 就会在非创建线程里 dealloc Tcl 解释器 → `Tcl_AsyncDelete: async handler deleted by the wrong thread` → 进程直接 `0x80000003` 无栈闪退（dump 落在 `tcl86t!Tcl_PanicVA`；2026-10 真实事故：截图点几次整个应用闪退）。规矩：① 窗口收尾必须 `root.destroy()` + 清掉 state 里所有窗口/闭包引用（尤其 `st["text_prompt"]`）+ **在本线程 `gc.collect()`**（参照 `record_tools._pick_region_overlay`、`ocr_tools.pin_image`、`SnipTool._snip_overlay` 的 finally）；② 后台线程里**别用 `tkfont.Font`**——不传 master 时会绑定全局 `tkinter._default_root`（可能是别的线程的 Tk），测字一律 `root.tk.call("font", "measure"/"metrics", spec, …)`；③ **画布 item 的 PhotoImage 先切 item/先隐藏，再替换或释放 Python 引用**——反过来会抛 `image "pyimageN" doesn't exist`，回调异常 traceback 会把 Tk root 留成环，随后就是上面那条闪退（2026-10 窗口悬停亮块的真实触发点）。契约在 `tests/test_ocr_tools.SnipTkThreadCleanupContractTest`。
- **识字结果窗的启动竞态**：`wv.start()` 跑起来之前（`webview.guilib is None`）创建的 pywebview 子窗只会排进 children 队列，等主窗 `shown` 才真正创建——原来摆位线程只等 5 秒句柄，超时就**永久放弃**、窗口永远隐藏（用户看到「启动后一段时间内点识字没反应」，日志只有一条 warning）。现在 `ocr_panel.opener` 在 GUI 循环没就绪时直接返回 None 走 Tk 兜底（文字一定显示），句柄等待放宽到 `PANEL_HANDLE_WAIT_SEC`(30s)；桌面启动还会起 `vigil-ocr-warm` 线程调 `ocr_tools.warm_up()` 预热 RapidOCR，首个识字不再吃冷加载延迟。`show_ocr_panel` 必须自己 catch 并 `log.exception`——Tk 回调异常会被 Tkinter 吞进 stderr，表现就是「点了没反应」。契约在 `tests/test_ocr_tools.OcrPanelStartupContractTest`。
- **截图连按以最新一次呼出为准**：`_begin_snip_session()` 在锁内登记新代号并设置旧会话的 `stop`，锁外最多等 `SNIP_PREEMPT_WAIT_SEC`（0.35 秒）。创建窗口前和开始分发前都检查取消。`tools/snip_loop.py` 在创建线程用非阻塞 `dooneevent` 分批处理消息，逐条检查停止信号，空闲或满一批后等待，首帧超时自动收尾。旧线程曾卡在 `Tcl_WaitForEvent`，连首帧与 `after` 看门狗都没有执行，不能把退出只交给 Tk 回调。禁止跨线程操作 Tk 或用进程级 `quit()`。OCR 和翻译线程只回传结果，遮罩结束时接管未交付的识字结果。`_run` 要在 `_snip_overlay` 返回后于原线程再次 `gc.collect()`，再发 `done`，避免其它线程回收 Tcl 解释器导致闪退。回归见 `tests/test_snip_loop.py` 与 `tests/test_ocr_tools.py`。
- **桌面退出必须先关功能小窗（2026-10 修复「托盘退出后进程还在」）**：`WebviewFeaturePopup` 的 `closing` 默认 cancel（隐藏复用），而 pywebview 只在 `len(BrowserView.instances) == 0` 时才 `Application.Exit()`——只要有一个隐藏小窗活着，主窗关掉后 `wv.start()` 永不返回，而托盘已经 `icon.stop()`，用户看到的就是「图标没了、进程还在后台」。所有退出路径（托盘退出 / 应用内退出与自更新 / 无托盘关窗）都必须**先 `force_close_popups()`（先摘掉小窗引用，再销毁原窗口）再关主窗**；**`cleanup` 里不许再销毁小窗**——它只在 GUI 消息泵退出后执行，`Control.Invoke` 会永久阻塞。托盘退出顺序是「先 `icon.stop()` 给反馈 → `_arm_force_exit(4s)` → 关窗」；硬退出兜底还覆盖解释器 atexit 等待线程池在途任务（监控 / 同步 / AI）那条路。契约在 `tests/test_desktop_quit.py`。
- **小窗隐藏超时要真销毁（`HIDE_TTL`，2026-11-09 收到 3 分钟）**：隐藏复用不是永久常驻——每个隐藏小窗＝一个 60~130MB 的 WebView2 渲染器。`WebviewFeaturePopup.hide()` 起 `threading.Timer(HIDE_TTL)`，到点 `_reclaim()` 真销毁；期间再按热键 `show()` 会取消定时器（复用零等待）。**回收与销毁必须先摘引用再拆窗口**（`_reclaim`/`destroy` 在锁内置 `self._win = None`，再调 `win.destroy()`）——否则热键恰好在回收瞬间呼出，`show()` 会拿到正在拆的窗口去 `show()/evaluate_js`。`PeekPopup` 是刻意的例外（真销毁生命周期，媒体不能后台出声）。契约在 `tests/test_feature_windows.py`。

- **截图大选区预览**：`tools/snip_preview.py` 在遮罩自己的 Tcl 解释器中复用原图和选区位图，画布项释放后再清引用。窗口快选亮块可以晚于首帧，按下时必须用鼠标坐标命中窗口候选，避免首帧单击漏选。
- **截图快选**：`tools/snip_windows.py` 在遮罩显示前快照顶层窗口顺序、独立 Chromium 渲染区和显示器范围。按顶层 Z 序先判遮挡，再匹配该窗口内的内容区；悬停与单击共用命中规则，矩形的右边和下边不含在区域内。
- **截图交付与收尾**：普通截图只编码一次 PNG，复制与备用落盘都失败时保留选区。钉图注册表只保存停止与退出信号，窗口线程自己拆窗后再确认。截图与钉图共用 `snip_loop.OverlayLoop`，首帧必须单独派发空闲事件。长截图每个会话复用一个工作线程，静帧降频不能影响手动滚动唤醒、自动滚动和最后一帧。
- **长截图工具栏**：`tools/snip_scroll_toolbar.py` 用 `snip_toolbar.build` 的贴图和命中盒；确认导出缺少最新画面的长图时在工具栏提示，固定区域的残留风险随导出状态提示。

### 提交

- 一次提交 = 一个主题；提交信息写**为什么**（"修复 X 导致的 Y"），而不是"改了 A 文件"。
- 提交前跑相关测试；跨域改动或发布前跑全量（见「测试」节）。

## 设置契约（`vigil/settings_contract.py`）

一项设置的固定五步：

1. `DEFAULTS` 补默认值（有嵌套写进对应 domain）；
2. 需要进 UI 的，加进对应 `*_view` / `get_settings` 返回；
3. 可写的，在 `api.settings.save_settings` / `_save_*` 接字段并校验；
4. 前端面板 `pages/settings/panels/`，分类 `settingsMeta.js`；
5. 调用方用 `storage.get_setting(domain)`，缺字段回落 `DEFAULTS`，**不要**各自写死魔法默认值。

敏感字段（API Key、SMTP 密码）在 view 里抹成 `has_*` 标记，明文永不回前端。**落盘现状（2026-10-20 更新，此前是明文）**：LLM `api_key` / `notify.email.password` / `github.token` / 云同步 OSS `access_key_id`+`access_key_secret` / SSH `password`+`key_passphrase` 已走 **Windows DPAPI 加密**（`vigil/secrets.py`，按「当前用户 + 本机」加封，密文带 `dpapi:v1:` 前缀）；读写边界透明加解密（`Storage.get_setting/set_setting`、`storage/ssh.py`），**调用方拿到的仍是明文**，所以业务代码不需要改。启动时 `Storage._migrate_secrets()` 幂等迁移老库明文，失败保留明文并记日志。换 Windows 用户/换机器后密文解不开 → `secrets.unprotect` 返回空串 + WARNING（界面显示"未配置"，让用户重填，**绝不把密文当密钥发出去**）；跨机迁移用 `python tools/secrets_backup.py export/import`（口令 scrypt + AES-GCM，依赖可选包 `cryptography`，缺包只影响导出）。**新增敏感字段时**：把它加进 `secrets.SECRET_DOMAINS`（域）或 `SECRET_KEYS`（精确键名，**别做子串匹配**——`max_tokens`/`hotkey` 会被误伤）；UI 登录密码仍是 PBKDF2 哈希（`api/auth.py` 的 `AuthApiMixin._set_password`）；访问密码的会话 token 在内存 `Api.sessions`（`vigil/api/__init__.py`，`token -> 最近使用时间`），重启即失效、要重新登录。

**思考参数按厂商区分（`reports._THINK_SPECS` / `think_spec(cfg)` / `should_echo_reasoning(...)`，唯一开关处）**：目前覆盖 **MiMo（小米）** 与 **DeepSeek**，官方文档两条硬要求（两家**回传触发条件不同**，别一刀切）：
  
① 开关都是 `thinking.type = enabled|disabled`（非 OpenAI 标准参数，得放 body）——**"开"也要显式发**，别指望网关默认值；`off` 时一律发 `disabled`；没命中能力表的厂商保持老行为（只在关时发）。
  
  
③ 思考开启时采样参数失效：MiMo 强制 temperature/top_p = 1.0/0.95；DeepSeek 忽略 temperature，top_p 只在思考下生效（<0.95 按 0.95）。连接面板按厂商给了提示（`thinkingHint()`），别让人以为低温还在起作用。
  
④ DeepSeek 还有强度 `reasoning_effort = low|high|max`（默认 high，映射 minimal/low→low、medium/high→high、xhigh/ultra/max→max）——能力表里已记 `effort_levels`；各功能页的 AI 模型设置按模型能力显示并保存思考强度。
  
`_open_chat` 读错误体有讲究——**只在可能与思考有关时读**，读完写进 `e._dsh_body` 缓存（`_error_text` 会复用它做友好文案，如「Max Tokens 超限」）；提前把 body 读空会让那些提示退化成「Bad Request」（踩过一次）。
  
**结构化输出（JSON 模式）**：MiMo / DeepSeek 官方支持 `response_format={"type":"json_object"}`——**只保证语法合法的 JSON**，字段结构仍靠提示词（我们的 JSON 动作提示词都写了「只输出 JSON」＋字段表）。约定：只给**结果会被 `parse_json_object` 解析的动作带（`trending.py` → `reports.llm_call`），能力表 `_JSON_MODE_PROVIDERS`（mimo/deepseek/openai/zhipu/qwen/moonshot/siliconflow）＋域名兜底；**工具回合（`llm_tool_turn`）绝不带**（模型必须能正常发 tool_calls）。网关不认时 `_open_chat` 去掉字段重试并**记住这颗配置**（`_JSON_MODE_REJECTED`，按 base_url+model），否则每次 JSON 调用都白跑一趟 400。
  
DeepSeek 还有三条硬要求，都在代码里兜住了：① **prompt 必须出现 json 字样**（`_ensure_json_word` 兜底补一句 system 说明；重试提示也用小写 json）；② **JSON Output 有概率返回空 content**（官方已知问题）→ `llm_call` 见空内容且带 JSON 模式时**去掉 response_format 重试一次**，`_llm_json` 也改成「第一次带、重试不带」——一直带着它会一直空；③ 输出上限要够（我们的按动作 `action_max_tokens` + 截断检测兜）。
  
**结构校验**：`reports.validate_json(data, schema)` + `_JSON_SCHEMAS`（按动作登记：review/archive…）——装了 `jsonschema` 用它，没装走内置子集（type/required/properties/items/enum）。**只做诊断不拒绝**（不通过也照样用，因为下游各有缺字段兜底；但会写日志），符合文档「重试强化提示词 / 业务降级」的建议。
  
**会话上下文预算与自动压缩（唯一实现 `vigil/context_budget.py`）**：带会话记忆的链有三条——SSH AI（`api/ssh.py`）、自动化编排（`auto_engine.flow_chat_turn`）、报告精修（`reports.llm_refine`）——每轮都要把历史一起发出去，越聊越长迟早撞上限报 400。设置落在 `llm` 域两个字段：`max_context`（模型上下文窗口 token）与 `compress_at`（压缩临界；留 0 = 按窗口取八成 `AUTO_RATIO`），旧设置 `llm.max_context` 仅作为兼容覆盖；未设时从当前模型目录读取窗口。`compress_at` 在 SSH、自动化和报告页面的模型设置弹层配置，**只有 `context_settings` 一个读者**，各域不许自己读 `max_context`（`tests/test_context_budget.py::ChainsContractTest` 用文本契约钉住「三条链都走 fit_history」且「没有第二个读者」）。`fit_history(history, cfg=…, storage=…, overhead_tokens=…, cache_key=…)` 返回 `(保留的近期消息, 摘要)`：越过临界只折**最早**的几轮，摘要一律拼进 **system**（`summary_block()`，各家接口对「消息序列中间的 system」支持不一致，头部才是每轮必发的位置），近期原文保底留住 `MIN_KEEP_TAIL` 条；`overhead_tokens` 要把本轮固定开销算进去（system 头 + 终端屏/诊断快照/报告全文），否则「历史没到临界但整包已经超限」照样炸。滚动 memo 是**进程内派生缓存**（键带前缀指纹，会话被改写即失效重算；重启只是重压一次，不丢用户内容——所以这里不建表、不动 storage）。**降级不许静默**：摘要调用失败 → 退回直接截断 + WARNING；压完仍超 `max_context` → `_trim_to_window` 从最早端继续丢到装得下 + WARNING（发出去必然 400 的请求没有意义）。**默认两个值都 0 = 完全不压**，行为与没有这个设置时一模一样；新增带记忆的对话链时接 `fit_history`，别在域里各写一份截断（历史上限常量如 `SSH_HISTORY_MAX` / `FLOW_CHAT_MAX_HISTORY` 只是防超长的护栏，真闸门是预算，前端也不许再各掐一个更小的条数）。
**LLM 连接与密钥**：多厂商多 key 的连接注册表与每条连接的模型目录在 `llm` 域（连接＝厂商+接口+密钥+默认模型；模型目录保存上下文窗口、输出上限、输入类型与推理强度）；「设置 → AI 设置」只维护连接和模型目录，各场景在自己的页面配置连接/模型、思考开关/强度与该功能参数。功能页共用 `frontend/src/components/AiModelControl.jsx`；调用方一律 `settings_contract.llm_config(storage, scene)` 取扁平配置，别再读旧单连接字段（provider/base_url/model/api_key 只作迁移来源与回滚兼容）。报告与日志的配置分别在 `report.llm_by_kind[kind]` 与 `devlog.llm`；**legacy `report.llm` 只作迁移兜底，设置 UI 不再编辑它**。api_key 保存走掩码约定：不传＝保持、null＝清除、非空＝覆盖。**思考开关**三级值 `auto/on/off`（连接默认 + 场景 `thinking` 覆盖，`off` 才发 `thinking.type=disabled`）。


## 前端约定

- 多页入口：主应用 + `quick` / `clipboard` / `todo-quick` / `ssh-quick` / `ip-quick` / `search-quick` / `notify` / `ocr-panel` 八个小窗（前七个是热键/常驻小窗，`ocr-panel` 由截图识字面板按需打开；新增小窗 = 前端 html + 入口 jsx 进 `vite.config` 的 `input`，服务端页面入口见 `web_pages._page_html` / `app.py`，热键小窗另加 `HotkeyFeature`）；小窗**优先** `window.pywebview.api.*`，浏览器降级 `fetch /api/*`。
- **小窗第一原则是「快」**（热键呼出就要能用）：① **不要再画一遍产品名/窗口名**——原生标题栏已经是「日迹 · 待办 / 日迹 · 剪贴板历史」，小窗头部只留**状态与快捷键提示**（`.tqw-head` / `.cb-header` 都是 7px 内边距的瘦条；2026-10 用户反馈"出现多余产品名字"）；② **不加多余动效**——入场/淡入/位移一律不加，剪贴板列表本来就连 `transition: none !important`；也别把主窗的入场动画抄进小窗样式表（真源是 base.css 的 `.app-shell`，小窗根本没有那个节点，抄过去是死代码）。③ 小窗样式表是**独立全量包**（`styles/todo-quick.css`、`src/clipboard-popup.css`、`src/quick.css`…），改这里就等于改小窗最终观感，注意别把主窗才有的选择器搬进来。④ **快捷捕获默认不预设任何"额外条件"**：待办小窗默认「不定时 + 中优先级」，输入框回车就是一条干净的待办（旧版默认今天 18:00 + 提醒，会静默给每条待办挂上截止）；常用的三枚截止时间放**常驻 chips 一行**（一次点击），自定义时间/提醒/优先级收进折叠面板，而折叠开关上要**显示当前已选的摘要**（收起也看得见，别让选择静默生效）；`vigil-reshow` 时把草稿与这些选项一起复位（每次呼出都是干净的一笔）。**例外——启动器的新建待办是另一口径，别再当 bug 改**：`launcher.execute` 的 `todo-add` 默认「今天 18:00 截止（到点顺延明天）+ 提前 2 小时提醒」（`_default_todo_due()`，副标题动态显示今天/明天、回执带截止时刻），2026-10 用户明确要求；提醒不用创建侧兜底——调度器 30s 扫 `due_todo_reminders`（`remind_at <= now` 即触发，提醒点已过也立即发）。⑤ **无边框小窗**（`HotkeyFeature(frameless=True)`，目前只有 SSH 快捷终端）：没有原生标题栏，窗口是「进来就用」的整块工作面。**拖动不要依赖 pywebview**：这个版本的 `js/customize.js` 会调 `_jsApiCallback('pywebviewMoveWindow', …)`，而 Python 侧**没有接收者**（整包搜不到），`easy_drag` / `.pywebview-drag-region` 按下去毫无反应（真实反馈："拖动不了"）。做法是自己接一条：`.sshq-grip` 的 `onMouseDown` 记 `screenX/Y` 位移（`requestAnimationFrame` 合并）→ 本地桥 `move_ssh_quick(dx, dy)`（`desktop/jsapi.py` 的 `_make_js_api_class` 内定义 `_JsApi`，内部累计 `drag_pos` 后调 `Window.move()`）→ 窗口跟着鼠标走；拖动区那个空 `span` **必须有非 0 高度**（`align-self: stretch`），否则鼠标命中的是父元素、手势根本收不到。`create_window(easy_drag=False)` 仍然要关——`easy_drag` 会把整窗变成拖动区，终端里选字就废了。无边框窗**没有原生 ✕ 与最小化**，也**不能再拖边缘缩放**（WinForms 无边框窗的限制，要缩放得自己接 WM_NCHITTEST）：隐藏靠热键切换或工具条里的关闭键。⑥ **小窗里的 AI 复用主窗接口与存档、但不复制主窗那套壳**：SSH 快捷终端的 AI 条走同一份 `POST /api/ssh/ai`（流式 job + `/api/ssh/ai/result` 250ms 轮询）与 `include_screen`（把当前会话最近 4000 字节终端输出当上下文），回答里的 \`\`\`bash 代码块渲染成可复制/可一键发到终端的命令卡（与主窗 `SshAiPanel` 同语言、同一套「发送到终端」语义）；形态是终端下方一条默认收起、可单独折叠回答的横条——小窗面积小，别把主窗的悬浮窗/拖拽/历史列表整套搬过来。**两边共用同一份 AI 会话存档**（`/api/ssh/ai/session/save` 与 `/api/ssh/ai/sessions?host=`，按 `host_key` 归属）：小窗与小窗/主窗之间能接着聊，**默认都载入该主机最新一条会话**（列表 `ORDER BY updated_at DESC`，第一条即最新）——主窗面板打开/切主机时自动 `openSession(list[0].id)`（只在当前没接上会话时做，别顶掉正在聊的），小窗在 AI 条打开或换主机时同样拉最新一条；小窗的「新对话」按钮只是把本地会话 id 清空（旧记录留在主窗历史里可回看）。
- 路由是自研 hash（`routes.js`）。旧链接要在 `parseHashRoute` 里做重定向，别直接删。
- **新功能入口注册清单（缺一即漏，2026-10 IP 工具连漏两次的教训）**：① **启动器必须注册**——`launcher.py` 的 `ACTIONS` 加一条 `kind: "page"` 动作（`test_launcher` 的页面直达集合有契约，记得同步 expected）；② **命令面板必须注册**——`CommandPalette.jsx` 的手写清单加 `go-*` 条目（icon/sub/href）；两者都是**手写清单**，只改 routes.js 不会出现里，搜不到（顶栏全局搜索本来就不含页面直达，别指望它兜底）；③ **全局搜索数据按需接**——只有功能产生**可搜的内容数据**（如热榜项目那种落库数据）才接 `/api/search` 分组（后端分组 + 顶栏 TopBar 渲染 + 空查询回齐键 + CommandPalette 同接口自动受益）；纯页面入口不用接；④ **关于页 / README / 更新日志必须同步**——`AboutPage.jsx` 的 `FEATURE_GROUPS` 功能全景补一行，README「功能总览」同口径，并在 `frontend/src/features/changelog/releases.js` 当前版本下补条目（新增/优化/修复分组）；三处是用户能看到的发布面，漏一个这次改动就等于没发生（`tests/test_frontend_registry.py` 会校验首条版本号与 `__version__` 一致）。⑤ **工具箱卡片只有一份清单**——分组、卡片标题/色调/描述在 `routes.js` 的 `TOOLBOX_GROUPS`，`TOOLBOX_TOOLS` 由它 `flatMap` 派生；`ToolboxPage` 只负责渲染（图标/hash 取 `PAGES[key]`）。新增工具 = `PAGES` 加页面 + 分组加一张卡，**别再在 ToolboxPage 里手写第二份 hash 清单**；`tests/test_frontend_registry.py` 锁「每个工具箱 key 都有 `go-*` 面板入口」。`#/m/<id>` 这类必须带 id 的详情页登记在 `DETAIL_PAGES`，不进导航/工具箱。
- **全局云同步入口只有一处：顶栏 `components/GlobalSync.jsx`**（右上角紧挨设置）。任何页面都能从这里上传/拉取；原来只在同步时出现的动态岛 `SyncPill` 已删除，别再往单页（包括笔记页）加同步按钮。图标每 3s 轮询 `/api/sync/status`，菜单里「立即拉取」是主操作；同步完成派发 `vigil-sync-done`（`detail.kind`），笔记/热榜/倒数日/首页监听它刷新，新受同步影响的页面接同一事件，别各自再轮询同步状态。**`sync.is_dirty` 只算本机写**：notes/countdowns/gh_favs/uploads 看 `device_id`（远端拉来的行已经在云端），blob 必须 `download_state='present'` 才可能待上传——远端只带元数据的 blob 没有本机字节，漏掉这个条件会让「刚同步完」的菜单一直亮着待同步（2026-10 真实反馈）。
- **AI 往笔记里写内容必须按「完整块」插入**（`NotesTab.insertBlock`：Markdown 解析后封一个**闭合** Slice 再 `tr.replace`）。行内插入（tiptap-markdown 的 `insertContentAt` 走 inline 解析）会把标题、列表首项压进上一段，代码块与 Mermaid 也掉格式——2026-10 实测「AI 续写」写出 `## 标题` 后正文粘成 `## 标题正文…`。配套两条：流式切块**只在空行切**（`NoteAiBar.tryFlush`），围栏代码块（``` 与 ~~~）内部不切；列表/引用/有序表按整块一次解析，别逐行软切。代码块与 Mermaid 走 `NoteCodeBlock`（lowlight + mermaid 渲染），AI 写入与手工粘贴同一条渲染路径。
- **笔记页是三段式工作台**：左栏 `features/notes/NotesRail.jsx`（分组 + 紧凑笔记行，可拖拽调宽，边界把手可收起/展开，切换笔记时自动展开当前分组）、中间编辑器（正文列宽约 820px）、宽屏（≥1600）右侧 Markdown 大纲（`lib/markdownOutline.js`，可折叠，<1600 自动隐藏）；分组存 `notes.folder`，`note_groups` 表保留空分组，删除分组只把笔记移回「未分组」，`folder` 参与同步冲突判定。别再拆回「列表页 / 全屏编辑页」两个路由页面。
- **滚动条样式只有一份：`styles/scrollbar.css`**（6px 细条 + 透明轨道，深浅两档）。主窗经 `base.css` 的 `@import` 自动带上；**独立样式包的小窗必须在入口显式 `import '../styles/scrollbar.css'`**（quick / clipboard / todo-quick / ssh-quick 已接），否则会退回系统默认粗滚动条（2026-10 真实反馈）。别在某个小窗里再写一份 `::-webkit-scrollbar`，也别给滚动容器加 `scrollbar-width`（Chromium 会切回系统滚动条）。
- 构建产物落到 `vigil/static/`；改界面后跑 `cd frontend && npm run build`，纯后端使用不依赖 Node。
- `.js` 文件里不要写 JSX（用 `createElement`，见 `routes.js` / `settingsMeta.js`）；`.jsx` 才可以用 JSX。
- 样式：`styles/base.css` 设计令牌（CSS 变量）+ antd 主题 token（`util.js`）。
- **主题是多窗口的事**：主题单源在设置（`app.theme`，见下），`localStorage.vigil_theme` 只是快取。四条规矩：① **原生标题栏是 Windows 画的，CSS 令牌管不到**——任何窗口启动或切换主题时都要 `reportTheme(theme)`（→ `POST /api/app/theme` → 落库 `app.theme` + `desktop.win32.apply_theme_to_windows` 给**所有**窗口设 DWM），否则深色模式下顶部那条永远是白的；② 光设 immersive dark 系统给的是**近黑色**，比项目深色底 `--bg`（#181818）更黑，看着不是一套（真实反馈："窗口更黑"）——所以 `reportTheme` 会把 `--bg/--text/--border` 的实际色值一起报上去，后端走 Win11 的 `DWMWA_CAPTION_COLOR/TEXT_COLOR/BORDER_COLOR` 对齐，Win10 不支持这些属性时自动退化成系统深色；③ **小窗是隐藏复用/常驻的**，只在启动时读一次会让它停在旧主题（真实反馈：深色切回浅色后小窗不变）→ 用 `components/ThemeRoot.jsx`（内部 `watchTheme`：storage 事件 + focus + visibilitychange + 2.5s 轮询兜底，跨 WebView2 实例也生效）；④ **OCR 面板跟随主题，但不要 `reportTheme`，也不要把主题写进 localStorage**——打开时按后端 `?theme=`（来自 `app.theme`）/ `vigil_theme` 快取应用当前主题（`applyTheme(mode, {persist:false})`），并用 `watchTheme` 跟随主窗切换；**绝不写快取**：桌面所有窗口共用同一份 WebView2 存储（`private_mode=False` + 同一 `storage_path`），同源小窗写 `vigil_theme` 会被主窗的 `watchTheme` 当成「用户切了主题」，接着 `reportTheme` 把 `app.theme` 落库（2026-10 真实反馈："截图关闭之后自动变成深色模式"，而且重启也回不来）。antd 的算法（default/dark）必须跟着主题重渲染 `ConfigProvider`——光改 `html[data-theme]` 只会让 CSS 变量变、组件还是旧配色，这就是小窗要套 `ThemeRoot` 的原因。**另：WebView 存储默认是 InPrivate**（`wv.start` 的 `private_mode` 默认 True）→ localStorage/cookie 跨启动不留，所以持久状态别只放 localStorage（`desktop.py` 已改成 `private_mode=False` + 数据目录下的 `webview/`）。
- **主窗是无边框自定义标题栏（2026-11 参考「灵动岛」；此前是原生标题栏显示「日迹 Daymark」）**：`create_window(..., frameless=True, easy_drag=False, shadow=True)`；页面顶栏 `components/TitleBar.jsx` 画品牌区（图标 +「日迹 Daymark」）+ 最小化/最大化/关闭，挂在 `App.jsx` 的 `.app-shell` 顶部（纵向），下面 `.app-body` 才是侧栏 + 主内容。**只在桌面桥就绪时渲染**（浏览器模式自动隐藏，不抢系统标签栏）。拖动走 `jsapi.move_main_window`（与 SSH 小窗同款 rAF 位移；pywebview 的 drag-region 这版是断的）；窗口控制 `minimize_main` / `toggle_max_main` / `close_main`（`post_close` → closing 事件，有托盘则隐藏）；边缘缩放靠 `win32.install_frameless_resize` 的 WM_NCHITTEST 子类（FormBorderStyle.None 没有原生缩放边，最大化时不缩放）。`create_window` 标题仍用空串防启动闪默认标题，`loaded`/`shown` 里 `set_caption_title` 写回 `native.Text`——无边框后看不见标题栏，但 Text 仍是任务栏/Alt+Tab 窗口名。`easy_drag` 必须关（会把整窗变拖区）。契约在 `tests/test_desktop_caption.py`。
- **页头只有一份实现：`components/PageHead.jsx` + base.css 的 `.page-head*`**（别在自己页面里再写一套标题行）：结构＝`[图标 32×32] 标题 20px/750 · 副标题` + 右侧动作；第二行（可选）左统计右工具。约定：**页头图标块与页头底色一律实色**（`--primary-weak` 底 + `--primary` 图标，**别用渐变**；页面里别的地方照旧——骨架 shimmer、封面遮罩、进度条这类渐变是另一回事，不在禁令内）；**搜索/筛选/页签放第二行 `tools`**，不塞标题行；动作顺序固定＝**更新时间(FreshAt) → 刷新(default) → 其它 → 主操作(primary，最右)**，破坏性操作 `danger`；统计数字用 `<b>`（`.page-head-stats b`，红色加 `.hot`）。**动作归属要分清**：页头 `acts` 只放**页面级动作**（新建 / 添加导入 / 刷新 / 清空 / 导出）；**依赖工作区输入或属于工作区布局的按钮留在工作区**——图片/视频的工具切换条在右侧参数坞（分组各占一整行 + 坞内滚动）、PDF 工具集的「开始处理」在左轨底部、内容对比的「开始对比」在 A/B 输入下方、二维码的「生成二维码」在参数行末尾。把这些搬进页头会把标题挤成好几行、工作区也少一截高度（2026-10 真踩过：工具条被搬上页头，页签挤成 2 行 + 分组标签被迫改成行内小字）。首页是仪表盘（日期徽章 + 问候语），工具类是画布工作台（顶部就是工具条、名字在坞里），这两类不套 PageHead。
- **首页布局三档**：基准「主栏 + 292 右栏」；**≥2100 才拆三栏**（左＝本周轨迹+最近提交 / 中＝今日待办+状态·日报·快捷 / 右＝倒数日+人生进度）。阈值别再往下调——三栏会把主栏从 1fr 压到六成，1680 时主栏只剩 ~640，比 1600 的两栏还窄。**轨迹图封顶 1040 居中**：7 根柱子不需要整屏宽，不封顶时 2559 下每格 272px、柱间空隙比柱还宽（2026-10 用户报「小屏和全屏不一样」，真因是布局被线性拉宽而不是两栏本身）。**最近提交取 40 条内部滚动**（只取 8 条时大屏面板 806 高却只有 8 行）。中栏**待办保持自然高度、状态/日报那块吃满剩余**（`flex: 0 0 auto` vs `flex: 1 1 0`）——待办今天只有几条时把整列撑满就是一大片空白（2026-10 用户圈出来的就是这块），日报取 30 条在卡内滚动才填得满。窄屏两栏下**状态卡固定成「统计 + 日报标题 + 最近一条 + 快捷入口」、列表不滚**（用户点名这块不要滚动条；`flex: 0 0 30px` 的 basis 必须写长度——只写 `height` 会被 `flex: 1` 的 0% 基数吃掉），只留一条是把高度让给待办；待办列表自己滚。**矮窗口不是一律整页滚**：`max-height: 1024` 且 ≥1280×860 时保持两栏、把倒数日挪到图表右侧（右栏只留人生/待办/状态，状态卡吃满剩余高度、快捷入口带分隔线做底栏；2026-10-19 修：931 高两栏右栏要 856、可视只有 674，拆三栏又太空）；720~859 高才拆三栏；只有 <1280 宽或 <720 高才整页滚动。滚动态必须把 `.v4-main` 放成 `auto auto` 并把 `.v4-commit-feed` 收回卡内滚动——否则 40 条提交会让 `1fr` 行按内容全展开、页面被撑到 2100+ px，右栏也被 grid 拉出大块空白；同时 App 给的 `.page.page-fit` 要一起放成 `height: auto`，只改 `.app-content` 的 overflow 没用，`.page-fit` 定高会让 `scrollHeight` 停在 `clientHeight`（量过，2026-10 真踩）。窄屏顺序靠 `.v4-side { order:-1 }` 保住「时间在前、今天在后」。
- **工具箱工作台铺满全屏**：App 外壳给 `TOOLBOX_TOOLS` 的页面多挂一个 `page-tool`，base.css 在 ≥1600 时 `.page.page-tool > .page { max-width: none }`——页内根节点通常也带 `.page`，会被「常规页 1760」再夹一次，2559 下左右各空 ~520（用户反馈「工具箱有些没适配全屏」就是它）。**工具箱首页本身也不再套 1760**（`#/toolbox` 的 `page-toolbox` 与工具页同口径铺满）；≥2100 时卡片固定 5 列，每组 5 张卡正好铺满一行，避免超宽屏只剩一半宽。页面自己的 `max-width: 1080/1200/1280` 也一并删掉（compare / upload / screenshot / memory / pdf2cad）：它们都是画布/工作区，宽一点更好用；常规内容页（记录 / 笔记…）仍保持 1760 的阅读宽度。**设置与关于同样全宽（2026-11-13 用户口径：没做全屏适配）**：设置页删掉 `.settings-page` 的 `max-width: 1080px`（外层本来就是 `page-fit`），关于页删掉 `.about-page` 的 `max-width: 860px` 并在 `App.jsx` 的 `WIDE_PAGES` 里登记（外壳加 `page-wide` → `.page.page-wide { max-width: none }`，否则 <1600 被 1280、≥1600 被 1760 卡住）；以后新增纯信息/配置页照此登记，别再写页内固定宽度。
- **动效只认令牌**（base.css 一处定义，别硬编码 `.14s`/`.16s`/裸 `ease`）：时长 `--dur-fast .15s`（反馈）`--dur .22s`（标准）`--dur-slow .3s`（位移/整块切换，对齐 antd `motionDurationSlow`）；缓动 `--ease`（标准）`--ease-out`（进场）`--ease-slide`（滑块位移，= antd easeInOut）；进场位移只有 `--enter-y 8px`。**通用关键帧 `fadeIn/fadeUp/pageIn/heroIn/popIn` 全站唯一真源在 base.css**（历史上曾寄生在 monitor.css，小窗拿不到）。进场只有两个来源：路由级 `.page-enter`（整页）与内容级 `.switch-enter`（替换占位/切页签、`display:none→可见` 会自动重放）；**同一个元素别叠两层淡入**。**选中态两套语言**：选择类（视图切换/筛选）＝主色实底白字（分段控件用 `components/SegTabs.jsx`，与 antd Segmented 同一动作语言；滑块 `.3s var(--ease-slide)`）；导航类（侧栏/设置左栏）＝主色淡底 + 左侧 3px 主色条。`prefers-reduced-motion` 由 base.css 全局兜底，不用每页各写。
- **浮层居中别用 `transform`（它会被按压反馈整条覆盖）**：`left:50% + transform:translateX(-50%)` 这种居中**会被任何写 `transform` 的状态规则覆盖**——最典型就是 base.css 的全局按钮按压反馈 `button:not(.ant-btn)…:active { transform: scale(.98) }`。踩过的坑（2026-10-15）：自动编排折叠胶囊 `:active` 一按就横跳半个身位、mouseup 落到画布、click 永不触发，用户看到的是「点好几次都打不开」；`.side-toggle` / `.tb-card` 当初被迫加进豁免清单也是同一个原因。**规矩**：浮层居中一律 `left/right:0 + margin-inline:auto`（配 `width:max-content`），别依赖 transform 定位；**别为了这一条把全局按压反馈改成独立 `scale` 属性**——首页 `.v4-btn`、SSH `.ssh-ai-fab`、命令面板 `.cmd-go` 等 6 处自己写 `:active{transform}`，全局换成 scale 会变成「scale × transform」双重缩放，等于修一处亏一片。**诊断口径**：`DOWN` 落在按钮、`UP` 却落在别的元素、`click` 只在共同祖先上触发＝典型的「按下瞬间目标自己移走了」，先查 transform/动画，别去怀疑事件绑定。
- **改动 CSS 的 `transition`/`animation` 前先想清楚**：批量替换时长/缓动时按逗号切分声明会把 `cubic-bezier(.22,.61,.36,1)` 从函数内部切开，导致整条声明失效——`opacity:0` + 动画揭示的元素（如首页 `.home-v4 .enter`）会**永久隐形**（2026-10 真踩过，整页空白）。改完必须机器校验：所有 `animation:` 引用的名字都能找到 `@keyframes`，且声明括号平衡。
- 按钮语义配色（全站统一，别自创）：页面主操作 `type="primary"`；卡片头/行内轻操作（刷新/编辑/展开）`type="text"` + `size="small"`；**破坏性操作（删除/清空/停止/移除）一律 `danger`**——实体按钮 `default+danger`、行内小操作 `text+danger`、确认弹窗用 `okButtonProps={{ danger: true }}`。「刷新」两档是约定不是漂移：工具栏用 default，卡片头用 text。
- **设置页控件语言（唯一一套，别自创；2026-10 收敛过一次，历史上混用了两套行语言）**：① **表单行只有一种**——`pages/settings/fields.jsx` 的 `SettingRows` / `SettingRow`（左标签 96px + 右控件，hint 在控件下）；`Field`（标签在上）**只**留给「控件本身占整行/很高」的块级编辑器：多行 textarea 模板、chips 网格、头像/封面、热键表。简单控件（开关 / 输入 / 数字 / 下拉 / 密码 / 路径）一律 `SettingRow`。② **控件尺寸一律 antd 默认**，`size="small"` 只给行内按钮。③ **宽度不写内联 `style={{ width: N }}`**，用 `.w-num`(96 短数字) / `.w-time`(104 HH:MM) / `.w-sm`(140) / `.w-md`(220) / `.w-lg`(320) / `.w-full`；不写就吃 `.sr-control` 自适应（输入 ≥200、下拉 ≥180、数字 ≥100）。单位与说明用 `<span className="sf-unit">`，**别用 antd `Space` 包宽度控件**。④ **按钮只有 antd 一种**：行内轻操作 `<Button size="small">`（图标-only 必须带 `title`）、行内确认 `<Button size="small" type="primary">`、卡片底部主操作默认尺寸 `primary`、破坏性 `danger`、选择型（模板/预设/时段）用 `PresetChips`；自绘的 `.set-mini-btn` 已删除，别再引入。⑤ **保存入口只有底部固定条那一个**（`.settings-foot`，随弹窗常驻、只有 `.settings-main` 自己滚动；顶栏 `.settings-top` 只留「设置」标题——2026-12 对齐参考样式，页头不再放保存按钮，也别再加第二处）。⑥ 文案：标签 2-6 字不带冒号句号，hint 一句话句末不加句号，placeholder 统一「请输入…」「留空则…」「例如 …」。⑦ **时刻字段一律 `TimePicker`（`format="HH:mm"`、`allowClear={false}`）**，写回就是 "HH:MM" 字符串——日报 `daily_time` / 周报 `weekly_time` / 热榜落榜 `fetch_time` / 自动化调度 `schedule.time` 全走它（2026-10 用户点单「不要让我手写」：手写框能存进任何字符串，还得靠后端 `_valid_schedule` 兜底报错）；开发日志提醒是 `HH:mm:ss` 的也已是 TimePicker。时长类（间隔分钟/小时）仍用 InputNumber。
- **终稿不许盖掉别人的改动**：`run_chapter_flow` 收尾写入前比对「库里正文」与「本次生成最后一次写入的值」(`live["mine"]`)，不一致＝生成期间有第三方改动 → 不覆盖、返回库里版本并记 `{type:"concurrent_edit"}` issue。live 写入本来就有这道闸，定稿不能没有。
- **前端轮询失败不许静默**：批量 `batch-status` 轮询连续 3 次失败就收尾（`running:false, done:true, error:'任务已不存在（后端可能重启过）'`）+ 报错提示；静默吞掉会让后端重启后面板永久「进行中」、所有入口永久禁用。`startPlanPoll` / `startFillPoll` / 单动作轮询都同款写法。
- **工具轨迹不许撑爆气泡**：`AiTurns` 默认只渲染**最近 6 条**工具行（`cap`，多余走「展开前面 N 条工具调用」；流式时正在跑的那步永远在视野内），参数摘要 `argsBrief` 只留 48 字（悬停显示完整参数）。CSS 上要三件套：ChatUI 的 `.Bubble` 上限是 32rem，必须收成 `max-width: 100%`（右栏只有 384px，否则气泡比容器宽）；`.Message/.Message-main/.Message-content/.ai-tool` 都要 `min-width: 0`（flex 子项默认不肯收缩，nowrap 参数的省略号不会出现）；`.nws-main .Bubble { overflow: hidden }` 兜住溢出。少任何一条，长参数都会溢到栏外。
- **看正文有「返回顶部」**：写作区用全站统一组件 `lib/ui.jsx` 的 `<BackToTop containerRef={editorScrollRef} threshold={160} />`（渲染在 `.nwx-main` 里、**不传 fixed**：滚动的是里面的 `.nwx-paper`，`.nwx-main` 已 `position: relative`，absolute 定位才不会随正文滚走；`fixed` 会 Portal 到 body 反而没法用页面级样式收位置）。位置由 `.nwx-main .back-to-top { right: 18px; bottom: 54px }` 压在底栏之上、右栏 AI 助手左侧。别自己写第二个回到顶部组件。
- **AI 写正文时视野跟着往下走（跟写）**：正文有两条落地路径——① 服务端每 ~2.5s 写库，页面 `quiet` 拉回来后经 `initialBody` 灌进编辑器（`ChapterEditor` 那个 `val` 驱动的 effect）；② 前端 `runAi` 的流式（`gen_chapter` / `continue`）走编辑器 API 的 `stream()`，**直接插 Tiptap 文档、不经过 `val`**。两条都要跟，所以：`stream()` 里插成功就地 `toBottomRef`，`val` 变长的 effect 里再跟一次。规矩：**只在「正文变长」时跟随**（智能体只改设定/伏笔那几拍不许拽视野）；`stickRef` 记用户是否贴底（离底 >90px 即暂停，滚回底部自动恢复，挂载时先按真实位置同步一次）；暂停时由 `.nwx-main .nwx-follow` 药丸提供「回到最新」（`edApiRef.current.follow()`）。`aiFollowing = chatWriting || aiRunning`。别改成「定期无脑拉到底」。
- **AI 更新提醒必须实时（`quiet` 不许压掉变更检测）**：跟写那一拍（每 ~2.5s 的 `load(..., {quiet:true})`）以前直接 `return`，于是「改了什么」只能攒到收尾或切章才一次抖出来（真实反馈）。现在 `quiet` **只压冲突弹窗**，快照 diff / 原位闪烁 / 通知照跑。**提醒只有一处**：右上通知卡（`components/AiUpdateNotice.jsx`）——原来纸面上还有一条「AI 变更条」（`AiChangeBar.jsx` + `.ai-changebar*` 样式），与它信息完全重复且压住正在写的正文，已删除，**别再往回加**。通知用**固定 key `ai-chg` 就地更新**（忙时 `duration:0` 常驻 + 顶部流动进度线 + 脉冲点，收尾换成「AI 更新完成」+ `duration:6` 自动淡出），避免每拍弹一张刷爆右上角。卡片结构：类型标签（`.ai-upd-kind` 按 kind 上色）+ 文本 + 增减上色（`.ai-upd-delta.up/.down`）+ 「去查看 / 知道了」两个明确动作（只靠"点整张卡"没有可发现性）。改这块时别再把 diff 塞回 `if (quiet) return;` 后面。
- **创作说明与多方案**：`review`/`verify_chapter` 输出可选 `note`（一句话创作取舍）→ 并进 `_review_and_persist` 的 summary（只进消息/通知，**绝不进正文**）；选区改写「重新生成」把上一版收进 `selVariants`（最多 4 版）——结果卡可「‹ 上一版」切回比对，重生成不丢稿。会话侧：空会话显示 `suggestions`（health 风险前 3）；用户说「以后都…」给「存为偏好」chip。
- **输入条工具行不许把发送/停止键挤出去**：右栏只有 384px，`.nws-cbar`（`/ 指令` + 讨论 + 思考 + 模型 + 圆形键）本来接近满宽——2026-10 连续踩两次：加「讨论」chip 后圆形键被挤出卡片（生成中**看不见暂停按钮**）；把标签写成「讨论/讨论中」切换又因为**变宽 12px** 顶溢出、键掉到第二行（都来自真实反馈）。规矩：圆形键放在 `.nws-cfoot`（左＝工具行 `flex:1 1 auto`，右＝键 `flex:none`）——**键永远钉在右下**；`.nws-cbar` 必须 `flex-wrap: nowrap`（换行会让「模型」掉到第二行，用户要一排）＋ 中间的下拉 `flex: 0 1 auto; min-width: 56px` ＋ `.ant-select-selection-item` 内部省略（**别写 `flex: none`，那会让它顶到换行**）；开关类 chip 的标签宽度必须恒定（激活只变色，用 `.nws-chip.on`），别在点击时改文字长度。加新 chip 前先算一遍宽度预算（选择器按 84/100 给）。圆形键的「运行中」判定是 `job || externalBusy`：**工作台自己跑闭环**（`aiRunning`，不经过会话 job）时也必须是停止键，`onStopExternal` 由工作台传（`stopAiRef.current = true`）。
- **设置表单的布局红线**：两列网格一律写 `minmax(0, 1fr)`（`1fr` 的隐式 `min-width` 是 min-content，长控件会把轨道顶宽 → 两列不等宽并溢出容器）；**别用 antd `Space` 包 `width: 100%` 的控件**（Space 子项是 `flex: none`，宽度会塌成 0，AI 设置的「模型名」输入框就这么消失过）——用 `.llm-inline`（控件 `flex: 1 1 auto; min-width: 150px`，按钮 `flex: none`）。
- **`aspect-ratio` 会被 `flex-shrink` 压掉（定高 flex 容器里的隐形坑）**：`flex-shrink` 默认是 1，纵向 flex 容器一旦是定高（如 `flex: 1` + `min-height: 0`），里面的子项就会被压缩——`aspect-ratio` 只决定**首选**高度，压不压得住看 `flex`。2026-10 真踩过：录制页 `.rec-mon-list` 定高 604px，`.rec-mon` 默认收缩，两张屏幕卡片各被压到 282px，`.rec-mon-shot` 的 `aspect-ratio: 16/9` 被压成 **3.66:1**（871×238），`object-fit: cover` 再裁掉上下 → 用户看到「预览被拉伸、显示不完整」。更隐蔽的是：被压扁后内容永远不溢出，容器的 `overflow-y: auto` **永远不会滚动**——「能滚」这个设计意图直接失效。规矩：**放在定高 flex 容器里的、靠 `aspect-ratio` 定高的子项，一律写 `flex: none`**；`<img>` 用 `object-fit: contain`（宁可留边也不裁画面），比例本身按**真实数据**内联写（`style={{ aspectRatio: \`${w} / ${h}\` }}`），别在 CSS 里写死 16/9——16:10、带鱼屏、竖屏都会被拉伸一次。同一条也适用于「网格里的固定比例块」（`.fl-tile`）：grid 轨道是 auto 才安全。`tests/test_record_preview_layout.py` 锁住这套契约（含构建产物是否跟上源码）。
- **AI 输出正文必须走共用渲染**：`components/AiText.jsx` 的 `AiText`/`AiFoldText`（Markdown 用 `markdown.jsx`，含流式光标与超长折叠、样式 `.ai-text`）。生成过程浮窗 `AiChatBubble`、SSH AI 助手都用它——**别再直接 `<div>{text}</div>` 输出模型文本**，否则 `**加粗**` 会原样显示（报告页渲染 Markdown、对话里不渲染的历史不一致就是这么来的）。工具轨迹条 `AiTimeline.jsx`：新工具必须补进 `TOOL_META`（否则显示英文原名），参数摘要走 `argsBrief()`（空 `{}` 不显示、JSON 转 `key=value`），运行中显示转圈 `live` 态。
- **笔记/日报的代码块统一走 `components/NoteCodeBlock.jsx`**：lowlight 语法着色 + Mermaid 代码块预览（`mermaid` 动态 import、`securityLevel:'strict'`）；`TiptapEditor` 里关掉 StarterKit 的 `codeBlock` 再注册它，别在各页另写第二套 Markdown 代码块渲染。Mermaid 源码保持纯文本，不做 highlight.js 上色。**粘贴纯文本时**由 `lib/markdownPaste.js` 判断是否像 Markdown（标题/列表/围栏/表格/链接等）；像就交给 TipTap 的 Markdown parser 转成文档，代码块内粘贴与带结构 HTML 的富文本粘贴都跳过，避免把普通文本/代码注释误当 Markdown。

## 周期报告（`#/reports`）与 Git 项目分类

- **导航与页面职责**：报告是一级菜单（日常组，紧跟记录），**记录页只留日报 / 开发日志**。旧 `#/generate`、`#/records?tab=weekly` 在 `routes.js.parseHashRoute` 重定向到 `#/reports?kind=weekly...`；报告页是 `pages/ReportsPage.jsx` + `features/reports/`（报告库 / 工作台 / AI 精修 / 范围选择），不要再把周报塞回记录页，也不要新增第二套报告预览弹窗。周期类型、报告库、生成/精修/邮件/归档都只在这个菜单里。
- **周期唯一口径 `vigil/report_period.py`**：周报 period=周一日期，月报=`YYYY-MM`，季报=`YYYY-Qn`，年报=`YYYY`；区间、归一化、上一期、下级周期全从这里取，API/构建/调度不许自己算月份天数或季度边界。旧链接带完整日期时归一到所属周期。构建实现落在 `reports_periodic.py`（月/季/年）、`reports_prompts.py`（提示词文本），`reports.py` 只保留 LLM 调用与编排；`reports_build.py` 保持日/周与 git 收集，不反向 import 周期模块。
- **项目分类**：`report_projects.category` 只接受 `work | personal`（默认 `work`，老库迁移不变）。个人项目**仍同步提交、仍出现在 Git 页与日报**，但默认不进自动周/月/季/年报；手动生成可选任意项目（含个人）。未归属项目（含已删除项目的孤儿条目）的手动记录**始终计入**，否则用户随手记会莫名消失。
- **范围与元数据**：生成接口支持 `scope=work|all|custom` + `project_ids`；默认 `work`。自动报告固定 `work`。`reports.meta` 存本次范围、实际引用的下级报告、覆盖缺口、渲染来源（`llm/template`）与素材来源（`raw/reports/mixed/digest`）；旧报告 meta 为空时界面显示“范围未记录”，不要假装当时选过范围。分类变更不回溯已存档报告，重新生成才按新分类。
- **长周期分层汇总**：月报用当月原始条目（按项目去重、确定性 cap）；季报优先引用 **3 份范围一致的月报**、年报优先引用 **4 份季报**（只取下级报告的「工作正文」段，不把概览/待办/风险再嵌一遍）；缺失或范围不一致（含项目后来改成 personal）时用原始记录摘要兜底，并在 `meta.coverage` / 界面标出。`_scope_compatible` 对 work/all 比较口径、对 custom 比较精确 id 集合，别只比 id 快照。
- **自动生成**：周报沿用 `weekly_day/weekly_time`；月报次月 1 日、季报下季首日、年报次年 1 月 1 日，默认 09:00。四类各有 `*_enabled` 开关，默认开；月/季/年按「当前周期首日 + 时刻」判定并支持启动补跑，已有存档不覆盖，邮件沿用 `email_enabled`。周报原有「上一完整周」口径不变。**调度编排在 `vigil/report_auto.py`**（scheduler 只注入 fired/mail 回调），没有数据的周期不造空归档；新增报告周期时同步这里与 `report_period.sub_periods`。
- **设置五步契约**：`report_settings` 合并 `REPORT_DEFAULTS`（周/月/季/年的 enabled/time/template + 邮件），`api/settings._save_report_settings` 校验时刻与模板长度，`SettingsPage.doSave` 的 `report` 段是手写清单，新增字段必须同时补。**设置页已拆成 `DevlogPanel` + `ReportsPanel`**：周期报告页顶部类型切换只显示当前类型，自动生成/模板/`llm_by_kind[kind]`（连接、模型、文风、写作要求、样例、分段）全部按类型独立；开发日志走 `devlog.llm`，不再复用 `report.llm`。旧的共享 `report.llm` 由 `Storage._migrate_report_llm_split` 一次性复制到四类报告与开发日志（marker `llm_split_v1`，旧 `model` 不复制），UI 深链 `report-ai`/`weekly` 别名到 `reports`。按类型的合并/归一化在 `vigil/report_llm.py`（`report_kind_llm_config` / `devlog_llm_config` / `normalize_llm_overlay`），`settings_contract.llm_config` 只负责连接解析；新增类型时同步 `REPORT_LLM_KINDS`、`reports_prompts.DEFAULT_EXAMPLES` 与设置页类型表。
- **测试**：周期边界/闰年/季度跨年、分类过滤、自定义范围含个人、月报→季报分层与 personal 回退、自动补跑、API counts/meta、设置 payload 与前端注册契约分别在 `tests/test_report_period.py`、`tests/test_reports.py`、`tests/test_scheduler.py`、`tests/test_settings_payload.py`、`tests/test_frontend_registry.py`。

## 更新日志（`#/changelog`）

- **数据单源 `frontend/src/features/changelog/releases.js`**：`RELEASES` 倒序（最新在前），每条 `{ version, date, title, milestone?, sections }`，`sections.kind` 只允许 `new / improve / fix`。页面 `pages/ChangelogPage.jsx` + `styles/changelog.css` 只负责渲染，**别在组件里再抄一份版本清单**。
- **维护口径**：每次发版把当前版本对应的条目补在最前（写用户能看到的变化，不写提交号与内部重构）；历史条目只补不改；`milestone` 留给大版本节点（1.0.1 / 2.0.0 / 2.1.0 / 2.2.0 / 2.3.1 这类）。首条 `version` 必须与 `vigil/__init__.py` 的 `__version__` 一致——`tests/test_frontend_registry.py` 会校验；版本号升了却忘写日志会先红在这条测试上。
- **入口与未读红点**：顶栏右上角 `TopBar` 的历史图标（`HistoryOutlined`，紧挨 GlobalSync）进入；红点由 `localStorage.vigil_changelog_seen` 与当前 `appVersion` 对比得出，**进过页面（任意入口）即标记已读**，不是每次启动都提醒。新增页面入口仍按「新功能入口注册清单」补齐 `launcher.py` / `CommandPalette.jsx` / 关于页 / README。
- **不自动从 git log 生成**：提交信息面向开发（含重构、测试、构建），更新日志面向用户；人写一遍才能说清「这次能看到什么」。发版流程同步写在 README「发布新版本」。

## 密码管理（`#/passwords`）

工具箱工具页。领域在 `vigil/passwords.py`（scrypt KDF + AES-256-GCM、解锁会话、空闲锁定、条目编解码），存储是 `vigil/storage/passwords.py` 的 `password_vault` / `password_entries` 两表（**库里没有明文**），HTTP 在 `vigil/api/passwords.py`，页面 `frontend/src/pages/PasswordsPage.jsx` + `frontend/src/features/passwords/`（`EntryModal` / `PasswordRailItem` / `PasswordDetail` / `passwordGen.js` / `view.js`），样式 `styles/passwords.css`。

- **安全边界不许破**：主密码经 `hashlib.scrypt` 派生 256-bit 密钥，密钥只存 `_SESSION` 进程内存（`IDLE_SEC=600` 空闲清除，进程重启即锁）；主密码不落库、不写日志。每条条目 JSON（标题 / 账号 / 密码 / 网址 / 备注 / 标签）整体 AES-GCM 加密后存 blob，AAD 绑定条目 id；换主密码用 `Storage.transaction()` 整批重加密，任何一条解不开就中止、不半途改库。
- **明文接口收窄**：`GET /api/passwords/items` 只下发标题 / 账号 / 网址 / 标签 + `has_password` / `has_notes` 布尔标记，不含密码与备注；复制 / 查看密码走 `POST …/<id>/reveal`，**查看备注 / 编辑才按需 `GET …/<id>`**（详情面板不自动拉明文，取回后只保留 `notes` 文本），前端明文显示 20 秒后自动隐藏。**别把 password 加回列表**。密码库**故意不接 `/api/search`**（页面搜索只在解锁后的内存列表里做），别把它加进全局搜索。
- **界面是保险库分栏**：左侧条目按第一个标签分组（`PasswordRailItem`，只负责选中，单击选中 / 双击编辑），右侧 `PasswordDetail` 是唯一操作面（账号 / 掩码密码 / 网址 / 按需展开的备注 / 编辑删除）；切换条目会清掉已显形的密码与备注，筛选或删除让选中项消失时自动落到第一条。别退回单列大卡片列表。
- **只允许本机**：`app.py` 的 `_api` 对 `/api/passwords` 前缀做回环守卫（`127.*` / `::1`），即使 `--host 0.0.0.0` 也不放行——否则已解锁会话会被同网段读走。改路由前缀时连这条一起看。
- **缺依赖不降级成明文**：`cryptography` 是密码库的硬依赖（`requirements.txt`），缺包时 status `crypto:false` + setup/unlock 503 + 页面给安装提示；KDF 仍只用标准库。**绝不允许 fallback 到 base64 / DPAPI-only 或明文落库**。
- **会话生命周期**：离开页面主动 `POST /lock`；页面重载 / 重进时若 status 仍是解锁态，先 `POST /lock` 再要求输入主密码（刷新不能绕过「离开即锁」）；解锁期间每 60s 查 status，后端空闲锁定后切回解锁页；错误解锁统一 401「主密码不正确」（不区分损坏 / 密码错），日志不带任何秘密。自动化 / 同步等域不许直接调 `passwords` 的条目接口。
- **注册清单**（新增页面固定七步）：`routes.js` 的 PAGES / TOOLBOX_TOOLS / parseHashRoute、`App.jsx` 的 lazy+fit+render、`ToolboxPage` 卡片、`launcher.ACTIONS`、`CommandPalette` 的 `go-passwords`、`AboutPage`、README；后端路由在 `api/__init__.py` 的 routes 表；`tests/test_passwords.py` 锁加密边界、API 与前端注册契约。

## JSON 工作台（`#/json`）

工具箱里的本地 JSON 工作台：左 CodeMirror 编辑、右「树 / 查询 / 转换 / 校验 / 统计」，另有「结构对比」「批量处理」两个模式。页面 `frontend/src/pages/JsonPage.jsx` + `frontend/src/features/json/`，样式 `styles/json.css`（骨架/编辑器）与 `styles/json-panels.css`（右栏面板/对比/批量）。

- **解析唯一实现是 `features/json/core/parse.js`**：手写解析器同时收集重复键、超过 2^53 的整数、精确行列号；`lenient` 只允许 `//` / `/* */` 注释与尾逗号（**不认单引号**，那会把一半非法配置悄悄放进来）；JSONL 自动识别条件是「整段不是合法 JSON，且第一行本身是合法值」，`jsonl=true` 时强制逐行。**别再写第二个 JSON.parse 包装层**——树/查询/转换/批量都用这一份结果。
- **路径与查询**：`core/path.js` 是树、Schema 错误、树内改值共用的路径语法（`$.a[0]['b.c']`）；`core/jsonpath.js` 是查询面板的唯一实现，支持递归下降、通配、切片、联合与过滤表达式，**不实现脚本表达式 / eval**。查询结果里的「替换左侧」是显式用户动作，页面会给撤销 toast。
- **转换**：`core/convert.js` 单向 JSON→YAML/CSV/TSV/TS 接口/JSON Schema(draft-07)/JSONL；YAML 对歧义字符串一律 JSON 双引号兜底，CSV 默认点号扁平化、数组保留成 JSON 字符串。转换结果不落库，替换左侧同样走撤销。
- **结构 diff**：`core/diff.js` 按对象键并集递归；数组优先按唯一 `id` 对齐，其次原始值 LCS，最后按下标；上限 2000 条并显式 `truncated`。它和「内容对比」不是一回事（那边是字符级文本 diff）。
- **大文件（>32MB）**：页面不进浏览器解析，走 `vigil/tools/json_tools.py` 的流式状态机（`POST /api/json/large`）：逐块读 UTF-8、逐字符校验、同目录临时文件 + `os.replace` 原子写盘；自动输出永远追加 `(1)` 不覆盖，显式另存为才允许 overwrite。**不要把它改回 `json.load` 整树读入**（大文件内存会炸）；`duplicates_checked=false` 表示超过 20MB 没建键集合（UI 显示「未检测」，**不能显示 0**）。
- **前端大文档**：`useJsonDoc` 在 1.5M 字符以上切 worker（`json.worker.js`），32M 字符以上只回传统计/错误、不回 data；树/查询/转换在页面侧关闭并显示说明。worker 不可用时小文件同步兜底、大文件明确报错，不静默。
- **树视图**：`JsonTree.jsx` 懒加载 + 每容器分块 200 个孩子；搜索全树但有 300k 节点上限；就地改值只支持字符串/数字输入、布尔切换，**JSONL 模式禁止改值**（否则会把 JSONL 序列化成数组）。改值/替换文档后统一「格式化整篇 + 撤销 toast」。
- **面板状态不能丢**：右栏五个面板**全部保持挂载**，用 `.json-panel-wrap.on` 切显隐——条件渲染会在切页签时清掉查询表达式、转换目标、Schema 文本。新增面板按同一方式挂进 `json-panel-wrap`。
- **文件页「发去 JSON 处理」**：`FilesPage` 的 `sendByKind('to-json')` 收 `.json/.jsonl/.ndjson`，经 `sendToRows` 带 `?in=` 到本页；单个直接载入，多个进批量队列，>32MB 的条目保留本地路径交给批量后端。读路径先过 `allowUserPath`，写路径过大文件 API 的 `_reject_write`。
- **验证**：纯函数 `cd frontend && node --test src/features/json/core/core.test.js`；后端 `python -m unittest tests.test_json_tools`；界面改动跑 `npm run build`（check-jsx + 构建），再用 CDP 在 1394×984 / 1280×768 / 2559×1392 与深色主题下验收（编辑、错误态、树内改值、查询、转换、Schema、结构对比、批量、大文件）。
- **注册清单**：`routes.js` 的 `PAGES` / `TOOLBOX_TOOLS` / `parseHashRoute`、`App.jsx` 的 lazy/fit/渲染、`ToolboxPage` 卡片、`launcher.ACTIONS`、`CommandPalette` 的 `go-json`、`AboutPage`、README；`tests/test_json_tools.JsonWorkspaceContractTest` 用文本契约钉住这些入口与布局约束。

## 全局启动器内容识别（`quick` / `Ctrl+Alt+D`）

启动器不再只吃搜索词：粘贴 JSON、截图图片、资源管理器复制文件或直接拖入文件时，输入框下方自动出现「内容卡 + 工具动作」。

- **唯一识别实现是 `vigil/launcher_content.py`**：`clipboard_content()` 按剪贴板序号读一次（文件 > 图片 > 文本），`detect_content()` 判断 JSON / JSONL / CSV / TSV / URL / 代码 / 长文本 / 文件路径；`TOOL_SPECS` + 扩展名表是工具分流的唯一注册表。前端只按 `tool` 映射图标和徽标，**不要在 Launcher.jsx 再写一份扩展名表**。
- **自动读剪贴板**：启动器每次呼出（`vigil-reshow` 或首挂载）自动扫一次；只读不写、不联网。短普通文本不弹卡（避免搜一个词就出现内容卡），JSON / URL / 代码 / 多行 / 文件才会。用户点卡片 × 后，同一剪贴板序号不再自动弹（`vigil_launcher_clip_dismiss`）。
- **粘贴/拖放**：`onPaste` 先读系统剪贴板；桌面端图片与 CF_HDROP 路径都能直接拿到。拖入文件走 `POST /api/launcher/import`（裸字节流到 `%TEMP%/vigil-import`）换路径；图片/任意文件再由 `/api/launcher/detect` 统一识别。**粘贴普通搜索词要落回输入框**，不能把所有粘贴都当内容。
- **交接**：动作是普通结果（`kind=content-open`），`↑↓/Enter` 照旧；`launcher_content.execute_content()` 负责：文件路径校验 + `FileStreamsMixin.allow_user_path` → `#/工具?in=...`；文本/图片先暂存到 `%TEMP%/vigil-import`（读放行目录，1 天 TTL）→ 同一交接；CSV 动作在服务端按首行表头转 JSON；代码/长文本可新建笔记；URL 走系统浏览器；二维码文本走 `#/qr?text=`。**不要再开第二套跳转/暂存逻辑**。
- **界面**：内容卡只占一行（图标/缩略图 + 标题/大小 + 预览 + ×），有识别结果时列表**只展示相关动作**，不把默认页面入口堆在下面；开始输入或点 × 就回到普通搜索/默认入口。CSS 在 `styles/quick.css` 的 `.lc-content*` 与 `.lc-drop`。
- **测试**：`python -m unittest tests.test_launcher_content tests.test_launcher`；改识别/分流先补这一份。前端改动跑 `npm run build`，启动器窗口 660×540 验收。

## 启动器自动化匹配（`quick` / `Ctrl+Alt+D`）

- **匹配口径**：`launcher.search_auto_tasks` 按 `auto_tasks.name / goal / 节点标题` 匹配，多词要求全部出现（可分散在三个字段），单字符只认名称前缀（否则 goal 里带该字的所有任务会刷屏）。命中结果 `kind=auto-run` 置顶，标题「运行自动化：<任务名>」，副标题带调度与上次结果。
- **不要拿剪贴板正文去猜任务**：自动化任务没有输入参数契约，把粘贴的正文匹配成某个任务再直接跑，用户会以为内容被喂进去了。内容识别只做工具分流（见上节），任务匹配只认搜索词。
- **执行链**：`launcher.execute(storage, item, scheduler=...)` → `start_auto_run(trigger="launcher")` → `scheduler.submit_auto_run`；`launcher` 属于显式手动触发（`Scheduler.MANUAL_TRIGGERS`），停用任务也能手动跑。提交失败必须收尾 run 行，不能留 running 僵尸把任务锁死。
- **两条执行入口都要传 scheduler**：`api/launcher.py` 用 `self.scheduler`，桌面桥从 `api_holder["api"].scheduler` 取；漏传时启动器会明确报「调度器未就绪」，不许假装成功。
- **深链**：返回 `#/auto?task=<id>&run=<id>`，`routes.js` 解析、`AutoPage` 打开对应任务并接上这次执行的轮询；`linkedTaskRef` 防列表刷新重复打开，离开详情时把 hash 清回 `#/auto`。`AutoRunView` 的 `launcher` 触发显示为「启动器」。
- **测试**：`tests/test_launcher.AutoTaskMatchTest` 锁名称/需求/节点标题匹配、命中置顶、重复执行拦截与手动触发口径；改这块先跑它。

## SSH 终端（`#/ssh`）

- **未连接空态直接显示已保存服务器列表**（`SshPage` 的 `.ssh-hosts` + `SshHostRail`，`showNew={false}`，新建按钮在卡头）：分组 / 搜索 / 最近连接 / 在线状态、点主机即连，不要再改回一条居中欢迎语。没有主机时才显示「还没有保存的服务器」CTA。
- 没有会话时右侧坞自动隐藏（`panel-closed`），PageHead 也不显示坞开关——否则空坞会压在主机列表上。`dockOpen` 仍保留用户偏好，连接后按原选择恢复。
- 主机数据仍只来自 `/api/ssh/hosts`；欢迎列表复用 `SshHostRail`，**不要写第二套主机行/编辑删除**。
- **SFTP 拖放上传走「前端字节暂存」而不是文件路径**：WebView2 的 drop 事件不暴露本机绝对路径（`File.path` 恒 undefined，Electron 才有；`webkitGetAsEntry().fullPath` 是页面内虚拟路径，后端 `os.path.exists` 必然落空，历史 bug 就是把它当路径发上去、回「没有可上传的文件」）。现在拖入的内容按相对结构流到 `POST /api/ssh/sftp/stage`（落 `<数据目录>/tmp/ssh-drop/<root>/<rel>`，`ssh_tools.safe_stage_rel` 逐段净化、单文件 2GB），换回暂存路径后走既有批量上传 job；job 收尾 `cleanup_stage_paths` 只删暂存树（commonpath 判定，真实用户路径绝不碰），前端中途放弃（超 800 个文件 / 网络失败）走 `DELETE /api/ssh/sftp/stage` 清半棵。单次上限 800 个文件，再多提示用「选择文件夹」按钮（真实路径零拷贝）。前端在 `frontend/src/features/ssh/dropStage.js`，别再退回 `fullPath` 假路径。
- **终端右键 = 菜单不是直接复制（2026-11-13 用户口径）**：主窗 `SshTermView` 右键弹 `features/ssh/TermContextMenu.jsx`（复制 / 粘贴 / 问 AI / 解释这段），复制只是菜单项之一；`termCopy.bindTermContextMenu(box, getTerm, onMenu)` 传 `onMenu` 即菜单、不传保持旧的「右键即复制选区」——快捷小窗 `SshQuick` 刻意不传（小窗第一原则是快），别两边改成同一种。问 AI / 解释这段复用 `askReq` 通道（`mode=fill` 预填、`mode=ask` 直接发），落到右侧 `SshAiPanel`。**「选中即问」浮标（`.ssh-sel-chip`）已整体删除（2026-11-13 用户口径：没点右键时不许冒出问 AI / 解释这段）**——选择类动作只认右键菜单，别再往终端上加悬浮按钮。
- **SSH 连接和传输**：主窗和快捷终端按已保存主机 ID 对应的 `host_key` 匹配会话，标签仅用于显示。上传和远端编辑统一走 `ssh_transfer.staged_remote`，不允许先删原文件。下载目录在任务中展开一次，超限必须明确失败。外部编辑器无活动任务时停止轮询，断线或写回失败保留本地副本。
- **远端文件编辑两种形态（2026-11-13 用户口径「双击打开、保存自动替换」）**：① **双击文件 = 内置编辑器**（`features/ssh/SshFileEditor.jsx`，CodeMirror + 按文件名匹配语言包，经 `lib/codeLang.js` 与文件页预览共用一份；Ctrl+S / 保存写回，脏状态关窗要确认，Esc 捕获阶段拦截防全局返回）；② **右键「用系统编辑器打开（自动回传）」**：后端下载副本到 `<数据目录>/tmp/ssh-edit/`，`os.startfile` 用默认程序打开，`sftp-edit-watch` 线程 1s 一拍按「签名变化且连续两拍一致」判定保存，自动 `sftp_write_file` 回传；前端每 2s 轮询 `/api/ssh/sftp/edit/watches` 弹「已自动回传 / 失败」并刷新目录。**读写口径**：只接 UTF-8 文本、单文件 2MB（二进制 / GBK / 超大明确报错让用户下载），写回走 `expect_mtime` 冲突检测（远端被改过 → 409，前端确认后才 force 覆盖）+ 临时文件 `posix_rename` 原子替换 + 保留权限；监视闲置 2 小时且确认无改动后删除本地副本。接口：`POST /api/ssh/sftp/read|write`、`POST /api/ssh/sftp/edit/open`、`GET /api/ssh/sftp/edit/watches`。测试在 `tests/test_ssh_sftp_upload.SftpEditTest`（含自动回传用例）。
- **SFTP 文件行图标 = 文件轮廓 + 格式徽标（2026-11-13 用户口径：「图片要显示图片格式」）**：目录固定 `FolderFilled`（主色），文件用 `lib/fileIcons.jsx` 的 `<FileTypeIcon name>`（自绘 SVG，20~21px）：图片/文档/压缩包/代码/音视频在文件轮廓底部画彩色格式徽标（PNG / JPG / WEBP / PDF / DOCX / ZIP / SH / MP4…），纯文本（txt/log/conf…）是带文本行的文件页，未知扩展名是空白轮廓；徽标色取自设计令牌（`.ssh-fm-row .c-name .ico.plain`）。扩展名注册表是唯一实现，文件页 `fmShared` 的 `CODE_EXTS` 也从这里引；**别再在 SSH 面板里写统一 `FileOutlined`、第二份扩展名表或退回纯色方块图标**。
- **同一台服务器可开多个终端窗口（2026-11-13 用户口径）**：后端 `ssh_connect` 本来就一连接一会话（不按 host 去重），限制只在前端 `connectHost` 的「已连接就复用」；现在默认点击已连主机仍复用（切到已有会话），主机行 hover 操作区的 ⧉ 按钮（`SshHostRail.onNewWindow`）显式 `{ newWindow: true }` 再握手一次，同一台可开任意多个；重名标签在页签条上按顺序带 `· 2`、`· 3` 序号，主机行「已连接」显示 `×N`。在途防重仍按 host id（连点不会连开两个）；`payloadsRef` 按 session id 存载荷，断线重连各自独立。
- **AI 运维助手只有一个可见入口：右下角悬浮小人（`.ssh-ai-fab` + `EyeTracker`，2026-11-13 用户口径）**——PageHead 不再放机器人按钮（和悬浮球重复，用户点名去掉）；键盘入口 `Ctrl+K` 命令面板里的「AI 运维助手」保留。打开面板后悬浮球隐藏（`aiOpen`），关闭在面板自己的 ×。别再往顶栏加第二个 AI 按钮。
- **上传是本地串行队列，不是单槽（2026-11-13 用户反馈「上传目录后又传文件，怕把目录顶掉」）**：后端每个上传 job 本来就独立，但前端以前只有一个 `uploadJob` 槽位——第二次上传会把第一条的轮询停掉（后端还在传，界面丢了进度、取消也取消不到）。现在 `SshPage` 用 `uploadJobs` 队列 + `pumpUploadQueue`：运行中的那条保持不动，后加的任务显示「排队中」（TransferBar 认识 `queued/starting`），前一个完成/取消/失败后自动接上；`TransferBar` 的取消回调传的是 **job 对象**（不是 kind），多条同类型传输才分得清。**串行而非并发**：同一台服务器共用一条 SSH/TCP，并发上传互相抢带宽、列目录更慢。**浏览走专用 SSH 连接（2026-11-13）**：`sftp_list` / `sftp_read_head` / `sftp_read_file` / `sftp_write_file` / 新建改名删除改权限统一走 `_browse_channel()`——会话懒建第二条 TCP（`session.browse_client`，复用同一套凭据、超时 6s、复验主机指纹），上传下载仍走主连接；原因是同一条 TCP 上大块数据会把 channel-open/listdir 小包堵在发送缓冲后面（FileZilla/WinSCP 同思路）。第二条连接建不起来时（服务器 `MaxSessions`/二次认证限制）退避 `BROWSE_RETRY_SEC` 并**回落主连接**，此时 `_priority_io()` 门闩让上传暂停下一块、先等 80ms 排空缓冲。新增交互型 SFTP 操作走 `_browse_channel`，别直接 `_sftp`（那是传输用的）。契约在 `tests/test_ssh_sftp_upload.py` 的 `PriorityIoTest` / `BrowseConnectionTest` / `UploadQueueContractTest`。

## 文件管理（`#/files`）与本地搜索

工具箱工具页。业务在 `vigil/tools/file_manager.py`（浏览 / 操作 / 预览读取 / 批量改名计划 / 查重），HTTP 在 `vigil/api/files.py`，索引域在 `vigil/file_index.py` + `vigil/storage/files.py`（门面）+ `vigil/storage/index_store.py`（独立库真身），搜索小窗 `search-quick`（`hotkey.FEATURE_SEARCH`，默认 `Ctrl+Alt+F`）。改这块先读下列硬约束：

- **删除一律走回收站**（`SHFileOperationW` + `FOF_ALLOWUNDO`，可还原）；网络 / 光驱位置**整单拦下**、显式确认（`permanent=true`）才永久删，`delete_items` 全量预检、不做「删一半」。拒写闸两层：结构区（盘根 / Windows / Program Files / ProgramData / `$Recycle.Bin`）在 file_manager 的 `refuse_reason`；凭据区（`auto_graph.path_is_sensitive`）+ 日迹数据目录根在 **api 层组合**——写路径只有 `api/files.py` 一个入口，两层合起来才是完整闸门。
- **读放行 = 会话级目录白名单**（`web_streams.allow_fm_dir`；files API 的 `_reject_read` 与 `/api/files/raw` 流分支共用 `files_read_allowed`）：文件页浏览过的目录可直接预览/流式读；单个文件放行走既有 `/api/paths/allow`（「发去工具」交棒前先调 `allowUserPath` 再跳 `?in=<路径>`，目标页消费后 `stripInParam` 清参）。**索引根 = 用户授权的搜索范围**：`files_search` / `files_index_status` / 索引配置接口都会把根登记进放行名单（`_allow_index_roots`）——搜索出的文件按定义都在根下，不登记的话搜索小窗点结果/定位全 403（2026-10 真实反馈）。别把判定分叉成两套。
- **用户内容响应必须带安全头（2026-10 同源 XSS 整改）**：`web_streams` 所有用户内容分支（笔记附件 / `/api/files/raw` / 视频文件 / pdf2cad、compare 上传件 / 头像 / 封面…）统一走 `_user_content_headers`——`X-Content-Type-Options: nosniff` + `Content-Security-Policy: sandbox`，**可执行内容（svg/xml/html，MIME 与扩展名双判）强制 `Content-Disposition: attachment`**（`<img src>` 渲染不受 attachment 影响、内嵌预览不坏；挡的是「顶层导航到 .svg 直链 → 脚本在 127.0.0.1 源内执行 → fetch 走明文 Key」这条攻击面）。`/badge*.svg` 与 `_static_file` 是自家生成内容不加；新增流式分支**必须**过 `_user_content_headers`，别再裸 `send_header("Content-Type", …)`。
- **file_index 的唯一写者是索引器**（`file_index.scan`，含手动重建 / 定时增量 / 操作后热更新 `reindex_paths`/`drop_paths`）：主表 + `file_fts`（名称/拼音）+ `file_content_fts`（正文前 64KB）同事务双写（FTS 行以 rowid = 主表 id 关联，**不设触发器**）；增量按 `(size, mtime, is_dir, has_content, 有拼音?)` 快照比对（v3 起正文在 FTS、主表只有 `has_content` 标记），**目录 mtime 带 2 秒容差**（NTFS 懒写元数据，不然每次重扫都空转重写）；自愈三处——按根开了内容索引但 `has_content=0` 回填、装了 pypinyin 但中文名行补拼音、根关掉正文时把已有正文**一次性清掉**（清完零重写）；**预算到顶（`content_capped`）先摘掉本轮回填触发**，否则没正文的行每轮被打回重写＝写放大；陈旧行靠扫描会话 temp 表 seen 集合清除（`file_index_scan_begin/touch/finish`）。
- **索引三表住在独立库 `file_index.db`（2026-10，与主库解耦）**：`vigil/storage/index_store.py` 的 `FileIndexStore`（独立连接 + 独立锁），Storage 门面的 `file_index_*` 全部委托它——百万行索引与数 GB 内容 FTS 的**维护成本不许压回主库全局锁**（真库实测：老实现每轮增量收尾反连接 DELETE 连锁 53 秒，截图/剪贴板/页面轮询全部排队；这正是「截图这些有时候很慢」的元凶）。两条配套规矩：① `file_index_scan_finish` 是**分块精确删除**（按 id 分块、与 seen 集合块内比对、每块独立事务），绝不准改回 `NOT IN (seen)` 反连接全表扫；② 查询排序用的 `file_usage`（≤500 行）仍留主库，`file_index_query` 读出后镜像进独立库 TEMP 表参与 JOIN，独立库不反向依赖主库连接。索引是可重建缓存：**不进 `backup_to` 备份**；老库三表由 `core._migrate` 的 `_drop_legacy_file_index` 清除（DROP 只挂 freelist，主库文件不缩、空间复用，`files_index_meta` 同时清掉让调度器自动重建）。`Storage(":memory:")`（测试）时索引库同取 `:memory:`（按 basename 识别，abspath 会把 `:memory:` 变成 cwd 下的假路径）。
- **索引库 schema v3（2026-10 存储瘦身，真库实测 33.8 万行 278.8 → 166.3 MiB、865 → 516 B/行、双盘重建 23s）**：对齐成熟工具「最小字段集」——① 主表**不存 path 原文**（显示路径由 `dir+name` 合成，唯一表达式 `index_store._path_expr`，盘根 `name=''` 行直接是 dir；`path:` 过滤走 `path_key` 的 LIKE，ASCII 大小写不敏感等价）、**不存 content 正文**（只留 `has_content` 标记，正文只进 FTS）；② 两张 FTS **不带 path_key 列**，条件一律 `fi.id IN (SELECT rowid FROM … WHERE … MATCH ?)`（fts5 对 UNINDEXED 列没索引，按 path_key 查/删是逐条全表线性扫）；③ FTS 按**能力阶梯**建（`_probe_fts_mode` 独立内存连接探测）：2=contentless（`content='' + contentless_delete=1`，SQLite≥3.43，正文零副本，中文语料实测 1.39× vs 存正文 4.22×）→ 1=普通 FTS → 0=无 FTS5（名称回落 LIKE、内容检索显式不可用）——**contentless 表读列值只会拿到 None（不报错），对 FTS 只许 rowid/MATCH 读法**（`test_fts_column_values_never_read` 钉住）；④ `PRAGMA user_version=3`：不符即整库清空重建（绝不原地 ALTER 缓存库）+ `VACUUM` + `wal_checkpoint(TRUNCATE)`（WAL 下不截断，本次会话看到的还是旧字节），门面把 `upgraded` 翻成主库 `files_index_meta.schema_upgraded` → status `needs_rebuild` → 横幅「一键重建」。**列序真源是 `index_store.FILE_ROW_COLS`**（门面 re-export，别再抄字面量；改列序 = 元组下标全体位移，漏一处静默串列）。
- **索引单飞**：`try_begin_scan/end_scan` 全局唯一锁；调度器 `_files_index_incremental` 按 `files.auto_interval_min`（0=关）到点才扫、失败 30 分钟退避（**必须把 content_roots/content_budget_mb 传给 scan**——漏传曾让「设置开着内容索引却持续失效」）；api 层 job（`_index_state`/`_dupes_state`，线程句柄 + 存活判定）负责进度与停止。**「删除索引」（`POST /api/files/index/clear`，2026-10）走同一把单飞锁**：后台 job 清空行 + 重置 meta + `file_index_vacuum()` 压缩索引库释放磁盘（DELETE 不缩文件，必须显式 VACUUM），进度走 status 的 `phase=clearing`；前端索引弹窗 footer 的 danger「删除索引」按钮（`FilesPage` footer 数组，扫描/删除进行中禁用）。**升级重建（`start {rebuild:true}`）走同一把锁**，前端唯一入口是横幅「结构已升级 → 一键重建」的确认弹窗（`FilesPage.rebuildIndex`）。
- **长任务停止（索引扫描 / 查重）要真停且有反馈**：`should_stop` 除目录边界外，**目录内每 `STOP_CHECK_EVERY=200` 条再查一次**（`file_index._scan_root` 与 `file_manager.scan_duplicates` 同口径），全量哈希按 1MB 分块查（`_file_sha1` 返回空串 = 未算完）；status 透出 `stopping`，前端把按钮切成「停止中」、收尾 toast「已停止」，查重 `phase=stopped` 时状态条显式标「结果不完整」。别只在目录边界查——十万级条目的目录要走完才响应，用户体感就是「点了停止根本没停」（2026-10 索引与查重两次真实反馈）。
- **内容索引按根开关 + 预算（2026-10，对齐 Windows Search / DocFetcher 的范围+配额做法）**：正文是索引库膨胀主凶（本机 8.4 万文本文件 64KB 截断 ≈ 952MB 原文，FTS 化再放大，历史实测 4.87GB）——设置在 `files` 域 `content_roots`（按根，新装默认关）+ `content_budget_mb`（默认 1024，0=不限）；**老 `index_content` 由 `files_view` 一次性派生**（True → 现 roots），view 不再回显旧键、cfg 接口兼容旧键（True → 全开）。口径唯一：`file_index.scan` / `reindex_paths` / 调度器三处同参（`_content_ctx` 归一），**归一顺序必须是 abspath→rstrip→normcase（`_norm_root_key`，裸盘符先补分隔符）——错一位就是 `abspath('C:')` 的盘符相对路径坑，真机的 C:\ D:\ 根全部匹配不上、内容索引静默全不生效（2026-10 全面验收在真库副本上抓到，锁在 `test_drive_root_content_keys`）**；到顶置 `stats.content_capped` → `meta.last_stats` → status 显式报，**绝不静默**；`file_index_content_bytes()` 按 `min(size, 64KB)×has_content` 记账（与 `file_manager.CONTENT_SNIPPET_CHARS` 同上限，账才对得上），扫描中按**实际摄取的 utf8 字节**累加（整文件读取与基线逐字节一致；用字符数会让中文语料差 3 倍）。真库全量实测（两盘、83,200 个正文文件）：正文用量 932MB → 索引库总量 **834MB**（名称 164 + 正文倒排约 670，contentless ≈0.7×），全量重建 136s。status 透出 `content_roots / content_budget_mb / db_size / content_used_bytes / content_capped / needs_rebuild`，前端弹窗每根一个正文 Switch、预算行（已用/到顶提示）、上次扫描显示库体积。
- **搜索语法注册表**在 `file_index._KEYWORDS`（`ext:` / `size:>` / `mtime:` / `path:` / `内容:`），查询全部参数化；拼音走 pypinyin（**可选依赖**，缺包自动降级为纯名称匹配），名称→(首字母, 全拼) 的唯一实现在 `vigil/pinyin_text.py`（文件索引与启动器的「本机应用」搜索共用，别再各写一份 `lazy_pinyin` 拼装）。FTS5 可用时名称/拼音走 MATCH、内容走 `file_content_fts`。**正文分词（`util.content_seg` / `index_store._content_runs`，两边必须同改，测试锁）＝ CJK 逐字（短语即子串）+ 字母数字整词/前缀（≥2 字前缀、单字母精确）**——内容检索是「词 + CJK 子串」语义、**不是 ASCII 子串**（`内容:mport` 不中 import，与 Lucene / Windows Search 同口径）；动机是全逐字会把超热单字母当短语位置锚，932MB 真库实测一次 MATCH 1.2 秒（2026-10 全面验收），词级后毫秒。**FTS5 缺编（能力阶梯 L0）= 名称回落主表 LIKE，而内容检索只存在于 FTS：`file_index_content_cond` 返回 `(None, None)`，`file_index.search` 必须把「内容检索不可用」报进 `parsed.errors` 并返回空——绝不把条件丢掉返回全量结果（静默错比报错糟得多）**，同轮 scan 也直接不读正文（不白读 64KB/文件）。
- **「全盘」是一等入口**：横幅的「全盘建立索引」直接铺 `type=本地磁盘` 的盘符根（弹窗里另有「全盘（本地磁盘）」按钮可往 draft 里追加；U 盘 / 网络位置只手动加）。`DEFAULT_EXCLUDES` 里的 `appdata` / `temp` 就是为整盘兜底的——不收用户缓存区，否则首扫慢一大截、结果全是中间文件；`ROOT_LEVEL_EXCLUDES`（Windows / Program Files / ProgramData）只在盘根下一级生效。
- **批量重命名预览与应用同口径**：`plan_renames` 的顺序去重模拟必须与 `rename/_unique_dest` 一致（预览里出现「 (2)」= 实改也是「 (2)」）；用户确认预览后才走 `rename_plan` / `rename_apply`。
- **工具栏与书签的界面口径（2026-10 用户点单）**：① 工具条（`.fm-bar`）只留不重复的入口——新建 / 重命名（多选进批量弹窗）/ 删除 / 更多 / 分析 + 过滤 / 隐藏项；**操作按钮统一靠右（新建在左）**，「预览（空格）/ 复制·移动到（Ctrl+C/V 与右键）」不占位（冗余按钮不展示）；结构上**按顺序排列、换行点自然落在操作区之后**，窄窗第二行是「过滤 + 隐藏项」，分组整齐。② `.fm-filter` 是可伸缩的（`flex: 0 1 190px; min-width: 110px`），中等宽度先压它、尽量保持一行。③ **书签（收藏）= 只加不删**：头部星标只做「收藏当前目录」——已收藏时点击**只提示、绝不原地反向移除**（原 toggle 静默删除是「操作逻辑不对」的真凶）；**移除的显式入口**＝列表项右侧 🗑 **和目录右键菜单的「取消收藏」**；**目录右键菜单有「收藏此目录 / 取消收藏」（`menuFor`/`searchMenuFor` 按 `is_dir` 条件包含，文件不显示此项）**，收藏/取消都给 toast 回执；存储 `vigil_fm_marks`（localStorage，WebView 已 `private_mode=False`、重启不丢）。
- **文件列表是双行行（2026-10 重构）**：`[图标软色块 30px] 名称主行 + 「类型 · 大小 · 修改时间」次行`（`fmKindLabel` 出类型文案，`fm-nm`/`fm-sub` 两层，选中只把名称压主色、元信息保持弱色）。**名称/大小/修改时间三列列头已删除**——排序收进底部状态条的「⇅ 名称 ↑」下拉（`SORT_LABELS` + `sortArrow`，目录恒在前），不要为了“对齐”把大小/时间再拆回独立列（会把行高和横向空白带回来）。换行顺序仍是「过滤 + 隐藏项」成组（`.fm-bar-end`）。过滤词/隐藏项变化会清空选择（否则会留下“看不见的选中项”，工具栏仍亮、状态条仍报已选）。
- **顶部搜索行 / 返回顶部 / 索引弹窗（2026-10-16 用户点单「顶部重构」）**：① 顶部工具行是 **Everything 式全宽搜索**——搜索框 `flex: 1 1 auto` 铺满整行（原 320px 定宽 + 按钮挤左、整行右侧全空），索引按钮钉在行尾（`.files-screen .page-head-tools-r` 与 `.fm-tools` 都 `flex: 1 1 auto; min-width: 0`，按钮 `flex: none`），索引数字走 `toLocaleString()`（337161 → 337,161）；窄窗搜索框自己缩，不要再写固定宽度。② 文件列表「返回顶部」= `lib/ui.jsx` 的 `<BackToTop containerRef={listRef} threshold={240} />`（浏览与搜索结果共用同一个 `.fm-list` ref；`.fm-main` 已补 `position: relative`，按钮位置在 files.css 的 `.fm-main .back-to-top` 压底部状态行之上的右侧）；**必须按 `searchRes/loc.path` 设 key 重挂**——列表元素换目录会整块换新（scrollTop 归零），但按钮组件不重挂就收不到 scroll 事件、上一个目录的「可见态」会挂着不消失（切目录后按钮虚假常驻）。③ 索引弹窗分「索引目录 / 扫描参数」两组（`.fm-idx-sec`）：空态是虚线框 `.fm-idx-empty`；添加拆两行——`.fm-idx-addbar`（全盘（本地磁盘）/ 选择文件夹）+ `.fm-idx-pathrow`（粘贴路径输入 + 添加按钮，空输入时禁用）；**每个根行右侧是正文开关 Switch**（该目录是否建内容索引；保存时把已删根从 `content_roots` 摘掉不留孤儿）；参数行 `.fm-idx-line`（自动增量 = InputNumber `addonAfter="分钟"`；**正文预算** = InputNumber `addonAfter="MB"`，0=不限，右侧显示已用 / 到顶提示），控件用 antd 默认尺寸（与 FmRenameModal 同语言，别再退回 size="small"）；「上次扫描」行显示索引库体积（`fmtBytes(idx.db_size)`）。
- 预览类型注册表在 file_manager（`kind_of` / `mime_for` / `content_exts`，`_TEXT_EXTS` 是正文摄取与文本预览的同一份来源——新增可预览类型改一处；**纯点文件与无扩展名走 `_TEXT_BASENAMES`**，`splitext(".env")` 给空扩展）；**压缩包**（zip / tar 系 / gz / bz2 / xz / 7z，7z 需可选 `py7zr`，缺包给安装提示）与 **CSV/TSV 表格**（`/api/files/table` → `read_table_preview`，前端复用 xlsx 网格）也走同一注册表；archive 分支保留 `/api/files/zip` 旧路径兼容。**代码类文本用 CodeMirror 只读高亮**（`@codemirror/language-data` 按需加载语言包，>20 万字符回落 `<pre>`，纯文本/日志/字幕不高亮）；**预览只有一种形态：空格呼出的浮层弹窗**（`FmPreview` large，features/files/）——**没有常驻预览栏、没有自动预览**（2026-10-15 用户点名口径：预览=弹窗、空格触发；三栏改两栏就是把预览区让给列表）。**docx / pptx / xlsx 走专属渲染**：docx = `docx-preview`（对比页同一份依赖）、pptx = `pptx-preview`（npm 包，闭源可免费商用；1.2MB 分块动态 import，只预览 ppt 时才下载）、xlsx = 单格网格（`GET /api/files/xlsx` → `file_manager.read_xlsx_preview`，复用 **`compare.xlsx_sheets`——表格提取全项目只此一份**，它只加展示上限：300 行 / 40 列 / 8 表 + 20MB 大小闸）；docx / pptx 失败或超限（15/30MB）自动回退 `TextPane` 提取文本并给提示（`friendlyDocError` 把 JSZip 英文报错翻成人话）。**库的样式/结构坑（都踩过）**：① docx-preview 的类名跟着 `className` 选项走——包裹层是 `.{className}-wrapper`、页体是 `.{className}`，别照抄默认 `.docx-wrapper`；**0.4 起段落包在 `section > article` 里**，任何按 section 直接取块级子节点的逻辑（对比页块级描色 `DocxResult.apply`）都要认 article 这层，否则整页描色失效（表现为「文档结构特殊，改动描色不可用」）；包裹层是 column flex，页体 `width` 必须显式 100%（auto 会让短文档缩成窄条），文档自带的 72pt/90pt 打印边距与浓阴影要 `!important` 压掉换纸面观感；② pptx-preview 的 wrapper 内联 `background:#000`，要 `!important` 压过（`.fm-pptx .pptx-preview-wrapper`），幻灯片容器 `mode:'list'`（堆叠滚动，slide 模式自带的翻页按钮不跟主题），宽度按 `clientWidth - 16` 算——给纵向滚动条留位，否则多出横向滚动条。**③ pptx-preview 的手写 XML 解析器有两个脆点+一个静默吞错（2026-10-16 拿真实微信文件定位，`FmPreview.sanitizePptx` 预归一化）**：a) 空元素写成 `<tag attr>空白</tag>`（非自闭合）时节点退化成裸字符串、attrs 全丢，主题解析对 undefined 读 `.val` 崩；b) 有的生成器缺 `p:defaultTextStyle`，库对它 `Object.keys(undefined)` 崩；c) **以上异常都被库内部 catch 吞掉 → 主题/母版/版式/幻灯片全空 → 现象是「N 页 PPT 预览全空白、不报错」**。修复 = 喂给库前过 `sanitizePptx`：纯空白内容的元素收成自闭合（`a:t` 除外——空格可能是真实文本）+ 缺 defaultTextStyle 补最小段；没改到就原样返回原 buffer（好文件零开销，改动超限仍走原降级链）。**排查方法可复用**：把库的 `.es.js` 拷成 `.mjs` + 假 DOM 在 Node 里直接驱动 `load()`，再把库里被吞的 catch 逐个打上日志——比在浏览器里猜快得多。**排查时发现的关键实现事实：pptx-preview 是从 `[Content_Types].xml` 枚举幻灯片（不是 presentation.xml）**，所以任何一处解析崩都会让全文件「0 页」。ext 两种口径要归一（浏览条目带点 `.docx`、搜索结果不带点 `docx`）。**对比页 docx 预览与文件页同一套纸面 CSS**（compare.css `.cmp-docx-doc*` 与 files.css `.fm-docx-doc*` 同规则，改一处要两边看）；**对比页各类都能「保证显示」**：pptx 在对比里不走渲染库（路由只有 xlsx/docx/pdf 三条专属链，pptx 落纯文本通道 → `diff_text(extract_pptx_text)`——python-pptx 提取，对渲染库踩的那些写法都没问题）；docx 样式渲染失败**自动切「逐行对比」**（响应里随包带 `result.text`，`DocxResult` catch 里 `fellBack` 一次性切换 + 警告；手动切回「原文预览」时报「样式渲染不可用」状态条，不打架不白板）。**行内改名**替代单文件重命名弹窗（**资源管理器同款「选中后再单击」**：行上慢的第二次单击（整行可触发、不限名称区域——限 .fm-name 曾因短名右侧空白点不到而「没反应」）、过一个双击间隔（500ms）且期间无任何操作才进改名——双击前奏（500ms 内的第二击）被识别后交给 dblclick 打开，其它点击/按键/双击会 clearTimeout 取消（**取消只许挂在「点空白处」的 e.target===currentTarget 分支里**——写在 if 外面会被行点击的冒泡触发，刚挂上的定时器当场自杀，2026-10 浏览器实测复现过「怎么点都不出来」），到期再复核「仍是这行的单选」；首次单击只选中、多选里的点击先收成单行。F2 / 重命名按钮 / 右键 → 列表行内 Input，Enter/失焦提交、Esc 取消，`renameGuard` 防 Enter+blur 双提交。**新名没写后缀自动补回原后缀**（`rename()` 单点口径：显式给了后缀则尊重用户，与 plan_renames 的 ai 模式一致；空名 / 尾点照旧报错，不会被补成 ".txt" 洗成合法）；**F2 只是备用入口，别当唯一入口**：全局热键（RegisterHotKey）会把按键吞掉、页面收不到——2026-10 真实反馈「F2 被 IP 小窗热键占用，改不了名」，才补的鼠标手势）；**行右键菜单与工具栏「更多」共用 `menuFor(entry)` 一份定义**（预览/打开/重命名/定位/复制路径/复制到/移动到/删除/发去工具）；**菜单统一收紧行距**——右键菜单与「更多」都带 `overlayClassName="fm-menu"`（26px 行 = 3px 内边距 + 20px 行高；用户点名「间距小一些」，antd 默认 32px 行撑得太长；files.css 里覆盖层选择器比 antd 多一级，因为它用 `:where(.css-hash)` 挂类、权重只有 3 类）；PDF 按页渲染走 PyMuPDF（可选依赖，缺包给安装提示）。
- **多选（浏览与搜索结果同一套手势）**：单击选中 / Ctrl 点选加选反选 / Shift 连选 / Ctrl+A 全选 / Delete 键删除；**右键作用于整个选择**——右键未选中的行先把它选成单行、右键已选中的行保留多选（Explorer 语义）。浏览列表按 name 键（`sel` / `anchorRef`），搜索结果按 path 键（`sSel` / `sAnchorRef`——跨目录重名不冲突）；搜索结果没有固定工具栏，选中后**状态行原地换成 复制到… / 移动到… / 删除 / 取消选择**，行右键菜单 = `searchMenuFor`（浏览菜单 + 「打开所在目录」；「重命名」跳回所在目录再触发行内改名，`pendingRenameRef` 与「定位」的 `pendingFocusRef` 走同一条跳转后处理 effect）。写操作后刷新一律走 `refreshAfterWrite`（搜索视图重跑搜索、浏览视图重载目录——搜索里删掉的项靠重跑自然消失）。**`doDelete` 的声明位置被 `onSearchKey` 与两个右键菜单依赖**（check-jsx 的 TDZ 门禁只认声明顺序），挪它要连引用一起看。
- **「发去工具」按目标语义分发（多选支持，2026-10）**：收口在 FilesPage 的 `sendByKind`——图片/音频/视频只发选中集里对应类型的文件（混选自动过滤 + 提示跳过几个），二维码一次一张（多图时发第一张 + 提示），**对比 1-2 个**（>2 警告拦下不发送，静默吞选择更糟），**PDF 工具收 PDF + 图片**（都进收集篮）。**「发去」区是动态生成的（`sendMenuItems`）——类型对不上就不显示、不是灰着占位**（用户口径）：图片选中才有「发去图片处理/二维码」，音频/视频同理，`to-compare` 对任何非目录文件都在（文本对比本来就吃任意文件）、`to-pdf` 在含 PDF/图片时在；菜单件数标签走 `countBy`+`withCount`（`发去图片处理（3 张）`），可用性按**选中集**推导（不是右键那一行）。菜单仍带 `style: { maxHeight: 'min(72vh, 560px)', overflowY: 'auto' }` 兜底（混选长菜单/矮窗口可滚；rc-trigger 自带贴底向上翻面，但菜单高过「翻上也放不下」的窗口就得靠它——不限高会顶出屏幕底被裁掉，2026-10 真实反馈）。接收侧：图片页 `?in=` **可重复**（`initialIns` 循环拉字节转 File 整批入队）、音频/视频页直接 `addPaths(ins)`（`useVideoSources` 的路径入列自带白名单登记与去重，零转换）、`routes.js` 的 `ins` 是全量数组（`in` 保留为第一条兼容旧链接）。搜索小窗的动作面板同步补了音频/视频/PDF 条目（按 hit.kind 出条目）。
- **「发去 PDF 工具」收集篮（2026-10 用户点单）**：**不自动跳转**（用户口径）——文件页发送只把路径加进 `fmShared` 的收集篮（localStorage `vigil_pdf_inbox`，跨目录累积去重），右下角常驻卡（`.fm-notices` 容器里第二张，显示「N 个 PDF · M 张图片」）点**「去处理」**才去 `#/pdftools`；PDF 工具页挂载时**并入文件列表即清空收集篮**（回文件页通知卡随之消失，与对比槽位「消费即清」同语义）。图片-only 发送进来自动落「图片转 PDF」页签。**图片转 PDF 的排序体验**：文件列表上下移按钮覆盖 `merge` 与 `images` 两类（此前只有 merge 有——图片合成同样按序却没法排序，2026-10 补齐），并且两类都支持**整行拖拽排序**（`can-order` 类 + `dragRowRef`，行内 drop 要 stopPropagation 防触发页面级文件拖放）。
- **对比页 A/B 槽位（跨目录收集）**：槽位算法是 `fmShared.placeCmpSlots`（纯函数，文件页与对比页共用一份口径）：「发去内容对比」按类型（图片→图对比槽、其余→文本槽，槽按页签分组）**填第一个空槽**（A 空填 A、否则 B），**两格已满不覆盖**。槽位存 **localStorage**（`vigil_cmp_slots`）。**跳转规则（2026-10 用户点名，三轮收敛）**：**单个文件发送不跳转**——留在文件页由文件页直接写盘（对比页根本不挂载，落位逻辑必须走 placeCmpSlots 而不是页内 intake）；反馈是文件页右下角的**常驻小卡 `.fm-cmp-notice`**（`slotNotice` 从槽位派生：本页发送后 `slotTick` 自增刷新；**挂载后也要再 tick 一次**——从对比页回来时那边的「退出即清空」发生在本次提交的清理阶段、晚于文件页首帧渲染，不重读会闪一帧旧卡）；1/2 显示「内容对比 1/2 · 文本/图片 · 从任意目录再发一个凑齐」，凑齐变「2/2 · A / B 已就位」并出 **「去对比」按钮（点击 `go('#/compare')` 直达）**；× 收起按**状态指纹**记（槽位再变会重新出现）；**单发不再发 toast**（反馈全走卡），只有「没放进去」（满槽未覆盖）才 info。**一次勾选两个仍自动跳转**（+ success toast）。**退出对比页 = 这次对比结束：unmount 时清空槽位**（不经此清，旧 A/B 会一直占位、新发送全被「两格已满」挡住；收集阶段在文件页完成，不被打断）——同一条规则也要求**页签模式记忆**：`vigil_cmp_mode` 存上次用的页签，重进若它没内容、另一个有则落有内容的（否则一次选两张图自动跳过来会停在空的文本页签上，2026-10 真实反馈）。对比页挂载时回填槽位、编辑/清空/交换实时回写（`clearSide` 清空 → 下次发送补那一侧）；`?in=` 入口（搜索小窗/旧链接）走页内 intake 用同一个 placeCmpSlots。**别再退回「永远填 A」或「单发也跳转」或「单发只弹 toast」或「退出不清槽位」**。
- **对比页「选中即预览」（2026-10-16 用户口径：选中文件后预览要立刻出现，而不是点完对比才看到）**：文本模式下任一 A/B 侧载入文件（含「发去」落位）后，卡片里直接铺**抽取出的内容**——`POST /api/compare/peek` → `compare.peek_text`，与 diff 走同一条 `read_text_file` 解析链（预览里看到的就是将要对比的文本）；截前 20 万字符（收尾到行边界），脚注报「共 N 行」/「仅预览前 N 行（共 M 行）」，行数口径 = 编辑器行号（结尾换行不算行）。前端：防抖 200ms + 每侧序号防串台（过期响应直接丢）；`peekFor(side, src)` 只认与当前 path 对得上的缓存（换文件时旧预览绝不能挂卡）；交换 A/B 预览跟着换侧不重拉；装完 PyMuPDF 用 `peekBump` 强制重拉此前报错的侧。**图片模式的图预览本来就是选中即显示、文件夹保持名称条**——此前只有文本文件是「名字条、对比后才见内容」。
- **文件剪贴板（Ctrl+C / Ctrl+X / Ctrl+V，与系统剪贴板互通）**：Ctrl+C/X 把选择写进**系统剪贴板**（`POST /api/files/clipboard` → `file_manager.set_file_clipboard`：CF_HDROP + Preferred DropEffect + CF_UNICODETEXT——资源管理器 / 其它应用里能直接粘贴，中文路径靠 fWide=1 的宽字符 payload）；粘贴**以系统剪贴板为唯一真源**（`GET /api/files/clipboard` → `get_file_clipboard`：读 CF_HDROP 与 drop effect——**在资源管理器复制的文件也能粘进日迹**），读不到（被占用 / 非 Windows）才退回应用内 `clip` 兜底；`op=clear` 清空（剪切粘完调用，Explorer 同款）。前端 `clip` 状态只用于剪切灰显（`.fm-row.fm-cut`）与兜底；**剪切到原目录在前端拦下**（后端会当重名改成「 (2)」）；`busy` 防 Ctrl+V 连按粘出双份；系统剪贴板写入失败**降级警告不挡流程**（应用内照常可粘）。**ctypes 硬坑**：x64 句柄必须走 `c_void_p` 原型（`GlobalAlloc/GlobalLock/GetClipboardData/SetClipboardData`），默认 c_int 会把 64 位句柄截成 32 位；`SetClipboardData` 成功后内存归系统、不能再 GlobalFree；OpenClipboard 要带重试（剪贴板常被输入法/浏览器占着）。DROPFILES 打包是纯函数 `_pack_dropfiles`，单测锁在 `test_file_manager.ClipboardPackTest`。执行与 ok/bad 结果处理收口 `runTransfer`（复制到…弹窗与粘贴共用，别再写第二份）；菜单 剪切/复制/粘贴 带 `extra` 快捷键角标，粘贴项**不因应用内 clip 为空而禁用**（系统剪贴板里有什么粘贴时才知道）。
- **键盘焦点两条铁律（2026-10-16 两连修，都是「键盘没反应」级）**：① **进入目录后把焦点交给列表**——`load()` 后由 effect（`loc && !listSkel && !renaming` 时 `listRef.focus()`）接管；不然双击导航后焦点落在 body 上，↑↓ / 空格 / Ctrl+A / Ctrl+V 全部哑火（资源管理器同款行为；行内改名激活中不抢焦点，否则会把刚弹出的改名输入框顶掉）。② **预览浮层只认 Esc 关闭（2026-10 用户口径：空格只负责开、不再负责关；浮层内按空格只 prevent 不透传）**——历史上曾因「空格既开又关」出过闪关竞态（打开那次按键的浮层关闭监听器在冒泡到 document 前就挂上了、同一按键把刚开的浮层立刻关掉，同步 `querySelector` 检查刚好撞见会误判为正常，MutationObserver 盯 `.fm-viewer` 的 ADDED→REMOVED 才定案）；改成 Esc-only 后该竞态类别消失，**`defaultPrevented` 守卫仍保留作防御**。搜索输入框焦点下同理：浮层开着时空格直接吞掉（不关也不打进搜索词）。**别把「空格关闭」改回来**。
- **索引状态必须有「空」与「错」两个可见态**：`files_index_meta` 记 `last_at` / `last_stats` / `last_error`（api `_index_work` 落库、status 随包返回；调度器增量刷新写同一份 meta，别只写 last_at；`last_stats` 现含 `content_capped`）；前端横幅按「未建 / 运行中 / 已建但空 / 出错」四态渲染（橙色的 warn 态），另有**第五态「需重建」**——`needs_rebuild`（meta.schema_upgraded）排在出错态之后：schema 升级清库后 count=0/last_at=0 落进「未建」会误导，专门横幅给「一键重建」出口（**没配过目录时不显示它**，落到「未建」引导先设目录，否则点重建会吃 400）；status 同时透出 `db_size`（库体积）、`content_used_bytes` / `content_capped`（预算用量与到顶）——体积与配额从此是看得见的。**别只认 `count > 0`**——扫了空目录/目录被排除时任务其实成功，只看 count 会把「建了但为空」显示成「从没建过」（2026-10 真实反馈：选到空目录后界面原样重复"还没建立索引"、像什么都没发生）；启动后若两次请求间已扫完，回执要按结果给（已就绪 N 项 / 没扫到文件），不能只说「已开始」。**「跳过部分目录」不算错**：整盘扫描必然遇到无权限 / 被占用的目录（如 `C:\Users\Public\Documents\My Videos` 这类 junction），完成但 `last_error_count > 0` 是常态——只进日志 + 索引按钮 tooltip + 弹窗「上次扫描」行，**不进橙色报警条**（报警条只留给 job 级崩溃 `idx.error`；2026-10 实测整盘 34 万项只跳过 1 个目录，当报警显示会吓到用户）。
- 文件操作后 `_index_touch` 热更新索引是**尽力而为**（失败只记日志，下一轮扫描收敛）；查重结果里的「保留 1 个」走删除接口 → 就地修剪结果列表，不重扫；**查重组数下发给前端的上限是 `MAX_DUPE_GROUPS=100`**（按可回收空间降序取头部、`group_total` 照报全量——整盘查重上万组，全量渲染会把滚动拖死，2026-10 实测 C:\ 18779 组；组内路径前端只显示前 20 条但删除仍处理全部）；空间分析 / 批量重命名弹窗 **body 固定高度**（内部滚动，打开与出结果不跳高度）。空间分析的动效口径：**目录占用行是「相对最大值」占比条**（右侧 % 数是对总量），条宽过渡 `--ease-slide` 且先 0 后放才播得出来；**查重中顶部是流动线而不是百分比进度条**（扫描前不知道总量，假装就是假数据）；结果容器挂 `.switch-enter` **一处**进场——**绝不逐组/逐行动画**（100 组会拖成幻灯片）；不做 treemap（要看树图装 WizTree，我们保留「定位」跳转）。
- **搜索小窗的交互面（2026-10 补齐，别往回退）**：单击选中 / 双击或 Enter 打开 / Ctrl+Enter 定位 / Ctrl+C 复制路径 / **Tab·→·右键 = 动作面板**（打开·定位·复制路径·复制文件名·发去工具——发去工具先 POST `/api/paths/allow` 再经 jsapi `nav_main` 桥唤起主窗带 `?in=`，浏览器模式降级提示）；空输入显示**最近打开**（`file_usage` 表，`files_open` 时记录、touch 裁剪到 500 条）+ 语法示例 chips（点击填入）；Esc 两段式（有输入先清空、空输入才关闭）；↑ 空输入召回上次搜索词（`vigil_fq_last`）；结果排序 = 命中质量 rank（前缀>子串>其余，见 `file_index.search`）→ 目录前 → `file_usage.hits` → mtime → 名称；结果带 `match`（name/pinyin/content）供「拼/文」徽章，路径显示保尾截断（`tailPath`），结果被 LIMIT 截断时底部说清「共 N 条」。
- **主页面搜索结果视图（`searchRes` 优先级最高，进目录/定位前必须先 `leaveSearch()`）**：双击目录、「定位」按钮若只 `load()` 不清搜索，界面会纹丝不动（`searchRes ? 结果 : 浏览` 的渲染分支决定的——2026-10 真实反馈「双击进入不了」）。键盘两套入口：**顶部搜索框内** ↑↓/Enter/Ctrl+Enter（`onSearchHeadKey`）、**结果列表获得焦点后** ↑↓/Enter（`onSearchKey`）；**空格预览有且只有一个实现（`previewSearchHit`）配三重入口**——输入框内「已选中（sActive≥0）」时、结果列表焦点时、以及 document 兜底（焦点飘到 body/按钮上也生效，靠 `defaultPrevented` 去重；目标元素是输入框则跳过）——**输入框内未选中时空格仍是打字**（多词查询不能废；2026-10 真实反馈「选好文件按空格不能预览」，根因就是焦点还在输入框、空格被打进了搜索词）；选中行跟滚动（`.fm-srow.act` scrollIntoView）；搜索框里 Esc 两段式（先清空，再按才轮到「工具页 Esc 返回工具箱」的全局兜底）。

## 人生进度（`#/life`）

页面很薄，口径都在两处：`vigil/life.py`（纯计算）与 `life` 设置域（几个输入）。

- **日期数学单源 `vigil/life.py`**：周岁、闰日生日回落、周一为一周始（与首页「本周轨迹」的 `startOf('isoWeek')` 同口径）、工作日计数、农历生日、每日一句全在后端，`LifePage` 只显示。**别在 JS 里再算一遍**——农历本来就没有前端库（复用 `countdowns.solar_to_lunar / lunar_to_solar / lunar_next_solar`，缺 `lunar_python` 时那一行说明缺什么，绝不拿公历顶替）。
- **月与年按「日历上过了几格」**（日序数 / 该周期总天数），日与周按精确到分钟：17 号说「只过了 16 天几小时」是别扭话，用户数的是月历上的日子。改这里要连 `tests/test_life.py::RhythmTest` 一起看。
- **一屏放得下、不出滚动条**（用户点名）：`.lf-stage` 是 `overflow:hidden` 的纵向 flex，**点阵轴是唯一可伸缩块**（`flex:1 + min-height:40`），其余各块固定高度；四条节奏并排 4 列、统计固定 6 列。矮窗口按优先级让位：**先收统计脚注（≤860）、再收每日一句（≤800）**——宁可少一句诗也不让轴压成一条细线；只有 ≤660 才允许舞台自己滚（那时「一屏」的前提已经不成立了）。改任何一块的高度都要回 `cdp` 复测 1366×768 / 1280×720 / 1440×900 的 `scrollHeight - clientHeight`。
- **农历录入出生日期**：`birth_mode=solar|lunar` + `lunar_year/month/day`（**月为负 = 闰月**，与倒数日同口径）。`life_view` 用农历**反推公历写回 `birth_day`**——公历仍是唯一真源，轴/周岁/退休全只认它，农历只是录入方式。**刚切到农历、三段还没选齐时要拿已有公历种上**（`life_view` 里那段 seed），否则用户一按「农历」生日就清空、整条轴消失。月列表按选中的农历年现算：那年没闰月就不出现「闰X月」。
- **参数全部在「个人信息」弹窗里改**（页头身份胶囊点开：头像 / 昵称 / 生日录入 / 预期寿命 / 退休年龄 / 每周工作日 / 紧迫感模式，改完即存）。页面底下**不再放参数条**——那一条会把舞台压矮，也不属于「看进度」这件事；设置页也不做重复面板（`_save_life_settings` 仍挂在 `/api/settings` 的 `_apply_settings` 上，走五步契约）。钳制不许下放到页面：`life_view` 是唯一一道闸（未来日期、越界岁数、1~1899 的农历年都在这里挡回——`0` 与「填了 1900」必须分得开）。**弹窗开着时 Esc 要在 window 捕获阶段 `preventDefault()`**，否则全局「工具页 Esc 返回工具箱」会跟着触发，一按 Esc 直接跳回工具箱（真踩过）。
- **生日主口径由录入方式决定，不由显示模式决定**：`birth_mode=lunar` 的人过的是农历生日，卡片主数字与倒数就按农历算（`birthday_info` 的 `primary/next_day/days_left/turning`，与倒数日 `lunar+repeat=year` 同一套换算，`test_lunar_countdown_matches_countdown_engine` 钉住两边同一天）；公历只是副行。**紧迫感模式只换配色，不许翻口径**——一开模式生日就「换了个日子」是用户明确报过的 bug。农历录入时周岁也按农历生日长（`lunar_age`，农历生日当天长一岁，页头显示的是它），公历录入才用 `age_on`。
- **走秒时钟 + 节奏条实时在走**：`Clock` 与 `RhythmCard` 各自持有一个 `useNow`（1s/60s），只重渲染自己那几块。节奏条不重算日历——后端给 `elapsed_sec / total_sec / tick`，前端只做 `elapsed + (now - now_ms)` 的加减（`now_ms` 随 `/api/life` 下发）；`tick=day` 的月/年是「过了几格」，不参与秒级推进。**别为了实时去轮询接口**（1s 一次会把 SQLite 打穿），也别在 JS 里重算月份天数/周一起点——口径仍只在 `vigil/life.py`。
- **刷新要看得见**：本地接口几十毫秒就回来，所以 `refresh()` 至少兜 700ms，并同时做四件事——按钮转圈、点阵轴换 key 重画一遍、**四条节奏卡 / 生日卡 / 退休卡也换 key**（`seq` 进 key，条从 0 重新长出来）、台面一道扫光（`.is-refreshing` 挂在页面根上）。刷新时把填充动画放慢到 `.62s` 并换成 `--ease-slide`：默认 `.3s + --ease-out` 在 120ms 就跑到七成，肉眼根本抓不到。只改 `loading` 不够：用户看到的会是「点了没反应」。60s 的自动轮询**不碰 `seq`**（只有手动刷新才递增），否则页面每隔一分钟自己闪一下。
- **点阵轴悬停**：划过的那一格戴 `outline` 环、顶端浮一张跟着滑的提示（`left` 过渡）。交互思路取自 Bencho 的 StackedBars，但**没有搬它的组件**：那是一张用种子随机数造出来的「四类告警量」demo 图，放上来等于给页面塞假数据。另一份 `PullToRefresh` 实际是一张余额卡 demo（假金额 + 下拉刷新 sheet），这一页按「一屏不滚」根本不产生下拉手势，也没搬；只借了「刷新要即时反馈」的思路。
- **紧迫感模式（`urgency`）只换显示、不动计算**：主数字换成还剩多少天、四条节奏与点阵轴改暖色、时钟秒位转红、文案「还剩」在前。档位 `urgentTone`：`≥70 红 / ≥45 橙 / 否则绿`（刚过 1% 的今天不该一脸警报）；填充仍然表示「已过」，只有颜色在报警。`tests/test_life.py::test_urgency_is_a_display_flag_only` 钉住「开着与关着算出来的进度一模一样」。
- **`LifeBar` 是全项目唯一的进度轨**（`features/life/LifeBar.jsx`，样式在 `styles/life-bar.css` 由组件自带 import）——首页迷你人生条、四条节奏、退休卡都用它，别再写第二种条。百分比药丸用「淡底 + 主文字色」（与 `.tag-soft` 同一套语言）：白字压在 cyan/gold 上只有 2~3:1。
- **每日一句是本地清单**（`life.QUOTES`，按「年内第几天」取，同一天永远同一句）——离线可开页，**不要**改成调 AI、也别把每日那句改成联网（断网就没得看）。只有旁边那个「换一句」按钮才走外部接口：一言 `v1.hitokoto.cn`（公开、无需 Key，`life.swap_quote`），失败**静默**回落本地、且与当天那句错开一条，所以接口**永远返回一句能显示的话**，只用 `online` 标记走没走成网。前端手动换的那句跨轮询保留（`quote.day === data.today` 才用），跨天自动回到当日那句。
- **头像与昵称**：页头身份胶囊打开「个人信息」弹窗改（`ProfileModal`），走的是**设置页个人资料同一份数据与接口**（`profile` 域 + `POST/DELETE /api/profile/avatar`，客户端压缩复用 `pages/settings/avatarUtils.js`）。改完调 App 的 `refreshProfile`，侧栏与登录卡片跟着变。这是刻意给的快捷入口，**不要**再往 life 域里存一份名字/头像。

## 屏幕录制（采集核心 2026-10 改造）

`vigil/record_tools.py` 管进程 / UI / 收尾，**采集源与 ffmpeg 参数组装的唯一真源是 `vigil/tools/record_capture.py`**（纯函数 + 探测，表驱动测试 `tests/test_record_capture.py`）。别在 record_tools 里再拼一套命令。

- **采集优先桌面复制（ddagrab）**：实测 1080p30 满帧（同场景 gdigrab 只有 28fps 且掉帧），GPU 合成窗口不会黑。显示器 ↔ DXGI 输出**必须靠缩略图比对**（`probe_dda_map`）：枚举顺序不保证一致（本机还插着 Oray / Todesk 两个虚拟显示器适配器），猜序号就是把 A 屏录成 B 屏。跨屏区域 / 整个虚拟桌面只能 gdigrab（DXGI 复制是逐输出的）；窗口模式仍走 PrintWindow 管道（要能跟住被移动的窗口），取不到尺寸才回落 `hwnd=`。
- **编码器一律实测**：`-encoders` 清单里有 ≠ 能用（本机 RTX 2060 驱动只给 NVENC API 13.0，ffmpeg 9 要 13.1，直接开不起来）。`probe_encoder` 用真实源跑 1 秒看产物；`auto` 档**不许在开录前同步等探测**（三个候选各 1 秒 = 把用户开头几秒录丢），没缓存就先用 x264 开录、探测丢后台线程，录制页加载时 `warm_capture_probe` 预热。用户显式点名硬件编码器时才同步等（`block=True`）。
- **长录制三件套**：① 分段 `-f segment` + **碎片化 MP4**（`frag_keyframe+empty_moov+default_base_moof`）——普通 mp4 被 kill 就是缺 moov 的废文件；② 采集进程意外退出**自动续录**（`_run_capture` 循环 + `_MAX_RESTARTS` 上限，段号接着排），中断信息**当场**写 `st["note"]`，不许等收尾才说；③ 磁盘守卫 `_disk_watch` 每 15 秒查一次，剩余空间撑不到 `_MIN_FREE_SEC` 就主动收尾。
- **收尾只做 concat + `-c:v copy`**（音频重编 AAC）：一小时录制也是秒级。所以**点击高亮改成录制时实时画在色键注解层**（`_show_click_ring`）——色键层 ddagrab 与 gdigrab 都采得到（红框描边正是靠这个事实才需要 WDA 排除），PIL `ImageGrab` 反而采不到；旧「收尾 overlay 烧光斑」要整条重编码，已删，别加回来。
- **被 kill 的那一段不可读**：收尾要逐段 `_probe_duration_ms` 挑掉时长为 0 的段再 concat（实测不挑就整体失败），并告诉用户丢了哪几段。成品先写 `out_path + ".mux"` 再原子替换——**这文件名没有可识别扩展名，收尾命令必须显式 `-f mp4`**（漏了报 "Unable to choose an output format"）。
- **注解层必须点击穿透**（`_mouse_passthrough`：只加 `WS_EX_TRANSPARENT`，**不加** WDA 排除，否则录不进画面）。
- 设置走五步契约：`record` 域新增 `engine` / `encoder` / `quality` / `segment_sec`（值域收在 `settings_contract.record_view`，调用方别各自兜底）；`status()` 回显 `pipeline`（实际用了哪条链）+ `segments` + `restarts` + `note`，录制页状态条直接显示——用户问"录出来怎么这么糊/少了开头"时先看这里。
- **录制文件库（2026-10 补齐 UI）**：`captures` 表 + `GET /api/record/list`（最近 100 条 + 全表 `total` / `total_bytes`，列表长度不能代替总量）、`POST /api/record/open`（**只认 capture id**，不接受任意路径）、`/api/record/reveal`、`/api/record/delete`。**删除默认走回收站**（`file_manager.delete_items`；所在卷不支持回收站时返回 `blocked`，前端确认后带 `permanent=true` 重发），**别再用 `os.remove` 直接删**；录制文件在录制页是**页头页签**（与全屏 / 窗口 / 区域同一排，`LIB_TAB`），**不许堆在录制工作区下面挤矮/挤滚页面**；录制完成与删除后自动刷新，热键开录时自动切回录制视图。

## 音频处理（`#/audio`）与网易云 `.ncm`

工具链在 `vigil/tools/audio_tools.py`（滤镜/参数/成片命名），HTTP 在 `vigil/api/audio.py`，页面 `frontend/src/pages/AudioPage.jsx`。**`.ncm` 是网易云的加密容器，ffmpeg 解不了**，所以进 ffmpeg 之前先由 `vigil/tools/ncm_tools.py` 解一次。

- **字节布局（对着真机文件核对过，别凭记忆改）**：头 `b"CTENFDAM"` + 2 字节 + uint32 密钥长度 + 密钥块（每字节 XOR 0x64）→ AES-128-ECB（固定密钥 `hzHRAmso5kInbaxW`）→ 去 PKCS7 → 去掉 17 字节 `neteasecloudmusic` 前缀 = 音频密钥；meta 段每字节 XOR 0x63 → 前 22 字节是 `163 key(Don't modify):` → 剩下 base64 → AES（密钥 `#14ljk_!\\]&0U<'(`）→ 去填充 → 前 6 字节 `music:` → JSON（曲名/艺术家/格式/时长）；音频段在封面块之后，逐字节与一段 **256 字节周期**的密钥流异或。
- **音频密钥流有两套公开实现**（网易云换过算法）：`_pad_rc4_std`（标准 RC4 KSA + 不换盒的 PRGA）与 `_pad_mbox`（KSA 用 `last_byte` 累加 + 静态 S 盒）。**两套都算，用解密后文件头的魔数（ID3/fLaC/OggS/RIFF…）判定用哪套**——选错一套解出来全是噪声，界面上看不出所以然。音频起点同理：先按已知布局试（封面长度字段各家实现不一致），试不中就**按 `魔数 ^ pad[0:L]` 这个模式全文件 find**（起点处密钥流下标必为 0，一次 find 定位）。
- **AES 有内置兜底**：优先 `cryptography`，缺包走模块里的纯 Python AES-128（只解几十字节的头部，够快）。内置实现有 NIST 已知答案向量 + 与 `cryptography` 对拍，**改它先跑 `tests/test_ncm_tools.py`**——当初行移位方向写反就是靠这条向量抓到的。
- **接入点**：`video_tools.AUDIO_INPUT_EXTS` 是「可接受的输入」（含 `.ncm`），`AUDIO_EXTS` 仍是 ffmpeg 能直接吃的（**视频页的「提取音频」不许收 `.ncm`**）；`audio_tools.validate_srcs` 放行 `.ncm`；`audio_tools.run` 先 `_prepare_sources` 解密并**保留原始路径用于产物命名**（解密产物名带哈希，直接拿来命名会变成「歌名-8位哈希-转码.mp3」）；`audio_tools.run(..., ctx=)` 传 `{"work_dir": 中间产物目录, "data_dir": 数据目录}`（API 传 `<data>/tmp/audio-results/ncm` 与数据目录，.ncm 解密按源文件 mtime 缓存，不重复解密）。
- **前端契约**：`POST /api/audio/probe` 对 `.ncm` 解密后探测，并回 **`play_path`**（解密后的文件路径）——浏览器也解不了 `.ncm`，波形与试听必须用它（`AudioPage` 的 `convInfo[p].playPath`，`decodeAudio`/`WaveEditor`/合并轨试听都走它）。解密产物在数据目录内，`/api/videos/file` 放行 ✓。
- **入口**：音频页「添加」的系统对话框过滤器（`desktop/jsapi.py` 用 `AUDIO_INPUT_EXTS`）、拖放导入（`video_tools.safe_import_name` 放行 `.ncm`）、启动器内容识别（`launcher_content.AUDIO_EXTS`）都认 `.ncm`。**文件管理页不认**（`file_manager._AUDIO_EXTS` 没加）——那里预览是 `<audio>` 直接播，`.ncm` 播不了；别为了「能发去音频页」把它塞进文件管理的音频分类。
- **人声/伴奏分离是 AI 源分离，不是相位抵消**（2026-10-23 换掉）：老实现是中置/侧声道提取，**数学上就分不出人声与伴奏**（用户实测：人声带伴奏、伴奏没声音）。现在走 `vigil/tools/separate_tools.py` 的 **HT-Demucs ONNX**（四轨 drums/bass/other/vocals，fp16 权重 158MB，MIT；`models/htdemucs.manifest.json` + 界面按需下载，**不随包分发**）。要点：① 模型吃 **7.8 秒（343980 采样 @44.1kHz）立体声**，长音频按 **25% 重叠**切块 + 线性渐变 **加权** overlap-add（对齐上游参考实现 infer.py）；② 「人声」= vocals 轨，「伴奏」= drums+bass+other；③ **依赖 numpy + onnxruntime**（桌面端已装，浏览器模式缺则按钮禁用并说明）；④ **模型没装必须报错，不许悄悄退回相位抵消**（`method=model` vs `method=phase` 是用户显式选择，界面写清楚「分不出人声与伴奏」）；⑤ 本机实测 1.6 秒/片段 → 4 分钟的歌约 50–70 秒，进度按「第几个文件 + 块进度」上报。
- **模型下载只有一份实现**：`vigil/tools/model_download.py`（清单拉取 + 后台下载 + 进度状态 + sha256 校验 + 原子替换），上色模型（`colorizer`）与分离模型共用，别再给第三个模型抄一遍。模型查找顺序统一走 `paths.model_dirs(data_dir)`：`<data>/bin` → 打包资源 → 仓库 `models/`。
- **模型会话只许走 `vigil/tools/model_slot.py`（唯一实现，2026-11-09）**：图片/音频的 ONNX 会话加载后常驻几百 MB（实测 LaMa 加载后 +277MB、跑一次 512² 推理峰值 630MB；显式释放后回落到 ~60MB），旧写法是各模块 `_sess_obj` 全局缓存、永不释放。六个引擎（上色 / AI 修补 / 人像抠图 / 人脸修复 / 老照片增强 / 人声分离）统一用 `ModelSlot`：**推理区间必须 `with slot.use(data_dir) as sess:` 包住**（槽内 `in_use` 计数保证推理中不会被卸载），调度器每 2 秒调 `release_idle_all()`，空闲超过 `IDLE_RELEASE_SEC`（10 秒，用户口径）就丢会话 + `gc.collect()`，下次用时由 loader 重新加载（大模型 1~3 秒）。`reset_session()`（换模型）走 `slot.reset()`，推理中则推迟到收尾后释放。**别再把 `_sess_obj` 写回去**（`tests/test_model_slot.py` 有源码契约）。OCR 引擎**故意不在此列**——它靠启动预热消除首次识字延迟，10 秒释放会让预热白做。
- **模型下载的界面契约（2026-10-23 用户投诉后定的，两条都是踩过的坑）**：① **下载入口必须渲染在舞台外的参数条里**（`AudioPage` 的 `.aud-sep-params`），放空态分支里的话，用户没加文件时只看到一句提示、连下载按钮都没有，会以为「点了没反应」——真实投诉：装完轻量包点下载模型没反应；② **下载状态是进程级单例**，「点下载」那次接口返回的快照可能还是上一轮的 `idle`——前端若拿快照决定要不要轮询进度，就会整个不轮询（后台其实在下，模型文件悄悄出现）。所以接口要在起线程**前**同步把状态置成 `downloading`（`ModelDownloader.mark_started`），前端也别只看那次快照（开着分离页签就定期查，下载中加密轮询）。

## 局域网传输（`#/lan`，电脑 ↔ 电脑）

工具箱「网络与传输」组的新工具，与「手机传文件」（`#/mshare`，对端是手机浏览器）是**两条并列链路**——底层传输思路一致，但身份、发现与确认流不同，**别把两者合并成一个实现**。

- **服务默认关闭，开关即真开真关**：服务状态是**运行态**（不落库），页头 Switch 直接起停。关掉时 `stop()` 会 `shutdown()` + `server_close()` 释放监听 socket，**不留任何对外端口**（不是「不响应」）。设置域 `lan` 只存跨重启要记的项：`auto_start`（随应用启动自动开）/ `device_name` / `device_id`（本机身份，首启生成后**不许被前端覆盖**，配对关系靠它认人）/ `inbox`（收件目录，空 = 数据目录/lan-inbox）。
- **传输端口只收不读**：独立 `ThreadingHTTPServer`（`0.0.0.0:0` 随机端口）只暴露 `/lt/*` 四个路径（ping / pair / push / status+cancel），**永不提供读取本机文件的能力**——落地路径严格限制在收件根内（`safe_name` 净化 + 按来源设备分子目录 + `.part` 临时文件完成后 `os.replace`）。主应用 API 仍只监听本机。
- **配对用 6 位码，密钥不经过网络**：`pair_key(code, id_a, id_b)` 由配对码 + 两端 device_id（排序）派生共享密钥，双方各自算出同一把；之后每个请求带 `X-Lan-Sig = HMAC-SHA256(密钥, ts:method:path)` 与 `X-Lan-Ts`，接收方按已配对设备查密钥并校验 ±300s 偏移。密钥落库走 DPAPI（`secrets.protect`），**不进云同步**。
- **配对端口必填、错端口要给人话**：服务监听的是**随机端口**（对方页面顶部写着），配对时端口填错就是 `WinError 10061 积极拒绝`（2026-10-27 用户实撞）——所以**不许有默认端口兜底**（留空＝连一个没人听的端口），后端直接回「请填写对方端口」；连不上时把 10061 翻译成「对方可能没开启 / 端口填错 / 防火墙没放行」。前端把对方「复制」的整段（`ip:port` + `配对码 123456`）粘进 IP 框自动拆开（`features/lan/lanFormat.js` 的 `parsePairText`，有 node 单测）。
- **配对请求必须带上自己的监听端口**：对方**主动来配对**时，它那条连接的源端口是临时端口，对面看不到它对外服务的端口——所以配对 body 里要带 `port`，被配方才记得住「对方在哪个端口」（2026-10-27 踩过：这里写成**自己**的端口 → 发起方再发文件时把文件发回自己，自己 403 关连接 → 发送端表现为「传了 1MB 就断」（10053），对面却已经收到文件）。`send_file` 再加一道防呆：地址指向本机时直接拒绝并提示重新配对。
- **前端进度轮询的定时器要常驻**：任务 id 列表**不能**在 effect 依赖里取（依赖数组是空 → 定时器建立时一个任务都还没有 → 永远不轮询，队列一直停在「0 B / 进行中」，哪怕后台早已传完）。定时器每拍自己从 ref 里取当前在跑的 id（`jobsRef` + `stRef`）；库里 state='sending' 的行也要一并轮询（可能是别的标签页发起的）。另外**速度没测出来时别显示剩余时间**（speed=0 时会算出「剩余 167722 小时」这种荒谬数字）。契约在 `tests/test_lan_transfer.py::TransferLoopTest::test_reverse_pairing_keeps_peer_port`。
- **速度靠流式换**：单请求整传（`Content-Length` 已知）+ 1MB 读写块 + `TCP_NODELAY` + 大 socket 缓冲，**不做 multipart 分块 / 不 base64 / 不压缩**——这三处是局域网传输慢的头号来源。实测回环 200MB ≈ 0.6s（322MB/s）。
- **进度与取消**：发送方按已发字节本地算速率与剩余时间（`on_progress` 回调 200ms 节流）；取消是「置旗标 + 通知对方删 `.part`」，**不许硬砍 socket**。
- **别忘了通知**：收到文件弹桌面提醒（`notifier.desktop_popup`，事件复用 `remind`）。
- **凭据必须长期有效（2026-10-27 修「一重启就配不上」）**：监听端口与配对码**都是长期项**，落 `lan` 域（`port` 默认 45301，`pair_code` 首次开启服务时生成并落库）。老实现两样每次重开都换（`bind 0` 随机端口 + 每次 `gen_code()`），于是**对方重启后本机存的地址与密钥全废**——而地址**只在「传输成功后」才刷新**（`touch_lan_peer` 只在 200 响应后才调），连不上就永远更新不了，**是死锁不是降级**；「在 UI 上关掉再打开服务」同样触发。固定之后对方重启 → 地址不变、密钥不变 → 配对关系自动延续。配套三条：① **端口被占要明说**（`start()` 捕 OSError 抛中文「端口 45301 被占用…换一个」），**绝不静默回退随机端口**——回退等于又回到老问题；② **凭据版本 `KEY_VER`**（`lan_peers.key_ver` 列 + `_migrate` 补列）——推导方式变更就 +1，老行 `key_ver=0` 读出来标 `needs_repair`，前端显示「需重新配对」并给一键重配入口，发送时直接报「对方需要重新配对」而不是让人对着 10061 猜；③ **长期凭据的代价要说清**：端口固定 + 码长期有效 = 知道对方 IP:端口与码就能推出密钥（`device_id` 在配对请求里明文传），靠「设置里一键重置配对码」（旧码立即失效、对方需重配一次）、签名 ±300s 时间窗、端口「只收不读」三条兜底。契约在 `tests/test_lan_transfer.py::PersistentCredentialTest`（含**对方重启后不重新配对就能直接传**的端到端用例）。
- **别把「手机传文件」那条链一起改成固定端口**：`vigil/lan_share.py` 是**扫码即用的临时会话**（URL + token + 2 小时有效期），凭据本来就该每次会话换——它没有「长期配对关系」，所以随机端口是对的。两条链只有身份/发现/确认流不同，**端口策略也不同**（一条长期、一条临时），别互相"对齐"。
- **前端页面结构（2026-10-27 重构，AirDrop 式「设备带 + 大投放区」）**：`LanPage.jsx` 拆三段——**设备带**（本机凭证卡 + 已配对设备卡横排 + 「添加设备」瓦片；设备卡即是「接收方选择器」，**选谁与传文件合成一个动作**，不再像旧版那样「左栏选设备、右栏拖文件」左右跳）/ **大投放区**（左 57%，标题随目标变「把文件拖到「XXX」」，三态 off·no-target·ready）/ **传输记录**（右 43%，收发**合并成一条流**，`SegTabs` 按全部·发送·接收筛选并带计数徽标）。两条配套：① 合并流 = 库里 `lan_transfers` + 内存实时 job + 服务端 `status().receiving`（正在收的文件名/大小/已收字节）三处合并后按时间倒序，行首用方向图标区分收/发；② **收件目录入口只有一处**——发送卡底部常驻一条「收件目录 路径 · 已接收 N 个 · 共 X MB」，别在传输记录卡再放第二个（同一个入口出现两次＝用户要猜该点哪个）。旧版把配对码放大成 26px 海报、占了首屏黄金视口，现在它是凭证卡里的一行等宽小字。
- **已收文件可打开 / 可删除（2026-10-27 补）**：收到文件行给三个动作——打开文件（`window.pywebview.api.open_file`，用系统默认程序打开；`open_path` 对文件只是在资源管理器里**选中**它，不是打开）/ 打开所在目录 / 删除。删除走 `POST /api/lan/inbox/delete {tid}`：按 tid 查记录的 `local_path`，路径必须严格在收件根内（否则 403），删文件后**连记录一起删**——文件没了记录还留着，就是一行点不开的僵尸。配套：`status()` 暴露 `receiving`（正在收的文件名/大小/已收字节/来源），`_recv` 的终态条目留 10 分钟后清理，别让字典无限长。
- **这条页面的三个 CSS 坑（都踩过）**：① **antd 的 `danger` 变体压不掉**——按钮想做成「平时灰、hover 才红」时别用 `danger` prop（它的 variant 背景色由 antd 的 CSS-in-JS 控制，外部 `color` 覆盖不掉，暗色主题切完还会反超），用普通 `type="text"` + 自定义 class 自己管颜色；② **同权重 CSS 按源顺序生效**——窄屏断点必须放 `lan.css` **末尾**，否则被后面的 `.ln-card` / `.ln-tile` 基础规则盖掉（`.ln-card{min-height:0}` 压掉断点里的 `min-height:300px`，症状是矮窗口下卡片被裁到屏幕外）；③ **flex item 的 `flex-basis:0` 在高度 auto 的父容器里不贡献高度**——单列布局时投放区会被自己的 `min-height` 顶出卡片外（内容压到下一张卡上），要用 `flex: 1 1 auto`。
- **启动器能直接局域网发送（2026-10-27 补）**：剪贴板里是文件（或粘贴/拖入文件）时，识别结果里**每个已配对设备各出一项**「局域网 · <设备名>（ip:port）」，排在工具动作**前面**——它更贴近「把文件给对面」这个意图，比「发去图片处理」更直接。执行走 api 层注入的回调（`launcher.execute(..., lan_send=...)` → `Api._lan_send_files`）：`launcher_content` 是纯内容模块、**不碰运行态服务**，开服务与起后台推送由 api 层负责。两条纪律：① **推送一律后台线程**（`send_file` 是同步的大文件流式传输，直接调会把启动器卡死）；② **服务默认关闭，但用户点了「局域网发送」就顺手开起来**——点了就是明确意图，不开这一步必然失败、用户还得自己再跑一趟。凭据版本对不上的设备**不列**（密钥已作废，发过去也连不上，那条由「局域网传输」页面提示重新配对）。发送失败要有桌面通知（`_lan_send_worker` 的 except 分支）——启动器点完只提示「正在发送」，没有后继通知就等于静默失败。
- **前端**：`frontend/src/pages/LanPage.jsx` + `features/lan/`（卡片组件与格式化）+ `styles/lan.css`（`ln-` 前缀）；文件路径来自 `window.pywebview.api.pick_any_files()`，拖拽则读 `File.path`（浏览器模式拿不到路径，降级提示用按钮选）。
- **测试**：`tests/test_lan_transfer.py`（密钥对称性 / 签名校验 / 文件名净化 / 两端回环实传 / 未配对拒绝 / 关闭释放端口）。

## 后端约定

- **依赖策略（2026-10 起放宽）**：**不再要求"核心零第三方依赖"**，可以引入依赖（含纯 Python 库，如 `jsonschema`）。仍然遵守两条：① **可选能力必须降级**——用 `try: import x except ImportError:` 包住，缺包时用内置实现或跳过该能力，绝不让主路径挂掉（桌面/ONNX/oss2/FFmpeg/`jsonschema` 都是这个模式）；② 新增依赖要写进 `requirements.txt`（或 `requirements-desktop.txt`）并说明用途，别只在自己机器上跑得起来。
- HTTP 层是标准库 `BaseHTTPRequestHandler`；JSON 走 `Api.handle`，裸字节流（上传/Range）走 `web_streams.py`。
- **静态资源缓存三档（唯一实现在 `web_streams._static_cache_policy`）**：`index.html` 一律 `no-store`（发版后旧 HTML 会引用已删除的 hash 资源，表现成「改了没生效」或白屏）；`assets/` 下带 8 位内容 hash 的产物 `public, max-age=31536000, immutable`（Vite 产物，名字即指纹）；其余同名文件 `no-cache` + ETag/304（favicon、logo 这类是原地覆盖，用 immutable 就永远刷不新）。**别按「是不是 .html」两分了事**——2026-10 之前所有静态文件都发 `no-cache` 且没有 ETag，连 304 都拿不到，每次启动都要把首屏 862KB 重下一遍；写错这两种都不会报错，只表现为「打开有点慢」或「更新不生效」。契约在 `tests/test_static_cache.py`（含路径穿越仍 404）。
- 路由表是显式列表（`vigil/api/__init__.py` 的 `self.routes`），handler 签名 `(match, query, body) -> (status, dict)`，参数错抛 `ApiError`。
- **媒体导出目录统一（图片 / 视频 / 音频）**：直接写入用户选定或默认目录，**不再按日期建 `daymark-*-日期` 子目录**；同名文件由 `video_tools.unique_output_path` 加 `-1/-2` 唯一化。三处同口径：图片 `image_tools.write_folder`、音频 `api.audio.audio_save`、视频 `api.video._resolve_out_dir` + `video_tools.process_one`。新增导出能力别再自己造时间文件夹。
- Storage **主库**单连接 + `RLock`，新代码不要开多连接；写路径经 Mixin 方法，别绕过。**唯一例外：文件索引独立库**（`file_index.db`，`storage/index_store.py`）——索引是可重建缓存，维护成本不许占用主库锁（见「文件管理」节的解耦规矩）。
- 密钥不进日志（`vigil_logging` 的 `_RedactFilter`）；webhook 只允许 `http(s)://`。
- **自动化任务的可靠性三件套（通知 / 重试 / 续跑）**：① 跑完通知——`deliver.notify`（`never`/`failure`（默认）/`always`）由 `Scheduler._notify_auto_result` 判定后走 `Notifier` 的 `auto` 事件（桌面弹窗/Toast/Webhook/邮件，渠道在「设置 → 通知渠道」），**定时任务无人值守，成败必须推得到人**；成功通知附产物开头 120 字摘要（光看「执行成功」不知道跑出了啥），`skipped` 也按 failure 档推「已跳过 · 无数据」；② 节点重试——`retry` 字段（0-3；AI 类节点默认 1，命令/脚本默认 0），**配置类检查（没配 Key）在重试循环之外**，别把它卷进重试（会把「去哪配」的提示换成模型裸报错）；③ 失败续跑——`auto_runs.node_outputs` 存各节点完整产出（单节点截 6 万字、总 80 万字上限），`run_task(resume_run_id=…)` → `execute_graph(cached_outputs=…)` 直接复用已算出的节点，接口 `POST /api/auto/tasks/run {resume_run_id}`（trigger=`resume`）。前端执行详情只有一份实现：`components/AutoRunView.jsx`（结果弹窗与 `AutoHistoryModal` 共用），别再写第二套步骤渲染。测试锁在 `test_auto_scheduler.AutoNotifyTest` / `test_auto_engine.ExecuteGraphTest`。
- **自动化任务是「AI 编译一次、按图执行」的节点图**（2026-10 扩展执行语义）。`auto_graph.NODE_TYPES` 是唯一注册表——校验、编译提示词、前端泛型表单三处同时生效，加节点/字段只改这一处。执行器分发收口在 `auto_engine._run_node_once`（重试循环与自愈重跑共用，改执行语义只改这里）：
  - **条件分支 `condition`**：AI 按 `criteria` 判定（json_mode），连线带 `branch: yes|no`（普通连线空串，`_clean_edge` 会清洗非法值）；只有被选分支上的下游真的执行，另一分支节点步骤标 `skipped`（画布虚线灰显，不是失败）。提示词口径「数据为空或拿不准一律不满足」——无人值守下漏跑一个分支比误跑好补救。前端在 condition 卡上画**两个出口端口**（绿=满足 1/3 高度、红=不满足 2/3 高度），连线按分支着色。
  - **AI 自愈**：`local_fetch`/`shell_run`/`script_run`/`http_fetch` 节点重试耗尽后，把「错误+参数+上游摘要」喂给模型出修正参数（`repair_node_params`，json_mode），**必须**过 `clean_params` 归一 + 危险命令闸门才重跑一次；参数没变（模型认为不是参数问题）保持原失败；单次运行自愈预算 `MAX_REPAIRS_PER_RUN=3`；`ai_generate/condition` 不参与（失败是网络/配置，没参数可修）；单步调试（`/api/auto/run-node`，`allow_repair=False`）保持确定性。自愈成功时节点步骤的 detail 记「首次失败 + AI 自愈已修正参数」，一个节点仍只占时间线一行，且修正参数随 `step.fixed_params` 留痕（收尾条「固化」按钮回写任务图，见下）。
  - **跨次记忆**：`ai_generate` 的 `memory=last` 把本任务上一次**成功且非空**的产出（截 8000 字）注入提示词——「对比上周/只写新增」靠它；失败历史与空产物不算「上次产出」，注入块由 `run_task` 查 `list_auto_runs` 得出、经 `execute_graph(memories=…)` 传入（memories 字典口径见下）。
  - **空数据跳过**：`local_fetch` 的 `skip_empty=skip` 且取数命中空标记（`_EMPTY_FETCH_RESULTS`：空串/「（查询无结果）」/「（该时间范围内没有提交记录）」）→ 整次运行 `status=skipped`，不跑下游、不投递；`_format_rows` 0 行时返回标记串是 skip 判定的依据，别改丢。
  - **调度四种**：`daily` / `weekly`（HH:MM + 星期）/ `interval`（1~72 小时，`_valid_schedule` 校验）/ `chain`（任务链，见下）。interval 按「上次跑完 + N 小时」判定且**从未跑过则立即跑**；`_auto_fired` 的按天 key 不适用于 interval（一天多次），防重靠 `last_run`（只在跑完时回写）+ `_auto_inflight` 两层。
  - **增量改图**：编排/对话请求带 `base_graph`（画布当前图）即为修改模式——模型输出**完整**新图，未提到的节点 id/参数/坐标原样保留。
  - **对话式编排（flow-chat，2026-10）**：底部编排面板是**聊天式四段**（`.auto-aibar` → `.auto-aibar-head` / `.auto-chat` 消息流 / `.auto-aibar-input` / `.auto-aibar-foot`）：头部**常驻**（徽标 + 「AI 编排」+「N 条对话」+ 右对齐「新对话」与收起键——第一条消息落下来时面板不再跳一下高度）；消息流 `max-height:320px` 内滚动（`scrollbar-gutter:stable`，出滚动条不横跳），用户气泡右 / AI 气泡左带圆形头像位、正文一律 `AiText` Markdown（错误分支共用同一只气泡，只是红字，别写第二种气泡）；输入是**凹槽**（`--surface-3` 底 + `:focus-within` 描主色），起手 1 行最多 5 行自增高（Enter 发送 / Shift+Enter 换行）；动作行＝左「⚡ 开始执行」+ 中按键提示 + 右**圆形主发送键**（`flex:none` 钉死、空输入 disabled）。**折叠不卸载**：胶囊与面板同时挂在 `.auto-dock` 里，靠 `.is-folded` 切状态——所以开合播得出过渡动画（条件渲染的元素没有「上一个状态」可插值），输入到一半的草稿也不会因折叠丢。动效分工：面板（div）用 `transform`（`translateY(--enter-y) scale(.96)` ↔ 原位，开 `--dur-slow --ease-out` 延 40ms、收 `--dur-fast`）；**胶囊是 `<button>`，动效必须走独立 `translate`/`scale` 属性**——它的 `:active` 会被全局按压反馈写 `transform`，用 transform 做动效两者互相覆盖。气泡进场用 `autoChatIn`（animation）、面板开合用 transition，不在同一元素＝没有叠两层淡入。**点画布空白处自动收起**：`AutoCanvas` 在 `startPan` 里上抛 `onBlankPress()`（该函数已有「只认画布本体 / `data-pan=1`」的闸，节点卡与左上节点面板都 stopPropagation，所以**点节点不收起**、检查器照常开），页面接 `applyFold(true)`；折叠状态只有 `applyFold` 一个写入口（同步落 `localStorage.vigil_auto_chat_fold`），别再散着 `setChatFolded`。**跟滚要看贴底状态**（`chatStickRef` + `onScroll`）：流式草稿每 400ms 更新，用户往上翻看时不许把他拽回底部，只有发送/原本贴底才跟随。**胶囊/面板居中一律用 `left:0; right:0; margin-inline:auto`，绝不用 `left:50% + translateX(-50%)`**——按钮按压反馈（base.css）会写 transform，`:active` 一按就把居中覆盖、胶囊横跳半个身位、mouseup 落到画布、click 永不触发（2026-10-15 用户报「点击好几次打不开」的真凶；全局反馈**没有**换成独立 `scale`——首页 / SSH 另有 6 处自己写 `:active{transform}` 的按压，换了会变成双重缩放）。思考过程流式进 `status.reasoning`（截 12000 字、只进内存 job 不落库），气泡里默认折叠成「深度思考 · N 字」可展开。**单行 Input 写长需求是灾难**（2026-10 用户截图反馈），别改回去。用户说需求 → 模型先检查当前图（缺节点/参数可执行性/歧义），讨论方案 → 用户说「开始执行」才 emit_graph 提交，提交即 dry-run，失败原因作为工具结果回喂（模型修正重提或如实说明）→ 总结回复。**会话落库**（2026-10 用户点名「保存一下会话历史」——以前只在前端内存里，切页/重启就丢）：`auto_chat_sessions` / `auto_chat_msgs` 两表，一个任务一份「最近会话」；第一句话常发生在画布还没保存成任务之前，所以 `task_id` 可空、`auto_chat_touch` **只挂没主的**会话（已归属的不搬家；前端跨任务发消息时不带旧 session_id，AutoPage 的 sameTask 判定，双保险）；user 消息随 `POST /api/auto/flow-chat` 进库、助手回复在 job 收尾进库（错误也落，带 `applied`/`is_err` 标记），随请求带的历史**不重存**；`GET /api/auto/chat?task_id=` 载入（**默认落点跳过 0 消息的空会话**——「新对话」留下的空段 updated_at 更大，纯按时间取会把有内容的历史整个盖掉，2026-10 真实反馈「会话历史怎么看不到了」；全是空会话才回落最近那条）、`GET /api/auto/chats?task_id=` 列历史会话（条数 + 首句摘要）、`GET /api/auto/chat?task_id=&session_id=` 按 id 精确切换（跨任务归属拒绝）、`POST /api/auto/chat/new` 开新段、删任务级联清会话；前端编排面板头部「历史」弹层切换回看（AutoPage 的 `openChatSession`，文本契约在 `test_auto_api.AutoPagePayloadContractTest`）。`POST /api/auto/flow-chat` = 一个后台 job（复用编译 job 字典与状态接口，status 多带 `reply`、`draft` 与 `reasoning`）；base_graph 是画布当前图——**画布是图的真源**，出图不落库、由自动保存接管；预算 `FLOW_CHAT_TURNS_MAX=5` 轮（设置可调，编排会话历史条数上限 `FLOW_CHAT_MAX_HISTORY` 只是护栏，真闸门是「设置 → AI 设置 → 会话上下文」预算）。三条硬规矩（都来自 2026-10-15 的真实抱怨「AI 回复之后不会自己动手编排」，用真实模型复现确认过）：① **先谈方案，说「开始执行」才动图**——工作模式分讨论轮与执行轮：讨论轮（用户在聊方案/提问题）模型只回文本是**正确行为**，绝不催办；执行轮 = 用户最后一条消息命中 `_is_go_signal`（开始执行/动手吧/可以了/出图吧/go…，措辞表见 `_GO_RE`，讨论措辞不得误触发）而模型仍未发 tool_call 时，服务端在同一回合内追一次 `FLOW_CHAT_NUDGE` 催办重跑（**只追一次**，实测它连着三轮都只追问「路径用哪个」，画布永远不动）。两条历史教训都别忘：无差别催办会毁掉「和它讨论方案」的能力（用户 2026-10-15 点名要持续沟通），完全不催办会让执行指令石沉大海。② **提交失败要留下真因**——参数不是 JSON / 没有 nodes / 结构不合法 / 试跑失败，各自的 `problem` 文案既回喂给模型**也写日志**（以前只有一行「模型提交图（0 节点）」，三种失败分不开、排查全靠猜），`finish_reason=length` 时直接提示调大 Max Tokens；轮次用尽仍没图时 reply 要说清「我几次提交的图都没通过校验」，绝不回空串让界面显示「已处理」。③ **模型漏带节点要点名**——修改模式下把 `base` 里被丢掉的节点 id 写进 reply（「新图比原图少了 N 个节点…」），丢了东西不能无声。配套流式：一次深度思考实测 117~164 秒、整段对话可到 4 分钟以上，所以前端**不能按固定总时长判超时**——`draft`/`state`/`turn` 任一变化都算「有进展」，静止超 `CHAT_IDLE_MS`(2 分钟) 或总超 `CHAT_HARD_CAP_MS`(15 分钟) 才收，同时把草稿实时打字进气泡（`AiText streaming`）；只显示「正在编排…」就是用户眼里的「卡住」。一次性 `/api/auto/compile` 保留（内部复用与契约测试仍用），**前端编排只走 flow-chat**。
  - **编译自检（试跑 + 自修复）**：编译产出图后自动 dry-run 一轮——只真跑 local_fetch（SQL/路径是高频错误源），其余节点占位（shell/脚本/http 有真实副作用，必须等用户确认图之后）；失败把原因回喂修复器（`_compile_self_heal`，emit_graph 修一轮）再试跑；修不好图照常返回、警告写进 notes——用户不当第一个测试员，但试跑问题绝不静默。
  - **节点全景（2026-10 扩到 8 类）**：5 类基础节点之外新增 **http_fetch**（仅 http(s)，非 2xx 按失败处理，错误带状态码与响应开头，可自愈；URL 参数每行 key=value 自动拼查询串，请求体分 JSON（发送前校验 + 自动 Content-Type）/表单/纯文本，请求头里写了 Content-Type 则以用户为准）、**save_file**（上游产出/自定义内容落 UTF-8 文件，显式编码由节点保证，凭据区与日迹数据目录拒写）、**notify**（流程中途发通知，走 Notifier 现有渠道；notifier 由调度器经 `run_task(notifier=…)` 线程进来，调试不传只留痕）。三者都过 `normalize` 参数归一；前端检查器对这三类走**通用 schema 渲染**（后端加字段前端零改动）。**路径字段带 `picker` 标记**：检查器渲染「选择」按钮调系统选择框（`pick_folder`/`pick_compare_file`/`pick_save_path`，另存为是 jsapi 的 SAVE_DIALOG 新方法），浏览器里降级为提示手动粘贴——覆盖取数的仓库/文件路径、写文件路径与命令/脚本的**工作目录 cwd**（取数的 path 由 source 动态决定 dir/file，不走标记）；注册表字段的 `picker` 属性只给前端看，别塞进提示词口径。**节点定位口径**：受控原语（取数/写文件/HTTP/通知）与万能逃生舱（命令/脚本）是有意分层、不是重复——各节点 desc 已写明「读文件用取数、落盘用写文件、调接口用 HTTP」，改 desc 时别把这层取舍删掉。**JSON 请求体是 CodeMirror 编辑器**（`JsonCodeEditor.jsx`，`@uiw/react-codemirror` + `@codemirror/lang-json` + `@codemirror/lint`，前端新增依赖的用途即此）：语法高亮 + jsonParseLinter 行内标错，输入时所见即所是，经 React.lazy 单独分包不进主包，配色跟随 html[data-theme]；HTTP body 的 JSON 模式走它，后端发送前校验仍是兜底——别退回纯 textarea。
  - **AI 查证（工具模式）**：ai_generate `with_tools=on` 时走只读工具循环（`query_db`/`read_file`/`git_log`，与取数节点同一套安全边界），预算 `AI_TOOL_CALLS_MAX=8` 次调用 / `AI_TOOL_TURNS_MAX=6` 轮往复，次数用尽强制要求直接产出；工具错误转文字回喂模型，不炸生成。**工具回合绝不带 json_mode**。
  - **结构化输出**：ai_generate `output_format=json` 走 json_mode（语法合法 JSON，下游脚本可直接解析）；与工具模式互斥。
  - **跨次记忆升级**：`memories` 字典 {"last":…, "external":…}——`memory=other` 按名称引用其他任务最近一次成功产出（`_resolve_memory_source`，精确匹配优先其次包含），找不到按「不参考」跑，绝不挡流程。
  - **任务链（kind=chain）**：schedule={"kind":"chain","task_id":N}——任务 N 成功后点燃下游；防环三层：只认 ok、`CHAIN_DEPTH_MAX=5` 深度封顶、inflight 防重；时间调度忽略 chain；保存时校验上游存在且不能是自己。
  - **自愈固化**：自愈修正的参数随步骤留痕（`step.fixed_params`），收尾条出「固化自愈参数(N)」按钮 → `POST /api/auto/tasks/apply-repair` 才回写任务图（改图必须经过人手确认）；失败且自愈也没救回来时收尾条提示人工调整。
  - **焦点跟随执行节点（`AutoCanvas`，2026-10）**：执行时把 `statusById` 里 `running` 的那个节点**平移到画布正中**（缩放不动），~300ms  glide 过渡配合既有的绕卡进度环。三条不许破坏的口径：① **整卡已在视野内（24px 余量）就不动**——刚点过「适应」的用户不该被拉回正中（真机实测：窄排布 4 节点跑完 transform 不变、glide 0 帧）；② **只有程序化移动才挂 `is-gliding`**（`.auto-layer.is-gliding { transition: transform var(--dur-slow) var(--ease) }`）——手动平移/拖节点起手必须 `setGlide(false)`，否则画布会跟在鼠标后面（`startPan` / `startNodeDrag` 里摘）；③ 用户正在拖（`dragging`）时暂停跟随，手动优先。开关是缩放条上的「跟随」（主色淡底=开），持久化 `localStorage.vigil_auto_follow`，关掉后跑完整任务 transform 一帧不动。
  - **任务健康度**：列表卡显示最近 20 次运行的成功率/均耗时/自愈运行次数（`_task_health_stats` + `storage.count_auto_repairs`，LIKE 扫 steps 不解析全量 JSON）。
  - **画布布局约束**：左上是常驻节点面板（`.auto-palette`，150px 宽），自动排布（`_auto_layout`）与手动加节点的默认 x 从 240~250 起排，别改回去——否则首个节点被面板压住。
  - **详情页是满高工作台（2026-10 二次重构，别改回「页头+编排框」的老布局）**：44px 瘦顶栏（返回/状态点/任务名就地编辑/上次运行/保存状态字/调度 chip/历史/立即运行/更多）→ 画布吃满剩余高度；调度/提醒/启用收在调度 chip 的 Popover 里。**保存是自动的**（防抖 1.2s + 运行/返回前冲刷 + 单飞防乱序，「立即运行」没有"先保存再运行"的限制）——前端没有保存按钮，顶栏只显示状态字。**节点编辑只有右侧检查器一个入口**（`AutoNodePanel.jsx`，选中即开、点空白即关；旧的 `AutoNodeModal` 弹窗已删除，别再引入第二套编辑界面）。**检查器悬浮在画布右缘（不占列、画布不回流），拖动画布/拖节点期间必须隐藏**——AutoCanvas 在事件回调里同步上抛 `onDraggingChange`（别改回 effect 转发，慢一帧面板会闪现），面板用 `is-hidden` 淡出且保持挂载（表单/试跑结果不丢）。AI 编排是画布**底部悬浮的聊天面板**（`.auto-aibar` 四段：常驻头部 / 消息流 / 输入区 / 动作行，结构见上条 flow-chat）。**运行反馈只留画布一处**：顶部中央的「运行状态位」——运行中是 HUD 进度条，跑完同位换成收尾条（`.auto-runbar`，「查看结果」进弹窗）；**不发应用内通知卡**（运行中/完成都不发，人不在画布前由 deliver.notify 的系统级渠道负责），别再把两套完成提示叠回来。**卡片正文是摘要**（最多 3 行截断，meta 只放非默认参数；拖动时卡身淡出、连线删除钮隐藏），全文看检查器。**节点运行动画是「绕卡进度环」**（conic-gradient + mask 露 2px 边，`@property --run-p` 插值）：st-running 主色光循环绕行，st-ok 绿色光走满一圈（.48s）才弹完成徽章，随后 `.auto-edge-live` 流向下一节点；别再往卡片头加第二道光带。删组件/删样式前先确认 `.auto-*` 契约测试与 payload 契约（`test_auto_api.AutoPagePayloadContractTest`）还能过。
- **自动化任务的本地命令/脚本（`shell_run` / `script_run`）有硬安全闸门**：危险指令判定唯一实现在 `auto_graph.command_reject_reason`（规则清单**可加不可松**，宁可误杀；命令行规则之外另收脚本级递归删除 `shutil.rmtree` / `fs.rm … recursive` / `rimraf`），**落图（`normalize`）与执行（`auto_engine._exec_shell` / `_exec_script`）两道门都调它**——安全控制允许这种冗余，别删任何一道；编译提示词第 8 条把边界告知模型。带超时（`timeout_sec` 1~300）与输出截断，工作目录过 `auto_graph.path_reject_reason`（凭据区 + **日迹数据目录根及内部**整棵拒——库里明文存着 LLM Key/SMTP 密码，read_file 读出 vigil.db 就是随 ai_generate 把密钥发给模型厂商；数据目录集合的解析唯一实现在 `auto_engine._guard_dirs`＝库所在目录 + move_data_dir 标记目录 + 默认 `%APPDATA%/vigil`，别自己数 `__file__`；项目工作目录/其它用户目录不拦；`shell_run`/`script_run` 无法沙箱化、命令仍可读写数据目录，属已知残余风险）。**上游产出经 stdin 喂给命令/脚本**（`input=`），没有上游必须 `stdin=DEVNULL` 立即 EOF——绝不继承控制台 stdin（真实卡死：`[Console]::In.ReadToEnd()` 等到天荒地老）；**Windows 上命令统一前置 `chcp 65001`**（PowerShell 5.1 的 `[Console]::In` 默认按 OEM 936 解码 UTF-8 stdin，会把「开发日志」读成「寮€鍙戞棩蹇?），落盘编码由提示词侧要求显式 UTF-8（Python `open(..., encoding='utf-8')` / `Set-Content -Encoding UTF8`）。执行全程 INFO 级逐步日志（节点开始/完成/失败 + 命令与超时摘要），卡在哪看控制台最后一行。启动时 `Scheduler` 调 `storage.mark_interrupted_runs()` 收尾孤儿 running 行（否则界面永远转圈 + 再跑 409）。**但那条只覆盖「进程死了」**：线程池里没进引擎就退出（任务被删、已停用）同样要把那条 run 行收尾——一律走 `Scheduler._abandon_run(run_id, task_id, reason)`，漏了就是用户看到的「点立即运行卡在转圈，之后再点全被 409 顶死」。**口径：`enabled` 只管定时与链式自动触发，手动「立即运行」（`trigger` 属 `Scheduler.MANUAL_TRIGGERS` = manual/resume）对停用任务照常执行**，别拿调度开关去拦显式意图；前端 `AutoPage.jsx` 的 run 轮询也要有连续失败/超时收尾（见「前端轮询失败不许静默」）。脚本按语言落临时文件执行（Python 走 `_python_executable` 解析——开发机直接用 `sys.executable`，**打包版里它是 Vigil.exe，跑 .py 等于再开一个桌面端会被单例锁拒绝**（2026-10-15 安装版真实事故），按「安装目录捆绑的 python/ → 系统 PATH」找真实解释器（release 时捆绑 3.11 embeddable，见打包节），都找不到给「装 Python 3」的中文提示；JS 用 `node`，缺 node 给中文提示）。测试锁在 `tests/test_auto_graph.py::CommandSafetyTest`（**放行清单也受保护**，别把日常构建/查询命令误伤进去）。
- **提醒卡片与测试通知（2026-10）**：`POST /api/notify/test` 接受 `notify` 草稿（桌面弹窗 / Webhook / 邮件），在内存里并进已存配置后分发、**不落库**；邮件密码走掩码约定（不传沿用已存、`null` 清除、非空覆盖）。设置页「通知渠道 → 发送测试通知」用它，保证刚填完 SMTP 点测试不会走旧配置。桌面卡片事件语义（down/up/todo/remind/countdown/auto/expiry/test）的标签与配色在 `components/DesktopNotify.jsx` + `styles/notify.css`；窗口尺寸由 `desktop/popup.py` 实测 `.notify-card` 后贴合，别写死高度。通知链接可能是完整地址（`dashboard_url` 拼的），跳转前走 `popup.hash_target` 取 fragment 再赋给 `location.hash`。
- **热榜收藏同步（2026-10）**：`gh_favs` 以 repo 为跨设备身份（自增 id 不同步），本地写推进 rev/rev_at/device_id，取消收藏写墓碑（`deleted_at`）；快照 `format 3` 新增 `gh_favs` 域，`sync.is_dirty` 计入收藏改动，合并用 `fav_content`。旧版客户端会因格式过新拒绝拉取新快照——跨设备前先升级。别把删除改回物理 DELETE，否则离线设备会把收藏推回来。
- **GitHub 热榜：口径与语言的唯一真源是 `vigil/trending.py` 的 `_SCOPE_SPECS` / `LANGS`**（注册表模式）。加一个榜＝加一条表项（`label` / `sub` / `source` / `since` / `lookback` / `topic` / `window`），校验、查询串、页签元数据三处同时生效；`GET /api/trending` 把 `scopes`/`langs` 随包返回，**前端不许再手写第二份口径清单**（以前 `TrendingPage.jsx` 自己写了一份 `SCOPES`，加口径要改两处、必然漂移；`tests/test_trending.py::TrendingFrontendContractTest` 用文本契约钉住）。两条取数路径由 `source` 决定：① `source:"html"`（`hot`/`week`/`month`）读官方 Trending 页——**GitHub 明确不提供 /trending 的 API**，只能抓 `article.Box-row`，好处是不吃 API 配额、自带「N stars today/this week/this month」，且**按新增星标排、不限建库时间**，这是 Search 的 `created:>=` 口径永远看不到的「老仓库突然爆火」；② Search API（`new`/`ai`）用 `_query` 按表项拼 q。五条约定：(a) 缓存 key 是 `日期|scope`，**选了语言才追加 `|语言`**（留空沿用老 key，历史数据与既有测试不失效）；(b) `window` 决定「和哪一期比」——日环比比昨天、周榜比 7 天前、月榜比 30 天前，`attach_history` 据此对出 `delta_stars` / `rank_change` / `new_entry` / `streak_days`，**没有上一期就返回 False 且一个字段都不写**（把「不知道」报成「没涨」就是假数据），并回一句 `note` 让前端说明，别默默少列；所以历史必须连续：调度器 `_trending_daily_fetch` 每天落库一次（`github.auto_fetch` 开关 + `github.fetch_time` 时刻，五步契约走全），只靠用户打开页面则哪天没打开哪天断档。时刻判定走 `_trending_due(now)`（`now >= 今天那个点`，`00:00` = 一起来就抓），**判定只看「过没过去」而不是一次性窗口**——应用当时没开、或抓取失败在退避，当天之后任何一轮检查都会补上；**测试里必须把 fetch_time 设成 `00:00`**，否则 09:00 之前跑用例会「什么都没做也通过」，是假绿不是假红）；(c) HTML 不是契约：正则解析条数低于 `HTML_MIN_ITEMS` 就当改版，**降级让 AI 读页面**（`_parse_html_with_llm`，json_mode + `validate_json`），**防幻觉硬闸：抽出的 repo 必须出现在原始 HTML 里，否则整条丢弃并记日志**——把「编造项目」降级成「漏列」；没配 AI 就用已解析的部分，一条都没有才抛中文 `ValueError`，绝不出静默空榜；(d) star/fork 的取数正则是 `stargazers"[^>]*>(?:\s*<[^>]+>)*\s*([\d,]+)`——**必须只跳标签不跳数字**，写成 `>.*?([\d,]+)` 会抓到 svg 的 `height="16"` 当成星标数（真实页面踩过，测试 fixture 里因此要带带属性的 svg）；(e) `flag_suspicion` 给疑似刷星项写 `suspect` 理由，**只标注、不排除**——实测官方榜首就是农场（2026-10：`morluto/rea` 标称本周 +21 万★，但 24.6 万★ 只有 833 个 watcher；另一例：建库 15 天 6.1 万★、1813 个 issue、同账号两个万星孪生仓库），静默删项用户既不知道少了什么也无从纠正；五条信号（forks>stars / 新建仓库 issue≥200 / 爆星却几乎无 fork / 同作者多仓库霸榜 / **官方标称 gained 与我们两次快照差得对不上**）都只用榜单自带字段，宁可漏标也不误伤真爆款。**星标增量、排名变化、连续在榜、存疑标记都是视图字段**：`_persistable` 落库前剥掉（`_ITEM_VOLATILE` / `_ROW_VOLATILE`），每次读按最新历史重算。已删掉「总榜」（`stars>1000` 按星标排序实测天天是 build-your-own-x / awesome / public-apis 那几个，零变化零信息量），别再加回来。
- 可选能力缺失时给中文可执行提示（该装什么），不要抛英文栈给用户。

## 命令行（Windows 开发机）

**不要写死工具路径**——开发机不止一台，`bash.exe` / `pwsh.exe` 装在哪会变（系统 Git、PortableGit、MSIX 别名各不相同）。**每次先探一次，再决定用哪条命令**；探出来的绝对路径只用于当前会话，别抄进文档或脚本。

### 第一步：探测当前会话的工具链

```bash
# Git Bash 在哪 —— Agent 的 Bash 工具本身就是 Git Bash，这条最可靠
which bash && cygpath -w "$(which bash)"   # → 形如 F:\...\PortableGit\usr\bin\bash.exe
bash --version | head -1                   # → GNU bash 5.x (x86_64-pc-cygwin)
which git && git --version                 # git 通常在同一发行版里（.../mingw64/bin/git）
```

```powershell
# PowerShell 7（pwsh）在哪、几版；以及"当前这个 shell 自己是几版"
(Get-Command pwsh -ErrorAction SilentlyContinue).Source
$PSVersionTable.PSVersion.ToString()
$PSVersionTable.PSEdition                   # Desktop = 5.1；Core = 7.x
```

示例输出（本机实测，仅示意格式，**以实际探测为准**）：

```
bash  → F:\...\resources\vendor\PortableGit\usr\bin\bash.exe   (bash 5.3.15)
pwsh  → C:\Users\<用户>\AppData\Local\Microsoft\WindowsApps\pwsh.exe   (7.6.7)
当前 shell → 5.1.22621.7582 / PSEdition=Desktop
```

### 两个必踩的坑（实测踩过）

1. **从 PowerShell 敲 `bash`，命中的是 WSL，不是 Git Bash。**
   `Get-Command bash` 返回的是 `C:\Windows\system32\bash.exe`（WSL 存根）——那是**另一个 Linux 环境**：
   `/f/...` 这类路径不通、Windows 侧的 python 也不在 PATH 里。要 Git Bash **必须用上面探出来的完整 `bash.exe` 路径**，别直接写 `bash`。
2. **会话里的 PowerShell 可能是 5.1，不是 7.x。**
   即使机器装了 pwsh 7（`pwsh.exe` 在 `%LOCALAPPDATA%\Microsoft\WindowsApps\`），Agent 的 pwsh 工具仍可能起在
   **Windows PowerShell 5.1**（判据：`$PSVersionTable.PSEdition -eq 'Desktop'`）。
   5.1 会**改写引号、`$`、反斜杠**（连嵌套双引号都吃掉）——所以**转义敏感的命令一律交给 Git Bash**，
   不要赌当前 shell 是 7.x，先跑一次 `$PSVersionTable.PSVersion` 确认。

### 用法约定

- **单行 / 简单命令**：当前 shell 直接跑（先按上面确认它是 5.1 还是 7.x）。
- **多行脚本 / 大量引号 / heredoc / 需要 `grep|sed|awk|find|xargs`**：**优先 Git Bash**（零转义最稳），
  或写成临时 `.sh` / `.py` 文件再执行；**临时文件用完删掉，别留在仓库**。
- **Agent 侧**：Bash 工具本身就是 Git Bash，这类活直接用它，不必从 pwsh 绕。
- 中文输出：bash 里 `export PYTHONIOENCODING=utf-8`；pwsh 里 `$env:PYTHONIOENCODING='utf-8'`
  （pwsh 7 默认 UTF-8，通常不用设；5.1 建议显式设）。
- Git Bash 调用模板（把 `<BASH>` 换成上面探出的真实路径，工作区路径按实际改）：

```powershell
# ① 复杂/多行命令：先用编辑器写 .sh 文件，再执行（零转义，最稳）
& '<BASH>' --noprofile --norc /f/dkj/project/vigil/tools/xxx.sh

# ② 一行命令：--% 停止 PowerShell 解析，引号原样交给 bash
```

- **盘符映射规则**：Windows 的 `F:\a\b` → bash 的 `/f/a/b`（**盘符小写 + 正斜杠**）；
  `F:\...` 反斜杠形式只用于 PowerShell 侧的可执行文件路径。当前工作区是 `D:\project\vigil` → `/d/project/vigil`。
- Unix 工具齐全：`grep / sed / awk / sort / head / tail / find / xargs`（Git 的 `usr\bin`）；`npm run build` 在 bash 里也正常。

## 测试

**默认只跑「与本次改动相关的测试」，不要每次都跑全量**（全量约 3.5 分钟、结果噪音大，用户明确要求；2026-10 实测 2256 项）：

```bash
# LLM 层（reports.py 的思考/JSON/校验）
python -m unittest tests.test_llm_thinking tests.test_llm_json_mode tests.test_llm_json_output tests.test_llm_polish
# 设置契约 / 路由层
python -m unittest tests.test_settings_payload tests.test_api
# GitHub 热榜（trending.py 口径注册表/环比/存疑 + 调度器每日落库 + 前端文本契约）
python -m unittest tests.test_trending
# 报告侧
python -m unittest tests.test_devlog tests.test_reports
```

- **`python -m unittest discover -s tests` 只在三种情况跑**：① 发布前 ② 改动横跨多个域（如同时动 storage + api + 前端）③ 用户明确要求。
- **在 Python 3.10 上全量会有一条「假红」**：`test_record_tools.WindowCaptureThreadTest.test_feeds_at_wall_clock_pace` 断言 100fps 下 0.3s 出 ~30 帧。Windows 上 3.10 的 `time.sleep` 粒度约 15.6ms（3.11+ 才切到高精度 waitable timer），而抓帧线程间隔是 10ms——睡过头后被「落后超过一帧即重新对齐」丢帧，只能跑到 ~70fps。**这是环境限制不是回归**：同一条在 3.13 上通过，且只影响 fps ≥ ~65 的录制目标（默认 30fps 不受影响）。要根治得在 `_window_capture_thread` 里调 `timeBeginPeriod(1)` 或改 waitable timer——属录制侧改动，需真机录制验证，别顺手改。
- 前端改动没有单测：跑 `cd frontend && npm run build`（内含 `check-jsx` 门禁）。跨前后端的形状（如 `BLOCKING_TYPES`、设置 payload 字段）**补一条文本契约测试**，比全量跑更值。
- Win32/GUI 用 Fake 对象隔离（见 `test_clipboard_auto_paste`、`test_foreground`）；**不要**在测试里杀真进程、弹真窗。
- 新增设置/路由时补一条契约测试，防止前后端形状漂移。
- **测试必须确定性**：不许依赖执行顺序、宿主机系统代理/注册表、毫秒级时钟。2026-10-19 的两个真实例子：① `gh_trending_recent` 只按 `fetched_at DESC`，批量刷新把几十行写进同一毫秒，同毫秒的行走 SQLite 扫描顺序 → 搜索/启动器列表两次结果不一样（已补 `key DESC` 兜底）；② `test_net_proxy` 的 3 条红一度被归因成「环境问题」，实际是 `ProxyHandler` 的 bypass 口径错了——**测试红了先查产品代码，别急着甩给环境**。修抖动要修根因（排序加 tiebreak、时间源可注入），不许靠加 `sleep` 或放宽断言糊过去。

## 打包与发布（很少动）

- PyInstaller **onedir**（onefile 有 `%TEMP%` DLL 竞态，别改成 onefile）。
- 版本与 `update.json` 走 `tools/release.py`（`--lite` 打轻量包：输出 `dist/VigilSetup-lite-<版本>.exe` 与 `update-lite.json`，**绝不改 `update.json`**，否则已装完整版会被自动更新换成轻量版；lite 标志同时写入 `VIGIL_PACK_MODE` 供 spec 剔除模型，Inno 通过 `/DPACK_TAG=-lite` 区分产物名）；ONNX 模型不进 git，见 `models/NOTICE.md`。release.py 的构建预检**覆盖两份依赖清单**（`requirements-desktop.txt` + `requirements.txt`，缺哪个自动 pip 补装——漏装 = 打出来的包静默降级，2026-10-16 实测「桌面依赖就绪」掩盖了 `requirements.txt` 里的 pypinyin 缺失；注意 `pip show` 的退出码在「部分命中」时返回 0，缺失名单要从 WARNING 文本解析）；**release.py 会在 PyInstaller 之后自动捆绑内嵌 Python**（`dist/Vigil/python/`：官方 3.11 embeddable + `._pth` 启用 import site + 预装 pip/requests，zip 缓存到 `build/`）——脚本节点因此在没装 Python 的机器上开箱可用；下载/捆绑失败只警告跳过（脚本节点退回系统 Python 口径），Inno 的 `recursesubdirs` 会自动带上 python/ 目录。**内嵌 Python 那两个坑（2026-10-17 一次发布白折腾）**：① 发布日志全是中文 + `✓`/`⚠`/`…`，中文 Windows 控制台默认 cp936，`print("✓…")` 会 UnicodeEncodeError（`build_desktop.bat` 靠 `PYTHONIOENCODING=utf-8` 兜着，直接 `python tools/release.py` 没有）——所以 `main()` 自己 `_force_utf8_console()`，日志行再用 `_safe()` 按 stdout 实际编码试编一次；**成功提示一律放 try 之外**，旧写法把它放进 try，编码异常被当成「捆绑失败」触发 `rmtree`，把已经装好 pip/requests 的目录删了（失败提示自己的 `⚠` 又再炸一次，真原因还看不见）；② 判「已捆绑」要看成品（`python.exe` + `Lib/site-packages/pip`），只看 `python.exe` 会把半成品静默跳过；清不掉残目录必须报出该删哪个目录。
- **双击安装报 `Setup was unable to create the directory ...\Temp\is-*.tmp  Error 5 拒绝访问` ＝ 项目目录被打了 Low 完整性标签**（2026-10-12 真踩过，重点看这条）：
  - **因果链**：带沙箱的智能体工具在项目里跑过命令/构建（沙箱给工作区打 `Mandatory Label\Low:(OI)(CI)` + 一套沙箱 DACL，让 Low 沙进程能写工作区、写不了系统其它地方）→ 打包产物继承 Low → **Windows 规则：新进程 IL = min(调用者, 镜像文件标签)**，双击时 Explorer 哪怕是 High，安装进程也跑在 Low → Low 写 Medium 的 `%TEMP%` 被 no-write-up 拒 → Error 5。向导之前的外层加载器就挂了，**与安装包内容无关**；`/LOG` 都不会生成。
  - **症状边界**：项目树内所有 exe 都中招（含 `dist\Vigil\Vigil.exe` 便携版：进程 Low 写不了 `%APPDATA%\vigil`）；已装到 `%LOCALAPPDATA%\Programs\Vigil` 的程序不回溯、不受影响；应用内升级（安装器下到数据目录再跑）也不受影响。
  - **诊断**：`icacls "D:\project\vigil"` 和 `icacls dist\VigilSetup-*.exe` 看 `Mandatory Label` 行。**注意 `Get-Acl`/`.Sddl` 默认不读 SACL，看不到标签**——只信 `icacls`。进程侧验证：双击出错时 Setup 进程活着，读其 token IntegrityLevel 会是 `S-1-16-4096`(Low)。
  - **解决**（两条，顺序不能反；PowerShell 下 `(OI)(CI)` 必须加引号，否则被当语法解析）：
    ```
    icacls "D:\project\vigil" /setintegritylevel M /T /C      # 先递归改现有 6 万+文件
    icacls "D:\project\vigil" /setintegritylevel "(OI)(CI)M"  # 后给根目录补继承标志（前一条会把根的标志剥掉）
    ```
  - **必须用管理员终端跑，且 `icacls` 的退出码会骗人**（2026-10-27 实测）：Agent 进程是**过滤过的管理员令牌**（`BUILTIN\Administrators` 是 deny-only，token 里没有 `SeRelabelPrivilege`），非提权跑这两条 → 递归那步**每个文件都「拒绝访问」**，但 `icacls` 照样**返回 0**。别看退出码，看输出里的「已成功处理 N 个文件; 处理 M 个文件时失败」——M 是 8 万多就等于没改。提权做法：把两条命令写进 `.cmd`，`Start-Process -FilePath <cmd> -Verb RunAs -Wait`（会弹 UAC，用户点「是」），日志重定向到 `%TEMP%` 再读。改完的判据是 `icacls <路径>` 出现 `Mandatory Label\Medium Mandatory Level:(NW)`，根目录那条还要带 `(OI)(CI)`（继承标志，前一条递归会把它剥掉）。**只信 `icacls` 的 `Mandatory Label` 行**——`Get-Acl`/`.Sddl` 默认不读 SACL 看不到标签，`-Audit` 又要 `SeSecurityPrivilege`（Agent 令牌没有）。
  - **复发**：只要又让沙箱智能体碰这个目录就可能再打上。打包后双击安装前先 `icacls` 看一眼；见到 Low 重跑上面两条。沙箱那套 DACL（自定义 SID、`Everyone` deny DeleteChild）与标签是配套的，改标签不影响它。

## 已知可选依赖基线

开发机缺 `oss2` / ONNX 时，`test_cloud`、`test_remove_watermark`、部分桌面小窗用例会挂——这是环境缺包，不是回归。跑全量前先心里有数。

**解释器版本天花板（2026-10-19 盘点）**：开发机与打包链都在 **Python 3.11**。`pymupdf` 2.0 没有 cp311 轮子（`pip` 直接报 `No matching distribution`），所以 PDF 侧停在 1.28.2——**这不是漏升级，是版本天花板**。要动得先升解释器（3.12 已由 CI 矩阵覆盖，3.13 需另验 opencv/rapidocr 轮子），再重验 PyInstaller + ONNX + WebView2 整条打包链，属独立任务，别夹在业务改动里做。
