@echo off
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
title MBA JINN v10 - Switch AI Brain

cd /d "%~dp0mba-jinn-v10\mba-jinn-v10"

if not exist "venv\Scripts\activate.bat" (
    echo [ERROR] Virtual environment nahi mila! Pehle SETUP-INSTALL.bat chalayein.
    pause
    exit /b 1
)

call venv\Scripts\activate.bat
python switch_brain.py
echo.
pause
