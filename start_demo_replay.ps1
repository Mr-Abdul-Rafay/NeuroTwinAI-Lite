# start_demo_replay.ps1
# NeuroTwinAI-Lite Demo Backup Session Launcher (Replay / Synthetic Stream)

$ErrorActionPreference = "Stop"

Write-Host "============================================================" -ForegroundColor Cyan
Write-Host " NeuroTwinAI-Lite — DEMO BACKUP SESSION (REPLAY STREAM)" -ForegroundColor Cyan
Write-Host "============================================================" -ForegroundColor Cyan

$root = $PSScriptRoot

# 1. Start Backend on 127.0.0.1:8000
Write-Host "Starting FastAPI Backend (127.0.0.1:8000)..." -ForegroundColor Cyan
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$root\backend'; ..\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000"

# 2. Start Frontend
Write-Host "Starting Vite Frontend (npm run dev)..." -ForegroundColor Cyan
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$root\frontend'; npm run dev"

# 3. Wait 3 seconds for backend to boot, then start replay_eeg.py for PAT-004 in loop mode
Write-Host "Waiting 3 seconds for services to initialize..." -ForegroundColor Gray
Start-Sleep -Seconds 3

Write-Host "Launching EEG Replay stream in loop mode for PAT-004..." -ForegroundColor Cyan
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$root'; .venv\Scripts\python.exe tools\replay_eeg.py --patient PAT-004 --loop"

Write-Host "`n============================================================" -ForegroundColor Green
Write-Host " Demo Backup Session Started!" -ForegroundColor Green
Write-Host " - Frontend UI             : http://localhost:5173" -ForegroundColor White
Write-Host " - Backend API             : http://127.0.0.1:8000" -ForegroundColor White
Write-Host " - Active Stream           : REPLAY / SYNTHETIC (loop mode for PAT-004)" -ForegroundColor White
Write-Host "============================================================" -ForegroundColor Green

