@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"

set "PY="
if exist ".venv-desktop\Scripts\python.exe" (
    set "PY=%~dp0.venv-desktop\Scripts\python.exe"
) else (
    where python >nul 2>nul
    if not errorlevel 1 set "PY=python"
)
if not defined PY (
    echo [ERROR] Python not found. Please create .venv-desktop or add python to PATH.
    pause
    exit /b 1
)

"%PY%" "%~dp0tools\pack_interactive.py"
set "RC=%ERRORLEVEL%"
echo.
pause
exit /b %RC%
