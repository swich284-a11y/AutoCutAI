@echo off
cd /d "%~dp0"
if exist "AutoCutAI.exe" (
    start "" "AutoCutAI.exe"
    exit /b
)
".venv\Scripts\python.exe" "app\main.py"
if errorlevel 1 pause
