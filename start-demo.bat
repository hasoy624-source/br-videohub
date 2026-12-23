@echo off
rem Demo mode: a built-in fake ComfyUI, never touches the GPU. ASCII only.
cd /d "%~dp0"
set PYTHONUTF8=1
set "PY=.venv\Scripts\python.exe"
set "PYTHONPATH=%CD%\backend"
"%PY%" -m h3wb --host 127.0.0.1 --port 8788 --demo %*
if errorlevel 1 pause
