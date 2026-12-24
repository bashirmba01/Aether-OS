@echo off
chcp 65001 >nul
title MBA JINN v10 - Install Ollama (Offline AI Brain)

echo ========================================================
echo          OLLAMA (LOCAL OFFLINE AI BRAIN) SETUP
echo ========================================================
echo.

ollama --version >nul 2>&1
if not errorlevel 1 (
    echo [OK] Ollama already installed hai!
    echo.
    echo Fast Model download karne ke liye yeh command chalayein:
    echo   ollama pull qwen2.5:1.5b
    echo.
    echo Ya Smart Model ke liye:
    echo   ollama pull qwen2.5:7b
    echo.
    pause
    exit /b 0
)

echo [1/3] Ollama aapke PC par install nahi hai.
echo [2/3] Official download page khol rahe hain...
start https://ollama.com/download/windows

echo.
echo ========================================================
echo                  INSTALLATION STEPS:
echo ========================================================
echo 1. Browser se "OllamaSetup.exe" download kar ke install karein.
echo 2. Install hone ke baad, command prompt khol kar yeh likhein:
echo.
echo       ollama pull qwen2.5:1.5b
echo.
echo    (Yeh sirf 1 GB ka model hai jo bohot fast chalta hai)
echo.
echo 3. Phir "1-START-AGENT.bat" chalayein — Agent offline chal parega!
echo ========================================================
echo.
pause
