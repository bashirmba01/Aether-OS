@echo off
rem MBA JINN — one-click Windows setup. (c) 2026 Bashir — MIT License.
setlocal

echo === MBA JINN setup ===
echo.

rem --- 1. Python check ---
python --version >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python not found.
    echo Please install Python 3.10+ from https://www.python.org/downloads/
    echo IMPORTANT: tick "Add python.exe to PATH" during install, then re-run this file.
    pause
    exit /b 1
)
for /f "tokens=2" %%v in ('python --version 2^>^&1') do echo Found Python %%v

rem --- 2. Virtual environment ---
if not exist venv (
    echo Creating virtual environment...
    python -m venv venv
    if errorlevel 1 (
        echo [ERROR] Could not create venv.
        pause
        exit /b 1
    )
)
call venv\Scripts\activate.bat

rem --- 3. Dependencies ---
echo Upgrading pip...
python -m pip install --upgrade pip
echo Installing MBA JINN dependencies...
pip install -r requirements.txt
if errorlevel 1 (
    echo [ERROR] pip install failed.
    pause
    exit /b 1
)

echo.
echo === Setup complete! ===
echo.
echo Next steps:
echo   1. Install Ollama (the free local AI): https://ollama.com/download/windows
echo      Then pull the model (one time, ~4 GB):
echo        ollama pull qwen2.5:7b
echo      Weak PC? Use a smaller model instead and set it in config.yaml:
echo        ollama pull qwen2.5:1.5b
echo.
echo   2. OPTIONAL - voice mode (mic + speaker):
echo        pip install -r requirements-audio.txt
echo.
echo   3. Run MBA JINN:
echo        venv\Scripts\activate
echo        python main.py --text
echo      (or: python main.py --voice  for hands-free mode)
echo.
pause
