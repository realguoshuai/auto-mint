@echo off
setlocal enabledelayedexpansion

cd /d %~dp0

echo ========================================
echo    Auto-Mint Trading System - Start
echo ========================================
echo.

set PYTHON=venv\Scripts\python.exe

echo [1/6] Checking Python...
if not exist "%PYTHON%" (
    echo [ERROR] venv not found. Create it: python -m venv venv
    pause
    exit /b 1
)
%PYTHON% --version
echo [OK] Using project venv Python

echo.
echo [2/6] Checking Node.js...
node --version >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Node.js not found, install Node.js 16+
    pause
    exit /b 1
)
for /f %%i in ('node --version') do set NODE_VERSION=%%i
echo [OK] Node.js %NODE_VERSION%

echo.
echo [3/6] Checking Python dependencies...
%PYTHON% -m pip show django >nul 2>&1
if errorlevel 1 (
    echo [INSTALL] Installing Python dependencies...
    %PYTHON% -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
    if errorlevel 1 (
        echo [ERROR] Failed to install Python dependencies
        pause
        exit /b 1
    )
    echo [OK] Python dependencies installed
) else (
    echo [SKIP] Python dependencies already installed
)

echo.
echo [4/6] Checking database...
if not exist "db.sqlite3" (
    echo [INIT] Creating database...
    %PYTHON% manage.py makemigrations
    %PYTHON% manage.py migrate
    if errorlevel 1 (
        echo [ERROR] Database init failed
        pause
        exit /b 1
    )
    echo [OK] Database created
) else (
    echo [SKIP] Database already exists
)

echo.
echo [5/6] Checking frontend dependencies...
if not exist "frontend\node_modules" (
    echo [INSTALL] Installing frontend dependencies...
    cd frontend
    call npm install --registry=https://registry.npmmirror.com
    if errorlevel 1 (
        echo [ERROR] Failed to install frontend dependencies
        pause
        exit /b 1
    )
    cd ..
    echo [OK] Frontend dependencies installed
) else (
    echo [SKIP] Frontend dependencies already installed
)

echo.
echo [6/6] Starting services...
echo ========================================
echo.
echo   Backend API: http://localhost:8000
echo   Frontend:    http://localhost:5173
echo.
echo   Close window to stop service
echo ========================================
echo.

start "Auto-Mint Backend" cmd /k "cd /d %cd% && %PYTHON% manage.py runserver"

timeout /t 3 /nobreak >nul

start "Auto-Mint Frontend" cmd /k "cd /d %cd%\frontend && npm run dev"

timeout /t 5 /nobreak >nul
start http://localhost:5173

echo [OK] Services started! Browser will open automatically.
echo.
pause
