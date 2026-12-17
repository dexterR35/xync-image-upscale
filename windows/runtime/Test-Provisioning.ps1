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
function Get-ShareFreeSpace($share) {
    $script:checkedShare = $share
    return 2GB
}

try {
    Test-InstallSpace '\\fixture\share\Xync' 3GB
    throw 'Skipped share free space check.'
} catch {
    if ($_.Exception.Message -notlike '*Not enough disk space*') { throw }
}
Assert-True ($checkedShare -eq '\\fixture\share') 'The free space check used the wrong UNC root.'

# Force curl into the local mock even when the network is available.
function curl.exe {
    $script:requests++
    $output = $args[[array]::IndexOf($args, '-o') + 1]
    if ($script:rejectRange) {
        if ($args -contains '-C') {
            $script:LASTEXITCODE = 22
            return
        }
        [IO.File]::WriteAllText($output, 'payload')
        $script:LASTEXITCODE = 0
        return
    }
    Assert-True ($args -contains '-C') 'Missing resume flag'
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
    Assert-True ((Get-RemainingBytes $target 8GB) -eq (8GB - 3)) 'Free space calculation ignored a partial model.'
    Get-File 'https://example.invalid' $target $hash 7
    Assert-True ($requests -eq 1 -and (Test-Hash $target $hash)) 'Partial file did not resume.'
    Assert-True ((Get-RemainingBytes $target 7) -eq 0) 'Free space calculation counted an installed model.'
    $archive = Join-Path $temp 'download\archive.zip'
    [IO.File]::Copy($fixture, "$archive.part")
    Get-File 'https://example.invalid' $archive $hash
    Assert-True ($requests -eq 1 -and (Test-Hash $archive $hash)) 'An already complete ZIP issued a range request.'
    $failedZip = Join-Path $temp 'download\range.zip'
    [IO.File]::WriteAllText("$failedZip.part", 'corrupt')
    $rejectRange = $true
    Get-File 'https://example.invalid' $failedZip $hash
    $rejectRange = $false
    Assert-True ($requests -eq 3 -and (Test-Hash $failedZip $hash)) 'A rejected ZIP range did not retry from scratch.'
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
    $stale = New-InstallStage $temp
    [IO.File]::WriteAllText((Join-Path $stale 'unrelated.txt'), 'preserved')
    $work = New-InstallStage $temp
    Assert-True ($work -ne $stale) 'A staging folder was reused.'
    $stage = Join-Path $work 'ComfyUI_windows_portable'
    Copy-PortableRuntime $SourceComfyDir $stage
    Assert-True (Test-PortableRuntime $stage) 'The copied runtime was incomplete.'
    [IO.Directory]::CreateDirectory($ComfyDir) | Out-Null
    $permissions = Get-Acl -LiteralPath $ComfyDir
    $permissions.SetAccessRuleProtection($true, $true)
    Set-Acl -LiteralPath $ComfyDir -AclObject $permissions
    $before = (Get-Acl -LiteralPath $ComfyDir).Sddl
    Move-StagedDirectory $stage $ComfyDir
    Remove-InstallStage $temp $work
    Assert-True (-not [IO.Directory]::Exists($work)) 'The current stage was not cleaned up.'
    Assert-True ([IO.File]::Exists((Join-Path $stale 'unrelated.txt'))) 'Another staging folder was touched.'
    Assert-True ((Get-Acl -LiteralPath $ComfyDir).Sddl -eq $before) 'Lost existing folder permissions.'
    Assert-True ((Test-PortableRuntime $ComfyDir) -and -not [IO.Directory]::Exists($stage)) 'Custom runtime directory was nested or misplaced.'
    $other = Join-Path $temp 'other'
    [IO.Directory]::CreateDirectory($other) | Out-Null
    [IO.File]::WriteAllText((Join-Path $other 'unrelated.txt'), 'preserved')
    try {
        Move-StagedDirectory $ComfyDir $other
        throw 'Overwrote an unrelated installation!'
    } catch {
        if ($_.Exception.Message -notlike '*destination is not empty*') { throw }
    }
    Assert-True ([IO.File]::Exists((Join-Path $other 'unrelated.txt'))) 'An occupied target was modified.'
    $oldNode = Join-Path $ComfyDir ".xync-$node"
    [IO.Directory]::CreateDirectory($oldNode) | Out-Null
    [IO.File]::WriteAllText((Join-Path $oldNode 'stale.py'), 'preserved')
    Install-NodePack $node 'https://example.invalid' $hash
    Assert-True ([IO.File]::Exists((Join-Path $oldNode 'stale.py'))) 'Overwrote an old node folder.'
    Assert-True (-not [IO.File]::Exists((Join-Path $ComfyDir "ComfyUI\custom_nodes\$node\stale.py"))) 'Installed stale node code.'
    [IO.Directory]::CreateDirectory($Downloads) | Out-Null
    $zip = Join-Path $Downloads 'MiniNode.zip'
    $package = Join-Path $temp ('MiniNode-' + ('a' * 40))
    [IO.Directory]::CreateDirectory($package) | Out-Null
    [IO.File]::WriteAllText((Join-Path $package '__init__.py'), 'fixture')
    Compress-Archive -LiteralPath $package -DestinationPath $zip
    $zipHash = (Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash
    Install-NodePack 'MiniNode' 'https://example.invalid' $zipHash
    Assert-True ([IO.File]::Exists((Join-Path $ComfyDir 'ComfyUI\custom_nodes\MiniNode\__init__.py'))) 'The ZIP installed at the wrong level.'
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
