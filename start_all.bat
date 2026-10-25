@echo off
title Smart Video Compression System Launcher
echo ========================================================
echo   Starting Smart Video Compression System
echo ========================================================
echo Starting Backend in a new window...
start "Backend (FastAPI)" cmd /k "cd /d %~dp0backend && .\venv\Scripts\uvicorn.exe app.main:app --reload --port 8000"

timeout /t 2 /nobreak >nul

echo Starting Frontend in a new window...
start "Frontend (Vite)" cmd /k "cd /d %~dp0frontend && npm run dev"

echo ========================================================
echo   Application launched!
echo   Frontend: http://localhost:5173
echo   Backend:  http://localhost:8000
echo   API Docs: http://localhost:8000/docs
echo ========================================================


