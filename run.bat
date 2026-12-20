@echo off
chcp 65001 >nul
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 (
  echo Python 3.10+ is required to run the source prototype.
  echo Install Python from python.org, then enable Add python.exe to PATH.
  pause
  exit /b 1
)
py -3 main.py
if errorlevel 1 pause
