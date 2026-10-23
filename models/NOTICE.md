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

- `build_desktop.bat`（完整包，默认）：全部模型随包，协议文件全带。
- `build_desktop_lite.bat`（轻量包）：剔除 `colorize.onnx` 与 `gfpgan_v1.4.onnx`
  （旧照修复的上色与人脸增强，约 760MB），这两个模型的协议文件不随
  轻量包分发，其余协议与 NOTICE 照常随包。轻量包运行时表现：
  旧照修复仍可用（LaMa 修损伤），仅无人脸增强；上色模型可在应用内
  按需下载补装（补装后同样适用本说明）。

**按需下载的模型（不随包分发）**

- `htdemucs.onnx`（人声/伴奏分离，158MB，MIT）：**不随任何安装包分发**，
  首次使用「人声伴奏分离」时在界面点「下载模型」补装，落 `<数据目录>/bin/`，
  下载后校验 sha256（清单见 `models/htdemucs.manifest.json`）。
- `colorize.onnx`：完整包随带，轻量包按需下载（同上机制）。

**使用声明**

- 修复/上色结果为生成式模型输出，颜色与细节为推测，不构成历史事实还原。
- 请仅对有权处理的照片使用增强功能。

