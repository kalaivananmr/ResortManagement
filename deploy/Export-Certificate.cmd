@echo off
rem Lakshmi Resort: save the office certificate (see the Deployment Guide)
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\export-certificate.ps1" %*
echo.
pause
