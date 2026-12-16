# One command to run the whole stack locally on Windows (PowerShell).
# On macOS and Linux use `make dev` instead; both do the same. See README.md, "Run everything".
#
# Usage, from the repository root:  .\scripts\dev.ps1
# Optional: -ApiPort 8000   -Pnpm pnpm

param(
    [int]$ApiPort = 8000,
    [string]$Pnpm = "pnpm"
)

$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)

if (-not (Test-Path "backend/.env")) {
    throw "backend/.env is missing. Run: cd backend; uv run python -m app.cli setup"
}

docker compose up -d --wait postgres mailpit
if ($LASTEXITCODE -ne 0) { throw "Docker could not start PostgreSQL and Mailpit. Is Docker Desktop running?" }

if (-not (Test-Path "dashboard-app/node_modules")) {
    & $Pnpm --dir dashboard-app install --frozen-lockfile
    if ($LASTEXITCODE -ne 0) { throw "pnpm install failed" }
}

$ApiUrl = "http://localhost:$ApiPort"
$env:VITE_API_URL = $ApiUrl
$backend = Start-Process uv -ArgumentList "run", "uvicorn", "app.main:app", "--reload", "--port", "$ApiPort" `
    -WorkingDirectory "backend" -NoNewWindow -PassThru
$dashboard = Start-Process $Pnpm -ArgumentList "dev" `
    -WorkingDirectory "dashboard-app" -NoNewWindow -PassThru

Write-Host "API: $ApiUrl   Dashboard: http://localhost:5173   Mailpit: http://localhost:8025   (Ctrl+C stops both)"
try {
    Wait-Process -Id $backend.Id, $dashboard.Id -Any
}
finally {
    foreach ($process in $backend, $dashboard) {
        if ($process -and -not $process.HasExited) { taskkill /PID $process.Id /T /F | Out-Null }
    }
}
