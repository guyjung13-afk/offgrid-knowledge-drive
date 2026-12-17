@echo off
title Off-Grid Knowledge Drive
cd /d "%~dp0"
if not exist "bin\python\pythonw.exe" goto missing
echo.
echo   Starting. Your browser will open in a moment.
echo   The Library and Maps work first. The assistant needs a few minutes to load.
echo.
echo   When you are done, double-click STOP before you unplug the drive.
start "" "bin\python\pythonw.exe" -B "bin\app\server.py"
ping -n 8 127.0.0.1 >nul
exit /b 0
:missing
echo   Some files are missing from this drive. Please open READ_ME_FIRST.txt.
pause
exit /b 1
