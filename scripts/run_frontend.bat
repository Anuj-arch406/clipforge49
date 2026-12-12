@echo off
title CLIPFORGE Frontend
set "VITE_API_URL=http://127.0.0.1:8741"
set "VITE_API_TOKEN=dev-token-change-me"
cd /d "%~dp0..\app"
call npm run dev
echo.
echo Frontend stopped. Scroll up for errors.
pause
