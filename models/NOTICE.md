# 第三方模型说明（NOTICE）

本仓库 `models/` 中的 ONNX 权重为第三方开源模型，**不是**本项目（日迹 Daymark）原创。
本项目为开源免费软件，分发这些权重时保留各模型许可证全文。

| 模型文件 | 用途 | 协议 | 上游 |
| --- | --- | --- | --- |
| `lama_fp32.onnx` | 图像修补（划痕/折痕/去水印） | Apache-2.0 | https://github.com/advimman/LaMa |
| `realesrgan_x4.onnx` | 去噪与清晰化 | BSD-3-Clause | https://github.com/xinntao/Real-ESRGAN |
| `u2net_human_seg.onnx` | 人像分割 | Apache-2.0 | https://github.com/xuebinqin/U-2-Net |
| `colorize.onnx` | 灰度/老照片上色（DDColor 512） | Apache-2.0 | https://github.com/piddnad/DDColor |
| `gfpgan_v1.4.onnx` | 人脸修复增强 | Apache-2.0 | https://github.com/TencentARC/GFPGAN |
| `yunet_face.onnx` | 人脸检测 | Apache-2.0 | https://github.com/opencv/opencv_zoo |
| `htdemucs.onnx` | 人声/伴奏分离（HT-Demucs 四轨，fp16 权重 158MB） | MIT | https://huggingface.co/Best-Practice/htdemucs-onnx |

每个权重旁的 `<name>.onnx.LICENSE` 即该模型许可全文或条款摘要 + 来源。
打包（`vigil_desktop.spec`）会将本目录下 `*.LICENSE` / `NOTICE.md` 一并放入安装包。

**打包模式**

- `slim` 精简包（`pack.cmd` 第 1 项 / `build_desktop_slim.bat`）：只带 `yunet_face.onnx`
  与全部 `*.LICENSE` / `NOTICE.md`；`lama_fp32.onnx`、`u2net_human_seg.onnx`、
  `realesrgan_x4.onnx`、`colorize.onnx`、`gfpgan_v1.4.onnx` 五个大模型不随包。
  前四个在应用内按需下载补装；`gfpgan_v1.4.onnx`（人脸增强，340MB）不开放下载，
  精简包下自动关闭人脸增强，其余功能可用传统算法/启发式上色兜底。
- `lite` 轻量包（`pack.cmd` 第 2 项 / `build_desktop_lite.bat`）：带 `yunet_face.onnx`、
  `lama_fp32.onnx`、`u2net_human_seg.onnx`、`realesrgan_x4.onnx`，只剔除上色与人脸增强；
  上色仍可在应用内按需下载。
- `full` 离线完整包（`pack.cmd` 第 3 项 / `build_desktop.bat`）：全部模型随包，
  供无网络环境分发，协议文件全带。

**按需下载的模型（精简包不随包分发）**

- `htdemucs.onnx`（人声/伴奏分离，158MB，MIT）：不随任何安装包分发，在「人声伴奏分离」下载。
- `lama_fp32.onnx`（LaMa 修补，198MB，Apache-2.0）、`u2net_human_seg.onnx`（人像抠图，168MB，Apache-2.0）、
  `realesrgan_x4.onnx`（Real-ESRGAN 清晰化，64MB，BSD-3-Clause）、`colorize.onnx`（AI 上色，435MB，Apache-2.0）：
  精简包不随包（上色在轻量包也不随包），在「图片处理」对应参数面板点「下载模型」补装。
- 上述模型均落 `<数据目录>/bin/`，校验 sha256（清单见 `models/*.manifest.json`，
  清单不可达时回退内置 hf-mirror / huggingface.co 直链）。

**使用声明**

- 修复/上色结果为生成式模型输出，颜色与细节为推测，不构成历史事实还原。
- 请仅对有权处理的照片使用增强功能。

