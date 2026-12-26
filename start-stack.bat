@echo off
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\local-stack.ps1" start
exit /b %ERRORLEVEL%
