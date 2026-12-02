# Install only the GPU exporter, without starting ComfyUI or using the GPU.
$ErrorActionPreference = 'Stop'
$directory = Join-Path $PSScriptRoot '.runtime\av1gpu-0.13.0'
$program = Join-Path $directory 'av1gpu.exe'
$library = Join-Path $directory 'nvjpeg64_12.dll'
if ((Test-Path -LiteralPath $program) -and (Test-Path -LiteralPath $library)) { return }

$url = 'https://github.com/maddog107/av1gpu/releases/download/v0.13.0/av1gpu-0.13.0-windows-x86_64-cuda12.zip'
$sha = 'bf61f2483886b4042e9c7c7f1e78a37bfb4a5547f6fd682dc117707bd81b5dfa'
$zip = [IO.Path]::GetTempFileName()
try {
    & curl.exe -fsSL --retry 3 -o $zip $url
    if ($LASTEXITCODE -ne 0) { throw 'Could not download the AVIF encoder.' }
    if ((Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash -ne $sha) { throw 'Invalid AVIF encoder checksum.' }
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $archive = [IO.Compression.ZipFile]::OpenRead($zip)
    try {
        New-Item -ItemType Directory -Force $directory | Out-Null
        foreach ($name in @('nvjpeg64_12.dll', 'av1gpu.exe')) {
            $entry = $archive.Entries | Where-Object Name -eq $name | Select-Object -First 1
            if (-not $entry) { throw "Missing $name in AVIF encoder package." }
            $target = Join-Path $directory $name
            [IO.Compression.ZipFileExtensions]::ExtractToFile($entry, "$target.part", $true)
            Move-Item -Force -LiteralPath "$target.part" -Destination $target
        }
    } finally { $archive.Dispose() }
} finally { Remove-Item -LiteralPath $zip -ErrorAction SilentlyContinue }
