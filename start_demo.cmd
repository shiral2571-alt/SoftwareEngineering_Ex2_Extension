@echo off
rem Double-click to start the demo (runs start_demo.ps1 next to this file).
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0start_demo.ps1" %*
pause
