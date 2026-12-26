param(
    [Parameter(Mandatory = $true, Position = 0)]
    [ValidateSet('start', 'stop')]
    [string] $Action
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$stateDir = Join-Path $root '.local-stack'
$statePath = Join-Path $stateDir 'processes.json'

function Get-StackProcess($record) {
    $process = Get-Process -Id $record.Id -ErrorAction SilentlyContinue
    if ($process -and [string]$process.StartTime.ToUniversalTime().Ticks -eq $record.Started) {
        return $process
    }
}

function Stop-StackProcess($record) {
    $process = Get-StackProcess $record
    if ($process) {
        & taskkill.exe /PID $process.Id /T /F
        if ($LASTEXITCODE -ne 0 -and (Get-StackProcess $record)) {
            throw "Could not stop $($record.Name)."
        }
    }
}

function Start-StackProcess($name, $executable, $commandLine, $directory) {
    $process = Start-Process -FilePath $executable -ArgumentList $commandLine `
        -WorkingDirectory $directory -WindowStyle Hidden -PassThru `
        -RedirectStandardOutput (Join-Path $stateDir "$name.log") `
        -RedirectStandardError (Join-Path $stateDir "$name-error.log")
    return @{
        Id = $process.Id
        Started = [string]$process.StartTime.ToUniversalTime().Ticks
        Name = $name
    }
}

function Wait-StackHttp($url, $record) {
    $deadline = (Get-Date).AddSeconds(60)
    do {
        if (-not (Get-StackProcess $record)) {
            throw "$($record.Name) exited. Check the logs in $stateDir."
        }
        try {
            $response = Invoke-WebRequest -UseBasicParsing -Uri $url -TimeoutSec 5
            return $response
        } catch {
            Start-Sleep -Seconds 1
        }
    } while ((Get-Date) -lt $deadline)
    throw "$($record.Name) did not become ready at $url. Check the logs in $stateDir."
}

$existing = @()
if (Test-Path -LiteralPath $statePath) {
    $existing = Get-Content -Raw -LiteralPath $statePath | ConvertFrom-Json
}

if ($Action -eq 'stop') {
    foreach ($record in $existing) { Stop-StackProcess $record }
    if (Test-Path -LiteralPath $statePath) { Remove-Item -LiteralPath $statePath }
    Write-Host 'Local stack stopped.'
    exit 0
}

foreach ($record in $existing) {
    if (Get-StackProcess $record) { throw 'The stack is already running. Use stop-stack.bat first.' }
}

$python = Join-Path $root '.venv\Scripts\python.exe'
$backend = Join-Path $root 'backend'
$frontend = Join-Path $root 'frontend'
$next = Join-Path $frontend 'node_modules\next\dist\bin\next'
$node = (Get-Command node.exe).Source
if (-not (Test-Path -LiteralPath $python) -or -not (Test-Path -LiteralPath $next)) {
    throw 'Install the Python and frontend dependencies using the README first.'
}

$listeners = [Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners()
if ($listeners | Where-Object { $_.Port -in 3000, 8000 }) {
    throw 'Port 3000 or 8000 is already in use. Stop the existing server first.'
}

New-Item -ItemType Directory -Path $stateDir -Force | Out-Null
$env:INPROCESS_WORKERS = 'false'
$env:FRONTEND_ORIGIN = 'http://localhost:3000'
$env:NEXT_PUBLIC_API_BASE_URL = 'http://127.0.0.1:8000'
$started = @()
try {
    $started += Start-StackProcess 'backend' $python '-m uvicorn app.main:app --host 127.0.0.1 --port 8000 --no-access-log' $backend
    $ready = Wait-StackHttp 'http://127.0.0.1:8000/health/ready' $started[0]
    if (($ready.Content | ConvertFrom-Json).status -ne 'ready') {
        throw 'The backend started but its database or encryption configuration is incomplete.'
    }
    $started += Start-StackProcess 'frontend' $node ('"{0}" dev --port 3000' -f $next) $frontend
    Wait-StackHttp 'http://localhost:3000/' $started[1] | Out-Null
    ConvertTo-Json -InputObject $started | Set-Content -LiteralPath $statePath
    Write-Host 'App ready at http://localhost:3000'
    Write-Host 'API ready at http://127.0.0.1:8000/health/ready'
    Write-Host "Logs: $stateDir"
} catch {
    foreach ($record in $started) { Stop-StackProcess $record }
    throw
}
