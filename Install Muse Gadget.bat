@echo off
rem Double-click installer. Runs the PowerShell installer with a policy
rem bypass for THIS process only (nothing is changed system-wide).
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\install.ps1"
