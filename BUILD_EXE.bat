@echo off
setlocal EnableExtensions
title CLIPFORGE AI - Build Windows installer
cd /d "%~dp0"
set "ROOT=%~dp0"
if "%ROOT:~-1%"=="\" set "ROOT=%ROOT:~0,-1%"
set "BACKEND=%ROOT%\backend"
set "APP=%ROOT%\app"
set "VPY=%BACKEND%\.venv\Scripts\python.exe"
set "TRIPLE=x86_64-pc-windows-msvc"

echo ==== CLIPFORGE: build Windows installer ====
echo.

where cargo >nul 2>&1
if errorlevel 1 (
  echo [ERROR] Rust is not installed.
  echo   1. Install Rust from https://rustup.rs  (choose the default, 64-bit MSVC^)
  echo   2. Install "Visual Studio Build Tools" with the "Desktop development with C++" workload:
  echo      https://visualstudio.microsoft.com/visual-cpp-build-tools/
  echo   3. Close this window, open a NEW one, and run BUILD_EXE.bat again.
  pause
  exit /b 1
)
where npm >nul 2>&1
if errorlevel 1 (
  echo [ERROR] Node.js not found. Install from nodejs.org
  pause
  exit /b 1
)

if not exist "%VPY%" (
  echo [ERROR] Backend environment missing. Run START_APP.bat once first, then close it and run this again.
  pause
  exit /b 1
)

echo [1/4] Installing PyInstaller...
"%VPY%" -m pip install --upgrade pyinstaller
if errorlevel 1 goto :fail

echo [2/4] Bundling the Python backend into one exe - this takes a few minutes...
pushd "%BACKEND%"
"%VPY%" -m PyInstaller --noconfirm --clean --onefile --name clipforge-backend ^
  --collect-all faster_whisper --collect-all ctranslate2 --collect-all onnxruntime ^
  --collect-all av --collect-all tokenizers --collect-all uvicorn --collect-all yt_dlp ^
  --hidden-import clipforge.app --collect-submodules clipforge --collect-data clipforge ^
  pyi_entry.py
if errorlevel 1 (
  popd
  goto :fail
)
popd
if not exist "%APP%\src-tauri\binaries" mkdir "%APP%\src-tauri\binaries"
copy /y "%BACKEND%\dist\clipforge-backend.exe" "%APP%\src-tauri\binaries\clipforge-backend-%TRIPLE%.exe" >nul
if errorlevel 1 goto :fail

echo [3/4] Installing frontend packages...
pushd "%APP%"
call npm install
if errorlevel 1 (
  popd
  goto :fail
)

echo [4/4] Building the installer - first Rust build takes 5-15 minutes...
call npm run tauri build
if errorlevel 1 (
  popd
  goto :fail
)
popd

echo.
echo ==== DONE ====
echo Installer folder: %APP%\src-tauri\target\release\bundle\nsis
start "" "%APP%\src-tauri\target\release\bundle\nsis"
echo Also the plain app: %APP%\src-tauri\target\release\clipforge.exe
echo NOTE: FFmpeg must be installed on the PC for video features: winget install Gyan.FFmpeg
pause
exit /b 0

:fail
echo.
echo [ERROR] Build failed. Scroll up to see the first error and send it to me.
pause
exit /b 1
