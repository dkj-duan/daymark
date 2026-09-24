---
feature: compare-ui
status: designed
updated: 2026-09-25
branch: master
commits:  # leave empty while in progress
---

# 对比页全屏两态工作台重构（compare-ui）

> 工作区覆盖：沙箱拦截 `git worktree add`（共享 ref store 保护），经用户确认**就地在 master 开发**，不建独立 worktree（与 image-tools 先例一致）。

## Report

## [S1] Problem

对比页（`frontend/src/pages/ComparePage.jsx` + `styles/compare.css`）经多轮迭代后存在两类问题：

1. **交互被切成两半**：输入在页面、结果在 96vw×84vh 的 Modal 弹窗里；关闭弹窗后结果入口退化成一条「查看结果」横幅，重开再关往复跳转。弹窗体与页面各自管理高度/滚动，结构脆弱。
2. **视觉语言是补丁堆叠**：顶栏、源卡片、chips、结果工具条分散演进，A/B 徽章靠 `:last-child` 定位（窄屏纵排时语义脆弱），各结果类型工具条（`cmp-bar`）结构雷同但细节不一致，缺少统一的结果态框架。

用户要求「全面重构对比功能的 UI」，已确认方向：**全屏两态工作台，功能全保留，只重编排 UI**。

## [S2] Design

### 核心架构：全屏两态工作台

页面内部状态 `view: 'input' | 'result'`，**移除 Modal 与 `resultOpen`**，结果直接内嵌页面全高渲染：

```
.page-compare（固定高度，无全局滚动条）
├─ view === 'input'（输入态）
│   ├─ cmp-topbar：模式分段（文本/图片）+ 副标题 + 清空
│   ├─ cmp-sources：A 卡片 | 圆形交换键 | B 卡片（撑满剩余高度）
│   ├─ cmp-actions：开始对比（主）＋ 查看结果（存在结果时显示）
│   └─ cmp-pdf-install：PyMuPDF 缺失安装条（现状保留）
└─ view === 'result'（结果态）
    ├─ cmp-toolbar（各结果组件渲染，flex: none）
    │    左：‹ 返回 + 结果类型标题 + 统计 chips
    │    右：该类型专属控件（变更导航/只看差异/sheet tabs/视图切换）
    └─ 结果内容区（flex: 1; min-height: 0，内部各自滚动）
```

状态迁移规则：

| 触发 | 迁移 |
| --- | --- |
| `run` 成功 | `view → 'result'`（替代原 `setResultOpen(true)`） |
| 结果工具栏「‹ 返回」或 **Esc**（仅结果态绑定） | `view → 'input'` |
| 输入态点击「查看结果」 | `view → 'result'`（替代原 `cmp-reopen` 横幅与 Modal 重开） |
| `clearAll` | 清结果 + `view → 'input'` |
| 结果存在时再次 `run` | 成功后直接刷新结果态内容 |
| 切换文本/图片模式 | 仅输入态可见；不清结果（与现状一致） |

### 结果工具栏统一契约

五类结果（text / xlsx 网格 / docx / pdf / 图片）统一渲染 `.cmp-toolbar` 顶条，替换现有各自为政的 `cmp-bar`：

- **顶层工具栏**首元素固定为「‹ 返回」按钮（触发 `onBack`），随后是类型标题与统计 chips，右侧插槽放类型专属控件。
- **`TextResult` 增加 `embedded` 属性**：docx / pdf 的「逐行对比」视图内嵌 `TextResult` 时不渲染返回与标题、工具条视觉降级为内嵌条（统计 + 导航 + 只看差异仍可用），避免双返回按钮。
- 各类型专属控件保持现状能力：text=变更导航（上下循环 + 计数）+ 只看差异；xlsx=sheet 切换；docx=原文预览/逐行切换 + 结构特殊提示；pdf=页面预览/逐行切换 + 页数/差异 chips；image=四视图切换（滑动/淡化/左右/差异高亮）+ 尺寸/差异像素统计 + 尺寸不同警告。
- 相同行折叠（>8 行折叠首 3 尾 1）、`onlyChanges`、滚动定位导航等行为**全部保留**。

### 输入态视觉重做

- **源卡片**：A/B 徽章颜色改为显式 `cmp-card.side-a` / `side-b` class（A=主色、B=绿色），废除 `:last-child` 推断；头部结构统一为「徽章 + 来源标签（粘贴文本/文件名/图片名）+ 操作（载入文件/选择图片/清空）」。
- **空态热区**：未载入时卡片体为居中大热区（图标 + 引导文案 + 支持格式），拖入高亮（现有 drag 态强化保留）。
- **载入态**：文件路径入 `title`，textarea 只读提示语保留（拖入新文件直接替换的语义不变）。
- **模式分段、交换键、操作行**保留现有交互，统一间距/圆角/阴影到同一套 token（12px 圆角、1px rgba 边框、CSS 变量主色）。

### 结果态视觉与主题

- 结果态沿用页面固定高度机制（`.app-content:has(.page-compare)` overflow hidden 不变），工具栏 flex none、内容区顶满，**不产生全局滚动条**。
- 语义色体系不变：add=绿 / del=红 / mod=琥珀 / ok=绿；chips 统一为 `cmp-chip` 视觉（统计组与可切换按钮组区分）。
- **暗色模式**：dark.css 无 `cmp-` 规则，全部样式继续只用 CSS 变量 + rgba 中性色，保证暗色自动适配；重构后需在暗色下走查一遍。
- 窄屏（<860px）：源卡片纵排 + 交换键旋转 90°（现状保留）；结果工具栏允许换行/横向滚动不破版。

### 交互增强（重构附带，工作台语义必需）

- 结果态 **Esc 返回**输入态。
- 输入态「查看结果」与「开始对比」同排，替代独立横幅。

## [S3] Out of Scope

- 不改后端：`vigil/compare.py`、`/api/compare/*`（text/image/upload/install-pdf/file）全部不动。
- 不新增 diff 能力（无 unified 视图、无 minimap、无新统计维度）。
- 不动其他页面与共享组件（App.jsx 仅在确需时最小改动，预期零改动）。
- 不新增第三方依赖；不改构建链。
- 不做结果状态的路由持久化（`view` 为内存态，切页即重置，与现状一致）。
- 不做 reduced-motion/动效体系大改，仅轻量过渡。

## Tasks

- [ ] T1: 两态状态机与去 Modal — acceptance: 代码中无 `Modal`/`resultOpen`/`cmp-reopen` 横幅；对比成功进入结果态，「‹ 返回」与 Esc 回输入态，输入态「查看结果」可重开，清空复位；`npm run check` 通过 (covers: S2)
- [ ] T2: 结果工具栏统一与五类结果适配 — acceptance: text/xlsx/docx/pdf/image 均渲染统一 `cmp-toolbar` 含返回；docx/pdf 逐行内嵌条无返回按钮；变更导航/只看差异/相同行折叠/sheet 切换/四视图/尺寸警告全部可用；`npm run check` 通过 (covers: S2; depends: T1)
- [ ] T3: 输入态视觉重做 — acceptance: A/B 徽章改显式 side class；卡片头/空态热区/拖拽态/模式分段/操作行按设计统一 token；<860px 纵排不破；`npm run check` 通过 (covers: S2; depends: T1)
- [ ] T4: 结果态视觉与主题/响应式 — acceptance: 结果态全高填充、无全局滚动条；亮/暗双主题 chips 与描色正常；窄屏工具栏不溢出破版；`npm run check` + `npm run build` 通过 (covers: S2; depends: T2, T3)
- [ ] T5: 全量走查与回归 — acceptance: 开发服务器手动走查清单全过（文本 diff 全交互、xlsx 网格、docx 预览/逐行、pdf 页面/逐行、图片四视图、拖拽载入、清空/交换、PDF 安装条不回归、亮暗主题）；`npm run build` PASS；结果记入 Report (covers: S2; depends: T4)
