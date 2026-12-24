@echo off
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
title MBA JINN v10 - AI Assistant

cd /d "%~dp0mba-jinn-v10\mba-jinn-v10"

if not exist "venv\Scripts\activate.bat" (
    echo [ERROR] Virtual environment nahi mila! Pehle SETUP-INSTALL.bat chalayein.
    pause
    exit /b 1
)

call venv\Scripts\activate.bat
echo.
echo ========================================================
echo          STARTING MBA JINN v10 (AI ASSISTANT)
echo ========================================================
echo * Brain switch karne ke liye: 'SWITCH-AI-BRAIN.bat' chalayein
echo * Offline Ollama ke liye:     'INSTALL-OLLAMA-LOCAL.bat' chalayein
echo.
python main.py --text
echo.
pause
