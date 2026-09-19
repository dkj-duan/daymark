@echo off
rem Vigil 桌面端打包：先构建前端，再出单文件 exe
rem 前置：pip install -r requirements-desktop.txt pyinstaller
cd /d "%~dp0"

echo [1/2] 构建前端...
cd frontend && call npm run build || goto :err
cd ..

echo [2/2] 打包 exe...
python -m PyInstaller vigil_desktop.spec --noconfirm || goto :err

echo.
echo 完成：dist\Vigil.exe
goto :eof

:err
echo 打包失败，请检查上方错误信息。
exit /b 1
