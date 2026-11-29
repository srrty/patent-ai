@echo off
title PatentAI - Backend Server (FastAPI)
cd /d "%~dp0"

echo ========================================================
echo   [PatentAI] Backend Server (FastAPI) Starting
echo ========================================================

if exist "venv\Scripts\activate.bat" goto ACTIVATE_VENV

echo [1/3] Creating Python venv...
python -m venv venv
if errorlevel 1 (
    echo [ERROR] Python venv creation failed!
    pause
    exit /b 1
)

:ACTIVATE_VENV
call .\venv\Scripts\activate.bat

echo [2/3] Checking dependencies...
pip install -r backend\requirements.txt

echo [3/3] Running FastAPI server at http://localhost:8000
echo Swagger API docs: http://localhost:8000/docs
echo --------------------------------------------------------
cd /d "%~dp0backend"
uvicorn main:app --reload --port 8000
pause
