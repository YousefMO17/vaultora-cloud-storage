<#
.SYNOPSIS
  Run any released milestone exactly as it was published, next to the others.
.DESCRIPTION
  Each milestone gets its own copy of the code (a Git worktree of its tag), its own
  .env, Compose project, port and volumes. Switching stops containers. It never
  deletes a volume and never moves data between versions.
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File .\scripts\milestone.ps1 list
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File .\scripts\milestone.ps1 start 1
#>
param(
    [Parameter(Position = 0)]
    [ValidateSet('list', 'prepare', 'start', 'stop', 'status')]
    [string]$Command = 'list',

    [Parameter(Position = 1)]
    [ValidateRange(1, 10)]
    [int]$Milestone
)

$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent

function Get-Released {
    # Tags look like v0.1.0. The middle number is the milestone.
    git -C $root tag --list 'v0.*.0' --sort=version:refname
}

function Get-Folder([string]$tag) {
    Join-Path $root (Join-Path '.milestones' ('m{0:d2}' -f [int]$tag.Split('.')[1]))
}

function Get-ProjectName([string]$folder) {
    # The first line of every compose.yaml is "name: <project>".
    (Get-Content (Join-Path $folder 'compose.yaml') -TotalCount 1) -replace '^name:\s*', ''
}

function Test-Running([string]$project) {
    [bool](docker ps --quiet --filter "label=com.docker.compose.project=$project")
}

function Initialize-Milestone([string]$tag) {
    $folder = Get-Folder $tag
    if (-not (Test-Path $folder)) {
        git -C $root worktree add --quiet --detach $folder $tag
        if ($LASTEXITCODE -ne 0) { throw "Could not create a copy of $tag." }
    }
    if (-not (Test-Path (Join-Path $folder '.env'))) {
        $project = Get-ProjectName $folder
        if (docker volume ls --quiet --filter "label=com.docker.compose.project=$project") {
            # New random passwords would not open existing data. Stop before any damage.
            throw "Data of '$project' already exists, but $folder has no .env. Copy the original .env there first."
        }
        python (Join-Path $folder 'scripts/init_env.py') | Out-Host
        if ($LASTEXITCODE -ne 0) { throw 'Could not create .env.' }
    }
    $folder
}

$released = @(Get-Released)

if ($Command -eq 'list') {
    foreach ($tag in $released) {
        $folder = Get-Folder $tag
        $state = 'not prepared'
        if (Test-Path $folder) {
            $state = if (Test-Running (Get-ProjectName $folder)) { 'running' } else { 'stopped' }
        }
        '{0,2}  {1}  {2}' -f [int]$tag.Split('.')[1], $tag, $state
    }
    return
}

$tag = "v0.$Milestone.0"
if ($released -notcontains $tag) { throw "Milestone $Milestone has no release tag here. Run 'git fetch --tags' or 'list'." }

if ($Command -eq 'prepare') {
    "Ready to run in $(Initialize-Milestone $tag)"
    return
}

if ($Command -eq 'start') {
    $folder = Initialize-Milestone $tag
    # Only one milestone runs at a time, to protect the laptop's memory.
    foreach ($other in $released | Where-Object { $_ -ne $tag }) {
        $otherFolder = Get-Folder $other
        if ((Test-Path $otherFolder) -and (Test-Running (Get-ProjectName $otherFolder))) {
            "Stopping $other. Its files are kept."
            docker compose --project-directory $otherFolder stop
            if ($LASTEXITCODE -ne 0) { throw "Could not stop $other." }
        }
    }
    docker compose --project-directory $folder up --detach --build --wait
    if ($LASTEXITCODE -ne 0) { throw "Could not start $tag." }
    "$tag is ready: http://$(docker compose --project-directory $folder port api 8000)"
    return
}

$folder = Get-Folder $tag
if (-not (Test-Path $folder)) { throw "$tag was never prepared, so there is nothing to $Command." }
if ($Command -eq 'stop') { docker compose --project-directory $folder stop }
if ($Command -eq 'status') { docker compose --project-directory $folder ps --all }
if ($LASTEXITCODE -ne 0) { throw "'$Command' failed." }
