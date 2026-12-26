@echo off
chcp 65001 >nul
cd /d "%~dp0"
python -B -X utf8 tools\deploy.py %*
set "result=%errorlevel%"
if not defined BB_NO_PAUSE pause
exit /b %result%
