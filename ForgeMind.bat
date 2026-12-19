@echo off
cd /d "%~dp0"
if exist ".venv\Scripts\pythonw.exe" (
    start "" ".venv\Scripts\pythonw.exe" "desktop_app.py"
) else if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" "desktop_app.py"
) else (
    echo Virtual environment not found. Create .venv and run: pip install -r requirements.txt
    pause
)
