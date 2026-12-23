@echo off
rem Lakshmi Resort: make a backup now (see the Deployment Guide)
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\backup.ps1" %*
echo.
pause
