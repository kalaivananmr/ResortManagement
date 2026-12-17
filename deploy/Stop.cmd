@echo off
rem Lakshmi Resort: stop the system (data is kept) (see the Deployment Guide)
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\stop.ps1" %*
echo.
pause
