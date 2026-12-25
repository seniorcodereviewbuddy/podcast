@echo off
setlocal
cd /d "%~dp0" || exit /b 1
if not exist ".venv\Scripts\python.exe" (
    echo .venv\Scripts\python.exe was not found. Run "uv sync --locked" in the repo folder first. 1>&2
    exit /b 1
)
".venv\Scripts\python.exe" prepare_for_phone.py %*
exit /b %errorlevel%
