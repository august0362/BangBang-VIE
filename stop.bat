@echo off
setlocal DisableDelayedExpansion
cd /d "%~dp0"
title BangBang VIE - Stop Online Server
"%~dp0runtime\python\python.exe" -I -B -X utf8 "%~dp0server\portable_launcher.py" --stop --all %*
exit /b %ERRORLEVEL%
