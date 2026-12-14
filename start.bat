@echo off
setlocal
cd /d "%~dp0"
if exist "Anima Studio.exe" (
  start "" "Anima Studio.exe"
  exit /b
)
where py >nul 2>&1
if errorlevel 1 (
  python launcher.py
) else (
  py -3 launcher.py
)
if errorlevel 1 pause
