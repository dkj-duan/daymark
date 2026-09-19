
@echo off
rem Vigil 桌面端打包：前端 -> 单文件 exe -> Inno Setup 安装包
rem 前置：pip install pyinstaller -r requirements-desktop.txt
rem 安装包（可选）：安装 Inno Setup 6 —— winget install -e --id JRSoftware.InnoSetup
cd /d "%~dp0"

echo [1/3] 构建前端...
cd frontend && call npm run build || goto :err
cd ..

echo [2/3] 打包 exe...
python -m PyInstaller vigil_desktop.spec --noconfirm || goto :err

for /f %%v in ('python -c "import vigil; print(vigil.__version__)"') do set APPVER=%%v

echo [3/3] 编译安装包（版本 %APPVER%）...
set "ISCC="
if exist "%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe" set "ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
if not defined ISCC if exist "%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if not defined ISCC if exist "%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe" set "ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
if not defined ISCC if exist "%ProgramFiles%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles%\Inno Setup 6\ISCC.exe"
if not defined ISCC (
    echo 未找到 Inno Setup 6，已跳过安装包制作。绿色版 exe 见 dist\Vigil.exe
    echo 安装 Inno Setup 后重新运行本脚本即可出安装包：
    echo     winget install -e --id JRSoftware.InnoSetup
    goto :eof
)
"%ISCC%" /DAPP_VERSION=%APPVER% installer\vigil.iss || goto :err

echo.
echo 完成：
echo   绿色版 dist\Vigil.exe（免安装，可单独分发）
echo   安装包 dist\VigilSetup-%APPVER%.exe（快捷方式/卸载器/自启选项）
pause
goto :eof

:err
echo 打包失败，请检查上方错误信息。
pause
exit /b 1


