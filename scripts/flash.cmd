@echo off
rem Runs flash.ps1 without changing the system execution policy (bypass applies to this call only).
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0flash.ps1" %*
exit /b %ERRORLEVEL%
