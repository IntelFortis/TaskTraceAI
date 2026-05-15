@echo off
echo ========================================
echo   TaskTraceAI - Windows Installer
echo ========================================
echo.

REM Check Python
python --version >nul 2>&1
if %errorlevel% neq 0 (
    echo [ERROR] Python 3.11+ is required. Install from https://python.org
    pause
    exit /b 1
)

echo [1/3] Installing TaskTraceAI package...
pip install -e .

echo [2/3] Installing optional dependencies...
pip install -e ".[local]"

echo [3/3] Creating config...
if not exist "%USERPROFILE%\.tasktraceai" mkdir "%USERPROFILE%\.tasktraceai"

echo.
echo ========================================
echo   Installation complete!
echo.
echo   Run: tasktraceai run "your task here"
echo   Dashboard: tasktraceai serve
echo ========================================
pause
