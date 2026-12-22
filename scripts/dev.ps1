# Starts the dev environment: Postgres (Docker) + roles script + migrations, a check of the local
# models, then four new windows: the backend (:8000), the frontend (:5173), the embedding service
# and the ingestion worker (spec 004).
# Usage (from repo root):  .\scripts\dev.ps1
#   -DbOnly  stop after the database and migrations steps (no model check, no windows): used by
#            db-reset.ps1 and by the infra tests (backend/tests/infra).
#   -Rerank  use the installed reranker in this terminal with a one-session key.
#   -RerankTimeoutSeconds  optionally override the delay for this session.
# Needs: Docker Desktop running, and a .env at the repo root (copy .env.example). To index
# documents, also the local models (uv run python -m app.ingestion.local_models download, from
# backend/) and EMBEDDING_SERVICE_KEY in .env.
param(
    [switch]$DbOnly,
    [switch]$Rerank,
    [ValidateScript({ $_ -gt 0 -and -not [double]::IsInfinity($_) })]
    [double]$RerankTimeoutSeconds
)

$root = Split-Path -Parent $PSScriptRoot

function Stop-Dev([string]$message) {
    Write-Host $message -ForegroundColor Red
    exit 1
}

# 1. Prerequisites, with a clear message instead of a stack trace.
if (-not (Test-Path (Join-Path $root '.env'))) {
    Stop-Dev "No .env at the repo root: copy .env.example to .env and fill it in (see README)."
}
if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    Stop-Dev 'Docker is not installed: install Docker Desktop, start it, then run this script again.'
}
docker info --format '{{.ServerVersion}}' 2>$null | Out-Null
if ($LASTEXITCODE -ne 0) {
    Stop-Dev 'Docker is not running: start Docker Desktop, wait until it is ready, then run this script again.'
}

# 2. Database: start Postgres and wait until it is healthy (data persists in the named volume).
Write-Host 'Starting the database (docker compose up -d --wait db)...' -ForegroundColor Cyan
Push-Location $root
docker compose up -d --wait db
$dbExit = $LASTEXITCODE
Pop-Location
if ($dbExit -ne 0) {
    Stop-Dev "The database did not start: see the output above and 'docker compose logs db' (a variable of .env.example missing from .env, such as FORGE_WORKER_PASSWORD? port 5433 or POSTGRES_PORT already in use?)."
}

# 3. Roles and extension of spec 004 (forge_worker, forge_dispatcher, vector): the init scripts
#    only run on a fresh volume, so this idempotent one is replayed on every start.
Write-Host 'Replaying the roles script (infra/postgres/initdb/20-knowledge-bases.sql)...' -ForegroundColor Cyan
Push-Location $root
docker compose exec -T db psql -U postgres -v ON_ERROR_STOP=1 -f /docker-entrypoint-initdb.d/20-knowledge-bases.sql
$rolesExit = $LASTEXITCODE
Pop-Location
if ($rolesExit -ne 0) {
    Stop-Dev 'The roles script failed: is FORGE_WORKER_PASSWORD set in .env? See the output above.'
}

# 3b. Database of the evaluation campaigns of spec 005 (forge_eval, vector, CONNECT for
#     forge_worker): idempotent, replayed right after the roles script. Never migrated here: the
#     evaluation command migrates it before each campaign.
Write-Host 'Replaying the evaluation database script (infra/postgres/initdb/30-evaluations.sql)...' -ForegroundColor Cyan
Push-Location $root
docker compose exec -T db psql -U postgres -v ON_ERROR_STOP=1 -f /docker-entrypoint-initdb.d/30-evaluations.sql
$evalExit = $LASTEXITCODE
Pop-Location
if ($evalExit -ne 0) {
    Stop-Dev 'The evaluation database script (infra/postgres/initdb/30-evaluations.sql) failed: see the output above.'
}

# 4. Migrations (as forge_owner, DATABASE_OWNER_URL from .env).
Write-Host 'Applying migrations (alembic upgrade head)...' -ForegroundColor Cyan
Push-Location (Join-Path $root 'backend')
uv run alembic upgrade head
$migrateExit = $LASTEXITCODE
Pop-Location
if ($migrateExit -ne 0) {
    Stop-Dev 'Migrations failed: check DATABASE_OWNER_URL in .env and the output above.'
}
if ($DbOnly) {
    Write-Host 'Database ready and migrated.' -ForegroundColor Green
    exit 0
}

# 5. Local models of spec 004 (Docling, OCR, bge-m3 in data/models): read from the disk only,
#    nothing is loaded. Missing, they stop the embedding service and the worker only: the API and
#    the interface start anyway.
Write-Host 'Checking the local models (app.ingestion.local_models check)...' -ForegroundColor Cyan
Push-Location (Join-Path $root 'backend')
uv run python -m app.ingestion.local_models check
$modelsExit = $LASTEXITCODE
Pop-Location
if ($modelsExit -ne 0) {
    Write-Host "The local models are missing or incomplete (see above): the embedding service and the worker will stop in their windows, so no document gets indexed. Install them once from backend/ with 'uv run python -m app.ingestion.local_models download' (network needed, about 2.9 GB), then run this script again. The API and the interface start anyway." -ForegroundColor Yellow
}

# 6. Four windows, opened whatever the models and the key: backend, frontend, embedding service,
#    then the worker (it waits for the service). psycopg's async mode needs a selector event loop
#    on Windows. Without the models or EMBEDDING_SERVICE_KEY, the service and worker windows say
#    what to install or to set in .env.
$rerankKey = $null
$rerankTimeout = $null
if ($Rerank) {
    $keyBytes = New-Object byte[] 32
    $random = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    try { $random.GetBytes($keyBytes) } finally { $random.Dispose() }
    $rerankKey = [Convert]::ToBase64String($keyBytes)
    if ($PSBoundParameters.ContainsKey('RerankTimeoutSeconds')) {
        $rerankTimeout = $RerankTimeoutSeconds.ToString([Globalization.CultureInfo]::InvariantCulture)
    }
}

function Invoke-WithDevReranker([scriptblock]$action) {
    if (-not $Rerank) {
        & $action
        return
    }
    $savedEnabled = $env:RERANK_ENABLED
    $savedKey = $env:RERANK_SERVICE_KEY
    $savedTimeout = $env:RERANK_TIMEOUT_SECONDS
    try {
        $env:RERANK_ENABLED = 'true'
        $env:RERANK_SERVICE_KEY = $rerankKey
        if ($null -ne $rerankTimeout) { $env:RERANK_TIMEOUT_SECONDS = $rerankTimeout }
        & $action
    } finally {
        $env:RERANK_ENABLED = $savedEnabled
        $env:RERANK_SERVICE_KEY = $savedKey
        $env:RERANK_TIMEOUT_SECONDS = $savedTimeout
    }
}

if ($Rerank) {
    Push-Location (Join-Path $root 'backend')
    try {
        Invoke-WithDevReranker { uv run python -m app.ingestion.rerank_service --check }
        $rerankCheckExit = $LASTEXITCODE
    } finally {
        Pop-Location
    }
    if ($rerankCheckExit -ne 0) {
        Stop-Dev 'The optional reranker is unavailable (see the check above). Run without -Rerank to start hybrid search.'
    }
}

$backend = 'uv run uvicorn app.main:app --reload --port 8000 --loop app.core.aio:selector_loop_factory'
Invoke-WithDevReranker {
    Start-Process powershell -ArgumentList '-NoExit', '-Command', "cd '$root\backend'; $backend"
}
Start-Process powershell -ArgumentList '-NoExit', '-Command', "cd '$root\frontend'; pnpm dev"
Start-Process powershell -ArgumentList '-NoExit', '-Command', "cd '$root\backend'; uv run python -m app.ingestion.embedding_service"
Start-Process powershell -ArgumentList '-NoExit', '-Command', "cd '$root\backend'; uv run python -m app.ingestion.worker"
Write-Host 'Backend           : http://localhost:8000/docs'
Write-Host 'Frontend          : http://localhost:5173'
Write-Host 'Embedding service : its own window (loads bge-m3 once, about 3 s)'
Write-Host 'Worker            : its own window (indexes the uploaded documents)'

if ($Rerank) {
    Write-Host 'Reranker          : this terminal (Ctrl+C stops the reranker; the API falls back to hybrid search)'
    Push-Location (Join-Path $root 'backend')
    try {
        Invoke-WithDevReranker { uv run python -m app.ingestion.rerank_service }
        $rerankExit = $LASTEXITCODE
    } finally {
        Pop-Location
    }
    if ($rerankExit -ne 0) { exit $rerankExit }
}
