# Run Chimera on this Windows computer with Docker Desktop: no GitHub, no cloud.
#
#   .\scripts\start.ps1                 start (first run builds the image, a few minutes)
#   .\scripts\start.ps1 -WithMemory     start, plus the optional Hindsight memory server
#   .\scripts\start.ps1 stop            stop everything (data is kept)
#   .\scripts\start.ps1 status          show what is running
#   .\scripts\start.ps1 logs            follow the logs (Ctrl+C to leave)
#   .\scripts\start.ps1 token           print the dashboard sign-in token
#   .\scripts\start.ps1 update          rebuild after you change files, then restart
#
# If Windows refuses to run scripts, run this once in the same window first:
#   Set-ExecutionPolicy -Scope Process Bypass
param(
    [ValidateSet('start', 'up', 'stop', 'down', 'status', 'ps', 'logs', 'token', 'update')]
    [string]$Command = 'start',
    [switch]$WithMemory
)
$ErrorActionPreference = 'Stop'
Set-Location (Split-Path -Parent $PSScriptRoot)
$Url = 'http://localhost:8000/ui/'

function Say($msg) { Write-Host $msg -ForegroundColor Cyan }
function Fail($msg) { Write-Host "Error: $msg" -ForegroundColor Red; exit 1 }

if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    Fail 'Docker is not installed. Get Docker Desktop from https://www.docker.com/products/docker-desktop/ and run this again.'
}
docker info *> $null
if ($LASTEXITCODE -ne 0) { Fail 'Docker Desktop is not running. Start it, wait until it says it is running, then run this again.' }
docker compose version *> $null
if ($LASTEXITCODE -ne 0) { Fail 'The docker compose plugin is missing. Update Docker Desktop.' }

function New-Secret {
    $bytes = New-Object byte[] 24
    [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    -join ($bytes | ForEach-Object { $_.ToString('x2') })
}

function Get-EnvValue($key) {
    if (-not (Test-Path .env)) { return '' }
    $line = Get-Content .env | Where-Object { $_ -match "^$key=" } | Select-Object -First 1
    if ($line) { return $line.Substring($key.Length + 1) } else { return '' }
}

function Set-EnvValue($key, $value) {
    $lines = @(Get-Content .env)
    $found = $false
    $lines = $lines | ForEach-Object {
        if ($_ -match "^$key=") { $found = $true; "$key=$value" } else { $_ }
    }
    if (-not $found) { $lines += "$key=$value" }
    # UTF-8 without a byte-order mark, which docker compose reads cleanly.
    [System.IO.File]::WriteAllLines((Join-Path (Get-Location) '.env'), [string[]]$lines)
}

function Initialize-Env {
    if (-not (Test-Path .env)) {
        Copy-Item .env.example .env
        Set-EnvValue 'POSTGRES_PASSWORD' (New-Secret)
        Say 'Created .env (your settings file). Add your Anthropic API key to it: CHIMERA_ANTHROPIC_API_KEY=...'
    }
    if (-not (Get-EnvValue 'CHIMERA_API_TOKEN')) {
        Set-EnvValue 'CHIMERA_API_TOKEN' (New-Secret)
        Say 'Generated a dashboard sign-in token.'
    }
}

function Wait-Healthy {
    Write-Host -NoNewline 'Waiting for Chimera to come up'
    for ($i = 0; $i -lt 90; $i++) {
        try {
            Invoke-WebRequest -UseBasicParsing -TimeoutSec 2 http://localhost:8000/health | Out-Null
            Write-Host ''; return
        } catch { Write-Host -NoNewline '.'; Start-Sleep -Seconds 2 }
    }
    Write-Host ''
    Fail "Chimera did not answer within 3 minutes. Run '.\scripts\start.ps1 logs' to see why."
}

function Start-Chimera {
    Initialize-Env
    if ($WithMemory) {
        Set-EnvValue 'COMPOSE_PROFILES' 'memory'
        Set-EnvValue 'CHIMERA_HINDSIGHT_ENABLED' 'true'
        if (-not (Get-EnvValue 'HINDSIGHT_API_LLM_API_KEY')) {
            Say 'Note: Hindsight needs HINDSIGHT_API_LLM_API_KEY in .env to extract memories.'
        }
    }
    Say 'Starting Chimera (the first run builds the image and takes a few minutes)...'
    docker compose up -d --build
    if ($LASTEXITCODE -ne 0) { Fail 'docker compose could not start the stack; see the messages above.' }
    Wait-Healthy
    Say 'Chimera is running.'
    Write-Host "  Dashboard: $Url"
    Write-Host "  Sign-in token: $(Get-EnvValue 'CHIMERA_API_TOKEN')"
    Write-Host '  Stop it with: .\scripts\start.ps1 stop'
    Start-Process $Url
}

switch ($Command) {
    { $_ -in 'start', 'up' } { Start-Chimera }
    { $_ -in 'stop', 'down' } { docker compose down; Say 'Stopped. Your data is kept in Docker volumes.' }
    { $_ -in 'status', 'ps' } { docker compose ps }
    'logs' { docker compose logs -f --tail 100 }
    'token' { Initialize-Env; Get-EnvValue 'CHIMERA_API_TOKEN' }
    'update' { Initialize-Env; docker compose up -d --build; Wait-Healthy; Say "Updated: $Url" }
}
