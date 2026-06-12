# Tryn — one-command setup (Windows PowerShell).
# Creates a Python venv, installs the backend, and installs the web UI deps.
# Usage:  ./setup.ps1
$ErrorActionPreference = "Stop"

Write-Host "==> Tryn setup starting..." -ForegroundColor Cyan

# 1. Python virtual environment
if (-not (Test-Path ".venv")) {
    Write-Host "==> Creating Python virtual environment (.venv)" -ForegroundColor Cyan
    python -m venv .venv
}
$py = ".\.venv\Scripts\python.exe"

# 2. Backend (server extra = FastAPI + MCP; llm = bring-your-own-model)
Write-Host "==> Installing backend (this may take a few minutes)" -ForegroundColor Cyan
& $py -m pip install --upgrade pip --quiet
& $py -m pip install -e ".[server,llm]" --quiet

# 3. Web UI
if (Get-Command npm -ErrorAction SilentlyContinue) {
    Write-Host "==> Installing web UI dependencies" -ForegroundColor Cyan
    Push-Location web
    npm install --silent
    Pop-Location
} else {
    Write-Host "!! npm not found — skipping web UI. Install Node.js to use the dashboard." -ForegroundColor Yellow
}

# 4. .env from example
if (-not (Test-Path ".env") -and (Test-Path ".env.example")) {
    Copy-Item ".env.example" ".env"
    Write-Host "==> Created .env (edit it to set your LLM provider / webhook)" -ForegroundColor Cyan
}

Write-Host ""
Write-Host "==> Setup complete!  Next: ./start.ps1" -ForegroundColor Green
