# 目录重构收尾清单 · 2026-10-14

- **背景**：2026-10-14 13:29 建立的重构任务清单（#9–#14）中，**#9–#13 全部完成**，
  **#14「更新架构文档与全量回归」在 14:10 因 429 限流（额度耗尽）中断**，未标记完成。
- **中断点**：助手于 14:08 说 "All green. Now updating architecture docs."，
  依次改了 `README.md` 架构章节、`AGENTS.md`「分层与新代码落点」章节，随后被掐断。
- **本文用途**：给出「还差什么」的完整、可执行清单。

---

## 一、现状核对（实测）

| 项 | 状态 | 证据 |
| --- | --- | --- |
| #9 前端 `src/` 重排 | ✅ 完成 | 根目录只剩 `App.jsx` / `main.jsx`；`entries/ components/ features/ hooks/ lib/ pages/ styles/` 齐备 |
| #10 `storage_*` → `vigil/storage/` | ✅ 完成 | 21 个文件；`__init__.py` 为门面，无畸形导入 |
| #11 `api_*` → `vigil/api/` | ✅ 完成 | 32 个文件；`api/__init__.py` 组装 Mixin |
| #12 工具族 → `vigil/tools/` | ✅ 完成 | 15 个工具模块（image/video/audio/ocr/pdf/qr/…） |
| #13 `novels_*` / `desktop_*` → 子包 | ✅ 完成 | `vigil/novels/`（flow/session/agent/run/quality）、`vigil/desktop/`（win32/jsapi/…） |
| 后端全量回归 | ✅ 通过 | `Ran 1321 tests in 112.4s → OK (skipped=98)` |
| 前端构建 | ✅ 通过 | 会话内 `✓ built in 9.48s`；`vigil/static` 已刷新，`index.html` 引用资源全部存在 |
| **#14 更新架构文档** | ✅ **已完成（2026-10-14 14:30）** | AGENTS.md 35 处 + README.md 1 处已同步；docs 四份加路径快照说明 |
| **#14 全量回归** | ✅ 通过 | `Ran 1321 tests in 114.4s → OK (skipped=98)` |

---

## 二、待完善清单

### P0 · 重构漏改的真实缺陷（必修）

**1. `tools/novel_bench.py:89-90` 两处 stale import —— ✅ 已修复**

修复前（`ModuleNotFoundError`）：

```python
from vigil import novels_flow          # ✗ ModuleNotFoundError
from vigil import novel_quality as nq  # ✗ ModuleNotFoundError
```

已改为（用 `as` 保住原变量名，下方所有调用点零改动）：

```python
from vigil.novels import flow as novels_flow
from vigil.novels import quality as nq
```

**验证（2026-10-14 14:35 实跑）**：
- `--steps synopsis` → 已越过 import，正常走到 `需要 LLM 配置：--db <应用库> 或环境变量 NOVEL_BENCH_API_KEY`；
- `--compare a.json b.json` → 正常输出「指标涨跌」（本就未受影响，第 85-86 行提前 return）。

> `tests/` 不覆盖 `tools/`，所以 1321 个测试全绿也没抓到它——这也是它被漏改的原因。

### P1 · 文档同步（#14 的未竟部分）—— ✅ 已完成

**2. `AGENTS.md` 后半部分的旧模块名（22 行 / 15 个名字 / 35 处）—— ✅ 已改**

「分层与新代码落点」章节此前已更新，本次补齐其余章节（统一改为点号模块路径，与文档既有风格
`novels.digest_style` / `reports.llm_call` 一致）。改动前的逐行位置（存档）：

| 行 | 旧写法 | 新路径 |
| --- | --- | --- |
| 51 | `api_settings.save_settings` | `vigil/api/settings.py` 的 `save_settings` |
| 55 / 63 / 71 / 77 | 见行内（`api_settings` / `api_images` / `desktop_feature_windows` 等） | 对应 `vigil/api/*.py`、`vigil/desktop/feature_windows.py` |
| 85 / 87 / 90 / 91 / 92 | `novels_flow.*` / `novels_session.*` / `novels_agent.*` | `vigil/novels/flow.py` / `session.py` / `agent.py` |
| 93 / 94 / 96 / 99 | `novels_flow` / `novels_run` / `storage_core` | `vigil/novels/flow.py` / `run.py`、`vigil/storage/core.py` |
| 111 / 112 / 115 | `api_novels.*` | `vigil/api/novels.py` |
| 122 / 126 / 129 | `novels_agent` / `novels_run` / `novels_flow` | 同上 |
| 168 | `# 小说模块改动（novels*/novels_flow/api_novels/novel_quality…）` | 标题需重写 |

**改动时的坑**：AGENTS.md 里有一句是**故意保留旧名**的，别误改——
「**别改门面模块名**：`vigil.api` / `vigil.novels` / `vigil.desktop` / `vigil.storage` 必须继续可导入」。
这句说的是**门面路径不变**，不是指旧的扁平文件名。

**3. `README.md:314` —— ✅ 已改**：`vigil/desktop.py` → `vigil/desktop/__init__.py`。
（README 其余模块引用此前已改好，第 604–608 行的「原 novels_flow.py」是**有意保留的注解**。）

**4. `docs/` 历史文档 —— ✅ 已加「路径快照说明」**：`CODE_REVIEW_2026-10-14.md`、
`-FIXES.md`、`REFACTOR_ASSESSMENT_2026-10-14.md`、`REFACTOR_LOG_2026-10-14.md` 四份，
文首注明「文中路径为重构前扁平布局、行号已失效、映射见 AGENTS.md」。
**刻意不逐条改写**——它们是带行号的审计快照，改路径反而误导。

> 回扫结果：`AGENTS.md` / `README.md` 旧模块名残留 **0 处**。

### P2 · 另一条线：超大文件拆分（评估报告 9 项，仅完成 1 项）—— ⬜ 未开始

已完成：`reports.py` 1712 → `reports.py` 1175 + `reports_build.py` 606。

剩余（按 `docs/REFACTOR_ASSESSMENT_2026-10-14.md` 的风险排序）：

| 文件 | 行数 | 风险 | 建议 |
| --- | --- | --- | --- |
| `vigil/novels/__init__.py` | 2837 | 🟢 低 | 先搬 `_ACTIONS`（~500 行纯数据）+ bible/prompt 函数 |
| `vigil/novels/agent.py` | 1774 | 🟢 低-中 | 拆 core / tools |
| `frontend/src/styles/novel.css` | 2822 | 🟢 低 | 按区域拆 + 入口按序 `@import` |
| `vigil/api/novels.py` | 1955 | 🟠 中 | 按域拆 Mixin（测试已有） |
| `vigil/novels/flow.py` | 1388 | 🟠 中 | **先给两个 350+ 行编排函数补特征测试** |
| `vigil/record_tools.py` | 2097 | 🔴 高 | **暂缓**（GUI+线程+global+测试薄） |
| `frontend/.../ImagesPage.jsx` | 1963 | 🔴 高 | **暂缓**（先建前端测试框架） |
| `frontend/.../NovelWorkspace.jsx` | 2918 | 🔴 高 | **暂缓**（先建前端测试框架） |

> 拆分规则见 `docs/REFACTOR_LOG_2026-10-14.md` 第四节：先摸 `mock.patch` 打桩契约，
> 只搬「无外部依赖、无打桩触碰」的叶子簇，保留转发层，四重验证。

### P3 · 收尾 —— ⬜ 未做

**5. git 工作区有大量未提交变更**（重构 = 大量 `D` + `??` 的文件移动，另有本次文档改动）。
需要一次提交把重构固化，否则改动一直悬在工作区。

---

## 三、功能可用性验证（2026-10-14 14:35 实测）

| 检查 | 命令 / 方法 | 结果 |
| --- | --- | --- |
| 全包导入冒烟 | 逐个 `importlib.import_module` `vigil/**` | **112 个模块全过、0 失败**（`vigil.tools.cutout` 因缺 numpy 按设计降级） |
| 后端全量回归 | `python -m unittest discover -s tests` | **`Ran 1321 tests in 114.4s → OK (skipped=98)`** |
| 应用启动 | `python vigil.py --port 8795 --data-dir <临时>` | 首页 `HTTP 200`；引用的 `assets/*.js` 全部存在 |
| 只读接口 | `GET /api/todos`、`GET /api/notes` | 均 `HTTP 200` |
| 门面导出 | `vigil.desktop.run_desktop` / `vigil.storage.Storage` / `vigil.novels.build_messages` / `vigil.api.Api` | 全部 `OK` |
| 打包入口 | `vigil_desktop.spec` 入口 `desktop.py`；`hiddenimports` 不含 `vigil.*` | 不受重构影响 |
| 工具脚本 | `tools/novel_bench.py` 两条分支 | `--steps` 越过 import；`--compare` 正常输出涨跌 |
| 全仓残留 | grep 旧扁平模块名（py/bat/spec/iss/yml/json） | **0 处** |

---

## 四、建议执行顺序

1. ~~修 `tools/novel_bench.py`~~（P0）—— ✅ 已完成；
2. ~~同步 `AGENTS.md` 剩余 22 行 + `README.md:314`~~（P1）—— ✅ 已完成；
3. 提交一次（P3）；
4. 之后再按评估报告推进超大文件拆分（P2，逐项独立验证）。
