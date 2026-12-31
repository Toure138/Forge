# The demonstration of Forge: four journeys in a real browser, on a phone and on a computer, with
# made-up data (spec 054). It uses neither the database `forge`, nor a real model, nor an account:
# a database of its own is made, then dropped. Images: frontend/demo/results.
# Usage (from repo root):  .\scripts\demo.ps1
#   -Open  instead, opens Forge in a window, signed in as a made-up owner, until it is closed.
# Needs: Docker Desktop running, a .env (its TEST_* variables), Edge or Chrome.
param([switch]$Open)

$root = Split-Path -Parent $PSScriptRoot
Push-Location $root
docker compose up -d --wait db
$dbExit = $LASTEXITCODE
Pop-Location
if ($dbExit -ne 0) { exit 1 }

Push-Location (Join-Path $root 'frontend')
$options = @()
if ($Open) { $options += '--open' }
node demo/run.mjs @options
$demoExit = $LASTEXITCODE
Pop-Location
exit $demoExit
