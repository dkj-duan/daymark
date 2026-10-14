# 日迹 Daymark（vigil）代码质量修复记录

- **修复日期**：2026-10-14
- **对应报告**：`docs/CODE_REVIEW_2026-10-14.md`
- **修复原则**：只修"明确缺陷 / 明确隐患"，**不改动任何功能语义**；所有修复均通过全量回归测试验证
- **回归结果**：`Ran 1321 tests in 113.857s` → **`OK (skipped=98)`**（基线：`1305 tests / FAILED (errors=18, skipped=77)`）

> **路径快照说明（2026-10-14 补记）**：本记录写于同日**目录重构之前**，文中 `vigil/api_*.py` / `vigil/storage_*.py` / `vigil/api.py` 等路径为**当时的扁平布局**；重构后已收进同名子包（`vigil/api/`、`vigil/storage/` 等），映射见 `AGENTS.md` 与 `README.md`「项目结构」。

---

## 一、修复总览

| 编号 | 严重度 | 问题 | 修复状态 |
| --- | --- | --- | --- |
| H-1 | 🔴 高 | 受限的任意本地文件读取面（父目录白名单永不回收） | ✅ 已修 |
| H-2 | 🔴 高 | 设置保存非原子，异常留半套配置 | ✅ 已修 |
| M-1 | 🟠 中 | 数据库迁移无版本号、吞掉所有 OperationalError | ✅ 已修（收窄异常，版本号待后续） |
| M-3 | 🟠 中 | 测试套件缺包时以 error 收场 | ✅ 已修 |
| M-6 | 🟠 中 | 登录接口无速率限制 | ✅ 已修 |
| M-7 | 🟠 中 | 会话表无锁保护 | ✅ 已修 |
| L-1 | 🟡 低 | `_VIDEO_MIME` 重复键 | ✅ 已修 |
| L-2 | 🟡 低 | 分节注释重复错位 | ✅ 已修 |
| L-3 | 🟡 低 | 字符串非法转义序列（SyntaxWarning） | ✅ 已修 |
| 额外 | — | `lan_share.py` bytes 字面量中文转义失效（真实 bug） | ✅ 已修 |
| 额外 | — | `video_tools.py` `re.split` 位置参数弃用警告 | ✅ 已修 |

**未修复（有意保留，见第三节说明）**：M-2（FTS 逐字符切分）、M-4（except 密度）、M-5（超大文件）、L-4/L-5/L-6。

---

## 二、逐项修复明细

### H-1　收紧媒体白名单为"精确文件 + TTL + 容量上限"

**文件**：`vigil/web_streams.py`、`vigil/api_pdf2cad.py`

- 原实现：`allow_user_path()` 把文件**父目录**加入进程级 `_user_dirs` 白名单，**永不回收** → 注册一个文件即可读取该目录下任意白名单扩展名文件。
- 新实现：改为**按精确文件**登记 `_user_files: {normcase(abspath) → 登记时刻(ms)}`：
  - `_USER_FILE_TTL_MS = 6h` 过期自动失效；
  - `_USER_FILES_MAX = 256` 超限按 LRU 淘汰；
  - `_user_file_allowed()` 校验"该确切路径曾被登记且未过期"。
- `api_pdf2cad.py:paths_allow` docstring 同步更正为"仅登记该文件本身，不含其父目录"。

**影响面核查**：逐一追踪前端消费方（`util.js`、`useVideoSources.js`、`ComparePage.jsx`、`Pdf2CadPage.jsx`、`ParamPanels.jsx`、`VideosPage.jsx`、`MSharePage.jsx`），确认**无任何合法流程依赖目录级放行**——所有读取路径均先经 `paths/allow` 登记该确切文件。

**验证**：注册 `win.ini` 后读同目录 `system.ini` → **403**（不再泄漏目录）；读已登记的 `win.ini` 因扩展名不在白名单 → 400；无扩展名文件 → 403。

---

### H-2　设置保存改为单事务原子提交

**文件**：`vigil/storage_core.py`、`vigil/api_settings.py`

- `Storage` 新增 `transaction()` 上下文管理器（`contextlib.contextmanager`）+ `_commit()` 辅助：
  - 事务内 `_txn_depth > 0`，各写操作**不单独提交**，由最外层统一 `commit`/`rollback`；
  - 支持嵌套（内层退出不提交），异常时最外层统一回滚。
- `save_settings()` 拆为外层（`with self.storage.transaction():` 包裹 `_apply_settings`）+ 内层 `_apply_settings()`；**副作用（ffmpeg override、热键重载）移到事务提交之后**执行，避免"配置回滚了但副作用已生效"。

**验证**：多域配置中途失败 → 全量回滚，无半套状态；事务嵌套 commit/rollback 行为正确。

---

### M-1　迁移异常收窄到"列已存在"

**文件**：`vigil/storage_core.py`

- 新增 `_add_column(table, col, ddl)`：仅当 `OperationalError` 文本含 `duplicate column` 时静默返回，其余（锁超时、磁盘满、语法错误）**记 warning 日志**。
- `_migrate()` 中十余处 `try/except OperationalError: pass` 全部改走该辅助；`idx_entry_ref` 重建失败也由静默改为记日志。

**验证**：真实数据库迁移，表 59→64、索引 32→34 无丢失，settings 行不变，二次运行幂等。

> 注：`PRAGMA user_version` 版本号机制属结构性改造，风险高于本次修复范围，**保留待后续专门排期**。

---

### M-3　测试缺包时 skip 而非 error

**文件**：`tests/test_face_restorer.py`、`test_remove_watermark.py`、`test_memory_tools.py`、`test_perler.py`、`test_pixelate.py`、`test_ssh_real.py`、`test_ocr_tools.py`、`test_pdf2cad.py`

- 6 个模块级导入失败的文件：改为 `try/except ImportError` + 模块级 `raise unittest.SkipTest(...)`；
- `test_ocr_tools.py`：`HAS_PIL` 标志 + `@unittest.skipUnless`；
- `test_pdf2cad.py`：`HAS_FITZ` 标志 + 逐用例 `@unittest.skipUnless`。

**验证**：缺包环境下 error 由 18 → **0**，全部转为 skip（98 skipped）。

---

### M-6　登录失败退避

**文件**：`vigil/api_auth.py`、`vigil/api.py`

- 新增常量 `LOGIN_FAIL_FREE = 3`、`LOGIN_BACKOFF_BASE_MS = 1000`、`LOGIN_BACKOFF_MAX_MS = 30_000`。
- 连续失败**超过** 3 次（即第 4 次失败）起进入指数退避（1s→2s→4s…封顶 30s）；退避期内登录返回 **429**；成功即清零。
- 状态 `_login_state = {"fails": 0, "until": 0.0}` 由 `_login_lock` 保护。

**验证**：4 次错误密码 → 401；第 5 次起 → 429；退避期内即使密码正确也 429；成功后计数清零。

---

### M-7　会话表加锁 + 原地淘汰

**文件**：`vigil/api.py`、`vigil/api_auth.py`

- `api.py` 新增 `self._session_lock = threading.Lock()`。
- `session_touch` 全程持锁，且**原地逐条淘汰**过期会话（不再整体重建 dict），消除"另一线程持有旧字典导致会话丢失"的窗口。
- 新增 `_clear_sessions()` 统一清空入口。

**验证**：8 线程 × 400 次并发会话操作，0 错误。

---

### L-1 / L-2　`web_streams.py` 清理

- 删除 `_VIDEO_MIME` 中重复的 `.gif` / `.bmp` 键。
- 修正错位的分节注释为 `# ---------- PDF 转 CAD / 对比页拖放上传 ----------`。

---

### L-3　非法转义序列修正

| 文件 | 修复 |
| --- | --- |
| `vigil/audio_tools.py:283` | `f"aselect=..."` → `rf"aselect=..."` |
| `vigil/qr_tools.py` | docstring 加 `r"""`；`'\;,:"'` → `r'\;,:"'` |
| `tests/test_compare.py` | docstring 加 `r"""` |
| `vigil/lan_share.py` | 见下 |

---

### 额外修复：`lan_share.py` 真实 bug

- `:113` 会话过期页原为 **bytes 字面量**，其中 `\uXXXX` 转义在 bytes 中**不被解释**，用户看到的是字面 `\u4f1a\u8bdd...` 而非中文。改为普通字符串 `(...).encode("utf-8")` + 真实中文。
- `_PAGE` 中 JS 正则 `\.` → `\\.`，避免 Python 层转义吞掉反斜杠导致前端正则失效。

### 额外修复：`video_tools.py` 弃用警告

- `re.split(pattern, text, 1)` → `re.split(pattern, text, maxsplit=1)`（两处），消除 Python 3.13 DeprecationWarning。

---

## 三、有意未修复项（附理由）

| 编号 | 问题 | 不修理由 |
| --- | --- | --- |
| M-2 | FTS 逐字符切分导致写放大 | 属**为中文子串可搜而做的有意权衡**（代码注释已声明），改动会触及检索精度，需产品决策 |
| M-4 | `except Exception` 428 处 | 绝大多数是**有意的可选依赖降级设计**，逐一收窄风险大于收益；建议后续引入 ruff `BLE001` 静态守护 |
| M-5 | `novels.py` 2837 行等超大文件 | 属**大型重构**，与"不破坏功能完整性"冲突，应专门排期 |
| L-4 | `App.jsx` 长条件链 | 涉及前端构建产物（`vigil/static/` 为 git 跟踪），改动需重跑 `npm run build`，本次不做 |
| L-5 | 606 处惰性 import | 为**打破循环依赖**的有意策略，保留 |
| L-6 | `desktop.py` 同名双入口 | 纯命名问题，有 README 说明，无功能影响 |

---

## 四、回归验证证据

```
python -m unittest discover -s tests
→ Ran 1321 tests in 113.857s
→ OK (skipped=98)
```

冒烟测试（`--port 8792` 全新数据目录）：

- 页面/静态资源 `/`、`/index.html`、`/static/favicon.svg`、`/badge.svg` → **200**
- 核心接口 `/api/session`、`/api/settings`、`/api/home`、`/api/todos`、`/api/overview`、`/api/monitors`、`/api/notes`、`/api/novels`、`/api/ssh/status`、`/api/hotkeys/status`、`/api/memory/status` → **200**
- 安全行为：越目录读 `win.ini` → **403**；跨站 `POST /api/todos`（`Origin: http://evil.example`）→ **403**；正常同源 POST → **200**
- `/api/calendar/month` 不带 `ym` → 400，属既有参数校验（`tests/test_calendar.py:247` 已有断言），非回归
