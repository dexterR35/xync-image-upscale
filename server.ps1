<#
  Xync-image-upscale server control.

    server.ps1 start      Start in the background (no console window) and open the app.
    server.ps1 stop       Stop the app and its ComfyUI engine.
    server.ps1 restart    Stop, then start.
    server.ps1 status     Show whether it is running.

  Add -NoBrowser to start/restart to skip opening the browser.
  Output goes to server.log and comfy.log in this folder.
#>
param(
    [ValidateSet("start", "stop", "restart", "status")]
    [string]$Action = "status",
    [switch]$NoBrowser
)

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"

$Root = $PSScriptRoot
$Url = "http://127.0.0.1:8012"
$AppPort = 8012
$EnginePort = 8191
$ComfyDir = $env:UPSCALE_COMFY_DIR
if (-not $ComfyDir) { $ComfyDir = Join-Path $Root "..\ComfyUI_windows_portable_nvidia\ComfyUI_windows_portable" }
$ComfyDir = [IO.Path]::GetFullPath($ComfyDir)
$Python = Join-Path $ComfyDir "python_embeded\python.exe"

function Say($text, $color = "Gray") { Write-Host "  $text" -ForegroundColor $color }

function Get-Status {
    # Returns $null when the app is not answering, otherwise its /status reply.
    try {
        $reply = Invoke-WebRequest "$Url/status" -UseBasicParsing -TimeoutSec 3
        return $reply.Content | ConvertFrom-Json
    } catch {
        return $null
    }
}

function Get-PortOwner($port) {
    $connection = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($connection) { return Get-CimInstance Win32_Process -Filter "ProcessId = $($connection.OwningProcess)" }
    return $null
}

function Test-OurProcess($process) {
    # Only ever force-stop this app's own processes: our server.py, or ComfyUI started for us on the engine port.
    if (-not $process -or -not $process.CommandLine) { return $false }
    $line = $process.CommandLine
    return ($line -like "*$Root\server.py*") -or ($line -like "*ComfyUI/main.py*" -and $line -like "*--port $EnginePort*")
}

function Stop-Leftovers {
    foreach ($port in $AppPort, $EnginePort) {
        $owner = Get-PortOwner $port
        if (-not $owner) { continue }
        if (Test-OurProcess $owner) {
            Say "Force-stopping leftover process $($owner.ProcessId) on port $port."
            Stop-Process -Id $owner.ProcessId -Force -ErrorAction SilentlyContinue
        } else {
            Say "Port $port is used by another program ($($owner.Name), PID $($owner.ProcessId)). Not touching it." Yellow
        }
    }
}

function Wait-Until($seconds, [scriptblock]$condition) {
    $deadline = (Get-Date).AddSeconds($seconds)
    while ((Get-Date) -lt $deadline) {
        if (& $condition) { return $true }
        Start-Sleep -Milliseconds 500
    }
    return $false
}

function Start-App {
    if (Get-Status) {
        Say "Already running at $Url" Green
        if (-not $NoBrowser) { Start-Process $Url }
        return
    }
    if (-not (Test-Path $Python)) {
        Say "ComfyUI Portable was not found at $ComfyDir. Run Install.bat first." Red
        exit 1
    }
    Stop-Leftovers   # e.g. an engine left behind by a crash would block the engine port
    $env:UPSCALE_SKIP_BROWSER = "1"
    Start-Process -FilePath $Python -ArgumentList "-s", "`"$Root\server.py`"" -WorkingDirectory $Root `
        -WindowStyle Hidden -RedirectStandardOutput (Join-Path $Root "server.log") -RedirectStandardError (Join-Path $Root "server.err.log")
    Say "Starting..."
    if (-not (Wait-Until 40 { Get-Status })) {
        Say "The app did not start. See server.err.log and comfy.log in $Root." Red
        exit 1
    }
    Say "Running at $Url" Green
    if (-not $NoBrowser) { Start-Process $Url }
    if (Wait-Until 180 { (Get-Status).ready }) {
        Say "Engine ready." Green
    } else {
        Say "Engine is still loading: $((Get-Status).message)" Yellow
    }
}

function Stop-App {
    $running = Get-Status
    if (-not $running -and -not (Get-PortOwner $AppPort) -and -not (Get-PortOwner $EnginePort)) {
        Say "Not running."
        return
    }
    if ($running) {
        try { Invoke-WebRequest "$Url/shutdown" -Method Post -UseBasicParsing -TimeoutSec 5 | Out-Null } catch { }
    }
    Say "Stopping..."
    $stopped = Wait-Until 30 { -not (Get-PortOwner $AppPort) -and -not (Get-PortOwner $EnginePort) }
    if (-not $stopped) {
        # Older versions have no /shutdown, or the engine is stuck: stop our own processes directly.
        Stop-Leftovers
        $stopped = Wait-Until 10 { -not (Get-PortOwner $AppPort) -and -not (Get-PortOwner $EnginePort) }
    }
    if ($stopped) { Say "Stopped." Green } else { Say "Could not stop everything. Check ports $AppPort and $EnginePort." Red; exit 1 }
}

Write-Host "Xync-image-upscale" -ForegroundColor Magenta
switch ($Action) {
    "start" { Start-App }
    "stop" { Stop-App }
    "restart" { Stop-App; Start-App }
    "status" {
        $state = Get-Status
        if ($state) { Say "Running at $Url ($($state.message))" Green } else { Say "Not running." }
    }
}
