@echo off
cd /d "%~dp0"
where python >nul 2>&1
if errorlevel 1 (
  echo Python was not found in PATH.
  exit /b 1
)
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 > uvicorn.out.log 2> uvicorn.err.log
