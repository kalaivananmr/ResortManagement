@echo off
rem Lakshmi Resort: restore from a backup (see the Deployment Guide)
net session >nul 2>&1
if errorlevel 1 (
  echo.
  echo   Please right-click Restore.cmd and choose "Run as administrator".
  echo.
  pause
  exit /b 1
)
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\restore.ps1" %*
echo.
pause
