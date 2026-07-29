@echo off
REM auto-mint 无人值守守护进程启动脚本（配合 Windows 任务计划）
REM 用任务计划在交易日 09:15 启动，登录/断线后自动重启；本脚本前台阻塞运行，由任务计划管理生命周期。

setlocal
set PROJECT_DIR=D:\code\git\auto-mint
set LOG_DIR=%PROJECT_DIR%\logs
set OUT=%LOG_DIR%\daemon.out

if not exist "%LOG_DIR%" mkdir "%LOG_DIR%"

cd /d "%PROJECT_DIR%"
call "%PROJECT_DIR%\venv\Scripts\activate.bat"

REM 启动守护进程（交易轮 60s / 风控轮 30s / 日终自动对账）
python manage.py run_daemon --loop --side both --trade-interval 60 --monitor-interval 30 >> "%OUT%" 2>&1
endlocal
