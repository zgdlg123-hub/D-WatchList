@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "PY_EXE=python"
if exist "%LOCALAPPDATA%\Programs\Python\Python313\python.exe" set "PY_EXE=%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
echo ============================================================
echo   D-WatchList Windows 本机零延迟 09:25 竞价秒报 + 09:32 出货锁
echo ============================================================
"%PY_EXE%" local_auction_0925.py --open-report
echo.
pause
