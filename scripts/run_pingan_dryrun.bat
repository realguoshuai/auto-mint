@echo off
REM =============================================================
REM  auto-mint · 平安证券「演练模式」一键启动脚本
REM -------------------------------------------------------------
REM  用途：接平安实盘前，先不花真钱跑一遍完整流程
REM        （信号扫描 -> 风控预演 -> 自动执行/离场演练 -> 通知），
REM        确认信号、风控、报单参数无误后再切真钱。
REM
REM  用法：
REM    run_pingan_dryrun.bat 1234567890
REM    （参数 1 为你的平安「资金账号」；不填则用下方默认占位，需先改）
REM
REM  前置：
REM    1. 已安装并登录平安证券 miniQMT（极简模式），客户端保持运行。
REM    2. 已把 QMT 的 Python 包（bin.x64）加入 PYTHONPATH（见下方 PYTHONPATH）。
REM    3. 先在 auto-mint 创建 broker=pa 的账户（python manage.py create_account --broker pa --account-id 你的资金账号）。
REM
REM  安全：本脚本强制 --dry-run，实盘不会真正报单/卖出。
REM        若要真钱，请用 run_daemon.bat 或设 AUTO_MINT_DRY_RUN=0（谨慎）。
REM =============================================================

setlocal
set PROJECT_DIR=D:\code\git\auto-mint
set LOG_DIR=%PROJECT_DIR%\logs

REM ---- 改成你自己的平安环境（下面三个最关键）----
set PINGAN_ACCOUNT=%1
if "%PINGAN_ACCOUNT%"=="" set PINGAN_ACCOUNT=你的平安资金账号
REM QMT 极简模式目录（userdata_mini），与 settings.QMT_MINI_PATH 一致
set QMT_MINI_PATH=D:\平安证券QMT\userdata_mini
REM 迅投客户号（不是资金账号！是 xt_trader 登录用的 customer id，向客户经理索取）
set QMT_SESSION_ID=你的迅投客户号
REM miniQMT 的 Python 包目录，确保 import xt_trader 可用（按你安装路径改）
set PYTHONPATH=%PYTHONPATH%;D:\平安证券QMT\bin.x64

if not exist "%LOG_DIR%" mkdir "%LOG_DIR%"

cd /d "%PROJECT_DIR%"
call "%PROJECT_DIR%\venv\Scripts\activate.bat"

echo ================================================
echo  平安证券 演练模式 (DRY-RUN)
echo  账户: %PINGAN_ACCOUNT%
echo  QMT : %QMT_MINI_PATH%
echo  模式: 仅风控预演 + 通知，不真正报单/卖出
echo  退出: Ctrl+C
echo ================================================

REM --dry-run 强制演练；交易轮 60s / 风控轮 30s
python manage.py run_daemon --account %PINGAN_ACCOUNT% --dry-run --side both --trade-interval 60 --monitor-interval 30

endlocal
