---
feature: image-tools
status: delivered
updated: 2026-09-23
branch: master
commits: 48b2400..8450eac
---

# 批量图片处理（image-tools）

## Report

**What was built** — 「图片处理」页（`#/images`）与 `POST /api/images/process`：本机 Pillow 批量处理。支持压缩/转格式/缩放/水印/裁剪/旋转/翻转/圆角/补边/合并（图/PDF/GIF）；左侧工具栏单功能切换；顶栏一键预设；中部大预览 + 悬浮快捷条；裁剪比例与方向键微调；右侧参数无下拉（芯片/九宫格）；ZIP 或另存，**默认写入 `<data_dir>/images/daymark-images-<日期>/`**。单次 ≤50 张、单张 ≤20MB、总输入 ≤200MB。

**Verification** — `python -m unittest tests.test_image_tools -v` → 34 tests OK；`python -m unittest discover -s tests` → Ran 375, OK (skipped=1)；`npm run check` → PASS（44 files）；`npm run build` → PASS。独立 review + 修复复审 PASS。

**Journey log**
- 沙箱拦截 worktree → 用户同意在 `master` 就地开发。
- `PlayOutlined` 不存在导致 build 失败 → `CaretRightOutlined`。
- Review 3 critical（裁剪 400/选框拖动/旋转方向）已修复复审。
- 空 files 须在 `require_pillow` 前校验，否则错报 503。
- 交互迭代：工具栏 → UX 重构 → 去下拉 → 另存默认数据目录。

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
| `merge_image` | 合并为图片 | 多图纵向/横向拼接，间距与背景色 → 单张 PNG/JPEG |
| `merge_pdf` | 合并为 PDF | 多图按序写入单页/多页 PDF（Pillow `save(..., format="PDF")`） |
| `merge_gif` | 合并为 GIF | 多图合成动图，帧间隔 ms |

去 EXIF 仍为全局选项（默认开）。输入格式：`PNG`/`JPEG`/`WebP`/`GIF`（非合并时 GIF 取首帧）。单文件 ≤20MB，单次 ≤50 张，总输入 ≤200MB。

### 后端契约

模块 `vigil/image_tools.py`，路由 `POST /api/images/process`（`vigil/api.py`）。

#### 请求 `options` 增补

```json
{
  "tool": "compress|format|resize|watermark|crop|rotate|flip|rounded|pad|merge_image|merge_pdf|merge_gif",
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

UX 重构布局（自上而下）：

1. **顶栏** — 标题 + 添加图片 + **当前工具一键预设**（如压缩 轻/标/极限，缩放 50%/1080/1920，格式 PNG/JPEG/WebP 芯片）+ 张数。
2. **左：工具栏** — 分组「编辑 / 合并」，12 个工具；高亮当前 `tool`；切换不丢图片列表。
3. **中：大预览** — 工具快捷条（旋转/翻转/裁剪/重置）+ 图上**悬浮圆钮**（左转/右转/水平翻/裁剪/处理）；无图拖放区；缩略图条切换预览。
   - `crop`：选框拖动/角点缩放 + 三分线；比例预设 free/1:1/4:3/16:9/3:4/9:16；方向键微调（Shift 加大）；Esc 重置全图；Enter 开始处理。
   - `rotate` / `flip`：CSS transform 即时预览（正角度 = 顺时针，与后端一致）。
4. **右：参数** — 仅当前工具表单 + 预设芯片 + 完成提示。
5. **底栏** — 张数/状态摘要、另存路径、**开始处理**（ZIP）与**另存**。

仍调用 `POST /api/images/process`；无 Pillow 显示 503 中文错误。样式 `frontend/src/styles/images.css`，前缀 `img-tools-`。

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
