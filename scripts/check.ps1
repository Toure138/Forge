# Runs every quality gate. Exit code != 0 if anything fails.
# Usage (from repo root):  .\scripts\check.ps1   or   powershell -File scripts/check.ps1
#   -OneByOne  run the backend tests one after the other, on forge_test only: slower, but with less
#              memory. Without it, they run in three parts at the same time (tests/run_parts.py).
param([switch]$OneByOne)
$ErrorActionPreference = 'Continue'
$root = Split-Path -Parent $PSScriptRoot
$failed = @()

function Invoke-Step($name, $dir, [scriptblock]$cmd) {
    Write-Host "`n=== $name ===" -ForegroundColor Cyan
    Push-Location (Join-Path $root $dir)
    & $cmd
    if ($LASTEXITCODE -ne 0) { $script:failed += $name }
    Pop-Location
}

Invoke-Step 'backend: ruff format' 'backend' { uv run ruff format --check . }
Invoke-Step 'backend: ruff check'  'backend' { uv run ruff check . }
Invoke-Step 'backend: mypy'        'backend' { uv run mypy }
# pytest needs the Postgres test database (Docker Desktop must be running).
Invoke-Step 'infra: database'      '.'       { docker compose up -d --wait db }
# Roles and extension of spec 004 (forge_worker, vector in forge_test): the init scripts only run
# on a fresh volume, so this idempotent one is replayed (FORGE_WORKER_PASSWORD must be in .env).
Invoke-Step 'infra: database roles' '.'      {
    docker compose exec -T db psql -U postgres -v ON_ERROR_STOP=1 -f /docker-entrypoint-initdb.d/20-knowledge-bases.sql
    if ($LASTEXITCODE -ne 0) {
        Write-Host 'The roles script failed: is FORGE_WORKER_PASSWORD set in .env? See the output above.' -ForegroundColor Red
    }
}
# Database of the evaluation campaigns of spec 005 (forge_eval): idempotent, replayed right after
# the roles script (it grants CONNECT to forge_worker). Never migrated here.
Invoke-Step 'infra: evaluation database' '.' {
    docker compose exec -T db psql -U postgres -v ON_ERROR_STOP=1 -f /docker-entrypoint-initdb.d/30-evaluations.sql
    if ($LASTEXITCODE -ne 0) {
        Write-Host 'The evaluation database script (infra/postgres/initdb/30-evaluations.sql) failed: see the output above.' -ForegroundColor Red
    }
}
Invoke-Step 'backend: pytest'      'backend' {
    if ($OneByOne) { uv run pytest } else { uv run python -m tests.run_parts }
}
Invoke-Step 'frontend: lint'       'frontend' { pnpm lint }
Invoke-Step 'frontend: typecheck'  'frontend' { pnpm typecheck }
Invoke-Step 'frontend: test'       'frontend' { pnpm test }

if ($failed.Count -gt 0) {
    Write-Host "`nFAILED: $($failed -join ', ')" -ForegroundColor Red
    exit 1
}
Write-Host "`nALL CHECKS PASSED" -ForegroundColor Green
