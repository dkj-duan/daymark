---
name: 日迹 Daymark
description: 本地优先、冷静克制、层次清晰的单人 Windows 桌面工作台设计系统。
colors:
  accent-blue: "#2563eb"
  accent-blue-hover: "#1d4ed8"
  accent-blue-weak: "#f1f5fe"
  accent-blue-dark: "#3b82f6"
  accent-blue-dark-hover: "#60a5fa"
  accent-blue-dark-weak: "#1b2a44"
  canvas-light: "#fbfbfb"
  surface-light: "#ffffff"
  recessed-light: "#f4f4f5"
  track-light: "#e9e9ec"
  hover-light: "#f3f3f5"
  canvas-dark: "#151619"
  surface-dark: "#1c1e24"
  recessed-dark: "#22252d"
  elevated-dark: "#232730"
  track-dark: "#2a2e38"
  hover-dark: "#252933"
  ink-primary-light: "#18181b"
  ink-secondary-light: "#52525b"
  ink-muted-light: "#71717a"
  ink-primary-dark: "#eff2f6"
  ink-secondary-dark: "#b8c0cd"
  ink-muted-dark: "#8e97a6"
  status-green: "#16a34a"
  status-orange: "#d97706"
  status-red: "#dc2626"
  status-purple: "#7c5cfc"
  status-cyan: "#0891b2"
typography:
  page-title:
    fontFamily: "\"Segoe UI Variable Text\", system-ui, \"Segoe UI\", \"PingFang SC\", \"Microsoft YaHei\", sans-serif"
    fontSize: "22px"
    fontWeight: 740
    lineHeight: 1.25
    letterSpacing: "-0.025em"
  section-title:
    fontFamily: "\"Segoe UI Variable Text\", system-ui, \"Segoe UI\", \"PingFang SC\", \"Microsoft YaHei\", sans-serif"
    fontSize: "15px"
    fontWeight: 700
    lineHeight: 1.35
    letterSpacing: "-0.01em"
  body:
    fontFamily: "\"Segoe UI Variable Text\", system-ui, \"Segoe UI\", \"PingFang SC\", \"Microsoft YaHei\", sans-serif"
    fontSize: "13.5px"
    fontWeight: 400
    lineHeight: 1.6
  label:
    fontFamily: "\"Segoe UI Variable Text\", system-ui, \"Segoe UI\", \"PingFang SC\", \"Microsoft YaHei\", sans-serif"
    fontSize: "12px"
    fontWeight: 600
    lineHeight: 1.4
  caption:
    fontFamily: "\"Segoe UI Variable Text\", system-ui, \"Segoe UI\", \"PingFang SC\", \"Microsoft YaHei\", sans-serif"
    fontSize: "11px"
    fontWeight: 500
    lineHeight: 1.35
  mono:
    fontFamily: "ui-monospace, \"Cascadia Code\", \"JetBrains Mono\", \"SFMono-Regular\", Consolas, monospace"
    fontSize: "12px"
    fontWeight: 400
    lineHeight: 1.5
rounded:
  xs: "6px"
  sm: "8px"
  control: "10px"
  card: "14px"
  panel: "16px"
  pill: "999px"
spacing:
  xs: "4px"
  sm: "8px"
  md: "12px"
  lg: "16px"
  xl: "20px"
  2xl: "24px"
  3xl: "32px"
components:
  button-primary:
    backgroundColor: "{colors.accent-blue}"
    textColor: "{colors.surface-light}"
    rounded: "{rounded.control}"
    height: "32px"
    padding: "0 14px"
  button-default:
    backgroundColor: "{colors.surface-light}"
    textColor: "{colors.ink-primary-light}"
    rounded: "{rounded.control}"
    height: "32px"
    padding: "0 14px"
  button-sm:
    rounded: "{rounded.sm}"
    height: "28px"
    padding: "0 10px"
  button-lg:
    rounded: "12px"
    height: "38px"
    padding: "0 18px"
  input:
    backgroundColor: "{colors.recessed-light}"
    textColor: "{colors.ink-primary-light}"
    rounded: "{rounded.control}"
    height: "34px"
    padding: "0 11px"
  card:
    backgroundColor: "{colors.surface-light}"
    textColor: "{colors.ink-primary-light}"
    rounded: "{rounded.card}"
    padding: "16px 20px"
  modal:
    backgroundColor: "{colors.surface-light}"
    rounded: "{rounded.panel}"
  chip:
    backgroundColor: "{colors.recessed-light}"
    textColor: "{colors.ink-secondary-light}"
    rounded: "{rounded.pill}"
    padding: "2px 10px"
---

# Design System: 日迹 Daymark

> **唯一真源**：全局 CSS 令牌定义在 [base.css](frontend/src/styles/base.css)，暗色覆写在 [dark.css](frontend/src/styles/dark.css)，Ant Design 运行时主题同步在 [util.js](frontend/src/lib/util.js)（`antdTheme()`）。新增/修改样式必须优先引用现有令牌，禁止在组件中硬编码散落的色值、野圆角或未定义变量。

## Overview

**Creative North Star: "Quiet Desk Workbench"（安静的桌面工作台）**

日迹 Daymark 是单人高频使用的本地桌面工具，覆盖速记、待办、收件箱、笔记、SSH 终端、自动化流程、站点监控与密码库。界面追求 **Linear / macOS Sequoia / Raycast** 式的克制与秩序：视觉结构由大面积中性表面与微弱的明度阶梯承载，主色蓝仅用于当前位置、主操作与聚焦环；高频操作保持瞬时响应，偶尔触发的面板与弹窗采用干脆利落的 GPU 合成动效。

**Key Characteristics:**
- **低噪高信息密度**：不靠重边框和花哨渐变制造存在感，靠字重、明度阶梯和留白建立层级。
- **深浅双色同构**：浅色与暗色均维护独立的 4~5 阶表面海拔，绝不使用扁平的纯黑或单色灰板。
- **原生桌面手感**：等宽数字防抖动、细滚动条、立体键帽提示、清晰的键盘焦点环与完整的五态反馈。
- **零卡顿克制**：严禁 `transition: all`、`ease-in`、`scale(0)` 与高频快捷键动画；禁止在 xterm/画布旁对 flex 容器做 `width` 过渡。

## Colors

### Primary
- **Daymark Blue** (`#2563eb` 浅 / `#3b82f6` 暗，`--primary`): 主按钮、激活态图标、聚焦环、链接与关键进度条。
- **Daymark Blue Hover** (`#1d4ed8` 浅 / `#60a5fa` 暗，`--primary-hover`): 主色悬停态。
- **Daymark Blue Weak** (`#eef4ff` 浅 / `#1b2a44` 暗，`--primary-weak`): 选中导航项、启用状态胶囊与轻量高亮底。

### Neutral & Surface Elevation（4~5 阶表面）
| 层级 | 令牌 | 浅色模式 | 暗色模式 | 用途 |
| --- | --- | --- | --- | --- |
| L0 画布 | `--bg` / `--sidebar-bg` | `#f6f7f9` | `#151619` | 页面背景、左侧主导航底、设置页舞台底 |
| L1 卡片 | `--card` / `--surface` / `--surface-1` | `#ffffff` | `#1c1e24` | 业务卡片、表格容器、设置分组卡 |
| L2 内嵌 | `--surface-2` / `--soft` | `#f2f4f8` / `#f7f9fc` | `#22252d` / `#181a20` | 搜索条、子列表内嵌区、输入框休息态 |
| L3 轨道/悬停 | `--surface-3` / `--hover` | `#e8ecf3` / `#edf1f6` | `#2a2e38` / `#252933` | 分段槽、行悬停、小徽章底 |
| L4 浮层 | `--bg-elevated` | `#ffffff` | `#232730` | Modal、Drawer、Popover、Dropdown |

### Borders（半透明发丝线）
- **Standard** (`--border`): 浅 `rgba(15, 23, 42, .09)` / 暗 `rgba(255, 255, 255, .085)` —— 卡片与面板外边界。
- **Soft** (`--soft-border`): 浅 `rgba(15, 23, 42, .055)` / 暗 `rgba(255, 255, 255, .055)` —— 列表行分隔、嵌套内线。
- **Strong** (`--border-strong`): 浅 `rgba(15, 23, 42, .15)` / 暗 `rgba(255, 255, 255, .145)` —— 悬停与强调边界。

### Four-Tier Text Hierarchy
- **Primary** (`--text`): 浅 `#181c23` / 暗 `#eff2f6` —— 标题、正文主信息、关键数值。
- **Secondary** (`--text2`): 浅 `#4a5568` / 暗 `#b8c0cd` —— 标签、次要说明、未选中导航文字。
- **Muted / Tertiary** (`--text3` / `--muted` / `--text-muted`): 浅 `#647084` / 暗 `#8e97a6` —— 时间戳、占位符、辅助说明。

### Semantic Status
- **Green** (`--green` `#16a34a` 浅 / `#34d399` 暗，`--green-bg`): 在线、成功、已完成。
- **Orange** (`--orange` `#f59e0b` 浅 / `#fbbf24` 暗，`--orange-bg`): 警告、待保存、即将过期、降级。
- **Red / Danger** (`--red` / `--danger` `#e5484d` 浅 / `#f87171` 暗，`--red-bg`): 故障、危险操作、错误。
- **Purple / Cyan / Gold / Pink**: 仅用于分类标识与图表语义区分，不得喧宾夺主。

### Named Rules
**The 60/30/10 Calm Rule.** 中性画布与卡片占界面约 90%，主色蓝严格控制在 10% 以内，只回答“我现在在哪、下一步点哪”。
**The Surface-Step Rule.** 嵌套容器必须通过明度阶梯（如 L1 卡片内放 L2 内嵌块）区分层次，不要靠加粗实线边框堆叠“套娃”。

## Typography

**UI Sans (`--font-sans`):** `"Segoe UI Variable Text", system-ui, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif`
**Mono (`--font-mono` / `--mono`):** `ui-monospace, "Cascadia Code", "JetBrains Mono", "SFMono-Regular", Consolas, monospace`
**Brand:** 中文 `KaiTi / STKaiti`，英文 `Palatino / Georgia`（仅用于品牌标识与开屏）。

### Hierarchy
- **Page Title** (`--text-xl` `22px`, weight `740`, line-height `1.25`, tracking `-0.025em`, `text-wrap: balance`): `PageHead` 唯一主标题。
- **Dialog / Stage Title** (`--text-lg` `18px–21px`, weight `680–720`, tracking `-0.02em`): 设置舞台、详情页主标题。
- **Section / Card Title** (`--text-md` `15px`, weight `700`, tracking `-0.01em`): 卡片标题与分区头。
- **Body** (`--text-base` `13.5px–14px`, weight `400`, line-height `1.6`): 正文与列表主文字。
- **Label** (`--text-sm` `12px–13px`, weight `600`): 表单标签、表头、按钮、徽章。
- **Caption** (`--text-xs` `11px`, weight `500`): 时间戳、分组标题、角标。**硬下限**：用户可读提示/报错文字禁止小于 `11px`。

### Named Rules
**The Tabular Numerals Rule.** 所有动态数字（计数徽章、响应耗时、可用率、金额、表格数值列、倒计时、日期列）必须设置 `font-variant-numeric: tabular-nums`。

## Layout

- **基础网格**: `4px` 基准单位，使用标准阶梯令牌：`--space-1 (4px)`、`--space-2 (8px)`、`--space-3 (12px)`、`--space-4 (16px)`、`--space-5 (20px)`、`--space-6 (24px)`、`--space-8 (32px)`。
- **主骨架**: 固定视口 `100vh`，桌面端顶部 `36px` 无边框标题栏 + 左侧 `224px`（收起 `64px`）导航栏 + 右侧独立滚动内容区。
- **常规页宽度**: 默认 `max-width: 1280px`（`≥1600px` 放宽至 `1760px`）；工作台（`page-fit`）与宽屏信息页（`page-wide`）铺满视口不留死白。
- **响应式断点**: `≤920px` 侧栏折叠为横向条；`≤820px` 设置弹窗切为上下布局；`≤640px` 设置行切为单列。
- **密度原则**: 工具工作台（SSH / 自动化 / 文件 / 密码）偏紧凑（`10–14px` 内边距）；阅读与配置卡适中舒展（`16–22px`）。

## Elevation & Depth

浅色模式依靠 **柔和分层阴影 + 发丝细框**，暗色模式依靠 **4% 明度阶梯 + 1px 细环**（深底上的重阴影无效，靠色阶说话）。

### Shadow Vocabulary
- `--shadow-1`: 浅 `0 1px 2px rgba(15,23,42,.04), 0 3px 10px -2px rgba(15,23,42,.035)` / 暗 `0 1px 2px rgba(0,0,0,.24), 0 4px 12px rgba(0,0,0,.14)` —— 静态卡片。
- `--shadow-2`: 浅 `0 0 0 1px rgba(15,23,42,.03), 0 6px 18px -2px rgba(15,23,42,.075)` / 暗 `0 0 0 1px rgba(255,255,255,.05), 0 8px 24px rgba(0,0,0,.32)` —— 悬停卡片。
- `--shadow-3`: 浅 `0 0 0 1px rgba(15,23,42,.04), 0 20px 52px -6px rgba(15,23,42,.14)` / 暗 `0 0 0 1px rgba(255,255,255,.08), 0 20px 52px rgba(0,0,0,.48)` —— 弹窗、下拉、悬浮面板。

### Motion Grammar
- **时长令牌**: `--dur-fast (.15s)` 悬停/按压/变色、`--dur (.22s)` 局部进场/展开、`--dur-slow (.3s)` 滑块/抽屉。普通 UI 动画保持 `<300ms`。
- **缓动令牌**: `--ease-out: cubic-bezier(0.23, 1, 0.32, 1)`（进出场首选）、`--ease-drawer: cubic-bezier(0.32, 0.72, 0, 1)`（抽屉/停靠侧栏）、`--ease-spring: cubic-bezier(.22, 1.25, .36, 1)`（指示条微弹）、`--ease-slide: cubic-bezier(.645, .045, .355, 1)`（分段滑块）。
- **频率门禁**: `Ctrl+K` 等高频键盘动作**零动画**；悬停位移必须包裹在 `@media (hover: hover) and (pointer: fine)` 内；所有动效必须服从 `prefers-reduced-motion: reduce`。

## Shapes

全站圆角严格收口为 **5 档语义阶梯**，新代码禁止再引入 `5px / 7px / 9px / 11px / 13px` 等中间值：

| 档位 | 令牌 | 值 | 适用元素 |
| --- | --- | --- | --- |
| XS | `--radius-xs` | `6px` | 键帽、代码块、行内 Tag、极小图标块 |
| SM | `--radius-control-sm` | `8px` | 小号按钮、下拉菜单项、紧凑输入、激活小导航项 |
| Control | `--radius-control` | `10px` | 默认按钮、输入框、选择器、常规导航项 |
| Card | `--radius-card` | `14px` | 业务卡片、设置分组卡、KPI 统计卡 |
| Panel | `--radius-panel` / `--radius` | `16px` | 弹窗、抽屉、浮层、工作台主面板 |
| Pill | `--radius-pill` | `999px` | 筛选芯片、状态徽章、进度条、圆形头像 |

**The Concentric Radius Rule.** 嵌套圆角尽量满足 `外圆角 ≈ 内圆角 + 内边距`（例如 `14px` 卡片内含 `6px` 内边距和 `8px` 控件，或 `10px` 槽内含 `2px` 边距和 `8px` 滑块）。

## Components

### Buttons
- **尺寸三档**: `--control-sm (28px / 8px)`、`--control-md (32px / 10px，默认)`、`--control-lg (38px / 12px)`。同一操作条内禁止混排不同高度。
- **状态**: 默认/悬停/禁用（不透明度不低于 `.55`）/聚焦环；`.ant-btn` 按压仅变亮度不位移，防止连续点击工具栏时偏移命中区；自定义芯片与独立卡片按压可使用 `scale(0.96–0.985)`。

### Inputs & Search
- 休息态优先使用轻微内嵌底色（`--surface-2`）或细框（`--border`）；聚焦统一使用 `--primary` 描边 + `0 0 0 3px color-mix(in srgb, var(--primary) 13%, transparent)`。
- AntD `affix-wrapper` 内层 `<input>` 必须保持透明无框无影，严禁出现“框中框”。

### Cards & Grouped Settings Panels
- 静态卡片使用 `--card` + `1px solid var(--border)` + `--shadow-1`；在设置弹窗等场景中，让舞台背景略退半档（`--bg` / `#181a20`），分组卡自然浮出。
- 分组标题置于卡片外上方（间距 `8–9px`），行间用 `--soft-border` 内缩分隔，最后一行无底边。

### Tables & List Footers
- **禁止**在白色卡片内用 `var(--surface-2)` / `var(--surface-3)` 给 UI 列表表头、底栏铺厚灰带（会造成「白 | 灰 | 白 | 灰」夹心）。
- UI 列表表头与底栏统一与卡片同底（`var(--card)` 或 `transparent`）+ `1px solid var(--soft-border)` 细分割线，列名使用 `font-weight: 500` + `--text3`；仅文档/Markdown/CSV 内嵌数据表保留浅灰表头以助扫读。
- `var(--surface-2)` 只留给真正可交互的凹槽控件（分段切换轨道、搜索输入框、筛选槽）与局部状态徽章。

### Light Palettes（浅色 4 套可实时切换）
- 默认 `pure`（纯白清朗）：纯白侧栏 `#ffffff` + 近纯白画布 `#fbfbfb` + 零色偏灰凹槽 `#f4f4f5`。
- 可选 `paper`（暖纸静墨，含暖调低饱和语义色）、`neutral`（零偏铅灰，Linear 风）、`slate`（青石松烟，Craft 深青蓝）。通过 `html[data-theme="light"][data-palette="..."]` 隔离，零干扰深色模式。

### Dark Palettes（深色 4 套可实时切换）
- 默认 `charcoal`（炭黑静谧）：`#151619` 画布 + `#1c1e24` 卡片 + `#22252d` 凹槽。
- 可选 `midnight`（深海曜石，Linear 夜蓝 + 靛蓝 `#6366f1`）、`oled`（曜黑纯墨，`#000000` 真黑高对比）、`warm`（暖夜胡桃，`#171513` 暖灰棕 + 暖调语义色，契合「暖纸静墨」）。通过 `html[data-theme="dark"][data-dark-palette="..."]` 隔离。

### Navigation & Active State
- **禁止**在圆角导航项一侧画生硬的 `2.5px–3px` 单边竖条作为唯一激活指示。
- 统一采用 **柔和主色底 + 内环描边**（侧栏/报告/设置常规列表）或 **浮动卡片胶囊**（设置 V3 左轨：`#fff` 浅 / `#232730` 暗 + 细环）。

### Keycaps & Badges
- 快捷键/搜索键帽（`.top-search-kbd`、`.sc-kbd`）使用 `--font-mono`、`--radius-xs (6px)`、`1px solid var(--border)` + `0 1px 0 var(--border)` 立体底边影。

## Do's and Don'ts

### Do:
- **Do** 优先引用 [base.css](frontend/src/styles/base.css) 中的语义 Token，改色/改圆角/改节奏先查单源真值。
- **Do** 为所有动态数字（计数、延迟、金额、日期、进度）加上 `font-variant-numeric: tabular-nums`。
- **Do** 同时检查浅色与暗色模式，确保浮层（L4）比卡片（L1）高一阶、输入框（L2）不比卡片刺眼。
- **Do** 用 `transition` 显式列出属性名（如 `border-color, background-color, color, transform`），并统一使用 `--dur-*` 与 `--ease-*` 令牌。
- **Do** 在新增/修改样式后运行 `cd frontend && npm run audit:design`（PowerShell：`Push-Location frontend; npm run audit:design; Pop-Location`）检查是否引入硬违规。
- **Do** 保留有意设计的特殊表面（二维码纯白底、Excel 网格白底、终端深色块、日报便利贴微倾斜）。

### Don't:
- **Don't** 写 `transition: all` 或省略属性名的裸 `transition: 200ms ease`。
- **Don't** 在 UI 进出场中使用 `ease-in` 或 `scale(0)`（最小起始缩放 `0.92–0.97` + `opacity: 0`）。
- **Don't** 给 `Ctrl+K` 等高频快捷键动作加开关动画。
- **Don't** 使用未定义的 CSS 变量（如未兜底的自定义名称）；引用前在 `base.css` 确认已声明。
- **Don't** 对用户可见报错/提示文字使用小于 `11px` 的字号。
- **Don't** 在圆角盒子单侧画 `border-left: 3px` 或 `inset 3px 0 0` 竖条作为通用选中态。
- **Don't** 在白卡内给 UI 列表表头/底栏铺 `var(--surface-2)` 厚灰带（改用 `var(--card)` / `transparent` + `--soft-border` 细线）。
- **Don't** 在组件里裸写中性灰 hex（`#fff`、`#f8fafc`、`#e5e7eb`、`#64748b`、`#333`）替代 `--card` / `--surface-*` / `--border` / `--text*`（特殊媒体/终端/QR 表面除外）。
