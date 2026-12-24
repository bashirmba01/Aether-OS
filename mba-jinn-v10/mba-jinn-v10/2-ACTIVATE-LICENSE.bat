@echo off
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
title MBA JINN v10 - License Activator

cd /d "%~dp0"

if not exist "venv\Scripts\activate.bat" (
    echo [ERROR] Virtual environment nahi mila! Pehle setup_windows.bat chalayein.
    pause
    exit /b 1
)

call venv\Scripts\activate.bat
echo.
echo ========================================================
echo       MINTING & INSTALLING 1-YEAR PRO LICENSE
echo ========================================================
echo.
python mint-test-license.py
echo.
pause
