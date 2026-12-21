# AGENTS.md — 日迹 Daymark / vigil 开发约定

本地优先、单人 Windows 桌面工具。数据存本机 SQLite；对外名「日迹 Daymark」，包名与数据目录仍为 `vigil`。

架构与子系统细节按需查看 `README.md`、`docs/ARCHITECTURE.md`、`docs/SUBSYSTEMS.md`。

## 分层与新代码落点

```
入口 vigil.py / desktop.py
  → vigil/app.py          HTTP 分发
  → vigil/api/            路由门面（__init__.py）+ 各域 Mixin
  → 领域模块              reports / notes / sync / checker / scheduler / …
  → vigil/tools/          重依赖工具（图片/视频/音频/OCR/PDF/二维码/AI）
  → vigil/desktop/        桌面壳与小窗
  → vigil/storage/        SQLite 门面（__init__.py）+ schema.py / 各域实现
  → vigil/paths.py        资源路径唯一真源
```

| 要加什么 | 放哪 |
| --- | --- |
| 新 REST 接口 | `vigil/api/<域>.py` Mixin + `vigil/api/__init__.py` 的 `routes` |
| 新定时任务 | `vigil/scheduler.py` `_loop` 周期表 |
| 新业务表 | `vigil/storage/schema.py` 的 `SCHEMA`（FTS 虚拟表与触发器单独放 `FTS_SCHEMA`）+ 对应 `vigil/storage/<域>.py` |
| 新设置项 | 先改 `vigil/settings_contract.py`，再接 `vigil/api/settings.py` 与前端设置面板 |
| 新前端页面 | `frontend/src/pages/` + `frontend/src/lib/routes.js` + `App.jsx` |
| 新设置面板 | `frontend/src/pages/settings/panels/` + `settingsMeta.js` |
| 新通用组件 / 域逻辑 | `frontend/src/components/` · `frontend/src/features/<域>/` · `frontend/src/styles/` |
| 新热键小窗 | 参照 `frontend/src/entries/quick.jsx` 与 `vigil/desktop/feature_windows.py` |

## 核心规则

1. **文档与「关于」页同步（必做）**：
   - 新增用户可见功能或重要增强时，必须同步更新：
     1. `README.md`（功能总览 / 对应章节）
     2. [AboutPage.jsx](frontend/src/pages/AboutPage.jsx)（`FEATURE_GROUPS` 功能全景，与 `README.md` 同口径）
   - 发版时同步更新 `frontend/src/features/changelog/releases.js`（首条 `version` 须与 `vigil/__init__.py` 的 `__version__` 一致）。
   - 新增页面/工具入口时，同时补齐 `routes.js`、`launcher.py`、`CommandPalette.jsx`。
2. **依赖与降级**：
   - 依赖方向单向：`app → api → 领域 → storage / tools`。不要改 `vigil.api` / `vigil.desktop` / `vigil.storage` 门面模块名。
   - 可选第三方依赖一律放函数内或 `try/except ImportError` 降级，不得提到模块顶层阻塞主路径。
   - 引入新依赖须写进 `requirements.txt` / `requirements-desktop.txt`。
3. **代码质量**：
   - 禁止裸 `except` 或 `except Exception: pass` 吞异常；降级、跳过、失败必须写日志或向用户反馈。
   - 路径推算统一走 `vigil/paths.py`，禁止手写多层 `os.path.dirname(__file__)`。
   - 出网请求直接走 `urllib.request.urlopen`（入口已调用 `vigil/net.py::install()` 自动刷新系统代理）。
   - 默认值单源：`settings_contract.DEFAULTS` + `storage.get_setting(domain)`。
   - 同步游标/设备状态存 `sync_state` 表，不要塞进 `settings`。
4. **安全与存储底线**：
   - 新增敏感字段（API Key / 密码 / Token）必须接入 `vigil/secrets.py`（DPAPI 加密），视图层抹成 `has_*` 标记，明文不回前端。
   - 文件删除走回收站，系统目录与敏感路径必须拦截。
   - 用户内容流式响应统一走 `web_streams._user_content_headers`（`nosniff` + `sandbox`）。
   - 数据库改列走幂等迁移，绝不手改用户库；`Storage` 单连接 + `RLock`。
5. **前端与桌面端约束**：
   - `.js` 文件不写 JSX；注释里不要写尖括号组件名（`check-jsx.mjs` 会拦截）。
   - 跨前后端工具名保持同步：`frontend/src/features/media/toolLabels.js`。
   - 后台线程创建的 Tk 窗口收尾须 `root.destroy()`、清空闭包引用并在本线程 `gc.collect()`；禁止跨线程操作 Tk。
   - 桌面退出必须先销毁所有隐藏复用的小窗，再关闭主窗。

## 验证与命令

- **只跑与本次改动相关的测试**（发布前或跨域大改才跑全量 `discover`）：
  ```powershell
  .\.venv-desktop\Scripts\python.exe -m unittest tests.<模块名>
  ```
- **前端检查与构建**（产物输出到 `vigil/static/`）：
  ```powershell
  Push-Location frontend; npm run build; Pop-Location
  ```
- **改了 Python 后端代码后**：提醒用户重启 `desktop.py`。
- **打包**：PyInstaller `onedir`，发布走 `tools/release.py`（轻量包加 `--lite`）。
