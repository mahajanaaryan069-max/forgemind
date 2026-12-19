@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo Virtual environment not found. Create .venv and run: pip install -r requirements.txt
    pause
    exit /b 1
)
start "" "http://127.0.0.1:8000/"
".venv\Scripts\python.exe" -m uvicorn app:app --reload --host 127.0.0.1 --port 8000
