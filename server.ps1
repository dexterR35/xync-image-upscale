<#
  Xync-image-upscale server control.

    server.ps1 start      Start in the background (no console window) and open the app.
    server.ps1 stop       Stop the app and its ComfyUI engine.
    server.ps1 restart    Stop, then start.
    server.ps1 status     Show whether it is running.

  Add -NoBrowser to start/restart to skip opening the browser.
  Add -QuickTunnel to start/restart for temporary, password-protected remote access.
  Add -NoLogin with -QuickTunnel to open the tunnel without a username and password.
  Tunnel visitors can never stop the server, download models or delete saved images.
  Output goes to server.log and comfy.log in this folder.
#>
param(
    [ValidateSet("start", "stop", "restart", "status")]
    [string]$Action = "status",
    [switch]$NoBrowser,
    [switch]$QuickTunnel,
    [switch]$NoLogin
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
    if (-not (Get-XyncProcess $AppPort)) { return $null }
    try {
        $reply = Invoke-WebRequest "$Url/status" -UseBasicParsing -TimeoutSec 3 -MaximumRedirection 0
        return $reply.Content | ConvertFrom-Json
    } catch {
        return $null
    }
}

function Get-QuickTunnel {
    if (-not (Get-XyncProcess $AppPort)) { return $null }
    try {
        Invoke-RestMethod "$Url/quick-tunnel" -TimeoutSec 3 -MaximumRedirection 0
    } catch {
        return $null
    }
}

function Show-QuickTunnel {
    $details = Get-QuickTunnel
    if (-not $details) {
        Say "Quick Tunnel is disabled. Run server.ps1 restart -QuickTunnel to enable it." Yellow
        exit 1
    }
    $deadline = (Get-Date).AddSeconds(45)
    while (-not $details.url -and -not $details.error -and (Get-Date) -lt $deadline) {
        Start-Sleep -Milliseconds 500
        $details = Get-QuickTunnel
    }
    if (-not $details.url) {
        if ($details.error) { Say $details.error Red }
        else { Say "Quick Tunnel is still connecting. See .runtime\cloudflared.log." Yellow }
        exit 1
    }
    Say "Quick Tunnel  $($details.url)" Green
    if ($details.login) {
        Say "Username      $($details.username)"
        Say "Password      $($details.password)"
    } else {
        Say "Login         none. Anyone with this address can use the app and see its saved images." Yellow
    }
}

function Get-PortOwner($port) {
    # An IPv6-only listener can coexist with our IPv4 loopback server.
    $addresses = @('127.0.0.1', '0.0.0.0', '::')
    $connection = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue |
        Where-Object { $_.LocalAddress -in $addresses } |
        Sort-Object { [Array]::IndexOf($addresses, $_.LocalAddress) } | Select-Object -First 1
    if ($connection) { return Get-CimInstance Win32_Process -Filter "ProcessId = $($connection.OwningProcess)" }
    return $null
}

function Test-OurProcess($process, $port) {
    # The port alone does not identify this installation. Match the paths
    # supplied by Start-App and server.py as complete, literal arguments.
    if ($process.Name -ne 'python.exe' -or -not $process.CommandLine) { return $false }
    $line = $process.CommandLine
    if ($port -eq $AppPort) {
        $scriptPath = [regex]::Escape((Join-Path $Root 'server.py'))
        return $line -match ('^(?:"[^"]+"|\S+)\s+(?:-[su]\s+)*(?:"{0}"|{0})(?:\s|$)' -f $scriptPath)
    }
    $config = [regex]::Escape((Join-Path $Root '.runtime\comfy_node_paths.yaml'))
    return $port -eq $EnginePort -and $line -match '\sComfyUI/main\.py\s' -and
        $line -match "\s--port\s+$EnginePort(?:\s|$)" -and
        $line -match ('\s--extra-model-paths-config\s+(?:"{0}"|{0})(?:\s|$)' -f $config)
}

function Get-XyncProcess($port, [switch]$FailIfOccupied) {
    $owner = Get-PortOwner $port
    if (-not $owner) { return $null }
    if (Test-OurProcess $owner $port) { return $owner }
    if ($FailIfOccupied) {
        throw "Port $port is used by another program ($($owner.Name), PID $($owner.ProcessId))."
    }
    return $null
}

function Stop-Leftover($port) {
    $owner = Get-XyncProcess $port
    if ($owner) {
        Say "Force-stopping leftover process $($owner.ProcessId) on port $port."
        Stop-Process -Id $owner.ProcessId -Force -ErrorAction SilentlyContinue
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
    if (Get-XyncProcess $AppPort -FailIfOccupied) {
        if (-not (Get-Status)) { throw "Xync is running but not responding. Wait for startup or use restart." }
        Say "Already running at $Url" Green
        if ($QuickTunnel) { Show-QuickTunnel }
        if (-not $NoBrowser) { Start-Process $Url }
        return
    }
    if (-not (Test-Path -LiteralPath $Python)) {
        Say "ComfyUI Portable was not found at $ComfyDir. Run Install.bat first." Red
        exit 1
    }
    if (Get-XyncProcess $EnginePort -FailIfOccupied) { Stop-Leftover $EnginePort }
    $env:UPSCALE_SKIP_BROWSER = "1"
    $env:UPSCALE_QUICK_TUNNEL = if ($QuickTunnel) { "1" } else { "0" }
    $env:UPSCALE_TUNNEL_LOGIN = if ($NoLogin) { "0" } else { "1" }
    Start-Process -FilePath $Python -ArgumentList "-s", "`"$Root\server.py`"" -WorkingDirectory $Root `
        -WindowStyle Hidden -RedirectStandardOutput (Join-Path $Root "server.log") -RedirectStandardError (Join-Path $Root "server.err.log")
    Say "Starting..."
    if (-not (Wait-Until 40 { Get-Status })) {
        Say "The app did not start. See server.err.log and comfy.log in $Root." Red
        exit 1
    }
    Say "Running at $Url" Green
    if ($QuickTunnel) { Show-QuickTunnel }
    if (-not $NoBrowser) { Start-Process $Url }
    if (Wait-Until 180 { (Get-Status).ready }) {
        Say "Engine ready." Green
    } else {
        Say "Engine is still loading: $((Get-Status).message)" Yellow
    }
}

function Stop-App {
    $running = Get-XyncProcess $AppPort
    if (-not $running -and -not (Get-XyncProcess $EnginePort)) {
        Say "Not running."
        return
    }
    if ($running) {
        try { Invoke-WebRequest "$Url/shutdown" -Method Post -UseBasicParsing -TimeoutSec 5 -MaximumRedirection 0 | Out-Null } catch { }
    }
    Say "Stopping..."
    $stopped = Wait-Until 30 { -not (Get-XyncProcess $AppPort) -and -not (Get-XyncProcess $EnginePort) }
    if (-not $stopped) {
        # Older versions have no /shutdown, or the engine is stuck: stop our own processes directly.
        Stop-Leftover $AppPort
        Stop-Leftover $EnginePort
        $stopped = Wait-Until 10 { -not (Get-XyncProcess $AppPort) -and -not (Get-XyncProcess $EnginePort) }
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
        if ($state -and $QuickTunnel) { Show-QuickTunnel }
    }
}
