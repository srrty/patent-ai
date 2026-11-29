@echo off
title PatentAI - Launcher
cd /d "%~dp0"

echo ========================================================
echo       PatentAI - AI Patent Novelty Analysis
echo                  One-Click Launcher
echo ========================================================
echo.

echo [1/3] Backend Server (FastAPI) Starting...
start "PatentAI - Backend (FastAPI)" cmd /k ""%~dp0start_backend.bat""

ping 127.0.0.1 -n 4 > nul

echo [2/3] Frontend Server (Next.js) Starting...
start "PatentAI - Frontend (Next.js)" cmd /k ""%~dp0start_frontend.bat""

echo [3/3] Opening Browser (http://localhost:3000)...
ping 127.0.0.1 -n 5 > nul
start http://localhost:3000

echo.
echo ========================================================
echo   Backend and Frontend are running in separate windows.
echo   To stop the application, simply close the terminal windows.
echo ========================================================
echo.
pause
