# 超大文件拆分可行性 —— 逐个评估报告

- **评估日期**：2026-10-14
- **评估对象**：`docs/CODE_REVIEW_2026-10-14.md` 中 M-5 列出的 9 个超大文件
- **评估方法**：与 `novels.py` 同一套判据 —— ①结构类型 ②模块级可变状态 ③真正的复杂度热点（AST 实测最大函数）④测试覆盖 ⑤调用点改动面 ⑥重构可验证性
- **数据来源**：AST 静态分析 + 全仓 import 追踪 + 测试文件实测统计

> 核心判据：**一个重构"能否保证不破坏功能"，取决于它有没有回归网。** 有测试的模块拆错了会立刻变红；没测试的模块拆错了只能靠用户发现。本报告据此分级。

> **路径快照说明（2026-10-14 补记）**：本报告写于同日**目录重构之前**，表中的 `vigil/novels_flow.py` / `vigil/api_novels.py` / `vigil/novels_agent.py` 等为**当时的扁平路径**。重构后对应 `vigil/novels/flow.py`、`vigil/api/novels.py`、`vigil/novels/agent.py`（映射见 `AGENTS.md`）。**未完成项与当前行数见 `docs/REFACTOR_REMAINING_2026-10-14.md`。**

---

## 一、汇总：风险分级与建议顺序

| # | 文件 | 行数 | 结构类型 | 模块级可变状态 | 最大函数（AST 实测） | 测试覆盖 | 风险 | 建议 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `vigil/reports.py` | 1712 | **纯函数 × 53** | 无（仅常量） | `llm_tool_turn` 150 | 506 行专测 + 被 27 文件引用 | 🟢 **低** | ✅ 可拆 |
| 2 | `vigil/novels.py` | 2837 | **纯函数 × 52** | 无（仅常量） | `build_messages` 600 | **6689 行 / 21 文件** | 🟢 低（拆文件）/ 🟠 中（拆函数） | ✅ 拆文件可做 |
| 3 | `vigil/novels_agent.py` | 1774 | 函数 × 70 + 2 类 | 无（仅常量表） | `run_tool_loop` 161 | 7 文件引用 | 🟢 **低-中** | ✅ 可拆 |
| 4 | `frontend/src/styles/novel.css` | 2822 | 纯 CSS | — | — | 无（CSS 无测试） | 🟢 **低** | ✅ 可拆（注意层叠顺序） |
| 5 | `vigil/api_novels.py` | 1955 | **Mixin × 101 方法** | `log` / 定时器 | `novel_health` 144 | 3 文件引用 | 🟠 **中** | ⚠️ 按域拆 Mixin |
| 6 | `vigil/novels_flow.py` | 1388 | 函数 × 19 + 1 类 | 无 | `run_generation_action` **382** | 12 文件引用 | 🟠 **中** | ⚠️ 需先补特征测试 |
| 7 | `vigil/record_tools.py` | 2097 | **GUI + 线程 + 3 类** | **2 个 global + 5 处锁/状态** | `_begin_countdown` **337** | **仅 1 文件 / 479 行** | 🔴 **高** | ❌ 不建议动 |
| 8 | `frontend/src/pages/ImagesPage.jsx` | 1963 | **React 单组件** | 94 个 hooks | — | **无任何测试** | 🔴 **高** | ❌ 先建前端测试 |
| 9 | `frontend/src/pages/NovelWorkspace.jsx` | 2918 | **React 单组件** | 72 个 hooks | — | **无任何测试** | 🔴 **高** | ❌ 先建前端测试 |

**关键结论**：
- 可以**放心拆**的只有 **4 个**（reports.py、novels.py 的拆文件部分、novels_agent.py、novel.css）；
- **2 个需谨慎**（api_novels.py、novels_flow.py）——有回归网，但热点函数复杂；
- **3 个高风险**（record_tools.py、两个前端页面）——**回归网缺失**，拆了无法验证。

---

## 二、逐文件详评

### 🟢 1. `vigil/reports.py`（1712 行）—— 最低风险

**结构**：**0 个类、53 个顶层纯函数**，职责在文件头注释里已写明三块：`sync_project()`（git 收集）/ `build_daily()`+`build_weekly()`（报告生成）/ `llm_polish()`（LLM 润色）。

| 判据 | 实测 |
| --- | --- |
| 顶层 class | **0** |
| 顶层 def | **53**（纯函数） |
| `global` 声明 | **0** |
| 模块级可变容器 | 无（`LLM_PROVIDERS`/`_SYSTEM_BASE`/`REFINE_PRESETS` 等均为只读常量） |
| 最大函数 | `llm_tool_turn` 150 行（无巨型函数） |
| 调用方式 | `from . import reports as reports_mod` → **属性访问**，全仓无 `from reports import X` 散点 |
| 测试 | `test_reports.py` 506 行；另被 **27 个测试文件**引用（LLM 基础设施被广泛依赖） |

**结论**：与 `novels.py` 同为"纯函数桶"，且**职责边界已经清晰**，是 9 个文件里最适合拆的。
**建议方案**：按注释里的三块职责拆为 `reports_sync.py`（git 收集）/ `reports_build.py`（报告生成）/ `reports_llm.py`（LLM 调用），`reports.py` 保留转发层。**风险低，可验证。**

---

### 🟢 2. `vigil/novels.py`（2837 行）—— 拆文件低风险，拆函数中风险

**结构**：1 个类（`_NoLimit(dict)`，旧调用兼容壳）、52 个顶层纯函数、0 个 `global`。

| 判据 | 实测 |
| --- | --- |
| `global` 声明 | **0** |
| 模块级可变容器 | 常量字典/元组/正则（`NOVEL_STYLE_PROMPTS`、`_ACTIONS`、`ACTION_ROLES`…），运行时只读 |
| 最大函数 | **`build_messages` 600 行**（30 个 action 分支）、`apply_archive` 265、`format_card_checklist` 97、`ingest_bible_json` 93、`revert_archive` 88 |
| 调用方式 | 主路径 `from . import novels as nm`；**另有 6 处 `from .novels import X` 直接导入**（`novels_agent.py` 的 `open_foreshadows`/`chapter_global_no`/`next_fb_no`/`FB_MUST_PAY_STRENGTH`/`scan_ai_cliches`/`scan_repetition`） |
| 测试 | **21 个文件 / 6689 行**，回归网最厚 |

**结论**：
- **拆文件**：低风险。保留 `novels.py` 转发层后，6 处直接导入**照常可用**，调用点零改动。
- **拆 `build_messages`（600 行）**：中风险。它是 30 分支 + 顺序累积共享局部状态，需先补特征测试。
- 说明：`_ACTIONS` 是一个约 500 行的模块级配置字典（L1540-2065），是"文件长"的一大来源——**纯数据，可原样搬到 `novels_actions.py`，零风险**。

**建议方案**：先做**纯搬移**（`novels_actions.py` 放 `_ACTIONS`、`novels_bible.py` 放 bible 相关、`novels_prompt.py` 放 build_messages 一族），`novels.py` 保留转发。**这一步风险低、收益大。**

---

### 🟢 3. `vigil/novels_agent.py`（1774 行）—— 低-中风险

**结构**：2 个类（`Tool`、`ToolContext`）、**70 个顶层函数**、仅 6 个方法。本质是"工具实现 + 注册表"。

| 判据 | 实测 |
| --- | --- |
| `global` 声明 | **0** |
| 模块级可变容器 | `TOOL_REGISTRY`、`BODY_EDIT_TOOLS`、`FRAMEWORK_STAGES` 等（注册表/常量） |
| 最大函数 | `run_tool_loop` 161、`dispatch` 71、`revert_one_tool_write` 66（均不巨型） |
| 测试 | 7 个文件引用 |

**结论**：以纯函数为主 + 一张工具注册表，拆分是机械操作。
**建议方案**：拆为 `novels_agent_core.py`（循环/调度）+ `novels_agent_tools.py`（工具实现）+ 保留注册表转发。**风险低-中，可验证。**

---

### 🟢 4. `frontend/src/styles/novel.css`（2822 行 / 128KB）—— 低风险

**结构**：纯 CSS，0 个 JS 组件。

**结论**：CSS 拆分**不改变任何选择器语义**，风险最低。唯一注意点：**CSS 靠声明顺序决定层叠优先级**，拆文件时必须保持 `@import` 顺序与原文件顺序一致（或统一走一个入口文件按序 import）。
**建议方案**：按区域拆 `novel-editor.css` / `novel-chat.css` / `novel-bible.css` 等，入口 `novel.css` 按序 `@import`。**验证方式**：`npm run build` + 肉眼比对关键页面样式。

---

### 🟠 5. `vigil/api_novels.py`（1955 行）—— 中风险

**结构**：**1 个类 `NovelApiMixin`，101 个方法**，`self.storage` 出现 **133 次**。这是**路由 Mixin**，与纯函数模块性质不同。

| 判据 | 实测 |
| --- | --- |
| 最大函数 | `novel_health` 144、`_job_start` 143、`novel_batch_start` 120 —— **全是中等规模，无巨型函数** |
| 模块级可变容器 | `_AUTO_REVIEW_TIMERS`、`_AUTO_REVIEW_LOCK`（后台定时器状态） |
| 调用方式 | `from .api_novels import NovelApiMixin`（被 `api.py` 组合进总路由）；`from .api_novels import cover_ctype_of`（被 `web_streams.py`） |
| 测试 | 3 个文件引用 |

**结论**：**"方法多但不巨型"**——问题不是复杂度失控，而是**单文件方法数太多**。拆分是机械的，但因 `self.storage` 深度耦合，需保持 Mixin 组合正确。
**建议方案**：按业务域切成 `api_novels_gen.py` / `api_novels_bible.py` / `api_novels_cover.py` 等，各出一个 Mixin，`api.py` 的继承列表里加上它们。**风险中，有测试可验证。** 收益中等（主要是可读性）。

---

### 🟠 6. `vigil/novels_flow.py`（1388 行）—— 中风险

**结构**：1 个类（`FlowReporter`）、19 个顶层函数、18 个方法。

| 判据 | 实测 |
| --- | --- |
| 最大函数 | **`run_generation_action` 382 行**、**`run_chapter_flow` 350 行** ← 两个巨型编排函数 |
| 模块级可变容器 | 无（`_ACTION_TEMPERATURE`、`_BUILD_ACTION` 为常量） |
| 测试 | 12 个文件引用 |

**结论**：文件长度主要由**两个 350+ 行的编排函数**撑起，性质与 `build_messages` 同类——顺序累积共享状态，拆分易错。
**建议方案**：**先给这两个函数补特征测试**（固定输入→快照输出），再按阶段拆成子步骤函数。**风险中，需测试前置。**

---

### 🔴 7. `vigil/record_tools.py`（2097 行）—— 高风险，不建议动

**结构**：3 个类（`RecordError`、`_WindowFrameGrabber`、`RecordHotkey`）、39 个函数、36 个方法。**这是录屏工具，含 tkinter GUI + 多线程 + 屏幕采集 + 音频。**

| 判据 | 实测 | 风险点 |
| --- | --- | --- |
| `global` 声明 | **2 个**（`_storage`、`_last_cfg`） | **存在模块级可变状态** |
| 模块级可变容器 | `_record_lock`、`_st`、`_click_events`、`_pick_lock`、`_last_cfg` | **锁 + 运行时状态交织** |
| GUI 依赖 | tkinter/Toplevel/Canvas 等 **14 处** | GUI 逻辑难以自动化测试 |
| 最大函数 | `_begin_countdown` 337、`_record_ui_thread` 307、`worker` 290、`_pick_region_overlay` 223 | 巨型函数集中在 UI/线程 |
| 测试 | **仅 `test_record_tools.py` 479 行** | **对 2097 行文件，覆盖过薄** |

**结论**：**这是 9 个文件里最不该动的。** 三重风险叠加：①有 `global` 和锁状态 → 拆分易破坏时序；②GUI/线程代码 → 无法自动化验证；③测试覆盖薄 → 拆错了没人发现。**拆它的期望收益（可读性）远小于破坏录屏功能的风险。**

**建议**：**保持现状**。若确要改善，先补录屏流程的集成测试，再议。

---

### 🔴 8. `frontend/src/pages/ImagesPage.jsx`（1963 行 / 76KB）—— 高风险

**结构**：**仅 1 个顶层组件**，内含 **94 个 `useState`/`useEffect`**。即"一个组件 1900 行"。

| 判据 | 实测 |
| --- | --- |
| 顶层组件数 | **1** |
| hooks 数量 | **94** |
| 测试框架 | **无**（`package.json` 无 vitest/jest/playwright/cypress） |
| 构建脚本 | 仅 `npm run check`（JSX 语法）+ `npm run build` |

**结论**：**无任何自动化回归网**。拆一个 94 hooks 的单组件 = 重新划分状态边界，是 React 重构里最容易引回归的一类改动，而**没有任何测试能接住错误**。
**建议**：**先建前端测试**（引入 vitest + testing-library，或至少 playwright 冒烟），再拆。在此之前不动。

---

### 🔴 9. `frontend/src/pages/NovelWorkspace.jsx`（2918 行 / 140KB）—— 高风险

**结构**：**仅 4 个顶层函数**（`fmtAgo`、`takeSnapshot`、`diffSnapshots`、`ChapterRow`），**72 个 `useState`/`useEffect`** → 一个约 2800 行的巨型组件。

| 判据 | 实测 |
| --- | --- |
| 顶层组件/函数 | 4（其中 3 个是纯工具函数） |
| hooks 数量 | **72** |
| 测试框架 | **无** |

**结论**：与 `ImagesPage.jsx` 同类，且规模更大（140KB）。**无测试 = 拆了无法验证。**
**建议**：**先建前端测试**。拆分时优先抽"无状态展示子组件"（如 `ChapterRow` 已是先例）+ 自定义 hook，从低耦合处切入。

---

## 三、建议执行顺序（按"风险从低到高、收益从大到小"）

**第一批 · 可立即执行（纯搬移，低风险，有回归网）**
1. `novels.py` → 把 `_ACTIONS`（约 500 行纯数据）与 bible/prompt 函数搬入兄弟模块，`novels.py` 保留转发层；
2. `reports.py` → 按 git 收集 / 报告生成 / LLM 三块拆；
3. `novels_agent.py` → 拆 core / tools；
4. `novel.css` → 按区域拆 + 入口按序 `@import`。

**第二批 · 需先补测试（中风险）**
5. `api_novels.py` → 按域拆 Mixin（机械操作，测试已有）；
6. `novels_flow.py` → 先给 `run_generation_action` / `run_chapter_flow` 补特征测试，再拆。

**第三批 · 暂缓（高风险，回归网缺失）**
7. `record_tools.py` → 保持现状（GUI+线程+global+薄测试）；
8. `ImagesPage.jsx` / `NovelWorkspace.jsx` → **先引入前端测试框架**，否则不做。

---

## 四、一个贯穿性的判断

这份代码库的**后端有较厚的回归网**（1321 个测试），所以后端拆分的风险总体可控——只要**每一步都跑全量测试**、**保留转发层**、**先搬纯数据再动逻辑**。

**真正卡住重构的不是代码本身，而是前端零测试。** 在引入前端测试之前，那两个 React 巨型组件的任何拆分都是"盲拆"。若你希望推进前端拆分，**第一步应该是建测试，而不是拆文件**。
