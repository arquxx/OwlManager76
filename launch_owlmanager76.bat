@echo off
setlocal enabledelayedexpansion
cd /d "%~dp0"
title OwlManager76 Launcher

REM If packaged standalone EXE is present, run it directly
if exist "%~dp0OwlManager76.exe" (
    start "" "%~dp0OwlManager76.exe" %*
    exit /b 0
)

REM Prefer existing local .venv
if exist "%~dp0.venv\Scripts\pythonw.exe" (
    start "" "%~dp0.venv\Scripts\pythonw.exe" "%~dp0main.py" %*
    exit /b 0
)
if exist "%~dp0.venv\Scripts\python.exe" (
    "%~dp0.venv\Scripts\python.exe" "%~dp0main.py" %*
    if errorlevel 1 pause
    exit /b %errorlevel%
)

REM Locate Python 3.10+ on PATH
set "PY_CMD="
where py >nul 2>&1 && set "PY_CMD=py -3"
if not defined PY_CMD where python >nul 2>&1 && set "PY_CMD=python"
if not defined PY_CMD (
    echo [OwlManager76] Python 3 was not found on this PC.
    echo Download the Windows Standalone build from https://f76.online/
    echo or install Python 3.11+ from https://www.python.org/downloads/
    pause
    exit /b 1
)

echo [OwlManager76] First-time setup: creating local environment (.venv)...
%PY_CMD% -m venv "%~dp0.venv"
if errorlevel 1 (
    echo [OwlManager76] Failed to create .venv.
    pause
    exit /b 1
)

echo [OwlManager76] Installing PyQt6 and Pillow...
"%~dp0.venv\Scripts\python.exe" -m pip install --upgrade pip >nul 2>&1
"%~dp0.venv\Scripts\python.exe" -m pip install -r "%~dp0requirements.txt"
if errorlevel 1 (
    echo [OwlManager76] Dependency installation failed. Check internet connection.
    pause
    exit /b 1
)

echo [OwlManager76] Launching...
start "" "%~dp0.venv\Scripts\pythonw.exe" "%~dp0main.py" %*
exit /b 0
