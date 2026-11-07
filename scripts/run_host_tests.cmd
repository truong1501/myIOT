@echo off
rem Runs run_host_tests.ps1 without changing the system execution policy (bypass applies to this call only).
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0run_host_tests.ps1" %*
exit /b %ERRORLEVEL%
