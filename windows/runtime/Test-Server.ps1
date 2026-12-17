# Exercise browser launcher ownership without opening ports or stopping processes.
$ErrorActionPreference = 'Stop'
$launcher = Join-Path (Split-Path (Split-Path $PSScriptRoot)) 'server.ps1'
$errors = $null
$ast = [Management.Automation.Language.Parser]::ParseFile($launcher, [ref]$null, [ref]$errors)
if ($errors) { throw $errors[0] }
foreach ($definition in $ast.FindAll({param($n) $n -is [Management.Automation.Language.FunctionDefinitionAst]}, $false)) {
    . ([scriptblock]::Create($definition.Extent.Text))
}

$Root = 'C:\Photo [work]\Xync'
$AppPort = 8012
$EnginePort = 8191
$server = [pscustomobject]@{ Name = 'python.exe'; CommandLine = '"C:\python app\python.exe" -s "C:\Photo [work]\Xync\server.py"' }
$engine = [pscustomobject]@{ Name = 'python.exe'; CommandLine = 'python.exe -s ComfyUI/main.py --port 8191 --extra-model-paths-config "C:\Photo [work]\Xync\.runtime\comfy_node_paths.yaml" --offline' }
if (-not (Test-OurProcess $server $AppPort) -or -not (Test-OurProcess $engine $EnginePort)) {
    throw 'The launcher failed to identify its own processes.'
}
function Get-NetTCPConnection {
    [pscustomobject]@{ LocalAddress = '::'; OwningProcess = 123 }
    [pscustomobject]@{ LocalAddress = '127.0.0.1'; OwningProcess = 456 }
}
function Get-CimInstance($ClassName, $Filter) {
    if ($Filter -ne 'ProcessId = 456') { throw 'The launcher selected the IPv6 listener over IPv4 loopback.' }
    return $server
}
if (-not (Get-XyncProcess $AppPort -FailIfOccupied)) { throw 'The launcher missed the IPv4 listener.' }
# Exercise the script's real argument binding and loopback URL with a simulated running instance.
$originalCommand = $server.CommandLine
$server.CommandLine = 'python.exe -s "' + (Join-Path (Split-Path $launcher) 'server.py') + '"'
$localStatus = @{ valid = $false }
function Invoke-WebRequest($Uri, [switch]$UseBasicParsing, $TimeoutSec, $MaximumRedirection) {
    $localStatus.valid = $Uri -eq 'http://127.0.0.1:8012/status' -and $MaximumRedirection -eq 0
    return [pscustomobject]@{ Content = '{"ready":true}' }
}
function Start-Process { throw 'Unexpected process launch.' }
foreach ($action in 'status', 'start') {
    $localStatus.valid = $false
    & $launcher $action -NoBrowser
    if (-not $localStatus.valid) { throw "$action did not check the local status endpoint." }
}
try {
    & $launcher status -UnknownOption
    throw 'The launcher accepted an unknown option.'
} catch [System.Management.Automation.ParameterBindingException] { }
$server.CommandLine = $originalCommand + '.bak'
$engine.CommandLine = $engine.CommandLine.Replace('Photo [work]', 'Another project')
function Get-PortOwner($port) { if ($port -eq $AppPort) { return $server } else { return $engine } }
function Invoke-WebRequest { $script:contacted = $true }
function Stop-Process { throw 'Tried to stop another process.' }
$contacted = $false
if ((Get-Status) -or (Get-XyncProcess $AppPort) -or (Get-XyncProcess $EnginePort)) {
    throw 'The launcher claimed a different installation.'
}
Stop-App
Stop-Leftover $EnginePort
try {
    Start-App
    throw 'The launcher did not report a port conflict.'
} catch {
    if ($_.Exception.Message -notlike 'Port 8012 is used*') { throw }
}
if ($contacted) { throw 'The launcher contacted an unrelated HTTP server.' }
Write-Host 'Server ownership checks passed.'
