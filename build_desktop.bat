
@echo off
rem Vigil 桌面端打包：前端 -> 依赖自检 -> 单文件 exe -> Inno Setup 安装包
rem 前置：pip install pyinstaller（其余桌面依赖本脚本自动补装）
rem 安装包（可选）：安装 Inno Setup 6 —— winget install -e --id JRSoftware.InnoSetup
cd /d "%~dp0"

echo [1/4] 构建前端...
cd frontend && call npm run build || goto :err
cd ..

echo [2/4] 检查桌面依赖（缺了自动补装，装过则秒过）...
rem requirements-desktop.txt 含 onnxruntime（AI 模型推理运行时）：
rem 打包环境缺它时 PyInstaller 收不到，出来的包 AI 能力全部「未就绪」。
rem 全部满足时 pip 不访问网络；镜像仅国内网络友好，可按需替换。
python -m pip install -r requirements-desktop.txt -q -i https://mirrors.aliyun.com/pypi/simple/ || goto :err

echo [3/4] 打包 exe...
python -m PyInstaller vigil_desktop.spec --noconfirm || goto :err

for /f %%v in ('python -c "import vigil; print(vigil.__version__)"') do set APPVER=%%v

echo [4/4] 编译安装包（版本 %APPVER%）...
set "ISCC="
if exist "%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe" set "ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
if not defined ISCC if exist "%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if not defined ISCC if exist "%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe" set "ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
if not defined ISCC if exist "%ProgramFiles%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles%\Inno Setup 6\ISCC.exe"
if not defined ISCC (
    echo 未找到 Inno Setup 6，已跳过安装包制作。程序目录见 dist\Vigil\
    echo 安装 Inno Setup 后重新运行本脚本即可出安装包：
    echo     winget install -e --id JRSoftware.InnoSetup
    goto :eof
)
"%ISCC%" /DAPP_VERSION=%APPVER% installer\vigil.iss || goto :err

echo.
echo 完成：
echo   程序目录 dist\Vigil\（Vigil.exe + 运行库）
echo   安装包 dist\VigilSetup-%APPVER%.exe（快捷方式/卸载器/自启选项）
pause
goto :eof

:err
echo 打包失败，请检查上方错误信息。
pause
exit /b 1


