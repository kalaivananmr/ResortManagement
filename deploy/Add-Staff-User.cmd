@echo off
rem Lakshmi Resort: add a staff member (see the Deployment Guide)
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\add-staff-user.ps1" %*
echo.
pause
