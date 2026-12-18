@echo off
cd /d "%~dp0"
echo Running the acceptance tests against E:\ . This takes a few minutes.
python bench\acceptance.py E:\
pause
