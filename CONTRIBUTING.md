# 贡献指南

感谢关注 **日迹 Daymark**（代码包名 `vigil`）。这是一个本地优先的日报/周报与个人效率工具，欢迎 Issue 与 PR。

## 开发前先读

- `README.md` — 项目简介、快速开始与常用约定
- `AGENTS.md` — **新代码放哪**、设置契约五步、测试与打包约定（改结构前必读）

## 环境

| 场景 | 要求 |
| --- | --- |
| 后端 | Python 3.10+（核心尽量零第三方） |
| 前端 | Node.js ≥ 18（只在改界面时需要） |
| 桌面模式 | `pip install -r requirements-desktop.txt` |
| 测试 | 标准库 `unittest`，无需额外安装 |

```bash
python vigil.py                 # 启动后端 http://127.0.0.1:8686
cd frontend && npm install && npm run dev   # 前端热更新（可选）
python -m unittest discover -s tests        # 全量测试
```

## 提交规范

- 信息用中文亦可，推荐 `feat:` / `fix:` / `polish:` / `chore:` 前缀，说明**为什么**改。
- 一个 PR 做一件事；附上复现步骤或测试说明。
- **不要**提交：`data/`、`.venv-desktop/`、`models/*.onnx`、临时脚本、无关的 `vigil/static` 哈希重命名。
- 前端有源码改动时再 `npm run build` 并提交 `vigil/static`；纯注释/文档改动不要带产物噪音。

## 测试

- 新功能请补 `tests/` 用例；改设置/路由时补契约测试防前后端形状漂移。
- 可选依赖（`oss2` / OpenCV / `pywebview` / ONNX）缺失时相关用例应 **skip**，不要让克隆仓库的人看到一片红。
- Win32/GUI 用 Fake 对象隔离，不要在测试里杀真进程、弹真窗。

## 行为约定（避免“好心办坏事”）

- 可选能力必须能降级：缺模型/缺 FFmpeg/缺桌面库时主路径仍可用，并给中文可执行提示。
- 密钥永不进日志；API 出口脱敏只回 `has_*`。
- 云同步、剪贴板、热键等 Windows 行为改动请尽量带测试或说明无法自动化的原因。

## 安全问题

请勿在公开 Issue 里贴 AccessKey、API Key、邮箱授权码。私密问题见 `SECURITY.md`。

## License

贡献即表示同意以 [MIT License](LICENSE) 授权你的改动。
