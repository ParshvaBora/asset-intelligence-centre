@echo off
REM Private app on http://127.0.0.1 only. Run windows_firewall_block.ps1 once (as admin) for OS-level egress blocking.
cd /d "%~dp0"
if exist .venv\Scripts\python.exe (set PY=.venv\Scripts\python.exe) else (set PY=py -3)
%PY% -B launch\run.py %*
pause
