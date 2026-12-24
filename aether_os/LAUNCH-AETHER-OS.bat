@echo off
setlocal
cd /d "%~dp0"
set "ELECTRON_EXE=%~dp0node_modules\electron\dist\electron.exe"
if not exist "%ELECTRON_EXE%" (
  echo Local Electron is missing. Run npm.cmd install in this folder, then launch again.
  pause
  exit /b 1
)
set "ELECTRON_RUN_AS_NODE="
start "" /B "%ELECTRON_EXE%" "%~dp0."
endlocal
