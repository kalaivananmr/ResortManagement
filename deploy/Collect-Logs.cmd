@echo off
rem Lakshmi Resort: collect messages for support (see the Deployment Guide)
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\collect-logs.ps1" %*
echo.
pause
