@echo off
rem H3 Workbench launcher. Keep this file ASCII only (cmd mis-parses UTF-8 text).
setlocal
cd /d "%~dp0"
set PYTHONUTF8=1
set "PY=.venv\Scripts\python.exe"
set "PYTHONPATH=%CD%\backend"
if not exist "%PY%" (
  echo [H3 Workbench] The Python environment is missing. Run the installer first:
  echo   powershell -ExecutionPolicy Bypass -File install.ps1
  pause
  exit /b 1
)
if not exist "web\dist\index.html" (
  echo [H3 Workbench] Building the web page for the first time...
  pushd web
  call npm ci --no-audit --no-fund
  call npm run build
  popd
)
title H3 Workbench
"%PY%" -m h3wb --host 127.0.0.1 --port 8787 %*
if errorlevel 1 pause
endlocal
