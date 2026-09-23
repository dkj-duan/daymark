---
feature: image-tools
status: delivered
updated: 2026-09-27
branch: master
commits: 9f7b145..9f7b145
---

# 批量图片处理（image-tools）

## Report

**What was built** — 「图片处理」页（`#/images`）与 `POST /api/images/process`：本机 Pillow 批量处理。支持压缩/转格式/缩放/水印/变换（裁剪+旋转+翻转一体）/圆角/补边/合并（图/PDF/GIF）；**全屏预览为主**（顶栏工具 chips + 中部大预览 + 底部参数坞 + 底栏操作）；色板选色（非文本输入框）；尺寸滑条；ZIP 或另存，**默认写入 `<data_dir>/images/daymark-images-<日期>/`**。单次 ≤50 张、单张 ≤20MB、总输入 ≤200MB。

后续迭代：(1) crop/rotate/flip 合并为「变换」，同屏预览、一次提交，CSS 顺序与后端 F·R 对齐。(2) 补边/圆角/合并所见即所得预览。(3) 合并策略回等比对齐公共边；(4) UI 重构为全屏预览 + 色板 + 滑条。

**Verification** — `npm run check` PASS（44 files）；`npm run build` PASS；`python -m unittest tests.test_image_tools -v` → 37 OK；`python -m unittest discover -s tests` → 378 OK (skipped=1)。独立 review：变换顺序/WYSIWYG/单图裁切 critical 均已修；全屏 UI + 等比合并评审无 critical。

**Journey log**
- 沙箱拦截 worktree → 沿用 `master` 就地开发。
- 后端不校验 tool 白名单 → 变换整合零后端改动。
- CSS 列表右先左后，须 flip 在前 rotate 在后对齐 crop→rotate→flip。
- 补边旧预览只是固定 padding，不是目标画布；圆角 CSS px 未乘显示 scale。
- GIF 逻辑屏须统一，否则后续帧缩成角标小图。
- PowerShell 改写源文件曾致 UTF-8 乱码 → 用 Python/Edit 写回。
- 合并策略：原尺寸补边 → 等比对齐 → 用户要求回到等比对齐；UI 改为全屏预览。

## [S1] Problem

日迹目前只能把图片当附件存进笔记或剪贴板，缺少一个本地批量处理入口：用户经常需要一次性缩放、转格式、压缩、去 EXIF、加水印后再使用，现在只能依赖外部工具，图片也不会离开本机。原版把所有参数堆在同一表单里，缺少「一次只做一件事」的工具切换与裁剪框选预览。

## [S2] Design

### 能力范围

独立侧边栏页面「图片处理」（hash `#/images`），后端用可选依赖 Pillow 在本机处理。**左侧工具栏每次只激活一个工具**，参数区与预览随工具切换；底部「开始处理」对当前列表批量套用该工具参数（合并类工具输出单文件）。

| 工具 key | 按钮 | 行为 |
| --- | --- | --- |
| `compress` | 图片压缩 | JPEG/WebP 质量 1–100（默认 85）；PNG optimize；可选去 EXIF |
| `format` | 格式转换 | `keep` / `png` / `jpeg` / `webp`；JPEG 合成白底 |
| `resize` | 修改尺寸 | 最长边或百分比；可选不放大；预览显示目标尺寸 |
| `watermark` | 添加水印 | 文字 + 图片水印，位置/透明度/字号/缩放 |
| `crop` | 裁剪 | 前端框选矩形 → `options.crop={x,y,w,h}`（原图像素）后端裁剪；预览可拖选 |
| `rotate` | 旋转 | `options.rotate` 角度（-180..180，常用 90/180/270）；预览 CSS 旋转 |
| `flip` | 翻转 | `options.flip` = `horizontal` \| `vertical` \| `both`；预览 CSS 镜像 |
| `rounded` | 添加圆角 | `options.rounded.radius` 圆角像素；输出优先 PNG/WebP 保透明 |
| `pad` | 补边留白 | `options.pad`：目标宽高 + 背景色 + 对齐；不足补边、超出可裁或缩放贴合 |
| `merge_image` | 合并为图片 | 多图等比对齐到公共边（横拼等高、竖拼等宽）后拼接，间距与背景色 → 单张；N 张同一规则 |
| `merge_pdf` | 合并为 PDF | 多图按序写入单页/多页 PDF（Pillow `save(..., format="PDF")`） |
| `merge_gif` | 合并为 GIF | 多图合成动图，帧间隔 ms |

去 EXIF 仍为全局选项（默认开）。输入格式：`PNG`/`JPEG`/`WebP`/`GIF`（非合并时 GIF 取首帧）。单文件 ≤20MB，单次 ≤50 张，总输入 ≤200MB。

### 后端契约

模块 `vigil/image_tools.py`，路由 `POST /api/images/process`（`vigil/api.py`）。

#### 请求 `options` 增补

```json
{
  "tool": "compress|format|resize|watermark|transform|rounded|pad|merge_image|merge_pdf|merge_gif",
  "crop": { "x": 0, "y": 0, "w": 100, "h": 80 },
  "rotate": 90,
  "flip": "horizontal",
  "rounded": { "radius": 16 },
  "pad": { "width": 800, "height": 600, "background": "#ffffff", "fit": "contain", "align": "center" },
  "merge": { "direction": "vertical|horizontal", "gap": 8, "background": "#ffffff", "delay_ms": 120 },
  "format": "keep|png|jpeg|webp",
  "quality": 85,
  "strip_exif": true,
  "resize": { "mode": "longest|percent", "value": 1920, "no_upscale": true },
  "watermark": { "enabled": true, "text": {}, "image": {} }
}
```

- `tool` 仅作前端语义与后端合并分支提示；**实际生效以传入的字段为准**（未传的字段不处理）。
- 管线顺序（单图）：解码 → crop → rotate → flip → resize → pad → rounded → watermark → format/quality → 写出。
- 合并类（`tool` 为 `merge_*` 或含 `merge` 配置）：解码全部 → 按方向拼接 / PDF / GIF → **单文件**输出；`count` 为 1。
- `crop` 校验：x,y ≥0，w,h ≥1，且不越界（相对解码后原图）；非法 → 400。
- `rotate`：浮点角度；`flip` 枚举非法 → 400。
- 其余错误语义与首版一致（400/422/503、folder/zip 交付、文件名净化）。

#### 合并输出命名

- `merge_image` → `merged.png` 或 `merged.jpg`
- `merge_pdf` → `merged.pdf`
- `merge_gif` → `merged.gif`

### 前端契约

全屏预览布局（T12，自上而下）：

1. **顶栏** — 标题 + 张数 + **工具 chips**（编辑/合并分段）+ 一键预设 + 添加/清空。
2. **主区 `img-tools-main`** — **中部大预览**（占主要高度）+ 图上悬浮圆钮（转/翻/变换/处理）+ 底部缩略图条；无图拖放区。
3. **底部参数坞 `img-tools-dock`** — 当前工具名 + 预设 + 状态；参数网格（滑条/色板/芯片），颜色用 `ColorField` 色板（非文本输入框），补边宽高/缩放值/字号等用 **Slider**。
4. **底栏** — 提示、另存路径、**另存** 与 **开始处理**（ZIP）。

仍调用 `POST /api/images/process`；无 Pillow 显示 503 中文错误。样式 `frontend/src/styles/images.css`，前缀 `img-tools-` / `img-tool-tab` / `img-swatch`。

### 迭代：合并预览 + 变换整合（2026-09）

用户反馈：合并类处理前无法在页面预览；裁剪/旋转/翻转拆成三个工具且预览与提交互斥。本轮只改前端交互与示意预览，后端契约不变。

#### 变换工具（替换 crop / rotate / flip）

- 左栏「编辑」组三键合并为一个 **`transform`（变换）**；删除独立 `crop`/`rotate`/`flip` 工具入口。
- 右参数区同屏：裁剪比例与区域 + 旋转（左/右 90°、角度滑条、复位）+ 翻转（水平/垂直/双向）。
- **一次提交**：`options.crop`（若有有效选框）、`options.rotate`、`options.flip` 可同时出现；`options.tool = "transform"` 仅作语义（后端以字段为准，管线已是 crop → rotate → flip）。
- **预览**：单一 stage 同时叠加 CSS `rotate` + `scaleX/Y`；裁剪框与图片在同一 transform 容器内一起变换。指针/键盘坐标经 **逆变换** 映射回原图像素，选框语义仍是解码后原图（与后端 crop 一致）。
- 预览快捷条与悬浮圆钮的 裁剪/左转/右转/翻转 均只激活/操作 `transform`，不再 `setTool` 到已删除的键。
- 未框选时允许提交：不发送 `crop`，仅 rotate/flip；全为默认时相当于无几何变换。
- 空选框 + 用户从未框选：不再拦截「开始处理」（旧 crop 强制框选取消）；Esc 仍重置选框为全图。

#### 合并前端示意预览

- `tool` 为 `merge_*` 时，中部预览不再只显示 `active` 单图，改为 **按 `items` 列表顺序** 的拼接示意：
  - `merge_image`：纵向/横向 flex 堆叠，`gap` 与 `background` 跟参数实时变化；子项为各图 `url` 缩略（object-fit: contain，示意对齐为居中，与后端 paste 对齐一致）。
  - `merge_pdf` / `merge_gif`：同样按序竖排示意，角标显示 `第 n/N 页` 或 `帧 n/N` + 工具名；不模拟真实翻页/播放。
- 改 `mergeDir`/`mergeGap`/`mergeBg` 或增删图片 → 示意即时更新，无需请求后端。
- 示意区标注「示意预览 · 以处理结果为准」；处理成功后仍走既有结果提示/下载。
- 列表缩略条、底栏、`POST /api/images/process` 请求体不变。

#### 兼容与范围

- 不新增后端字段、不改 `vigil/image_tools.py` 管线语义。
- 不保留旧 `crop`/`rotate`/`flip` 三个 tool key 的前端入口（后端仍接受这些字段值）。

#### 所见即所得预览（补边 / 圆角 / 合并）

用户反馈预览与保存结果不一致，要求所见即所得：

- **补边**：预览渲染目标画布（`padW×padH` 宽高比 + 背景色），`img` 用 `object-fit`（contain/cover/stretch）+ 居中对齐，与后端 `_apply_pad` 一致；去掉固定 16px padding 伪预览。
- **圆角**：后端 `radius` 为原图像素并 `min(r, w/2, h/2)`；预览 `border-radius = radius × (clientWidth/naturalWidth)`，ResizeObserver 跟显示尺寸变化。
- **合并**：预载列表原始像素，按后端算法（对齐 + gap + 背景）算输出画布，统一 scale 后绝对定位子图；不再对每张独立 `max-height` 压成等高。标注输出尺寸。
- **PDF/GIF**：PDF 各页可不同尺寸（按序示意）；GIF 统一 max 逻辑屏、内容原尺寸居中（见下），预览按帧画布竖排示意。
- **无滚动条完整展示**：预览 stage `overflow: hidden`；ResizeObserver 量 stage 内容盒，合并/补边/单图均按实际可用区等比缩放，禁止溢出滚动。
- **合并等比对齐公共边**（回到上一版策略）：横拼缩到 `max(height)`、竖拼缩到 `max(width)`，LANCZOS 不变形。测试：`test_merge_image_horizontal_equalizes_height`。
- **GIF 帧统一画布**：逻辑屏 `max宽×max高`，各帧原尺寸居中；测试 `test_merge_gif_unifies_frame_size`。
- **全屏预览 UI（T12）**：预览铺满视口；工具/参数/操作收在**右侧浮空面板**（stage 右侧 padding 预留，不遮挡图片）；颜色为色板；尺寸用滑条。
- **补边四边外边距（T13/T14）**：UI 改为 **上/下/左/右边距滑条 + 背景色**；后端 `pad.margins` 模式——原图不缩放，画布 = 原图 + 四边距。旧 `width/height/fit` 仍兼容。测试 `test_pad_four_margins_mode`。水印：预览叠层 + 默认输出 PNG。
- **修改尺寸 vs 变换**：不重叠——「修改尺寸」= 等比缩放像素；「变换」= 裁剪/旋转/翻转（不改缩放）。UI 提示已标明。
- **水印拖拽（T15/T16）**：去掉九宫格位置；预览上**拖动**改位置、**拖右下角**改大小；提交 `x,y` 像素（后端 `_wm_place` 优先于 position）。图片水印用 **`scale_self`（相对水印原分辨率，100%=原像素）**，不再按主图比例。测试 `test_text_watermark_xy_pixels`、`test_image_watermark_scale_self_original_size`。
- **处理/保存动画 + 413（T17）**：全屏毛玻璃遮罩 + 三环旋转 + 进度条（处理中/保存中，完成短暂显示后再关闭）；JSON 体上限 28MB→**400MB**，避免多图 base64 触发 413；底栏「另存/开始处理」加大圆角与渐变主按钮。
- **保存体验（T18）**：成功角标改为圆形对勾；`targetDir` 记入 localStorage + `settings.images.output_dir`；另存成功后调用桌面 `open_path` 打开输出目录。
- 纯前端实现，不新增后端接口（413 例外：`app.py` `_read_json` 上限）。

### 架构：API 按域拆分（T19）

为后续视频处理等功能留扩展点，原 `api.py`（~2150 行）拆为 **Mixin 域模块**，`Api` 只保留路由表与 `handle()`：

| 模块 | 职责 |
|------|------|
| `api_common.py` | `ApiError`、常量、clamp |
| `api_monitor.py` | 监控/概览/统计/导出/探测 |
| `api_settings.py` | 设置/头像/图片/通知/各域设置保存 |
| `api_report.py` / `api_devlog.py` | 报告与开发日志 |
| `api_home.py` / `api_app.py` | 首页搜索端口 / 数据目录升级 |
| `api_clipboard.py` / `api_todo.py` / `api_notes.py` / `api_sync.py` / `api_auth.py` | 各功能域 |

对外契约不变：`from vigil.api import Api, ApiError, SESSION_TTL_MS`。全量测试 **383 OK**。

### 测试边界

在既有 `tests/test_image_tools.py` 上追加：

11. crop：100×50 图裁 (10,10,40,20) → 输出尺寸 40×20；越界 crop → 400。
12. rotate 90：宽高对调。
13. flip horizontal：左右镜像（角落颜色对调）。
14. rounded：圆角外像素透明（PNG RGBA）。
15. pad：800×600 contain 居中白底。
16. merge_image vertical：两图高度相加（+gap）。
17. merge_pdf：输出 magic `%PDF`。
18. merge_gif：输出 GIF89a/87a 且可被 Pillow 打开为 GIF。
19. 非法 rotate/flip → 400。

前端验收：`npm run check` 通过；工具栏可切换；裁剪预览可框选并提交成功。

本轮追加验收：

- 左栏仅一个「变换」；同一次「开始处理」可同时带上 crop+rotate+flip（网络面板或结果尺寸可证）。
- 合并工具下预览为多图示意，改方向/间距/背景立即反映；处理后端结果与既有一致。
- `npm run check` / `npm run build` 通过；既有 `tests/test_image_tools.py` 不回归。

## [S3] Out of Scope

- 不改笔记附件、剪贴板、头像既有图片逻辑
- 不做 OCR、截图标注、HEIC/RAW
- 不引入新第三方 Python 依赖（继续仅用可选 Pillow；PDF/GIF 合并仅用 Pillow 能力）
- 不做任务队列/后台异步进度（同步一次请求完成）
- 不写入 notes 附件库，不参与 OSS 同步
- 不新增设置项持久化处理默认值（会话内表单状态即可）

## Tasks

- [x] T1: 后端 `vigil/image_tools.py` 处理管线与 `POST /api/images/process` 路由 — acceptance: `tests/test_image_tools.py` 中缩放/格式/压缩/EXIF/水印/ZIP/folder/校验用例全部通过 (covers: S2)
- [x] T2: 前端 `#/images` 侧边栏页与 App 导航接入 — acceptance: `npm run check` 通过；侧边栏出现「图片处理」，页内可选图、调参、下载 ZIP 或另存目录 (covers: S2; depends: T1)
- [x] T3: 全量回归与文档 API 行 — acceptance: `python -m unittest discover -s tests` 通过；README REST API 增补 `/api/images/process` (covers: S2; depends: T1)
- [x] T4: 改版工具栏 + 裁剪/旋转/翻转/圆角/补边/合并 — acceptance: 新增测试 11–19 通过；`npm run check`/`build` 通过；页面为左工具栏+单图预览，裁剪可框选 (covers: S2; depends: T1)
- [x] T5: UX 重构（顶栏预设/大预览快捷条/右参数/底操作/裁剪比例与快捷键） — acceptance: `npm run check`/`build` 通过；一键预设可改参数；预览悬浮条可转/翻/裁；裁剪比例预设与方向键微调可用 (covers: S2; depends: T4)
- [x] T6: 前端合并为单一「变换」工具并联合预览/提交 — acceptance: 左栏无独立裁剪/旋转/翻转；一次处理可同时应用 crop+rotate+flip；`npm run check` 通过 (covers: S2)
- [x] T7: 合并类前端拼接示意预览 — acceptance: merge_* 下预览按列表顺序示意且随方向/间距/背景即时更新；`npm run build` 通过；后端测试不回归 (covers: S2)
- [x] T8: 补边/圆角/合并所见即所得预览 — acceptance: 补边画布比例与 fit、圆角按原图 px×显示 scale、合并按原图尺寸统一 scale（PDF/GIF 不拼画布）；`npm run check`/`build` 通过 (covers: S2)
- [x] T9: 预览区无滚动条完整展示 — acceptance: stage overflow hidden + 按可视区缩放；大图/合并预览不出滚动条且完整可见；`npm run check`/`build` 通过 (covers: S2)
- [x] T10: 合并等比对齐公共边（多图） — acceptance: 横拼等高、竖拼等宽；`test_merge_image_horizontal_equalizes_height` 通过；预览与后端一致 (covers: S2)
- [x] T11: GIF 合并帧统一画布 — acceptance: 不同尺寸帧输出同一逻辑屏且内容原尺寸居中；`test_merge_gif_unifies_frame_size` 通过 (covers: S2)
- [x] T12: 全屏预览 UI 重构 — acceptance: 预览铺满 + 右侧浮空工具；色板选色非输入框；尺寸滑条；`npm run check`/`build` 通过 (covers: S2)
- [x] T13: 补边四边外边距 — acceptance: contain 图不贴边、四边均有背景；`test_pad_four_side_outer_margin` / `test_pad_oversize_keeps_margin_all_sides` 通过；预览与后端一致 (covers: S2)
- [x] T14: 补边改为四边边距输入 + 水印预览修复 — acceptance: 上/下/左/右边距滑条；`test_pad_four_margins_mode` 通过；水印预览叠层 + PNG 输出；尺寸/变换分工提示 (covers: S2)
- [x] T15: 水印拖动定位与缩放 — acceptance: 预览可拖动/角点缩放；去掉位置九宫格；`test_text_watermark_xy_pixels` 通过；`npm run check`/`build` 通过 (covers: S2)
- [x] T16: 图片水印按原分辨率缩放 — acceptance: `scale_self` 100%=水印原像素；预览与提交一致；`test_image_watermark_scale_self_original_size` 通过 (covers: S2)
- [x] T17: 处理/保存全屏动画 + 修复 413 — acceptance: busy 全屏动画（处理中/保存中）；`_read_json` 上限 400MB；底栏按钮美化；`npm run check`/`build` 通过 (covers: S2)
- [x] T18: 成功角标 + 记忆保存目录 + 打开文件夹 — acceptance: 圆形对勾角标；`settings.images.output_dir` + localStorage 恢复；另存成功调用 `open_path`；`npm run check`/`build` 通过 (covers: S2)
- [x] T19: API 按域拆分（Mixin） — acceptance: `api.py` 收成门面 + 11 个域模块；`from vigil.api import Api` 不变；全量 383 OK (covers: S2)
