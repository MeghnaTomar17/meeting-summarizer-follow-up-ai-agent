# MannerAI — run a backend service or background process locally in venv
#
# Usage: .\scripts\run-service.ps1 <target>
#
#   HTTP services (uvicorn, auto-reload):
#     gateway | meeting | ai | search | worker
#   Background processes (each needs its own terminal):
#     celery      Celery consumer that executes AI/indexing/cleanup jobs
#     dispatcher  Meeting Service outbox dispatcher (publishes queued jobs)
#
# A meeting stays "Pending / AI Queued" unless BOTH celery and dispatcher run.
# 'worker' is only the Worker HTTP health API; it never consumes jobs.

param(
    [Parameter(Mandatory = $true, Position = 0)]
    [ValidateSet("gateway", "meeting", "ai", "search", "worker", "celery", "dispatcher")]
    [string]$Service
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

$venvPython = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $venvPython)) {
    Write-Error "Virtual env not found. Run .\scripts\setup.ps1 first."
}

$backend = Join-Path $Root "backend"

if ($Service -eq "celery") {
    $workerDir = Join-Path $backend "worker-service"
    $env:PYTHONPATH = "$workerDir;$backend"
    Set-Location $workerDir
    Write-Host "Starting Celery consumer (broker from CELERY_BROKER_URL, default redis://localhost:6379/1)..." -ForegroundColor Cyan
    # --pool=solo is required on Windows; prefork is not supported there.
    & $venvPython -m celery -A worker_queue.celery_app:celery_app worker --pool=solo --concurrency=1 --prefetch-multiplier=1 --loglevel=INFO
    exit $LASTEXITCODE
}

if ($Service -eq "dispatcher") {
    $env:PYTHONPATH = $backend
    Set-Location (Join-Path $backend "meeting-service")
    Write-Host "Starting Meeting Service outbox dispatcher..." -ForegroundColor Cyan
    & $venvPython -m app.outbox_dispatcher
    exit $LASTEXITCODE
}

$env:PYTHONPATH = $backend

$services = @{
    gateway = @{ Dir = "backend\gateway-service"; Module = "app.main:app"; Port = 8000 }
    meeting = @{ Dir = "backend\meeting-service"; Module = "app.main:app"; Port = 8001 }
    ai      = @{ Dir = "backend\ai-service";      Module = "app.main:app"; Port = 8002 }
    search  = @{ Dir = "backend\search-service";  Module = "app.main:app"; Port = 8003 }
    worker  = @{ Dir = "backend\worker-service";  Module = "app.main:app"; Port = 8004 }
}

$config = $services[$Service]
Set-Location (Join-Path $Root $config.Dir)

Write-Host "Starting $Service-service on port $($config.Port)..." -ForegroundColor Cyan
& $venvPython -m uvicorn $config.Module --host 0.0.0.0 --port $config.Port --reload
