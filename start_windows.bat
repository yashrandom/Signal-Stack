@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  py -3 -m venv .venv
  if errorlevel 1 exit /b 1
)
.venv\Scripts\python.exe -m pip install -r requirements.txt
if errorlevel 1 exit /b 1
if not exist .env copy .env.example .env >nul
echo Open http://127.0.0.1:8000 after the server starts.
.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
