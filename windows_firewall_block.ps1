# Run once in an elevated PowerShell. Blocks ALL outbound traffic for the Python interpreter
# used by the private app (loopback 127.0.0.1 is not affected by Windows Firewall rules).
# The public research process must then be run with a *different* interpreter copy (see docs/SECURITY.md).
param([string]$Python = (Resolve-Path ".venv\Scripts\python.exe"))
New-NetFirewallRule -DisplayName "AIC private app - block outbound" -Direction Outbound -Program $Python -Action Block -Profile Any
Write-Host "Outbound blocked for $Python. Verify with: python launch\verify_privacy.py"
