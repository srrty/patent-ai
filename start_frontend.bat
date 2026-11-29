@echo off
title PatentAI - Frontend Server (Next.js)
cd /d "%~dp0frontend"

echo ========================================================
echo   [PatentAI] Frontend Server (Next.js) Starting
echo ========================================================

if exist "node_modules\.bin\next.cmd" goto RUN_DEV

echo [1/2] Installing npm packages. This takes about 1-2 minutes on first run...
call npm.cmd install
if errorlevel 1 (
    echo [ERROR] npm install failed!
    pause
    exit /b 1
)

:RUN_DEV
echo [2/2] Running Next.js server at http://localhost:3000
echo --------------------------------------------------------
call npm.cmd run dev
pause
