# Build a per-user Windows x64 bootstrapper. All generated files stay in .install/build and dist.
[CmdletBinding()]
param([switch]$Test, [switch]$PackageOnly, [switch]$SignedDesktop, [string]$ReleaseVersion = $env:XYNC_VERSION)
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot
$build = Join-Path $root '.install\build'
$dist = Join-Path $root 'dist'
$csc = Join-Path $env:SystemRoot 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
New-Item -ItemType Directory -Force $build, $dist | Out-Null
if (-not (Test-Path -LiteralPath $csc)) { throw 'Install .NET Framework 4.8 on x64 Windows.' }

function Build-Executable($file, $sources, $flags) {
    & $csc /nologo /target:exe /platform:x64 /optimize+ /codepage:65001 "/out:$file" @flags @sources
    if ($LASTEXITCODE) { throw "Compilation failed for $file" }
}

# A hosted builder has no GPU. PackageOnly affects this build step only, never
# the installed preflight or the CUDA probe in the desktop app.
if (!$ReleaseVersion) { $ReleaseVersion = '1.0.5' }
if ($ReleaseVersion -cnotmatch '\A(0|[1-9][0-9]{0,4})\.(0|[1-9][0-9]{0,4})\.(0|[1-9][0-9]{0,4})\z' -or
    ($ReleaseVersion.Split('.') | Where-Object { [int]$_ -gt 65534 })) { throw 'Expected a three-part release version.' }
$template = Get-Content -LiteralPath "$PSScriptRoot\shared\Version.cs" -Raw
$versionFile = Join-Path $build 'Version.cs'
$template -replace '\d+\.\d+\.\d+\.0"', ($ReleaseVersion + '.0"') | Set-Content -LiteralPath $versionFile -Encoding UTF8
$publicKey = Join-Path $root 'release\update-key.xml'
if (-not (Test-Path -LiteralPath $publicKey)) { throw 'Missing update verification key.' }
$keyFlag = "/resource:$publicKey,update-key.xml"
$hardware = Join-Path $PSScriptRoot 'shared\Hardware.cs'
$probe = Join-Path $build 'HardwareCheck.exe'
Build-Executable $probe @($hardware, "$PSScriptRoot\Probe.cs") @()
if (!$PackageOnly) {
    & $probe
    if ($LASTEXITCODE) { throw 'CUDA preflight failed. Build stopped.' }
}
if ($Test) {
    $tests = @(Get-ChildItem "$PSScriptRoot\tests\Hardware*.cs" -File | ForEach-Object FullName)
    if (-not $tests.Count) { throw 'Missing hardware tests' }
    Build-Executable "$build\HardwareTests.exe" (@($hardware) + $tests) @()
    $modes = @('--hidden')
    if (!$PackageOnly) { $modes += '--live' }
    foreach ($mode in $modes) {
        & "$build\HardwareTests.exe" $mode
        if ($LASTEXITCODE) { throw "Hardware gate tests failed ($mode)." }
    }
    & "$PSScriptRoot\runtime\Test-Provisioning.ps1"
    & "$PSScriptRoot\runtime\Test-Server.ps1"
}

$version = '1.0.2903.40'
$sdkHash = 'EF128016DD1E51C59178C827ED5B8AA3322C57AFA8675D930F8109505542AD74'
$sdkZip = "$build\webview2.zip"
if (-not (Test-Path $sdkZip) -or (Get-FileHash $sdkZip).Hash -ne $sdkHash) {
    & curl.exe -fsSL --retry 3 --proto '=https' -o "$sdkZip.part" "https://api.nuget.org/v3-flatcontainer/microsoft.web.webview2/$version/microsoft.web.webview2.$version.nupkg"
    if ($LASTEXITCODE -or (Get-FileHash "$sdkZip.part").Hash -ne $sdkHash) { throw 'Unable to verify Microsoft WebView2 SDK.' }
    Move-Item -LiteralPath "$sdkZip.part" -Destination $sdkZip -Force
}

$sdk = "$build\webview2"
Expand-Archive -LiteralPath $sdkZip -DestinationPath $sdk -Force
$common = @(Get-ChildItem "$PSScriptRoot\shared\*.cs" -File | Where-Object Name -ne 'Version.cs' | ForEach-Object FullName) + @($versionFile)
if ($Test) {
    $updateSources = $common + @("$PSScriptRoot\desktop\UpdateService.cs","$PSScriptRoot\setup\AppUpdate.cs","$PSScriptRoot\tests\UpdateTests.cs")
    Build-Executable "$build\UpdateTests.exe" $updateSources @('/r:System.Net.Http.dll','/r:System.Web.Extensions.dll',
        '/r:System.IO.Compression.dll','/r:System.IO.Compression.FileSystem.dll','/r:System.Drawing.dll','/r:System.Windows.Forms.dll','/define:UPDATE_TESTS',$keyFlag)
    & "$build\UpdateTests.exe"
    if ($LASTEXITCODE) { throw 'Update tests failed.' }
}
$icon = "$build\Xync.ico"
Build-Executable "$build\IconBuilder.exe" @("$PSScriptRoot\Icon.cs") @('/r:System.Drawing.dll')
& "$build\IconBuilder.exe" $icon
if ($LASTEXITCODE) { throw 'Icon generation failed.' }
$manifest = Join-Path $build 'app.manifest'
(Get-Content -LiteralPath "$PSScriptRoot\app.manifest" -Raw).Replace('@VERSION@', $ReleaseVersion) |
    Set-Content -LiteralPath $manifest -Encoding UTF8
$flags = @('/target:winexe', $keyFlag, "/win32icon:$icon", "/win32manifest:$manifest",
           '/r:System.Drawing.dll','/r:System.Windows.Forms.dll','/r:System.Net.Http.dll','/r:System.Web.Extensions.dll')
$webview = @("$sdk\lib\net462\Microsoft.Web.WebView2.Core.dll", "$sdk\lib\net462\Microsoft.Web.WebView2.WinForms.dll")
$desktop = @(Get-ChildItem "$PSScriptRoot\desktop\*.cs" -File | ForEach-Object FullName)
$hostExe = "$build\Xync Upscale.exe"
if ($SignedDesktop) {
    $signed = "$root\signed\Xync Upscale.exe"
    & "$root\release\signpath\Test-Authenticode.ps1" -Signed $signed -Original "$root\unsigned\Xync Upscale.exe" -Version $ReleaseVersion -CertificateSHA256 $env:SIGNPATH_CERT_SHA256
    Copy-Item -LiteralPath $signed -Destination $hostExe -Force
} else {
    Build-Executable $hostExe ($common + $desktop) ($flags + @($webview | ForEach-Object { "/r:$_" }))
}

# Allowlist deployment files. Do not copy model caches, logs, user images or unrelated repository files.
Add-Type -AssemblyName System.IO.Compression.FileSystem
$payload = "$build\payload.zip"
$stream = [IO.File]::Create($payload)
function Add-PayloadFile($source, $name) {
    [IO.Compression.ZipFileExtensions]::CreateEntryFromFile($archive, $source, $name.Replace('\','/')) | Out-Null
}
try {
    $archive = New-Object IO.Compression.ZipArchive($stream, [IO.Compression.ZipArchiveMode]::Create)
    foreach ($file in @('LICENSE','image_exports.py','modelhub.py','photo_edits.py','previews.py',
            'server.py','video_studio.py','workspace.py','install.ps1','install-avif.ps1','install-hash.ps1','models.json',
            'video-models.json','comfy_nodes\xync_chroma\__init__.py','CHANGELOG.md')) {
        Add-PayloadFile "$root\$file" $file
    }
    # Screenshots and maintainer instructions stay in the tagged source.
    $source = "https://github.com/dexterR35/xync-image-upscale/blob/v$ReleaseVersion"
    $readme = Get-Content -Raw -Encoding UTF8 -LiteralPath "$root\README.md"
    $readme = $readme -replace '!\[([^\]]+)\]\(docs/screenshots/', ('[$1](' + $source + '/docs/screenshots/')
    $readme.Replace('](release/README.md)', "]($source/release/README.md)") |
        Set-Content -LiteralPath "$build\README.md" -Encoding UTF8
    Add-PayloadFile "$build\README.md" 'README.md'
    $sourceNotice = Join-Path $build 'SOURCE.txt'
    @("Xync Upscale $ReleaseVersion - GPL-3.0-only. See LICENSE. No warranty.",
      "Corresponding source and build scripts: https://github.com/dexterR35/xync-image-upscale/tree/v$ReleaseVersion",
      "Third-party terms: docs/THIRD-PARTY-NOTICES.md and docs/MODEL-LICENSES.md") |
        Set-Content -LiteralPath $sourceNotice -Encoding ASCII
    Add-PayloadFile $sourceNotice 'SOURCE.txt'
    foreach ($file in 'MODEL-LICENSES.md','THIRD-PARTY-NOTICES.md','CODE-SIGNING.md','PRIVACY.md',
            'licenses\av1gpu-LICENSE.txt','licenses\av1gpu-THIRD-PARTY-NOTICES.md') {
        Add-PayloadFile "$root\docs\$file" "docs\$file"
    }
    foreach ($dir in 'web','workflows') {
        Get-ChildItem "$root\$dir" -File | Where-Object Extension -in '.js','.css','.html','.json' | ForEach-Object {
            Add-PayloadFile $_.FullName "$dir\$($_.Name)"
        }
    }
    foreach ($file in ($webview + @($hostExe,"$sdk\runtimes\win-x64\native\WebView2Loader.dll"))) {
        Add-PayloadFile $file (Split-Path $file -Leaf)
    }
    foreach ($file in 'LICENSE.txt','NOTICE.txt') { Add-PayloadFile "$sdk\$file" "WebView2-$file" }
    foreach ($file in 'WebView.ps1','Uninstall.ps1') { Add-PayloadFile "$PSScriptRoot\setup\$file" $file }
    Add-PayloadFile "$PSScriptRoot\README.md" "windows\README.md"
} finally {
    if ($archive) { $archive.Dispose() }
    $stream.Dispose()
}
if ($Test) {
    & "$build\UpdateTests.exe" --payload $payload
    if ($LASTEXITCODE) { throw 'App-only upgrade test failed.' }
}

$setup = @(Get-ChildItem "$PSScriptRoot\setup\*.cs" -File | ForEach-Object FullName)
$installer = "$dist\Xync-Upscale-Setup-x64.exe"
Build-Executable $installer ($common + $setup + "$PSScriptRoot\desktop\ChildJob.cs") ($flags + @(
    '/define:SETUP', '/r:Microsoft.CSharp.dll', '/r:System.IO.Compression.dll', '/r:System.IO.Compression.FileSystem.dll', "/resource:$payload,payload"))
foreach ($binary in $installer,$hostExe) {
    $info = (Get-Item -LiteralPath $binary).VersionInfo
    if ($info.ProductName -cne 'Xync Upscale' -or $info.CompanyName -cne 'Xync' -or
        $info.ProductVersion -cne "$ReleaseVersion.0" -or $info.FileVersion -cne "$ReleaseVersion.0" -or
        $info.OriginalFilename -cne (Split-Path $binary -Leaf) -or
        [Reflection.AssemblyName]::GetAssemblyName($binary).Version.ToString(3) -ne $ReleaseVersion) {
        throw "Version mismatch in $binary"
    }
}
$hash = (Get-FileHash -LiteralPath $installer).Hash.ToLowerInvariant()
"$hash  $(Split-Path $installer -Leaf)" | Set-Content -LiteralPath "$installer.sha256" -Encoding ASCII
Write-Host "Built $installer ($hash)"
if ($Test) {
    & "$PSScriptRoot\tests\Test-Signing.ps1" -Installer $installer -ReleaseVersion $ReleaseVersion
    $target = Join-Path $build ("negative-" + [guid]::NewGuid().ToString('N') + "\Xync Upscale")
    $start = New-Object Diagnostics.ProcessStartInfo
    $start.FileName = $installer
    $start.Arguments = '--quiet "--dir=' + $target + '"'
    $start.UseShellExecute = $false
    $start.CreateNoWindow = $true
    $start.EnvironmentVariables['CUDA_VISIBLE_DEVICES'] = '-1'
    $check = [Diagnostics.Process]::Start($start)
    $check.WaitForExit()
    if ($check.ExitCode -ne 2 -or (Test-Path -LiteralPath $target)) { throw 'Negative setup test failed.' }
    Write-Host 'PASS Installer refused the GPU-masked process without writing an installation.'
}
