@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "PYTHONIOENCODING=utf-8"

rem 有 py 启动器就用 py -3，否则退回 python
where py >nul 2>nul
if %errorlevel%==0 (set "PY=py -3") else (set "PY=python")

echo 正在启动 FAI 过闸网页界面……
echo 浏览器会自动打开 http://127.0.0.1:8765/ ；关掉这个窗口即退出。
echo.

rem 装过 fai 就直接用命令；没装就用源码跑（本目录即仓库根）
where fai >nul 2>nul
if %errorlevel%==0 (
  fai serve %*
) else (
  set "PYTHONPATH=%CD%\src"
  %PY% -m fai serve %*
)

pause
