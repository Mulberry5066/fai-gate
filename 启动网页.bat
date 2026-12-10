@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "PYTHONPATH=%CD%\src"
set "PYTHONIOENCODING=utf-8"
echo 正在启动 FAI 过闸网页界面……
echo 浏览器会自动打开 http://127.0.0.1:8765/ ；关掉这个窗口即退出。
py -3 -m fai serve %*
pause
