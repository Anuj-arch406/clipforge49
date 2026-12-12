@echo off
setlocal EnableExtensions
title CLIPFORGE AI Launcher
cd /d "%~dp0"

set "ROOT=%~dp0"
if "%ROOT:~-1%"=="\" set "ROOT=%ROOT:~0,-1%"
set "BACKEND=%ROOT%\backend"
set "FRONTEND=%ROOT%\app"

echo ========================================
echo   CLIPFORGE AI - From hours to highlights
echo ========================================
echo Folder: %ROOT%
echo.

if not exist "%BACKEND%\pyproject.toml" (
  echo [ERROR] Cannot find backend\pyproject.toml. Keep START_APP.bat in the same folder as "backend" and "app".
  pause
  exit /b 1
)
if not exist "%ROOT%\scripts\run_backend.bat" (
  echo [ERROR] scripts\run_backend.bat is missing. Extract the whole zip, do not move this file alone.
  pause
  exit /b 1
)

set "PY="
where python >nul 2>&1 && set "PY=python"
if not defined PY where py >nul 2>&1 && set "PY=py -3"
if not defined PY (
  echo [ERROR] Python 3.10+ not found. Install from python.org and tick "Add python.exe to PATH".
  pause
  exit /b 1
)
where npm >nul 2>&1
if errorlevel 1 (
  echo [ERROR] Node.js not found. Install Node 18+ from nodejs.org, then run again.
  pause
  exit /b 1
)

if not exist "%BACKEND%\.venv\Scripts\python.exe" (
  echo [setup] Creating Python environment...
  %PY% -m venv "%BACKEND%\.venv"
  if errorlevel 1 (
    echo [ERROR] venv creation failed. Python must be 3.10 or newer.
    pause
    exit /b 1
  )
  echo [setup] Upgrading pip...
  "%BACKEND%\.venv\Scripts\python.exe" -m pip install --upgrade pip
  echo [setup] Installing backend packages - several minutes, please wait...
  "%BACKEND%\.venv\Scripts\python.exe" -m pip install --prefer-binary -e "%BACKEND%[dev]"
  if errorlevel 1 (
    echo [ERROR] pip install failed.
    rmdir /s /q "%BACKEND%\.venv"
    pause
    exit /b 1
  )
)

if not exist "%FRONTEND%\node_modules\" (
  echo [setup] Installing frontend packages...
  pushd "%FRONTEND%"
  call npm install
  if errorlevel 1 (
    popd
    echo [ERROR] npm install failed.
    pause
    exit /b 1
  )
  popd
)

echo.
echo Starting backend and frontend...
start "CLIPFORGE Backend" cmd /k call "%ROOT%\scripts\run_backend.bat"
timeout /t 4 /nobreak >nul
start "CLIPFORGE Frontend" cmd /k call "%ROOT%\scripts\run_frontend.bat"
timeout /t 7 /nobreak >nul
start "" "http://127.0.0.1:5173"

echo.
echo App: http://127.0.0.1:5173   Health: http://127.0.0.1:8741/health
echo Run STOP_APP.bat to stop. This window closes in 5 seconds.
timeout /t 5 >nul
endlocal
