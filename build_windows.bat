@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 (
  echo Python 3.10+ is required to build the Windows application.
  echo Install Python from python.org, then enable Add python.exe to PATH.
  pause
  exit /b 1
)
echo Installing the Windows application builder...
py -3 -m pip install --upgrade "pyinstaller>=6,<7"
if errorlevel 1 goto :fail
echo Building the standalone application...
py -3 -m PyInstaller --noconfirm --clean --onefile --windowed ^
  --add-data "install_engine.ps1;." ^
  --add-data "start_engine.ps1;." ^
  --add-data "auto_select_engine.ps1;." ^
  --add-data "stop_engine.ps1;." ^
  --name RknSosat ^
  main.py
if errorlevel 1 goto :fail
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0rename_output.ps1"
if errorlevel 1 goto :fail
echo.
echo Build complete. See the dist folder for the application.
pause
exit /b 0
:fail
echo Build failed. Review the messages above.
pause
exit /b 1
