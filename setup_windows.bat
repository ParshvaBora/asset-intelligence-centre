@echo off
cd /d "%~dp0"
py -3 -m venv .venv && .venv\Scripts\pip install -r requirements.txt && echo Setup complete. Run start_windows.bat
pause
