@echo off
title MIRA Mobile PWA - Anywhere Camera & Voice Bridge
cd /d "%~dp0"
if exist "venv\Scripts\python.exe" (
    "venv\Scripts\python.exe" "%~dp0start_remote_phone.py"
) else (
    python "%~dp0start_remote_phone.py"
)
pause
