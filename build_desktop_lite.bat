
@echo off
rem Daymark desktop LITE packager (VIGIL_PACK_MODE=lite, 轻量包):
rem Bundles face detector + LaMa / U2Net cutout / Real-ESRGAN (excludes only
rem colorize.onnx and gfpgan_v1.4.onnx), plus ffmpeg deduplicated (~530MB installer).
rem Colorize can still be downloaded on demand inside the app.
rem Output installer is DaymarkSetup-lite-<version>.exe and manifest update-lite.json.
cd /d "%~dp0"

set "VIGIL_PACK_MODE=lite"
call "%~dp0build_desktop.bat" %*
