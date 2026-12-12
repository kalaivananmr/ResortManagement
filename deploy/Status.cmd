@echo off
rem Lakshmi Resort: is everything running? (see the Deployment Guide)
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\status.ps1" %*
echo.
pause
