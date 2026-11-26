param([switch]$Stop, [switch]$NoBrowser)

$ErrorActionPreference = 'Stop'
$stockRoot = Split-Path -Parent $PSScriptRoot
$stockUrl = 'http://127.0.0.1:8765'
$stockApp = 'stock-research-paper-v1'
$stockPython = Get-Command python.exe -ErrorAction SilentlyContinue
$stockArgs = @('-B', '-X', 'utf8', '-m', 'stock_research')
if (-not $stockPython) {
    $stockPython = Get-Command py.exe -ErrorAction SilentlyContinue
    $stockArgs = @('-3') + $stockArgs
}
if (-not $stockPython) {
    Write-Error 'Install Python 3.10 or later, then try again.'
}

function Get-StockResearchHealth {
    try {
        return Invoke-RestMethod -Uri "$stockUrl/api/health" -TimeoutSec 1
    } catch {
        return $null
    }
}

if ($Stop) {
    Push-Location -LiteralPath $stockRoot
    try {
        & $stockPython.Source @stockArgs --stop
        exit $LASTEXITCODE
    } finally {
        Pop-Location
    }
}

$stockHealth = Get-StockResearchHealth
if ($stockHealth -and $stockHealth.app -ne $stockApp) {
    Write-Error 'Port 8765 is occupied by another service.'
}
if (-not $stockHealth) {
    $stockRuntime = Join-Path $PSScriptRoot '.runtime'
    New-Item -ItemType Directory -Path $stockRuntime -Force | Out-Null
    $stockProcess = Start-Process -FilePath $stockPython.Source -ArgumentList $stockArgs `
        -WorkingDirectory $stockRoot -WindowStyle Hidden -PassThru `
        -RedirectStandardOutput (Join-Path $stockRuntime 'server.log') `
        -RedirectStandardError (Join-Path $stockRuntime 'server-error.log')
    for ($stockAttempt = 0; $stockAttempt -lt 30; $stockAttempt++) {
        $stockHealth = Get-StockResearchHealth
        if ($stockHealth -and $stockHealth.app -eq $stockApp) { break }
        if ($stockProcess.HasExited) { break }
        Start-Sleep -Milliseconds 300
    }
    if (-not $stockHealth -or $stockHealth.app -ne $stockApp) {
        $stockProcess.Refresh()
        if (-not $stockProcess.HasExited) { Stop-Process -InputObject $stockProcess }
        Write-Error "Unable to start the assistant. See $stockRuntime\server-error.log"
    }
}

if (-not $NoBrowser) { Start-Process $stockUrl }
Write-Output $stockUrl
