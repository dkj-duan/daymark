---
feature: image-tools
status: delivered
updated: 2026-09-23
branch: master
commits: 48b2400..8450eac
---

# 批量图片处理（image-tools）

## Report

**What was built** — 新增侧边栏「图片处理」页（`#/images`）与后端 `POST /api/images/process`：本机 Pillow 批量处理，支持缩放（最长边/百分比、可选不放大）、PNG/JPEG/WebP 格式转换与质量压缩、去 EXIF（关闭时可保留原 EXIF）、文字/图片水印；交付为 base64 ZIP 下载或另存到 `daymark-images-<日期>/` 子目录。单次 ≤50 张、单张 ≤20MB、总输入 ≤200MB；部分失败进 `failed[]` 不整批中断，全部失败 422，缺 Pillow 503。

**Verification** — `python -m unittest tests.test_image_tools -v` → 19 tests OK；`python -m unittest discover -s tests` → Ran 360, OK (skipped=1)；`npm run check` → PASS；`npm run build` → PASS。独立 review 与修复后复审均对 Spec/Correctness/Consistency 给出 PASS。

**Journey log**
- 沙箱拦截 `git worktree add`，经用户确认改为在 `master` 就地开发。
- 首版 `PlayOutlined` 不存在导致 vite build 失败，改为 `CaretRightOutlined`。
- Review 发现 `strip_exif=false` 曾为空操作、缺 503 测试与列表逐项状态，已修复并补测试。
- 水印图损坏原先会把整批打成 422，改为请求级 400；空 files 在 `require_pillow` 之前校验。

## [S1] Problem

日迹目前只能把图片当附件存进笔记或剪贴板，缺少一个本地批量处理入口：用户经常需要一次性缩放、转格式、压缩、去 EXIF、加水印后再使用，现在只能依赖外部工具，图片也不会离开本机。

## [S2] Design

### 能力范围

独立侧边栏页面「图片处理」（hash `#/images`），后端用可选依赖 Pillow 在本机批量处理，支持：

| 能力 | 行为 |
| --- | --- |
| 缩放/改尺寸 | 按最长边像素或百分比缩放，默认保持宽高比；可选不放大（结果不超过原尺寸） |
| 格式转换 | 输出 `keep` / `png` / `jpeg` / `webp`；JPEG 无透明通道时合成白底 |
| 压缩减体积 | JPEG/WebP 质量 1–100（默认 85）；PNG 走 Pillow optimize |
| 去 EXIF | 默认开启：写出时不携带 EXIF/XMP 等元数据（Pillow 不写入即视为剥离）；关闭时挂回原 EXIF |
| 水印 | 文字水印与图片水印可同时启用；文字含内容、位置、透明度、字号；图片水印为一张透明图，可缩放与定位 |

输入格式：`PNG` / `JPEG` / `WebP` / `GIF`（GIF 仅取首帧，不输出动画 GIF）。单文件 ≤ 20MB，单次最多 50 张，总输入 ≤ 200MB。

### 后端契约

新模块 `vigil/image_tools.py`（纯处理逻辑，不依赖 Api 实例），API 路由挂在 `vigil/api.py`：

#### `POST /api/images/process`

JSON 请求：

```json
{
  "files": [{ "name": "a.png", "data": "<base64 可含 data: 前缀>" }],
  "options": {
    "resize": { "mode": "longest" | "percent", "value": 1920, "no_upscale": true },
    "format": "keep" | "png" | "jpeg" | "webp",
    "quality": 85,
    "strip_exif": true,
    "watermark": {
      "enabled": false,
      "text": { "content": "日迹", "position": "bottom-right", "opacity": 0.45, "font_size": 32 },
      "image": { "data": "<base64>", "scale": 0.2, "position": "bottom-right", "opacity": 0.8 }
    }
  },
  "delivery": "zip" | "folder",
  "target_dir": "仅 delivery=folder 时必填"
}
```

成功响应 `200`：

```json
{
  "ok": true,
  "delivery": "zip",
  "count": 3,
  "failed": [{ "name": "bad.gif", "error": "无法识别的图片" }],
  "zip": "<base64 zip>",
  "filename": "daymark-images-2026-09-23.zip",
  "path": null,
  "saved_bytes": 123456
}
```

- `delivery=zip`：返回 base64 ZIP（前端解码后触发浏览器下载）。
- `delivery=folder`：服务端在 `target_dir` 下创建子目录 `daymark-images-<YYYY-MM-DD>/` 写入结果文件；`path` 为该子目录绝对路径；不返回 `zip`。
- `target_dir` 必须已存在且是目录（与 `export_save` 同规则）；文件名由服务端基于原名净化生成，禁止 `..` 与路径分隔符。
- 校验失败（空 files、超限、非法 options、缺 target_dir）→ `ApiError(400, 中文消息)`。
- Pillow 未安装 → `ApiError(503, "需要安装 Pillow 才能使用图片处理")`。
- 单张处理失败不整批失败：进 `failed[]`，其余成功；若全部失败 → `ApiError(422, ...)`。
- 不改变请求中的原图文件；处理结果只写输出目标。

#### 处理管线顺序

固定顺序，避免水印被后续缩放破坏或 EXIF 又写回：

1. 解码（含 GIF 取首帧、透明通道处理）
2. 缩放（`resize` 启用时）
3. 水印（文字 / 图片，按配置叠加）
4. 格式转换与压缩（`format`、`quality`）
5. 写出（`strip_exif` 默认 true：不写入元数据；false 时挂回原 EXIF）

文字水印字体：优先系统中文字体（如 `C:\Windows\Fonts\msyh.ttc`、`simhei.ttf`），找不到则 Pillow `load_default()`。位置枚举：`top-left|top-center|top-right|middle-left|center|middle-right|bottom-left|bottom-center|bottom-right`。

### 前端契约

- `App.jsx`：`PAGES` 增加 `images: { hash: '#/images', label: '图片处理', icon: PictureOutlined }`；`MAIN_NAV_KEYS` 加入 `images`；`parseHash` 支持 `#/images`。
- 新页 `frontend/src/pages/ImagesPage.jsx`：
  - 多选文件（input accept=`image/png,image/jpeg,image/webp,image/gif`）+ 拖拽加入；列表展示缩略图、文件名、大小、状态（待处理/成功/失败原因）。
  - 参数区：尺寸模式与数值、输出格式、质量滑条、去 EXIF 开关、水印表单（文字/图片可切换或并存）。
  - 交付：ZIP 下载按钮始终可用；另有「另存到文件夹」——桌面端 `window.pywebview.api.pick_folder()`，浏览器模式粘贴目录路径。
  - 提交调用 `POST /api/images/process`（JSON + base64，与头像上传一致，不新增 multipart）。
  - ZIP：`atob` → `Blob` → `URL.createObjectURL` 下载；folder：展示 `path` 成功提示（部分失败 toast 也带 path）。
- 无 Pillow 时展示后端 503 的中文错误，不静默失败。

### 测试边界

`tests/test_image_tools.py`（unittest，模式对齐 `test_api.py`）：

1. 缩放：最长边 100 的图 → long=50 后尺寸为 50 边；`no_upscale` 时 10→20 输入不放大。
2. 格式：PNG→JPEG 输出可被 Pillow 打开为 JPEG；透明 PNG→JPEG 非透明。
3. 压缩：同图 quality=30 的 JPEG 字节数 ≤ quality=95。
4. EXIF：带 EXIF 的 JPEG 处理后 `getexif()` 为空；`strip_exif=false` 时保留。
5. 文字水印：白底图叠字后，目标区域不再是纯白。
6. 图片水印：角落 alpha 叠加后像素变化。
7. ZIP 交付：响应含可解压 `zip`，内含预期数量文件。
8. folder 交付：临时目录下生成子目录与文件；非法 `target_dir` → 400。
9. 部分失败：混入损坏文件时 `ok` 且 `failed` 非空；全部失败 → 422。
10. 路由校验：空 files、超 50 张、非法 format、坏水印图、缺 Pillow（mock）→ 明确 4xx/5xx。

前端验收：`npm run check`（既有 JSX 检查）通过；侧边栏可见「图片处理」并可打开 `#/images`。

## [S3] Out of Scope

- 不改笔记附件、剪贴板、头像既有图片逻辑
- 不做 OCR、截图标注、动画 GIF 逐帧处理、HEIC/RAW
- 不引入新第三方 Python 依赖（继续仅用可选 Pillow）
- 不做任务队列/后台异步进度（同步一次请求完成）
- 不写入 notes 附件库，不参与 OSS 同步
- 不新增设置项持久化处理默认值（每次会话内表单状态即可）

## Tasks

- [x] T1: 后端 `vigil/image_tools.py` 处理管线与 `POST /api/images/process` 路由 — acceptance: `tests/test_image_tools.py` 中缩放/格式/压缩/EXIF/水印/ZIP/folder/校验用例全部通过 (covers: S2)
- [x] T2: 前端 `#/images` 侧边栏页与 App 导航接入 — acceptance: `npm run check` 通过；侧边栏出现「图片处理」，页内可选图、调参、下载 ZIP 或另存目录 (covers: S2; depends: T1)
- [x] T3: 全量回归与文档 API 行 — acceptance: `python -m unittest discover -s tests` 通过；README REST API 增补 `/api/images/process` (covers: S2; depends: T1)
