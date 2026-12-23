
@echo off
rem Daymark desktop packager: frontend -> isolated venv deps -> PyInstaller -> Inno Setup
rem Pre-req: Inno Setup 6 (optional): winget install -e --id JRSoftware.InnoSetup
rem Default (FULL) build: all AI models ship in the installer (offline full pack).
rem VIGIL_PACK_MODE=lite -> light pack (LaMa/cutout/enhance bundled, ~530MB);
rem VIGIL_PACK_MODE=slim -> slim pack (on-demand models, ~142MB).
cd /d "%~dp0"

rem Force UTF-8 so pip can read UTF-8 requirements files on Chinese Windows (GBK default)
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8
chcp 65001 >nul

set "PACK_TAG="
set "PACK_TAG_ARG="
if /i "%VIGIL_PACK_MODE%"=="slim" (
    set "PACK_TAG=-slim"
    set "PACK_TAG_ARG=/DPACK_TAG=-slim"
    echo ============================================
    echo  打包模式：SLIM 精简包（仅人脸检测随包，大模型应用内下载）
    echo ============================================
) else if /i "%VIGIL_PACK_MODE%"=="lite" (
    set "PACK_TAG=-lite"
    set "PACK_TAG_ARG=/DPACK_TAG=-lite"
    echo ============================================
    echo  打包模式：LITE 轻量包（带修补/抠图/清晰化，不含上色/人脸增强）
    echo ============================================
) else (
    set "VIGIL_PACK_MODE=full"
    echo ============================================
    echo  打包模式：FULL 离线完整包（全部 AI 模型随包）
    echo ============================================
)

rem Dedicated venv: avoids global-site conflicts (e.g. nonebot-plugin-imageutils wants Pillow<10)
set "VENV_DIR=%~dp0.venv-desktop"
set "VENV_PY=%VENV_DIR%\Scripts\python.exe"

if not exist "%VENV_PY%" (
    echo Creating packaging venv...
    python -m venv "%VENV_DIR%" || goto :err
)

echo [1/4] Building frontend...
cd frontend && call npm run build || goto :err
cd ..
set "APPVER="
for /f %%v in ('"%VENV_PY%" -c "import vigil; print(vigil.__version__)"') do set APPVER=%%v
if not defined APPVER goto :err
node frontend\scripts\release-data.mjs verify "%APPVER%" || goto :err

echo [2/4] Ensuring desktop deps in isolated venv...
rem onnxruntime ships with the package for AI features at runtime.
"%VENV_PY%" -m pip install -U pip -q -i https://mirrors.aliyun.com/pypi/simple/ || goto :err
"%VENV_PY%" -m pip install -r requirements-desktop.txt -q -i https://mirrors.aliyun.com/pypi/simple/ || goto :err
rem 基础可选依赖也要装进 venv：jsonschema / lunar_python 这类 try-import 能力
rem 不在 requirements-desktop.txt 里，漏装 = 打出来的包静默降级（黄历、JSON 校验缺失）
"%VENV_PY%" -m pip install -r requirements.txt -q -i https://mirrors.aliyun.com/pypi/simple/ || goto :err
"%VENV_PY%" -m pip install pyinstaller -q -i https://mirrors.aliyun.com/pypi/simple/ || goto :err

echo [3/4] Packaging exe...
"%VENV_PY%" -m PyInstaller vigil_desktop.spec --noconfirm || goto :err
node frontend\scripts\release-data.mjs verify "%APPVER%" "dist\Daymark\_internal\vigil\static" || goto :err
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "tools\verify_package_version.ps1" -Path "dist\Daymark\Daymark.exe" -Expected "%APPVER%" || goto :err

echo [4/4] Building installer version %APPVER%...
set "ISCC="
if exist "%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe" set "ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
if not defined ISCC if exist "%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if not defined ISCC if exist "%ProgramFiles%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles%\Inno Setup 6\ISCC.exe"
if not defined ISCC (
    echo Inno Setup 6 not found. Portable files are still in dist\Daymark\
    echo Install Inno Setup or run the installer build yourself later:
    echo     winget install -e --id JRSoftware.InnoSetup
    goto :eof
)
"%ISCC%" /DAPP_VERSION=%APPVER% %PACK_TAG_ARG% installer\vigil.iss || goto :err
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "tools\verify_package_version.ps1" -Path "dist\DaymarkSetup%PACK_TAG%-%APPVER%.exe" -Expected "%APPVER%" || goto :err

echo.
echo Done:
echo   Portable dir: dist\Daymark\ (Daymark.exe + bundled libs)
echo   Installer:    dist\DaymarkSetup%PACK_TAG%-%APPVER%.exe (shortcuts/uninstall/options)
echo   Venv:         .venv-desktop\ (packaging only; not shipped)
pause
goto :eof

:err
echo Build failed. See error messages above.
pause
exit /b 1

