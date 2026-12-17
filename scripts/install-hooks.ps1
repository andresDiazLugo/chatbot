$ErrorActionPreference = "Stop"

$repoRoot = Split-Path $PSScriptRoot -Parent
Set-Location $repoRoot

git config core.hooksPath .githooks
Write-Host "Git hooks enabled: .githooks"
