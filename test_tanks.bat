@echo off
setlocal
cd /d "%~dp0"
set "view=--open"
if defined BB_NO_PAUSE set "view="
"%~dp0runtime\python\python.exe" -I -B -X utf8 "%~dp0tools\test_tank_basics.py" %view% %*
set "result=%errorlevel%"
if not "%result%"=="0" if not defined BB_NO_PAUSE pause
exit /b %result%
