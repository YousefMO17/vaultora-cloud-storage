<#
.SYNOPSIS
  Project-scoped commands for the Vaultora lab. Touches only this project.
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File .\scripts\vaultora.ps1 start
#>
param(
    [Parameter(Mandatory, Position = 0)]
    [ValidateSet('init', 'start', 'status', 'logs', 'test', 'stop', 'restart', 'down', 'cleanup', 'reset')]
    [string]$Command,

    [Parameter(Position = 1)]
    [ValidateSet('api', 'worker', 'db', 'objects')]
    [string]$Service
)

$ErrorActionPreference = 'Stop'
Set-Location (Split-Path $PSScriptRoot -Parent)

function Invoke-Native {
    # Run a program and stop the script if it reports failure.
    # The [string[]] cast matters: splatting a single plain string would pass
    # its characters one by one.
    $program, [string[]]$arguments = $args
    & $program @arguments
    if ($LASTEXITCODE -ne 0) { throw "'$args' failed with exit code $LASTEXITCODE" }
}

$target = @(if ($Service) { $Service })

switch ($Command) {
    'init' { Invoke-Native python scripts/init_env.py }
    'start' {
        Invoke-Native docker compose up --detach --build --wait @target
        $address = Invoke-Native docker compose port api 8000
        Write-Host "Vaultora is ready: http://$address"
    }
    'status' { Invoke-Native docker compose ps --all }
    'logs' { Invoke-Native docker compose logs --tail 50 --timestamps @target }
    'test' {
        if (-not (Test-Path .venv)) {
            Invoke-Native python -m venv .venv
        }
        Invoke-Native .\.venv\Scripts\python.exe -m pip install --quiet --disable-pip-version-check --require-hashes -r tests/requirements.txt
        Invoke-Native .\.venv\Scripts\python.exe -m pytest
    }
    'stop' { Invoke-Native docker compose stop @target }
    'restart' { Invoke-Native docker compose restart @target }
    'down' { Invoke-Native docker compose down }
    'cleanup' { Invoke-Native docker compose exec -T worker python -m app.worker --once }
    'reset' {
        Write-Warning 'This permanently deletes every file and row stored in THIS lab (volumes vaultora-m02_db-data and vaultora-m02_object-data).'
        if ((Read-Host "Type DELETE VAULTORA DATA to continue") -cne 'DELETE VAULTORA DATA') {
            Write-Host 'Nothing was deleted.'
            return
        }
        Invoke-Native docker compose down --volumes
    }
}
