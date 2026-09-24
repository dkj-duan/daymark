---
feature: video-tools
status: delivered
updated: 2026-09-24
branch: master
commits: cc4ed0c..
---

# 视频处理（video-tools）

## Report

**What was built** — 独立侧边栏页 `#/videos`「视频处理」与 `POST /api/videos/*`：基于 **FFmpeg 子进程**（路径探测 + 中文安装引导），MVP 八工具（压缩/时长裁剪/画面裁剪/格式转换/修改尺寸/旋转翻转/封面/合并）。输入为**本地绝对路径**（不 base64）；异步 `job_id` + 前端进度轮询；默认输出 `<data_dir>/videos/`。架构为 `video_tools.py` + `api_video.py` Mixin + `VideosPage.jsx`。项目允许视频功能引入外部运行时（FFmpeg / 可选 imageio-ffmpeg）。

**Verification** — `python -m unittest tests.test_video_tools -v` → 19 tests OK (1 skip 无本机 FFmpeg)；`python -m unittest discover -s tests` → Ran 405, OK (skipped=2)；`npm run check` → PASS（45 files）；`npm run build` → PASS。首轮 review 多项 critical（裁剪键名、webm 编码、percent 缩放、异步进度桩、缺 API/FFmpeg 测试）修复后，复审 Spec/Correctness/Consistency 均为 PASS、无 critical。

**Journey log**
- 放弃「核心零依赖」表述，视频依赖 FFmpeg；无本机 FFmpeg 时 API/UI 引导安装。
- 首版 crop FE `w/h` 与 BE `width/height` 不一致导致必 400 → 双写 + 后端双读。
- webm 误用 libx264+aac → 按容器改 vp9/opus；percent≥100 曾被 no_upscale 静默吞掉。
- process 由同步改为 job 线程 + progress 轮询，`run()` 回传顶层 `path`。
- 真实 FFmpeg 编码测试 `skipUnless` 本机可用；API 契约测试覆盖 400/404/503。

## [S1] Problem

日迹已有本地图片批量处理，但视频只能当笔记附件存着，缺少本机压缩、裁剪、转码、合并、提取封面等能力。用户需要与图片处理同级的「视频处理」工具页，覆盖截图中的常用能力（压缩/时长与画面裁剪/转格式/改尺寸/旋转翻转/封面/合并等）。项目将**放弃「后端核心零第三方依赖」原则**，允许为视频引入外部运行时（FFmpeg 及可选 pip 包）。

## [S2] Design

### 决策摘要

| 轴 | 决定 |
|----|------|
| 引擎 | **FFmpeg 子进程**；启动与页内检测 PATH / 配置的便携路径；可选 `imageio-ffmpeg` 等 pip 分发作为兜底；未安装 → 503 + 中文引导 |
| 范围 | **两期**。本期 MVP 见下；二期：转为动图、加速、音频处理、视频水印、帧提取 |
| 入口 | 独立侧边栏页 **`#/videos`「视频处理」**，与 `#/images` 并列 |
| 交互 | 复用图片处理模式：左工具切换 + 中部预览/时间轴 + 底栏参数与操作；**本地路径选文件**（不 base64 视频） |
| 输出 | 默认 `<data_dir>/videos/`；可选其它目录；桌面 `open_path` 打开结果 |
| 架构 | `vigil/video_tools.py` + `vigil/api_video.py`（VideoApiMixin）+ 路由注册 + `frontend/src/pages/VideosPage.jsx` |

### 本期（MVP）工具

| tool key | 按钮 | 行为（FFmpeg 意图） |
|----------|------|---------------------|
| `compress` | 视频压缩 | 按 CRF/预设重编码，可选分辨率上限 |
| `trim` | 时长裁剪 | `-ss`/`-to` 截取区间 |
| `crop` | 画面裁剪 | `crop` filter 矩形（相对分辨率或百分比） |
| `format` | 格式转换 | 目标容器/编码（如 mp4/libx264、webm 等 MVP 支持集合） |
| `resize` | 修改尺寸 | `scale` 等比或指定宽高 |
| `transform` | 旋转/翻转 | `hflip`/`vflip`/`transpose` 或 rotate |
| `cover` | 视频封面 | **嵌入封面图**到视频（选本地图片 → `attached_pic` / mkv attach），输出仍是视频 |
| `merge` | 视频合并 | 同编码优先 concat；否则先统一转码再 concat |
| `audio` | 音频提取 | `-vn` 抽音轨 → mp3/m4a/wav/opus/aac/flac |
| `frames` | 帧提取 | 按 fps/间隔/数量导出 `frame-%04d.jpg|png` 序列目录 |
| `gif` | 转为动图 | `fps` + 目标宽度 → GIF（高度等比，默认最长边 ≤480） |

### 输入与交付契约（与图片不同）

- **输入**：`src` 为**绝对路径**列表（桌面原生选文件 / 浏览器粘贴路径）；服务端校验存在性与扩展名（mp4/mov/webm/mkv/avi/m4v 等）。
- **不走 base64**：避免 400MB JSON 与内存爆炸；大文件只传路径。
- **输出**：`delivery=folder` 默认写入 `<data_dir>/videos/<task 或日期>/`；`delivery` 不提供 ZIP（视频体积大）。
- **任务**：同步短任务可直接 POST 完成；**超过阈值（如 5s 预估或文件较大）走异步 job**：`POST /api/videos/process` 立即返回 `job_id`，前端轮询 `GET /api/videos/progress?job_id=`；进度解析 ffmpeg `-progress` 或 stderr time=。
- **错误**：缺 FFmpeg → 503；路径无效 → 400；ffmpeg 非零退出 → 422 + 摘录 stderr 尾部。

### API（`api_video.py` + `api.py` 路由）

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/api/videos/ffmpeg` | `{ available, path, version }` |
| POST | `/api/videos/probe` | `{ src }` → 时长/分辨率/编码/音轨（ffprobe，无则 ffmpeg -i） |
| POST | `/api/videos/process` | `{ srcs[], tool, options, delivery, target_dir? }` → 同步结果或 `{ job_id }` |
| GET | `/api/videos/progress` | `?job_id=` → `{ status, percent, error?, result? }` |

`tool` 语义同图片：**以传入字段为准**；管线由 `video_tools.build_args(tool, options)` 生成 argv 列表，禁止 shell 拼接。

### 前端

- `App.jsx`：`PAGES.videos`、`MAIN_NAV_KEYS` 增加 `videos`、`parseHash` `#/videos`、渲染 `VideosPage`。
- `VideosPage.jsx`：工具 chips（MVP 8 项）、路径列表、`<video>` 预览（mp4/webm）、trim 时间条/crop 矩形（预览 overlay）、底栏进度与另存；无 ffmpeg 显示安装指引。
- 样式 `videos.css`，类名前缀 `vid-tools-`（避免与图片页类名冲突）。

### 桌面与依赖

- `desktop.py`：可选 `pick_video_files` 或复用已有 `pick_note_files`/文件对话框返回路径。
- `requirements-desktop.txt`：注明视频处理需 **ffmpeg**；可选注释 `imageio-ffmpeg`。
- README：环境表增加「视频处理」行；检测逻辑文档化。
- 放弃「核心零依赖」表述处需改 README 相关句（允许：标准库核心仍尽量少依赖，**桌面视频功能可依赖 ffmpeg/pip 可选包**）。

### 测试边界

`tests/test_video_tools.py`（无 ffmpeg 时 skip 依赖用例；有则跑）：

1. `ffmpeg_available` 缺失 → API 503 或 `{available:false}` 与 UI 引导一致。
2. 非法路径 → 400。
3. 有 ffmpeg：trim 输出时长接近区间；resize 后分辨率符合；merge 两段输出可 probe。
4. job progress：mock ffmpeg 进度或短任务同步路径。
5. 参数不进 shell：`build_args` 返回 list，含用户输入仅作为独立元素。

前端：`npm run check` / `build` 通过。

## [S3] Out of Scope（本期）

- 二期工具：动图、加速、音频混音/提取、视频水印、任意帧序列提取
- 浏览器内 WebCodecs 转码
- 云端转码、队列集群
- 自动捆绑完整 ffmpeg 进安装包（仅检测 + 引导；可选 pip 包兜底可写入依赖说明）
- 不改图片处理 API 语义

## Tasks

- [x] T1: `video_tools.py` 探测/参数构建/trim+resize+format 基础管线 — acceptance: 无 ffmpeg 时明确错误；有 ffmpeg 单测 trim/resize 通过 (covers: S2)
- [x] T2: `api_video.py` + 路由 `/api/videos/*` — acceptance: probe/process/ffmpeg/progress 接口契约与测试通过 (covers: S2; depends: T1)
- [x] T3: `VideosPage.jsx` + 导航 `#/videos` + 样式 — acceptance: `npm run check`/`build` 通过；MVP 8 工具可选路径处理并拿到结果路径 (covers: S2; depends: T2)
- [x] T4: 封面/合并/crop/transform 与进度轮询补齐 — acceptance: 对应单测或 API 测试通过；长任务前端显示进度 (covers: S2; depends: T2)
- [x] T5: README/依赖说明与全量回归 — acceptance: 全量 unittest 通过；README 更新视频处理说明 (covers: S2; depends: T3)
