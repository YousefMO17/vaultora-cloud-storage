<#
.SYNOPSIS
  Project-scoped commands for the Vaultora lab. Touches only this project.
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File .\scripts\vaultora.ps1 start
#>
param(
    [Parameter(Mandatory, Position = 0)]
    [ValidateSet('init', 'start', 'status', 'logs', 'migrations', 'check', 'test', 'stop', 'restart', 'down', 'cleanup', 'backup', 'drill', 'reset')]
    [string]$Command,

    [Parameter(Position = 1)]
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

$services = 'api', 'worker', 'migrate', 'db', 'objects'
if ($Command -in 'backup', 'drill') {
    if (-not $Service) { throw "Name the backup folder, for example: $Command backups\monday" }
}
elseif ($Service -and $Service -notin $services) { throw "Unknown service '$Service'. Use one of: $($services -join ', ')" }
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
    'migrations' { Invoke-Native docker compose run --rm migrate python -m app.migrate --status }
    'check' {
        # Exit code 1 means "problems found", which is an answer and not a failure of the script.
        docker compose exec -T worker python -m app.check
        exit $LASTEXITCODE
    }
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
    # A new folder every time. An existing backup is never overwritten.
    'backup' { Invoke-Native python scripts/backup.py save $Service }
    'drill' { Invoke-Native python scripts/backup.py drill $Service }
    'reset' {
        Write-Warning 'This permanently deletes every file and row stored in THIS lab (volumes vaultora-m04_db-data and vaultora-m04_object-data).'
        if ((Read-Host "Type DELETE VAULTORA DATA to continue") -cne 'DELETE VAULTORA DATA') {
            Write-Host 'Nothing was deleted.'
            return
        }
        Invoke-Native docker compose down --volumes
    }
}
