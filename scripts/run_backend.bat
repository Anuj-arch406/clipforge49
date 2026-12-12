@echo off
title CLIPFORGE Backend
set "ROOT=%~dp0.."
set "TOKEN=dev-token-change-me"
set "DATA_DIR=%LOCALAPPDATA%\ClipForge\dev-data"
if not exist "%DATA_DIR%" mkdir "%DATA_DIR%"
cd /d "%ROOT%\backend"
".venv\Scripts\python.exe" -m clipforge --host 127.0.0.1 --port 8741 --data-dir "%DATA_DIR%" --token "%TOKEN%"
echo.
echo Backend stopped. Scroll up for errors.
pause
