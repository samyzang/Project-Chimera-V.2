@echo off
rem Double-click to start Chimera with Docker Desktop.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0start.ps1" %*
pause
