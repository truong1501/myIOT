@echo off
rem Talk to Jarvis. Closes after "ket thuc phien" or 2 minutes of silence.
title Jarvis
chcp 65001 >nul
set PYTHONUTF8=1
"%USERPROFILE%\.venvs\ai_api\Scripts\python.exe" "%USERPROFILE%\OneDrive\myIOT\RaspberryPi\AI_API\tests\pc_client.py" --idle 120
if errorlevel 1 pause
