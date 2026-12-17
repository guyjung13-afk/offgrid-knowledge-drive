@echo off
title Off-Grid Knowledge Drive
cd /d "%~dp0"
echo.
"bin\python\python.exe" -B "bin\app\stop.py"
ping -n 6 127.0.0.1 >nul
