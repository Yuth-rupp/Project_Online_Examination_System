# One-click Windows PowerShell launcher for ExamSystem (Backend + Frontend)
$ErrorActionPreference = "Stop"

if (-not (Test-Path ".venv")) {
    Write-Host "[1/4] Creating Python virtual environment..." -ForegroundColor Cyan
    python -m venv .venv
}

Write-Host "[2/4] Activating virtual environment & installing dependencies..." -ForegroundColor Cyan
& ".\.venv\Scripts\python.exe" -m pip install --upgrade pip -q
& ".\.venv\Scripts\pip.exe" install -r requirements.txt

if (-not (Test-Path ".env")) {
    Write-Host "[3/4] Creating .env from .env.example..." -ForegroundColor Cyan
    Copy-Item .env.example .env
}

Write-Host "[4/4] Starting ExamSystem at http://127.0.0.1:8000 ..." -ForegroundColor Green
& ".\.venv\Scripts\python.exe" run.py
