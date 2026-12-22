@echo off
title Lumas AI Setup
cd /d "%~dp0"

where python >nul 2>nul
if errorlevel 1 (
    if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" (
        set "PYEXE=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
    ) else (
        echo Python 3.12 was not found. Please install Python 3.12 first.
        exit /b 1
    )
) else (
    set "PYEXE=python"
)

echo Creating virtual environment...
"%PYEXE%" -m venv .venv
if errorlevel 1 exit /b 1

echo Installing Lumas dependencies...
".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 exit /b 1

echo.
echo Lumas setup complete! Double-click start_lumas.bat to launch.
exit /b 0
