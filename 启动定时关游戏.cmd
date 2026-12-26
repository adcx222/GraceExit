@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

where pythonw >nul 2>nul
if %errorlevel%==0 (
    start "" pythonw "game_timer.py" %*
    exit /b 0
)

where python >nul 2>nul
if %errorlevel%==0 (
    start "" python "game_timer.py" %*
    exit /b 0
)

echo [GraceExit] 未检测到 Python（pythonw / python）。
echo 请先安装 Python 3.10+ 并勾选 "Add Python to PATH"。
pause
exit /b 1
