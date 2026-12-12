@echo off
title CLIPFORGE AI - Stop
taskkill /FI "WINDOWTITLE eq CLIPFORGE Backend*" /F >nul 2>&1
taskkill /FI "WINDOWTITLE eq CLIPFORGE Frontend*" /F >nul 2>&1
for /f "tokens=5" %%P in ('netstat -ano ^| findstr ":8741" ^| findstr "LISTENING"') do taskkill /PID %%P /F >nul 2>&1
for /f "tokens=5" %%P in ('netstat -ano ^| findstr ":5173" ^| findstr "LISTENING"') do taskkill /PID %%P /F >nul 2>&1
echo Stopped.
timeout /t 2 >nul
