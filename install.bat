@echo off
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1"
if errorlevel 1 (echo. & echo [X] Install failed. Send the messages above to Claude. & pause & exit /b 1)
timeout /t 3 >nul
