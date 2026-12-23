@echo off
rem Lakshmi Resort: schedule the daily backup (see the Deployment Guide)
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\register-backup-task.ps1" %*
echo.
pause
