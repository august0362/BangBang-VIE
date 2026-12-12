@echo off
setlocal DisableDelayedExpansion
cd /d "%~dp0"
title BangBang VIE - Online Game Server
if not exist "%~dp0runtime\python\python.exe" (
  echo Thieu runtime Python.
  pause
  exit /b 1
)
"%~dp0runtime\python\python.exe" -I -B -X utf8 "%~dp0server\portable_launcher.py" --game-only %*
set "BB_EXIT=%ERRORLEVEL%"
if not "%BB_EXIT%"=="0" (
  echo.
  echo Khong khoi dong duoc Game Server Online. Xem thong bao phia tren.
  if not "%BB_NO_PAUSE%"=="1" pause
)
exit /b %BB_EXIT%
