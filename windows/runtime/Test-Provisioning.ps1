# Windows PowerShell 5.1. Test the provisioning helpers against fake packages,
# without installing anything, importing user data or contacting the network.
$ErrorActionPreference = 'Stop'
$root = Split-Path (Split-Path $PSScriptRoot)
. (Join-Path $root "install-hash.ps1")
$errors = $null
$ast = [Management.Automation.Language.Parser]::ParseFile((Join-Path $root 'install.ps1'), [ref]$null, [ref]$errors)
if ($errors) { throw $errors[0] }
foreach ($definition in $ast.FindAll({param($n) $n -is [Management.Automation.Language.FunctionDefinitionAst]}, $false)) {
    . ([scriptblock]::Create($definition.Extent.Text))
}
function Fail($message) { throw $message }
function Assert-True($condition, $message) { if (-not $condition) { throw $message } }

# Force curl into the local mock even when the network is available.
function curl.exe {
    $script:requests++
    Assert-True ($args -contains '-C') 'Missing resume flag'
    $output = $args[[array]::IndexOf($args, '-o') + 1]
    if ($script:badPayload) {
        [IO.File]::WriteAllText($output, 'corrupt')
    } elseif ([IO.File]::Exists($output)) {
        [IO.File]::AppendAllText($output, 'load')
    } else {
        [IO.File]::WriteAllText($output, 'payload')
    }
    $script:LASTEXITCODE = 0
}

# Use one fresh, owned directory, including spaces in paths.
$id = [guid]::NewGuid().ToString('N')
$temp = Join-Path $PSScriptRoot "fixtures $id"
[IO.Directory]::CreateDirectory($temp) | Out-Null
try {
    $fixture = Join-Path $temp 'test.bin'
    $target = Join-Path $temp 'download\model.bin'
    [IO.File]::WriteAllText($fixture, 'payload')
    $hash = (Get-FileHash -LiteralPath $fixture -Algorithm SHA256).Hash
    $requests = 0
    Get-File 'https://example.invalid' $target $hash 7 $fixture
    Assert-True ($requests -eq 0 -and (Test-Hash $target $hash)) 'Trusted local model must be copied and verified.'
    [IO.File]::WriteAllText($target, 'badfile')
    [IO.File]::WriteAllText("$target.part", 'pay')
    Get-File 'https://example.invalid' $target $hash 7
    Assert-True ($requests -eq 1 -and (Test-Hash $target $hash)) 'Partial file did not resume.'
    Assert-True (Test-Hash $fixture $hash) 'Modifying the installed copy changed the source.'
    $badPayload = $true
    $badTarget = Join-Path $temp 'download\reject.bin'
    try {
        Get-File 'https://example.invalid' $badTarget $hash 7
        throw 'Corrupt payload passed!'
    } catch {
        if ($_.Exception.Message -notlike '*failed verification*') { throw }
    }
    Assert-True (-not [IO.File]::Exists($badTarget) -and -not [IO.File]::Exists("$badTarget.part")) 'Corrupt file left behind.'

    $SourceComfyDir = Join-Path $temp 'trusted source'
    $ComfyDir = Join-Path $temp 'isolated runtime'
    $Downloads = Join-Path $temp 'work'
    $node = 'ComfyUI-Kandinsky-ImageSR2'
    foreach ($dir in 'alembic_db', 'api_server', 'app', 'blueprints', 'comfy', 'comfy_api', 'comfy_api_nodes',
                     'comfy_config', 'comfy_execution', 'comfy_extras', 'middleware', 'utils') {
        [IO.Directory]::CreateDirectory((Join-Path $SourceComfyDir "ComfyUI\$dir")) | Out-Null
    }
    $approved = @('python_embeded\python.exe', 'ComfyUI\main.py', 'ComfyUI\comfy\module.py',
                  "ComfyUI\custom_nodes\$node\__init__.py")
    $private = @('ComfyUI\custom_nodes\unknown\__init__.py', 'ComfyUI\user\settings.json',
                 'ComfyUI\input\secret.jpg', 'ComfyUI\output\private.png', 'ComfyUI\models\extra.pth',
                 'ComfyUI\extra_model_paths.yaml', 'ComfyUI\.git\config', 'python_embeded\__pycache__\cache.pyc')
    foreach ($relative in $approved + $private) {
        $path = Join-Path $SourceComfyDir $relative
        [IO.Directory]::CreateDirectory((Split-Path $path)) | Out-Null
        [IO.File]::WriteAllText($path, 'fixture')
    }
    Copy-PortableRuntime $SourceComfyDir $ComfyDir
    Install-NodePack $node 'https://example.invalid' $hash
    foreach ($relative in $approved) {
        Assert-True ([IO.File]::Exists((Join-Path $ComfyDir $relative))) "Missing runtime file $relative"
    }
    foreach ($relative in $private) {
        Assert-True (-not [IO.File]::Exists((Join-Path $ComfyDir $relative))) "Copied unexpected file $relative"
    }
    Write-Host 'Provisioning checks passed.'
} finally {
    $resolved = (Resolve-Path -LiteralPath $temp).Path
    if ((Split-Path $resolved) -eq $PSScriptRoot -and (Split-Path $resolved -Leaf) -eq "fixtures $id") {
        Remove-Item -LiteralPath $resolved -Recurse -Force
    }
}
