@echo off
rem Lakshmi Resort: quarterly restore test (see the Deployment Guide)
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\restore-test.ps1" %*
echo.
pause
