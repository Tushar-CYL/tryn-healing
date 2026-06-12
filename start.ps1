# Tryn — start the backend API and (if available) the web UI.
# Usage:  ./start.ps1
$ErrorActionPreference = "Stop"
$py = ".\.venv\Scripts\python.exe"

if (-not (Test-Path $py)) {
    Write-Host "!! .venv not found. Run ./setup.ps1 first." -ForegroundColor Red
    exit 1
}

# Load .env into the process (simple KEY=VALUE parser).
if (Test-Path ".env") {
    Get-Content ".env" | ForEach-Object {
        if ($_ -match '^\s*([^#=]+)=(.*)$') {
            [Environment]::SetEnvironmentVariable($matches[1].Trim(), $matches[2].Trim())
        }
    }
}

Write-Host "==> Starting Tryn API on http://localhost:8000" -ForegroundColor Cyan
$api = Start-Process -PassThru -NoNewWindow $py `
    -ArgumentList "-m","uvicorn","healer.api:create_app","--factory","--port","8000"

if (Get-Command npm -ErrorAction SilentlyContinue) {
    Write-Host "==> Starting web dashboard on http://localhost:5173" -ForegroundColor Cyan
    Push-Location web
    try {
        npm run dev
    } finally {
        Pop-Location
        if ($api -and -not $api.HasExited) { Stop-Process -Id $api.Id -Force }
    }
} else {
    Write-Host "==> API running. Open http://localhost:8000/health to verify." -ForegroundColor Green
    Wait-Process -Id $api.Id
}
