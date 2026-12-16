# Install only the GPU exporter, without starting ComfyUI or using the GPU.
param([string]$SourceRuntimeDir)
. (Join-Path $PSScriptRoot 'install-hash.ps1')
$ErrorActionPreference = 'Stop'
$directory = Join-Path $PSScriptRoot '.runtime\av1gpu-0.13.0'
$files = @{
    'av1gpu.exe' = 'df2307d33100b745dd814b2140243b01e3feaa3fe5a1eb8a0874f9714614a68b'
    'nvjpeg64_12.dll' = '26559f5319f6b947912daded08680ab248d5af7867529402af050b38b53193ff'
}
function Test-AvifBinaries($folder) {
    foreach ($name in $files.Keys) {
        $file = Join-Path $folder $name
        if (-not [IO.File]::Exists($file) -or (Get-InstallHash $file) -ne $files[$name]) {
            return $false
        }
    }
    return $true
}
if (Test-AvifBinaries $directory) { return }
if ($SourceRuntimeDir) {
    $source = Join-Path $SourceRuntimeDir 'av1gpu-0.13.0'
    if (Test-AvifBinaries $source) {
        [IO.Directory]::CreateDirectory($directory) | Out-Null
        foreach ($name in $files.Keys) {
            [IO.File]::Copy((Join-Path $source $name), (Join-Path $directory $name), $true)
        }
        return
    }
}

$url = 'https://github.com/maddog107/av1gpu/releases/download/v0.13.0/av1gpu-0.13.0-windows-x86_64-cuda12.zip'
$sha = 'bf61f2483886b4042e9c7c7f1e78a37bfb4a5547f6fd682dc117707bd81b5dfa'
$zip = [IO.Path]::GetTempFileName()
try {
    & curl.exe --proto '=https' -fL --connect-timeout 30 --progress-bar --retry 3 -o $zip $url
    if ($LASTEXITCODE -ne 0) { throw 'Could not download the AVIF encoder.' }
    if ((Get-InstallHash $zip) -ne $sha) { throw 'Invalid AVIF encoder checksum.' }
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $archive = [IO.Compression.ZipFile]::OpenRead($zip)
    try {
        New-Item -ItemType Directory -Force $directory | Out-Null
        foreach ($name in $files.Keys) {
            $entry = $archive.Entries | Where-Object Name -eq $name | Select-Object -First 1
            if (-not $entry) { throw "Missing $name in AVIF encoder package." }
            $target = Join-Path $directory $name
            [IO.Compression.ZipFileExtensions]::ExtractToFile($entry, "$target.part", $true)
            Move-Item -Force -LiteralPath "$target.part" -Destination $target
        }
    } finally { $archive.Dispose() }
} finally { Remove-Item -LiteralPath $zip -ErrorAction SilentlyContinue }
