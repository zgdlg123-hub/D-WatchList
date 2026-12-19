@echo off
chcp 65001 >nul
cd /d "%~dp0docs"
set "PY_EXE=python"
if exist "%LOCALAPPDATA%\Programs\Python\Python313\python.exe" set "PY_EXE=%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
echo ============================================================
echo   D-WatchList 本机可视化界面一键预览 (http://127.0.0.1:8765)
echo ============================================================
echo 正在启动本地预览服务并打开浏览器...
echo （不用时直接关闭新弹出的黑色小窗口即可停止本地预览服务）
start "DWatchList_Preview_Server" /min "%PY_EXE%" -m http.server 8765 --bind 127.0.0.1
timeout /t 2 /nobreak >nul
start "" "http://127.0.0.1:8765/index.html"
echo.
echo ✅ 已在浏览器打开：http://127.0.0.1:8765/index.html
pause
