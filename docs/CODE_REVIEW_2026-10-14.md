# 日迹 Daymark（vigil）代码质量检测报告

- **审计日期**：2026-10-14
- **审计对象**：`F:\dkj\project\vigil`（版本 `2.2.0`，git 仓库）
- **审计方式**：全量源码精读 + 全局静态模式扫描 + 测试套件实跑（Python 3.13.12）
- **审计范围**：`vigil/`（111 个 .py）、根入口、`tests/`（95 个测试文件）、`frontend/src/`、构建与配置文件

> 本报告所有结论均来自实际代码，附 `文件:行号` 证据。凡属推断或无法确证的内容已明确标注。

> **路径快照说明（2026-10-14 补记）**：本报告写于同日**目录重构之前**，文中出现的 `vigil/api_*.py` / `vigil/storage_*.py` / `vigil/novels_*.py` / `vigil/novel_*.py` / `vigil/desktop_*.py` 等路径是**当时的扁平布局**。重构后这些文件已按域收进同名子包（`vigil/api/`、`vigil/storage/`、`vigil/novels/`、`vigil/desktop/`、`vigil/tools/`），一一对应关系见 `AGENTS.md`「分层与新代码落点」与 `README.md`「项目结构」。**行号已随重构失效，引用时请以模块名为准。**

---

## 一、审计范围与量化基线

| 项目                       | 实测值                                       |
| ------------------------ | ----------------------------------------- |
| 后端 Python 行数             | 46,824 行（`vigil/` 111 个 .py）+ 128 行根入口    |
| 测试代码行数                   | 24,128 行 / 95 个测试文件                       |
| 前端源码行数                   | 62,710 行（jsx/js/css，不含 node_modules）      |
| REST 路由条数                | 约 300 条（`vigil/api.py:100-394`）           |
| API Mixin 数              | 31 个 `api_*.py`                           |
| 存储 Mixin 数               | 17 个 `storage_*.py`                       |
| 数据表 / FTS 虚拟表 / 触发器 / 索引 | 39 / 4 / 27 / 34                          |
| 测试套件实跑结果                 | **1305 个测试，165.9 秒，18 errors，77 skipped** |

**测试实跑命令与结论**：

```
python -m unittest discover -s tests
→ Ran 1305 tests in 165.905s
→ FAILED (errors=18, skipped=77)
```

---

## 二、总体结论

**这是一份质量明显高于同类个人项目平均水平的代码库。** 在本次审计的全部维度中，**未发现远程代码执行、SQL 注入、认证绕过、硬编码凭据一类的高危漏洞**；相反，多处安全细节（跨站写防护、路径穿越校验、CRLF 头注入过滤、PBKDF2 参数、密钥掩码约定）做得比大多数商业项目更严谨。

主要问题集中在**可维护性与工程规范**层面，而非安全层面：

1. 存在一个**受限的任意本地文件读取面**（需特定配置前置条件）；
2. **设置保存非原子**，异常时可能留下半套配置；
3. **数据库迁移无版本号机制**，靠"试错 + 吞异常"堆叠；
4. **测试套件在缺包环境下以 error 而非 skip 收场**，与项目自己写下的契约相矛盾；
5. 超大文件与 `except Exception` 的密度偏高，长期维护成本在累积。

---

## 三、问题清单（按严重程度分级）

### 🔴 高

---

#### H-1　受限的任意本地文件读取面

**证据**

- `vigil/api_pdf2cad.py:42-50`
  ```python
  def paths_allow(self, match, query, body):
      """注册用户主动选择的本地路径（父目录进入本会话媒体白名单）。
      桌面端桥选择/拖放落盘后由前端调用；服务端校验文件存在。"""
      path = str(body.get("path") or "").strip().strip('"')
      if not path or not os.path.isfile(os.path.abspath(os.path.expanduser(path))):
          raise ApiError(400, "路径无效")
      FileStreamsMixin.allow_user_path(path)
      return 200, {"ok": True}
  ```
- `vigil/web_streams.py:320-335`　`allow_user_path()` 把该文件**父目录**加入进程级白名单，**永不回收**（`_user_dirs` 是类属性，进程存活期内一直有效）。
- `vigil/web_streams.py:337-358`　`_video_file_allowed()` 放行"数据目录 / temp / 用户白名单目录"下的文件。
- `vigil/web_streams.py:274-313`　`_VIDEO_MIME` 白名单**包含文本类扩展名**：`.txt` `.md` `.csv` `.log` `.json` `.xml` `.py` `.js` `.html` `.css` `.ini` `.yml` `.yaml`。

**问题**

服务端只校验"路径存在"，**不校验"该路径确实是用户通过原生对话框主动选择的"**。客户端可以自行构造任意路径：

```
POST /api/paths/allow   {"path": "C:\\Users\\<user>\\Documents\\任何存在的文件.txt"}
GET  /api/videos/file?path=C:\Users\<user>\Documents\目标文件.txt
```

两跳之后即可读取该目录下**任意白名单扩展名的文件**。这与 `web_streams.py:339` 的注释所声明的安全模型（"防的是路径探测，不拦用户亲手选的文件"）不符——当前实现无法区分"用户亲手选"和"攻击者指定"。

**前置条件与真实风险（客观评估）**

| 部署形态                                          | 可利用性                             |
| --------------------------------------------- | -------------------------------- |
| 默认 `127.0.0.1` + 已设访问密码                       | 需先取得会话；本机同用户进程本就有文件读权限，**无实质提权** |
| 默认 `127.0.0.1` + 未设密码（默认状态）                   | 本机任意进程可读；提权有限，但绕过了"仅媒体预览"的设计意图   |
| **`--host 0.0.0.0`（README 明确支持的局域网模式）+ 未设密码** | **局域网内任意设备可读取本机文本类文件**，属真实风险     |

跨站防护（`app.py:167-187`）会拦截来自第三方网页的 POST，因此 drive-by 网页攻击路径被堵住——这一点值得肯定。

**改进建议**

1. 服务端为 `allow_user_path` 引入**一次性凭据**：原生文件对话框由后端发起时生成 `token`，前端回传 `token + path`，后端校验 token 未被使用且与路径匹配，杜绝客户端凭空指定路径。
2. `_user_dirs` 增加**容量上限与 TTL**（如最多 20 个目录 / 30 分钟过期），避免进程内无限累积。
3. 媒体流白名单**移除文本类扩展名**，或对文本类走独立的、更严格的授权通道。
4. 若维持现设计，应在 README「已知边界」中如实写明该白名单的语义边界，避免使用者误以为它只覆盖媒体文件。

---

#### H-2　设置保存非原子，异常会留下半套配置

**证据**

- `vigil/api_settings.py:98-176`　`save_settings()` 单个方法约 215 行，顺序执行 13 组独立写入：
  ```python
  self.storage.set_setting("notify", new)          # :131
  ...
  self._save_llm_settings(body.get("llm"))         # :146
  self._save_report_settings(body.get("report"))   # :147
  self._save_ai_settings(body.get("ai"))           # :148
  self._save_clipboard_settings(body.get("clipboard"))  # :149
  ...
  self.storage.set_setting("images", img_cfg)      # :161
  self.storage.set_setting("pdfs", p_cfg)          # :166
  self.storage.set_setting("qr", q_cfg)            # :171
  self.storage.set_setting("audio", aud_cfg)       # :176
  ```
- `vigil/storage_core.py:357-363`　`set_setting()` 每条语句**独立提交**（`self._db.commit()`），无外层事务。

**问题**

任何一处校验失败（例如 `_save_llm_settings` 抛 `ApiError`，或 `_save_ai_settings` 内部抛异常）都会导致**前面已写入的域生效、后面的域未生效**，且客户端收到错误响应后无从知晓哪些改动已落盘。用户看到的"保存失败"与实际的半套状态不一致，排查困难。

**改进建议**

- 在 `Storage` 上提供 `transaction()` 上下文管理器（`BEGIN IMMEDIATE` … `COMMIT/ROLLBACK`），让 `save_settings` 整体包在一个事务里；校验全部前置到写库之前，做到"要么全成功、要么全不动"。
- 或`者至少把 save_settings 拆成"先全量校验 → 再全量写入"两阶段。`

---

### 🟠 中

---

#### M-1　数据库迁移无版本号机制

**证据**：`vigil/storage_core.py:92-210`　`_migrate()` 共约 120 行，形如：

```python
try:
    self._db.execute("ALTER TABLE report_projects ADD COLUMN author_filter TEXT NOT NULL DEFAULT ''")
except sqlite3.OperationalError:
    pass
for col in ("style", "length_type", "agent_note", "pov"):
    try:
        self._db.execute(f"ALTER TABLE novels ADD COLUMN {col} TEXT NOT NULL DEFAULT ''")
    except sqlite3.OperationalError:
        pass  # 列已存在
# ... 同类结构重复 10 余次
```

**问题**

1. 用"执行失败就吞掉"来表达"列已存在"，无法区分 `OperationalError` 的**真实原因**（锁超时、磁盘满、语法错误都会被静默吞掉）。
2. 无 schema 版本号（`PRAGMA user_version` 或 `schema_version` 表），迁移无法按序、幂等地组织；新增迁移只能继续往这个函数尾部追加。
3. 每次启动都要跑几十次注定失败的 `ALTER TABLE`，属无谓开销。

**改进建议**：引入 `PRAGMA user_version`，把迁移组织为 `(version, callable)` 列表，按版本号顺序执行并推进版本；`except` 收窄到"列/表已存在"的精确判断（先查 `PRAGMA table_info`）。

---

#### M-2　全文索引逐字符切分的性能与膨胀代价

**证据**

- `vigil/storage_util.py:62-68`
  ```python
  def fts_seg_text(text) -> str:
      return " ".join(text or "")
  ```
- `vigil/storage_schema.py:429-520`　`search_index` 的 6 组 INSERT/UPDATE/DELETE 触发器（`trg_sidx_*`），覆盖 report_entries / reports / devlogs / clipboard_items / todos / notes。
- `vigil/storage_core.py:241-249`　`novel_fts` 重建时对 `summary || char(10) || body` 做同样切分。

**问题**

逐字符插空格会把原文体积**放大约 2 倍**（每个汉字后加一个空格），且每个字都成为独立 token。对于长文档——尤其是小说章节正文（单章数千至数万字）——每次正文写入都会触发 `novel_fts` 触发器，生成一份 2 倍体积的切分串，带来：

- 写放大：正文每保存一次，索引层都要重建该行的切分结果；
- 存储膨胀：FTS5 索引体积约为切分后文本的数倍；
- 自动保存场景下（笔记 1.5 秒防抖、小说正文自动保存）反复触发。

这是**为换取"中文子串可搜"而做的有意设计**（`storage_util.py:63-66` 注释已说明），并非疏漏，但代价未在任何文档中量化。

**改进建议**

1. 对超长文本（如 > 8KB）改用 **bigram（双字）切分**，索引体积约为单字的 1/2、检索精度基本持平，是中文 FTS 的常见折中。
2. 小说正文的 FTS 同步改为**延迟批量重建**（如保存后 5 秒合并一次），避免自动保存期间反复触发。
3. 在 `docs/` 中补充索引体积与写入开销的实测数据，便于后续权衡。

---

#### M-3　测试套件缺包时以 error 收场，与项目契约不符

**证据**

README `已知边界` 第 630 行明确承诺：

> **全量测试在缺包环境应显示为 skip 而不是 fail**。

实测在未安装可选依赖的环境中：

```
Ran 1305 tests in 165.905s
FAILED (errors=18, skipped=77)
```

6 个测试模块**直接导入失败**（`unittest.loader._FailedTest`，计为 error）：

| 测试文件                               | 失败原因                                   |
| ---------------------------------- | -------------------------------------- |
| `tests/test_face_restorer.py:6`    | 模块级 `import numpy as np`               |
| `tests/test_remove_watermark.py:8` | 模块级 `import numpy as np`               |
| `tests/test_memory_tools.py`       | 需要 `PIL`                               |
| `tests/test_perler.py`             | 需要 `PIL`                               |
| `tests/test_pixelate.py`           | 需要 `PIL`                               |
| `tests/test_ocr_tools.py:33`       | `_img()` 内 `PIL`，无跳过守卫                 |
| `tests/test_pdf2cad.py:20`         | `_make_fixture` 内 `fitz`/`ezdxf`，无跳过守卫 |
| `tests/test_ssh_real.py:27`        | 模块级 `paramiko.ServerInterface`         |

对照组：项目内已有 **25 个测试文件**正确使用了 `skipUnless` / `skipIf`（如 `tests/test_pdf_tools.py` 模块级 `raise unittest.SkipTest("本机未安装 PyMuPDF")`），说明规范是存在且被部分遵守的——上述文件属**漏改**。

**影响**：CI 在缺包环境下永远是红的，真实的回归失败会被淹没在噪声里；README 的承诺与事实不符。

**改进建议**：为上述模块补 `@unittest.skipUnless(HAVE_NUMPY, "未安装 numpy")` 守卫（模块级 `import` 改为 `try/except ImportError` 后置标志），使缺包环境回到 `skipped` 而非 `error`。建议在 CI 中增加一个"无可选依赖"的 job 专门守护这条契约。

---

#### M-4　`except Exception` 密度偏高（428 处）

**证据**

```
vigil/ 目录下 except Exception 出现 428 次；裸 except: 0 次（无裸捕获，这点做得对）
分布 Top 5：record_tools.py 50 · ocr_tools.py 31 · api_novels.py 18 · ssh_tools.py 17 · scheduler.py 17
```

**问题**

绝大部分属于**有意的降级设计**（可选依赖缺失、外部命令失败、桌面 API 不可用），且多数带注释说明，属合理用法。但在以下几类场景中，宽泛捕获会掩盖真实缺陷：

- 数据写入路径（如 `api_upload.py:96/102/112` 连续三处 `except Exception`）；
- 后台线程入口（异常被吞后任务静默终止，用户只看到"没反应"）。

**改进建议**

- 数据一致性相关的写路径收窄到具体异常类型（`sqlite3.Error` / `OSError` / `ApiError`）；
- 后台线程的顶层 `except` 至少保证 `logging.exception()` 落盘（多数已做，建议补齐剩余部分）；
- 可引入 `ruff` 的 `BLE001`（blind-except）规则做静态守护，配合 `# noqa` 白名单标注有意为之的位置。

---

#### M-5　超大文件（单文件复杂度）

**证据**

| 文件                                      | 行数 / 体积     |
| --------------------------------------- | ----------- |
| `vigil/novels.py`                       | **2,837 行** |
| `vigil/record_tools.py`                 | 2,097 行     |
| `vigil/api_novels.py`                   | 1,955 行     |
| `vigil/novels_agent.py`                 | 1,774 行     |
| `vigil/reports.py`                      | 1,712 行     |
| `vigil/novels_flow.py`                  | 1,388 行     |
| `frontend/src/pages/NovelWorkspace.jsx` | **142 KB**  |
| `frontend/src/styles/novel.css`         | 128 KB      |
| `frontend/src/pages/ImagesPage.jsx`     | 78 KB       |

**问题**

`novels.py` 单文件 2837 行、且已拆出 `novels_agent/flow/run/session/quality` 五个兄弟模块，说明拆分方向是对的但**尚未拆完**——`novels.py` 仍是"剩下的都往里放"的桶。前端 `NovelWorkspace.jsx` 142 KB 单文件组件，同样超出可维护阈值。

对比：`App.jsx` 仅 273 行、`api.js` 仅 37 行，说明**项目整体具备良好拆分意识**，问题集中在小说域。

**改进建议**：小说域按"数据模型 / 提示词构建 / 质量检查 / 卡片渲染"四个方向继续下沉；`NovelWorkspace.jsx` 抽出「正文编辑器」「助手对话」「章节列表」三个子组件与自定义 hook。

---

#### M-6　登录接口无速率限制

**证据**：`vigil/api_auth.py:54-61`

```python
def login(self, match, query, body):
    password = str(body.get("password") or "")
    if not self.verify_password(password):
        raise ApiError(401, "密码错误")
    token = secrets.token_urlsafe(32)
```

**问题**：无失败计数、无延迟、无锁定。`/api/login` 是免会话可达的端点（`app.py:196`），在 `--host 0.0.0.0` 场景下可被离线暴力破解。PBKDF2 20 万次迭代（`api_auth.py:22-23`）提供了不错的单次成本，但不足以抵御长期在线爆破。

**改进建议**：按来源 IP 做失败计数 + 指数退避（连续 5 次失败后延迟 1s→2s→4s…），并在日志中记录失败来源。

---

#### M-7　会话表无锁保护

**证据**：`vigil/api_auth.py:41-52`

```python
def session_touch(self, token: str) -> bool:
    seen = self.sessions.get(token)
    if seen is None or now_ms() - seen > SESSION_TTL_MS:
        self.sessions.pop(token, None)
        return False
    self.sessions[token] = now_ms()
    if len(self.sessions) > 50:
        self.sessions = {k: v for k, v in self.sessions.items()
                         if now_ms() - v <= SESSION_TTL_MS}
    return True
```

**问题**：`self.sessions` 是普通 `dict`（`api.py:99`），而服务是 `ThreadingHTTPServer`（`app.py:48-50`，每请求一线程）。第 50 行**整体重新赋值** `self.sessions`，若另一线程此刻正在 `session_touch` 中读取旧字典，可能出现会话丢失（用户被意外登出）。`set_setting` / `Storage` 各处都有 `RLock`，唯独这里没有。

实际影响很小（触发窗口极窄、后果是重新登录），但属明确的线程安全隐患。

**改进建议**：改用 `threading.Lock` 保护，或改用 `collections.OrderedDict` + 逐条淘汰，避免整体重建。

---

### 🟡 低

---

#### L-1　`_VIDEO_MIME` 字典存在重复键

**证据**：`vigil/web_streams.py:289-292`

```python
".gif": "image/gif",
".bmp": "image/bmp",
".gif": "image/gif",   # 重复
".bmp": "image/bmp",   # 重复
```

已用 `uniq -d` 验证 `.bmp` 与 `.gif` 各出现两次。功能无影响（后值覆盖前值且值相同），属冗余代码。

**建议**：删除 289-290 行。

---

#### L-2　分节注释重复且错位

**证据**：`vigil/web_streams.py`

```
428:    # ---------- 对比差异图 ----------
431:        """对比差异图：hash 限 16 位十六进制、文件名白名单，无路径穿越面。"""
448:    # ---------- 对比差异图 ----------     ← 重复，且其下实际是 _UPLOAD_EXTS / pdf2cad 相关代码
```


**建议**：把 448 行改为 `# ---------- PDF 转 CAD / 对比上传 ----------` 之类与内容相符的分节。

---

#### L-3　字符串存在非法转义序列（SyntaxWarning）

**证据**（Python 3.12+ 已报 `SyntaxWarning: invalid escape sequence`，未来版本将升级为 `SyntaxError`）

| 文件:行                        | 内容                                                       |
| --------------------------- | -------------------------------------------------------- |
| `vigil/audio_tools.py:283`  | `f"aselect=not(between(t\,{start:.3f}\,{end:.3f})),..."` |
| `vigil/lan_share.py:113`    | 含 `\u4f1a` 等未加 `r` 前缀的字面量                                |
| `vigil/lan_share.py:435`    | JS 正则 `/^.*(?=\.[^.]+$)/` 直接写在普通字符串里                     |
| `vigil/qr_tools.py:132`     | docstring 含 `\ ;`                                        |
| `vigil/qr_tools.py:135`     | `ch in '\;,:"'`                                          |
| `tests/test_compare.py:293` | docstring 含 `\w+`                                        |

**建议**：给含反斜杠的字面量加 `r` 前缀，或把反斜杠写成 `\\`。这是一次性、低风险的批量修正，建议在升级 Python 前完成。

---

#### L-4　`App.jsx` 中的长条件链

**证据**：`frontend/src/App.jsx`

- `:176-183`　`fit` 变量由 26 个 `||` 串成：
  ```jsx
  const fit = page === 'home' || page === 'git' || page === 'records'
    || page === 'notes' || page === 'novel' || ... ;
  ```
- `:210-258`　28 个 `{page === 'xxx' && <XxxPage />}` 平铺分支。

**建议**：`fit` 改为 `new Set([...]).has(page)`；页面分支改为 `const PAGES_MAP = { home: HomePage, ... }` + 统一渲染，可同时消除"新增页面漏改一处"的风险（项目已因这类手写清单踩过坑，见 `routes.js:8-9` 注释）。

---

#### L-5　函数内惰性 import 达 606 处

**证据**：`vigil/` 下缩进层级的 `from .` / `import` 共 **606 处**，如 `web_streams.py:31`、`api_auth.py:43`、`api_pdf2cad.py:45`。

**问题**：这是为**规避循环依赖**与**加速启动**而采取的有意策略（`api.py` 与 `storage_core.py` 的 Mixin 交叉引用确实存在），但代价是：静态分析工具难以建立完整依赖图、IDE 跳转与重构支持变差、函数级 import 有一定运行时开销。

**建议**：保留必要的循环依赖规避，但把"仅为加速启动"的那部分惰性导入整理成模块级导入；可在 `AGENTS.md` 中写明"惰性 import 仅用于打破循环依赖"，避免该模式被无差别扩散。

---

#### L-6　`desktop.py` 同名双入口易混淆

**证据**：根目录 `desktop.py`（29 行，入口 shim）与 `vigil/desktop.py`（504 行，实现）。二者同名，`from vigil.desktop import ...` 与 `import desktop` 指向不同文件。

**建议**：现状可用且有 README 说明，但建议在根 `desktop.py` 顶部加一行注释说明"真正的实现在 `vigil/desktop.py`"，降低新人误改的概率。

---

## 四、值得肯定的部分（有证据）

以下结论均经代码核对，非泛泛而谈：

| 维度                  | 证据                                                                                                                                                                   |
| ------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **无命令注入**           | 全仓 `shell=True` 在应用代码中为 **0 处**；`subprocess` 一律传列表参数（`checker.py:301`、`ports.py:38`、`reports.py:103`、`notify.py:212`、`launcher.py:163`）                              |
| **无动态代码执行**         | `eval()` / `exec()` / `pickle.loads` / `marshal.loads` / `yaml.load` 在 `vigil/` 中均为 **0 处**                                                                          |
| **SQL 全部参数化**       | 动态 SQL 仅出现在 `_patch_row`（`storage_core.py:324-343`）等 8 处，**列名全部来自硬编码字面量白名单**，值走占位符；已逐一核对调用点（`storage_upload.py:45`、`storage_report.py:47`、`storage_monitor.py:35` 等） |
| **密码学实践正确**         | PBKDF2-HMAC-SHA256 / 200,000 迭代 / 16 字节随机盐（`api_auth.py:21-23`）、`secrets.compare_digest` 常量时间比较（`:39`）、`secrets.token_urlsafe(32)` 会话令牌（`:58`）；改密后强制清空所有会话（`:26-30`） |
| **路径穿越防护完备**        | 静态资源（`web_streams.py:697-702`）、对比缓存图（`:434-436`）、笔记附件（内容寻址 sha256）、PDF 转 CAD（`:496-498` 双重 `basename`）、视频流（`:337-358` 目录白名单）**五条路径逐一校验**                             |
| **HTTP 头注入防护**      | `Content-Disposition` 文件名过滤控制字符并转 RFC 5987（`web_streams.py:249-255`、`:508-512`）                                                                                      |
| **跨站写防护**           | `app.py:167-187` 基于 `Sec-Fetch-Site` / `Origin` / `Referer` 判定，且对无这些头（curl、桌面端）放行，避免误伤——考虑周全                                                                         |
| **keep-alive 边界处理** | 裸字节流上传在超限时主动 `close_connection`（`web_streams.py:159`、`:533`），避免残留 body 污染下一个请求；注释中说明了踩坑历史                                                                            |
| **线程安全主体到位**        | `Storage` 全方法 `RLock`（`storage_core.py:54`）、调度器 `_inflight` + `RLock`（`scheduler.py:102-103`）、各 AI 任务 job 独立锁（`api_novels.py:857`、`api_ai.py:240`）                   |
| **依赖声明完整**          | 代码中出现的全部 12 个第三方包（PIL/cv2/ezdxf/fitz/jsonschema/lunar_python/numpy/onnxruntime/oss2/paramiko/pptx/webview）**均在 requirements 中声明**，无遗漏                                |
| **仓库卫生**            | `.gitignore` 正确排除 `data/`、`dist/`、`build/`、`models/*.onnx`、`.venv-desktop/`；`git ls-files` 确认**无数据库、日志、密钥入库**；CI 存在（`.github/workflows/ci.yml`）                      |
| **可降级设计**           | 可选能力一律 try-import + 降级，FTS5 缺失回落 LIKE（`storage_core.py:67-76`），主路径不被拖垮                                                                                               |

---

## 五、改进优先级建议

| 优先级 | 事项                                                    | 对应编号      | 预估影响面                                 |
| --- | ----------------------------------------------------- | --------- | ------------------------------------- |
| P0  | 修复媒体白名单的授权语义（一次性 token / TTL / 移除文本扩展名）               | H-1       | 安全，改动集中在 2 个文件                        |
| P0  | 补测试缺包守卫，恢复"缺包即 skip"契约                                | M-3       | 8 个测试文件，纯增量                           |
| P1  | `save_settings` 事务化                                   | H-2       | `storage_core.py` + `api_settings.py` |
| P1  | 迁移机制引入 `user_version`                                 | M-1       | `storage_core.py`                     |
| P1  | 登录失败退避                                                | M-6       | `api_auth.py`                         |
| P2  | 清理重复键 / 错位注释 / 非法转义序列                                 | L-1~L-3   | 低风险批量修正，适合单独一个 commit                 |
| P2  | 小说域继续拆分；FTS 切分策略评估                                    | M-2 / M-5 | 工作量较大，建议排期                            |
| P3  | `except Exception` 收窄 + ruff BLE001 守护；`App.jsx` 路由表化 | M-4 / L-4 | 渐进式重构                                 |

---

## 六、结论

日迹 Daymark 的安全基本面**扎实**——在命令执行、SQL、认证、路径处理四个高风险面上均无实质缺陷，多项防护细节达到或超过商业项目水准。本次审计发现的问题**以工程规范与可维护性为主**：

- **安全维度**仅 1 项需要处理（H-1），且需特定部署前置条件才构成真实风险；
- **工程规范维度**有 2 项应尽快处理：设置保存的原子性（H-2）与测试契约的兑现（M-3）；
- **可维护性维度**的压力集中在小说域（`novels.py` 2837 行）与全仓 `except Exception` 密度，属于需要排期、逐步偿还的技术债，**不影响当前功能正确性**。

考虑到项目自述为"本地优先、单人自用"，当前质量水位**明显高于其定位所需**；上述改进建议按 P0→P3 推进即可，无需大规模重构。

---

*报告生成：2026-10-14 · 所有结论均基于当日代码快照与实测数据*
