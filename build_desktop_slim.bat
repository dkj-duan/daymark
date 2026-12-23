
@echo off
rem Daymark desktop SLIM packager (VIGIL_PACK_MODE=slim, 精简包):
rem Only yunet_face.onnx (~0.2MB) ships in the installer; LaMa / U2Net /
rem Real-ESRGAN / DDColor download on demand inside Image tools, and GFPGAN
rem face enhancement is disabled (~142MB installer, ffmpeg deduplicated).
rem Output installer is DaymarkSetup-slim-<version>.exe and manifest update-slim.json.
cd /d "%~dp0"

set "VIGIL_PACK_MODE=slim"
call "%~dp0build_desktop.bat" %*
