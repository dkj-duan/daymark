
@echo off
rem Daymark desktop LITE packager: full pipeline minus the "old photo restoration"
rem AI models (colorize.onnx 436MB + gfpgan_v1.4.onnx 325MB).
rem Installer shrinks ~760MB. Runtime impact:
rem   - 旧照修复仍可用（LaMa 修损伤），仅无人脸增强
rem   - 上色模型可在应用内「设置 → 图片处理」按需下载补装
rem The pipeline itself is identical to build_desktop.bat: the spec reads
rem VIGIL_PACK_MODE=lite and skips those two models. Output installer name
rem is DaymarkSetup-lite-<version>.exe (does not overwrite the full installer).
cd /d "%~dp0"

set "VIGIL_PACK_MODE=lite"
call build_desktop.bat
