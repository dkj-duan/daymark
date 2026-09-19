---
feature: project-author-filter
status: delivered
updated: 2026-02-14
branch: master
commits: 7ec982e923611ad98a60568ce939b054117c517d..HEAD
---

# 项目「只同步上传人」完整闭环

## Report

**What was built** — 添加/编辑 Git 项目时支持多选「只同步上传人」：存储规范化为逗号串，创建/更新 API 接受 string|array，同步用转义后的多 `--author`（忽略大小写）+ 本地子串兜底，只收所选作者的新提交。作者下拉合并「所选仓库 + 全局已收集」；项目卡片可改过滤（可保存并同步）。添加/同步/删除后 Git 页列表与统计立即刷新，无需切换菜单；卡片上传人徽标过长时截断并用 Tooltip 展示全文。

**Verification** — `python -m unittest discover -s tests` → 85 tests OK (1 skipped PRE-EXISTING)；`cd frontend && npm run build` → vite PASS。独立评审后修复 C1（`--author` 正则/大小写）与 C2（NUL path 500）；用户要求后续不再评审。

**Journey log** — 半成品 UI 已有单选下拉但后端不落库；环境 `GIT_AUTHOR_*` 会覆盖测试仓库作者，测试需显式覆盖。`git --author` 为大小写敏感正则，须 `re.escape` + `--regexp-ignore-case`，否则会静默漏收或 fatal。

## [S1] Problem

用户添加 Git 项目进日报时，希望按上传人过滤，只把自己（或指定人）的提交写进日报；半成品不落 `author_filter`，也无编辑入口。后续 amendment：上传人支持多选；添加后 Git 页需立即刷新；多人过滤标签不可糊成一团。历史他人提交由用户自行处理。

## [S2] Design

### 行为契约

1. **创建** `POST /api/report/projects`：`author_filter` 接受逗号串或数组，规范化（trim/去空/去重）为逗号串；空 = 不过滤。
2. **更新** `PUT /api/report/projects/{id}`：同规范化；缺省键不改；空串/空数组清除。
3. project 对象始终含 `author_filter`。
4. **同步**：解析多人 → 每人 `re.escape` 后 `--author=` + `--regexp-ignore-case`（OR）；本地 name/email 对任一值子串匹配保留；空 = 全部；只增不删。
5. **作者列表** `GET /api/report/authors[?path=]`：全局 ∪ 仓库作者；无效 path（含 NUL）返回 200 空仓库部分。
6. **前端**：添加弹窗与卡片编辑均为 `mode="multiple"`；路径变化拉仓库作者；添加/同步/删除后 `onRefresh`  bump `reloadKey` 立即刷新列表与统计。
7. **卡片徽标**：过长截断为 `首人 +N`，Tooltip 全文。

### 存储

- `report_projects.author_filter TEXT`；`normalize_author_filter` / `parse_author_filter`；migrate 一次补列。

## [S3] Out of Scope

- 清理历史非目标作者提交（用户自理）。
- `build_daily`/`build_weekly` 按 project 过滤。
- 作者名含逗号的往返（逗号连接格式固有限制）。
- 认证/多用户。

## Tasks

- [x] T1: 存储层落库 author_filter（schema/migrate/add/update/row）并去掉重复 ALTER — acceptance: 单测通过 (covers: S2)
- [x] T2: API 创建/更新接受 author_filter；authors 支持 path — acceptance: API 单测通过 (covers: S2; depends: T1)
- [x] T3: reports.sync_project 按 author_filter 过滤 — acceptance: 多选/大小写/元字符单测通过 (covers: S2; depends: T1)
- [x] T4: 前端添加弹窗 + 卡片编辑 filter — acceptance: build 成功 (covers: S2; depends: T2)
- [x] T6: Amendment 多选 — acceptance: 多选单测 + npm build PASS (covers: S2; depends: T1)
- [x] T7: 添加后立即刷新 + 上传人徽标截断 — acceptance: onRefresh 链路 + build PASS (covers: S2; depends: T4)
- [x] T5: 回归：全量 unittest + 前端 build — acceptance: 85 OK + vite PASS (covers: S2; depends: T6)
