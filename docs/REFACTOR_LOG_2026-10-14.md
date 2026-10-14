# 超大文件拆分记录 · 第 1 例：`reports.py`

- **执行日期**：2026-10-14
- **依据**：`docs/REFACTOR_ASSESSMENT_2026-10-14.md` 中风险最低的第 1 项
- **结果**：`reports.py` 1712 行 → **`reports.py` 1175 行 + `reports_build.py` 606 行**
- **回归**：`Ran 1321 tests in 117.762s` → **`OK (skipped=98)`**

> **路径快照说明（2026-10-14 补记）**：本记录写于同日**目录重构之前**，正文提到的 `vigil/novels_flow.py` / `vigil/novels_agent.py` / `vigil/api_novels.py` 等为**当时的扁平路径**；重构后对应 `vigil/novels/flow.py`、`vigil/novels/agent.py`、`vigil/api/novels.py`。

---

## 一、拆分结果

| 模块 | 行数 | 内容 |
| --- | --- | --- |
| `vigil/reports_build.py`（新增） | 606 | git 提交收集、日/周报组装、HTML 渲染 |
| `vigil/reports.py`（保留 + 转发层） | 1175 | LLM 调用层 + `generate()` 顶层编排 + 转发全部构建层公开名 |

**`reports_build.py` 的内容**：`sync_project` / `list_repo_authors` / `sync_all` / `display_detail` / `_entry_line` / `_monitor_section` / `_completed_todos_section` / `_fmt_duration` / `_activity_section` / `build_daily` / `_weekly_work_md` / `build_weekly` / `md_to_html` / `report_email_html` / `day_str` / `today_str` / `week_start` / `report_settings`，以及 `GIT_FIELD_SEP` / `GIT_RECORD_SEP` / `_COMMIT_HASH_RE` / `DEFAULT_WEEKLY_TEMPLATE`。

**依赖方向**：`reports_build.py` ← `reports.py`（单向、无环）。`reports_build` 完全自包含，不反向引用。

---

## 二、关键陷阱：`mock.patch("vigil.reports.X")` 契约

**第一版拆分方向是错的，而且是错的很有代表性，必须记下来。**

最初按"职责内聚"把 **LLM 簇**（`llm_call` / `llm_call_stream` / `_open_chat` …）搬去 `reports_llm.py`，`reports.py` 保留 git/构建。AST 等价、命名空间 84=84 全部通过，**但全量测试出现 7 个失败**，报错是：

```
AssertionError: '<urlopen error Tunnel connection failed: 502 Bad Gateway>' is not None
```

表面看是网络问题（代理 502），实则是**补丁失效**导致的连锁反应。

**根因**：测试大量使用

```python
mock.patch("vigil.reports.llm_call_stream", ...)   # 58 处 llm_call / 25 处 llm_call_stream
mock.patch.object(reports, "_open_chat", ...)      # 3 处
```

这些补丁**只替换 `vigil.reports` 模块的属性**。函数搬到 `reports_llm.py` 后，`reports_llm` 内部调用走的是**它自己的模块全局**，补丁打不着 → 本该被 mock 的 LLM 调用真的发了网络请求 → 撞上代理 502 → 7 个测试失败。

**验证结论**：被打桩的 4 个名字（`llm_call` 58 次 / `llm_call_stream` 25 次 / `llm_tool_turn` 13 次 / `_open_chat` 3 次）**全部是 LLM 函数**，且互相纠缠（`_open_chat` 被 `llm_call`/`llm_tool_turn`/`llm_call_stream` 调用；`llm_call` 被 `llm_test`/`llm_refine`/`_polish_once` 调用）。因此 **LLM 簇必须整体留在 `reports.py`**。

**修正后**：改为搬出 git/构建/渲染簇（该簇经 AST 核验**零外部依赖、零打桩触碰**），依赖变为单向无环，测试全绿。

---

## 三、验证证据（四重）

| 检查 | 方法 | 结果 |
| --- | --- | --- |
| **公开命名空间** | 对比改造前后 `dir(reports)` | **84 → 84，零丢失零新增** |
| **逻辑等价** | 逐顶层定义比对 `ast.dump()` | **73 个定义全部逐字节等价** |
| **打桩生效** | 校验被打桩函数的 `__globals__ is reports.__dict__` | **7 个函数全部为 True**；`patch reports.llm_call` 后 `llm_test` 确认走 mock |
| **全量回归** | `python -m unittest discover -s tests` | **1321 tests / OK (skipped=98)**，耗时 118s（补丁生效时无真实网络调用） |

保留的兼容性（外部代码零改动）：

- `reports.LLM_PROVIDERS`、`reports.REFINE_PRESETS`（被 `api_report.py` / `api_settings.py` / `settings_contract.py` 引用）—— 保持同一对象；
- `reports.urllib.request`（被测试 `mock.patch.object(reports.urllib.request, "urlopen")` 打桩）—— `reports.urllib.request is urllib.request` 为 True；
- `reports._jsonschema`（被 `test_llm_json_output.py` 引用）—— 转发自原模块级 try/except 导入；
- 所有构建层名字经转发层导出，`from . import reports as reports_mod` 调用方无需改动。

---

## 四、可复用的拆分规则（后续拆分请遵循）

1. **先摸打桩契约**：`grep -rn "mock.patch.*<模块名>\|patch.object(<模块名>," tests/`。被 `mock.patch("vigil.X.Y")` 打桩的函数，**其调用点必须与 X 共享同一模块全局命名空间**——即该函数与其调用者都得留在 `X.py`。
2. **搬"无外部依赖、无打桩触碰"的叶子簇**，不要搬"被依赖/被调用"的核心簇。
3. **保留转发层**：`reports.py` 显式 `from .reports_build import (...)`，保证 `reports.X` 全兼容。
4. **保留原 stdlib 导入**：`import urllib.request` 等即使看似未用也保留，因为外部可能 `reports.urllib.request` 打桩。
5. **四重验证**：命名空间一致 → AST 等价 → 打桩生效 → 全量测试全绿。
6. **注意模块级 `Try` 节点**：如 `try: import jsonschema as _jsonschema`，按 AST 切分时不能漏（它绑定模块级名字）。

---

## 五、下一步

按 `REFACTOR_ASSESSMENT_2026-10-14.md` 的排序，第一档剩余项：

- `novels.py`：搬出 `_ACTIONS`（约 500 行纯数据）+ bible/prompt 函数（拆文件低风险；**注意先查打桩契约**）；
- `novels_agent.py`：拆 core / tools；
- `novel.css`：按区域拆 + 入口按序 `@import`。

> 后续每一项都应先跑第 4 节的第 1 步（摸打桩契约），再决定搬哪些。
