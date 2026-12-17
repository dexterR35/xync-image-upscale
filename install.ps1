<#
  Xync-image-upscale first-time installer.

  Sets up everything Xync-image-upscale needs, skipping anything already present:
    1. ComfyUI Portable (NVIDIA)         -> ..\ComfyUI_windows_portable_nvidia\ComfyUI_windows_portable
    2. Kandinsky ImageSR 2.0 node pack   -> ComfyUI\custom_nodes\ComfyUI-Kandinsky-ImageSR2
    3. Models (SHA-256 verified):
         kandinsky-imagesr-2.0-bf16.safetensors  (7.96 GB, full quality)  -> models\diffusion_models
         ae.safetensors                          (0.34 GB, FLUX.1 VAE)    -> models\vae
         kandinsky-imagesr-2.0-int8-convrot      (4.03 GB, optional, for 12 GB GPUs)

  Usage (from Install.bat or PowerShell):
    install.ps1                 Normal install. Asks about the optional INT8 model on GPUs under 14 GB.
    install.ps1 -IncludeInt8    Also download the INT8 model without asking.
    install.ps1 -SkipInt8       Never download the INT8 model.
    install.ps1 -IncludeRSFNet Install the academic and non-commercial RSFNet retouch model.
    install.ps1 -IncludeDeMoE  Install the non-commercial DeMoE deblur model and examples.
    install.ps1 -IncludeVideo Install RelayVSR 2× and 4× and the NVIDIA RTX HDR nodes.
    install.ps1 -Verify         Also re-check SHA-256 of models that are already present.
    install.ps1 -ComfyDir PATH  Use a different ComfyUI Portable folder (same as UPSCALE_COMFY_DIR).
    -Desktop is reserved for Xync Setup after native CUDA preflight. The optional
    -SourceComfyDir and -SourceRuntimeDir must point to a trusted local install.
#>
param(
    [string]$ComfyDir = $env:UPSCALE_COMFY_DIR,
    [switch]$IncludeInt8,
    [switch]$SkipInt8,
    [switch]$IncludeRSFNet,
    [switch]$IncludeDeMoE,
    [switch]$IncludeVideo,
    [switch]$Verify,
    [switch]$Desktop,
    [string]$SourceComfyDir,
    [string]$SourceRuntimeDir
)

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"   # Invoke-WebRequest is very slow with the progress bar on PS 5.1
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

$Root = $PSScriptRoot
. (Join-Path $Root "install-hash.ps1")
if ($Desktop) {
    if ($env:XYNC_CUDA_VERIFIED -ne "1" -or -not $ComfyDir) {
        throw "Run Xync Upscale Setup to check CUDA compatibility before desktop installation."
    }
    if ([IO.Path]::GetFullPath($ComfyDir) -ne [IO.Path]::GetFullPath((Join-Path $Root "..\ComfyUI_windows_portable"))) {
        throw "Desktop setup requires its own ComfyUI_windows_portable directory."
    }
    $Verify = $true
    $SkipInt8 = $true
} elseif ($SourceComfyDir -or $SourceRuntimeDir) {
    throw "Source directories are only supported by Xync Upscale Setup."
}
if (-not $ComfyDir) { $ComfyDir = Join-Path $Root "..\ComfyUI_windows_portable_nvidia\ComfyUI_windows_portable" }
$ComfyDir = [IO.Path]::GetFullPath($ComfyDir)
if ($ComfyDir.TrimEnd('\') -eq [IO.Path]::GetPathRoot($ComfyDir).TrimEnd('\')) { throw "Choose a ComfyUI Portable folder below the drive root." }
$ComfyDir = $ComfyDir.TrimEnd('\')
$Downloads = Join-Path $Root ".install"
$Python = Join-Path $ComfyDir "python_embeded\python.exe"
$pip = @("-s", "-m", "pip")
if ($Desktop) { $pip += @("--isolated", "--disable-pip-version-check", "--no-cache-dir") }
$pip += @("install", "--no-warn-script-location")

# Both official Windows builds must stay in sync with shared/Hardware.cs.
$cu126 = $Desktop -and $env:XYNC_CUDA_BUILD -eq "cu126"
$ComfyUrl = "https://github.com/Comfy-Org/ComfyUI/releases/download/v0.47.0/ComfyUI_windows_portable_nvidia.7z"
$ComfySha = "8ab3f3f22161689436befe60fcc127a306577ab4eec3b524d0ef6ecd1aed8153"
$ComfySize = 2107960067
if ($cu126) {
    $ComfyUrl = "https://github.com/Comfy-Org/ComfyUI/releases/download/v0.47.0/ComfyUI_windows_portable_nvidia_cu126.7z"
    $ComfySha = "62c91355ce9e69615ed3d9eac1fa84e59c1935d5a678610dd7f628121c4b82d9"
    $ComfySize = 1999512675
}
$NodeUrl = "https://codeload.github.com/NidAll/ComfyUI-Kandinsky-ImageSR2/zip/9babb2e8287bc2fefd7b975825925318fba1414f"
$NodeSha = "2cb1f979bf997479361e48311977a22189f720d7b6dbab83d4157e519dee96a5"
$SevenZipUrl = "https://github.com/ip7z/7zip/releases/download/26.06/7zr.exe"
$SevenZipSha = "e80db2dad715a6c5adabe292d31ed54e11f4e9b99ca349827b50573b175891bc"

# Share the core manifest with the app's model manager.
$entries = Get-Content -LiteralPath (Join-Path $Root "models.json") -Raw | ConvertFrom-Json
if ($IncludeVideo) {
    $entries += (Get-Content -LiteralPath (Join-Path $Root "video-models.json") -Raw | ConvertFrom-Json)
}
$Models = @()
$PhotoModels = @()
foreach ($entry in $entries) {
    $model = @{ Name = Split-Path $entry.path -Leaf; Size = $entry.size; Sha = $entry.sha256; Url = $entry.url }
    if ($entry.app) {
        $PhotoModels += $model
    } else {
        $model.Folder = Split-Path $entry.path -Parent
        $Models += $model
    }
}
$Models += @{
    Name = "kandinsky-imagesr-2.0-int8-convrot.safetensors"; Folder = "diffusion_models"; Size = 4032334688; Optional = $true
    Sha = "fcc47f8ec15c32a1241acb5254b8a473b4ce4b7c59e4a1d9c5e6b383178e4b49"
    Url = "https://huggingface.co/NidAll/Kandinsky-ImageSR-2.0-ComfyUI/resolve/main/kandinsky-imagesr-2.0-int8-convrot.safetensors"
}
if ($IncludeRSFNet) {
    $PhotoModels += @{
        Name = "RSFNet_map_fivek_zas.pth"; Size = 64569318
        Sha = "9d343542ca311fb7eb868fc8c14eb24a76faa91e3eb4f8ae6468dd8de76b8118"
        Url = "https://huggingface.co/Vicky0522/RSFNet-models/resolve/main/RSFNet_map_fivek_zas.pth"
    }
}
if ($IncludeDeMoE) {
    $code = "https://raw.githubusercontent.com/cidautai/DeMoE/b94965eff1889f99ed570cacd057d6501b1a1814"
    $examples = "https://huggingface.co/spaces/Cidaut/DeMoE/resolve/3b1c7ee3f5465137533eb19c56619b9fe6466735/examples"
    $PhotoModels += @(
        @{ Name="DeMoE.pt"; Size=80848778; Sha="5b0aef148ffcb1a5572b4da6cbd33f86ed2e18639db28b46838aae46bcd011a5"; Url="https://huggingface.co/Cidaut/DeMoE/resolve/af92959bafe437a32caefe312c5b897fdd5eab66/DeMoE.pt" },
        @{ Name="DeMoE.py"; Size=4722; Sha="9052afa02cc8dc6e2d990ecf7356a0b4a994c85e5b6c8d665ddab9c73bf3030e"; Url="$code/archs/DeMoE.py" },
        @{ Name="arch_model.py"; Size=3759; Sha="1bbfa0bfcca0905b41b3bfd4cb7053b2c77ee6a2e6d34a320f494de34e15a8b6"; Url="$code/archs/arch_model.py" },
        @{ Name="arch_util.py"; Size=2596; Sha="4c1907331b1e74990b814030401c8435977116f46ddb1cbfca48cf6636f147d3"; Url="$code/archs/arch_util.py" },
        @{ Name="moeblocks.py"; Size=2412; Sha="c07ee117e413fd4ee9fbddfee63adb68bb3c220aa0da391250df6165441c372d"; Url="$code/archs/moeblocks.py" },
        @{ Name="LICENSE"; Size=20938; Sha="47af901517d801751c0477a055c61ee18d571eddf73acc8d5423a83f56fcce57"; Url="$code/LICENSE" },
        @{ Name="defocus.png"; Size=7215582; Sha="0f15ee1e9e132a78121d30807ac736ef2002bdfca77d3b6d6f12f7c917477b1b"; Url="$examples/defocus/1P0A1811.png" },
        @{ Name="low_light.png"; Size=246053; Sha="c566978dafd3282daa3f00e3366444f5acd96eedd4855d88f8b109289e7a7d31"; Url="$examples/low_light/0031.png" },
        @{ Name="global_motion.png"; Size=482386; Sha="ac968c8d9d6a584822bdbee6648414a4f8d39e93bfd4896b7a07f8afcd6d2757"; Url="$examples/global_motion/blur_4.png" },
        @{ Name="synth_global_motion.png"; Size=984345; Sha="5df0bf03ebcf840862de3f50a41e5f849075d61ad8584831a05278fd3583b914"; Url="$examples/synth_global_motion/000050.png" },
        @{ Name="local_motion.png"; Size=3467683; Sha="a873478349366796559b7d9c934d66bfa24a496197cf23b465c55d7a39efddd3"; Url="$examples/local_motion/12_blur.png" }
    ) | ForEach-Object { $_.Name = "demoe\$($_.Name)"; $_ }
}

function Step($text) { Write-Host ""; Write-Host "== $text" -ForegroundColor Magenta }
function Ok($text) { Write-Host "   [ok] $text" -ForegroundColor Green }
function Info($text) { Write-Host "   $text" }
function Warn($text) { Write-Host "   [!] $text" -ForegroundColor Yellow }
function Fail($text) { Write-Host ""; Write-Host "   [x] $text" -ForegroundColor Red; exit 1 }
function GB($bytes) { "{0:N2} GB" -f ($bytes / 1GB) }

function Test-Hash($path, $sha) {
    Info "Checking SHA-256 of $(Split-Path $path -Leaf)..."
    return (Get-InstallHash $path) -eq $sha
}

function Get-File($url, $target, $sha, [long]$size = 0, $source = $null) {
    # Never publish an unverified archive or model. Retain partial HTTP downloads
    # after a network failure so the next run of Setup can resume.
    if ($sha -notmatch '^[a-f0-9]{64}$') { Fail "No SHA-256 for $target." }
    if ((Test-Path -LiteralPath $target -PathType Leaf) -and (Test-Hash $target $sha)) { return }
    $part = "$target.part"
    [IO.Directory]::CreateDirectory((Split-Path $target)) | Out-Null
    $saved = if ([IO.File]::Exists($part)) { (Get-Item -LiteralPath $part).Length } else { 0 }
    # A node ZIP has no declared length. A previous run may already have
    # received all of it, in which case a new range request can fail with 416.
    if ($saved -gt 0 -and $saved -ge $size) {
        if (($size -eq 0 -or $saved -eq $size) -and (Test-Hash $part $sha)) {
            Move-Item -Force -LiteralPath $part -Destination $target
            return
        }
        if ($size -gt 0) { Remove-Item -Force -LiteralPath $part }
    }
    if ($source -and [IO.File]::Exists($source) -and (Get-Item -LiteralPath $source).Length -eq $size) {
        Info "Copying $(Split-Path $target -Leaf) from the local installation..."
        [IO.File]::Copy($source, $part, $true)
        if (Test-Hash $part $sha) {
            Move-Item -Force -LiteralPath $part -Destination $target
            return
        }
        Warn "Local copy failed verification. Downloading a clean copy."
        Remove-Item -Force -LiteralPath $part
    }
    Info "Downloading $(Split-Path $target -Leaf)..."
    $options = @("--disable", "--proto", "=https", "-L", "--fail", "--connect-timeout", "30", "--speed-time", "120", "--speed-limit", "1024",
                 "--retry", "5", "--retry-delay", "3", "--progress-bar", "-o", $part)
    & curl.exe @options -C - $url
    # curl --fail maps a rejected range (HTTP 416) to exit 22, including
    # a corrupt node ZIP whose full length was unknown before downloading.
    if ($LASTEXITCODE -eq 33 -or ($LASTEXITCODE -eq 22 -and $size -eq 0 -and $saved -gt 0)) {
        & curl.exe @options $url
    }
    if ($LASTEXITCODE -ne 0) { Fail "Download failed (curl exit $LASTEXITCODE). Run setup again to resume. $url" }
    if (($size -gt 0 -and (Get-Item -LiteralPath $part).Length -ne $size) -or -not (Test-Hash $part $sha)) {
        Remove-Item -Force -LiteralPath $part
        Fail "$(Split-Path $target -Leaf) failed verification. Run setup again."
    }
    Move-Item -Force -LiteralPath $part -Destination $target
}

function Get-RemainingBytes($file, [long]$size) {
    if ([IO.File]::Exists($file) -and (Get-Item -LiteralPath $file).Length -eq $size) { return 0L }
    if ([IO.File]::Exists("$file.part")) {
        return [Math]::Max(0L, $size - (Get-Item -LiteralPath "$file.part").Length)
    }
    return $size
}

function Get-ShareFreeSpace($share) {
    # FileSystemObject accepts a UNC share without mapping a drive letter.
    return (New-Object -ComObject Scripting.FileSystemObject).GetDrive($share).AvailableSpace
}

function Test-InstallSpace($folder, [long]$needed) {
    $volume = [IO.Path]::GetPathRoot($folder)
    if ($volume.StartsWith('\\')) {
        try { $free = Get-ShareFreeSpace $volume }
        catch {
            Warn "Could not check free space on $volume. Allow about $(GB ($needed + 1GB))."
            return
        }
    } else {
        $free = (Get-PSDrive -Name $volume.Substring(0, 1)).Free
    }
    Info "Needs about $(GB $needed) free; $volume has $(GB $free)."
    if ($needed -gt 0 -and $free -lt ($needed + 1GB)) {
        Fail "Not enough disk space on $volume. Free up at least $(GB ($needed + 1GB - $free)) and run again."
    }
}

function Test-PortableRuntime($folder) {
    return [IO.File]::Exists((Join-Path $folder 'python_embeded\python.exe')) -and
        [IO.File]::Exists((Join-Path $folder 'ComfyUI\main.py'))
}

function New-InstallStage($parent) {
    # Never merge files left by another install or an interrupted extraction.
    [IO.Directory]::CreateDirectory($parent) | Out-Null
    $folder = Join-Path $parent ('.xync-' + [guid]::NewGuid().ToString('N'))
    return (New-Item -ItemType Directory -Path $folder -ErrorAction Stop).FullName
}

function Remove-InstallStage($parent, $folder) {
    try {
        $stage = Get-Item -LiteralPath $folder -Force -ErrorAction Stop
        if ($stage.Name -notmatch '\A\.xync-[0-9a-f]{32}\z' -or
            $stage.Parent.FullName.TrimEnd('\') -ne [IO.Path]::GetFullPath($parent).TrimEnd('\') -or
            ($stage.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            throw "Unexpected staging path."
        }
        Remove-Item -LiteralPath $stage.FullName -Recurse -Force -ErrorAction Stop
    } catch { Warn "Could not clean up staging folder $folder. $($_.Exception.Message)" }
}

function Assert-InstallTarget($destination) {
    if ([IO.File]::Exists($destination)) { Fail "The destination is a file: $destination." }
    if ([IO.Directory]::Exists($destination)) {
        if ([IO.File]::GetAttributes($destination) -band [IO.FileAttributes]::ReparsePoint) {
            Fail "Choose a regular folder instead of a link: $destination."
        }
        if ([IO.Directory]::GetFileSystemEntries($destination).Length) {
            Fail "The destination is not empty. Check the existing files in $destination."
        }
    }
}

function Move-StagedDirectory($stage, $destination) {
    Assert-InstallTarget $destination
    if ([IO.Directory]::Exists($destination)) {
        # Preserve the selected folder's permissions. Non-recursive deletion
        # fails safely if a file appeared during extraction.
        Set-Acl -LiteralPath $stage -AclObject (Get-Acl -LiteralPath $destination)
        [IO.Directory]::Delete($destination, $false)
    }
    # Publish in one rename so a cancellation cannot leave half a runtime.
    [IO.Directory]::Move($stage, $destination)
}

function Copy-RuntimeFiles($source, $destination, [string[]]$files = @()) {
    # robocopy handles long embedded package paths. No junction traversal, no
    # mirror/delete, no copied permissions or shared writable model links.
    if (-not $files) { $files = @("/E") }
    & "$env:SystemRoot\System32\robocopy.exe" $source $destination @files /XJ /R:2 /W:2 /MT:8 /NFL /NDL /NJH /NJS /NP /XD __pycache__ .git /XF *.pyc
    if ($LASTEXITCODE -ge 8) { Fail "Could not copy $source (robocopy exit $LASTEXITCODE)." }
}

function Copy-PortableRuntime($source, $destination) {
    $engine = Join-Path $source "ComfyUI"
    $target = Join-Path $destination "ComfyUI"
    # Allowlist the engine's own code. User projects, settings, uploads, outputs,
    # arbitrary custom nodes and model collections belong to the old install.
    Info "Copying Python and CUDA libraries..."
    Copy-RuntimeFiles (Join-Path $source "python_embeded") (Join-Path $destination "python_embeded")
    Info "Copying ComfyUI..."
    Copy-RuntimeFiles $engine $target @("*.py", "alembic.ini", "LICENSE", ".comfy_environment", "pyproject.toml", "requirements.txt")
    foreach ($dir in "alembic_db", "api_server", "app", "blueprints", "comfy", "comfy_api", "comfy_api_nodes",
                     "comfy_config", "comfy_execution", "comfy_extras", "middleware", "utils") {
        Copy-RuntimeFiles (Join-Path $engine $dir) (Join-Path $target $dir)
    }
}

function Install-NodePack($name, $url, $sha) {
    $relative = "ComfyUI\custom_nodes\$name"
    $target = Join-Path $ComfyDir $relative
    if ([IO.File]::Exists((Join-Path $target "__init__.py"))) { Ok "$name already installed."; return }
    Assert-InstallTarget $target
    # Keep extraction and the final rename on the same volume even with a
    # custom ComfyUI folder on a different drive.
    $stage = New-InstallStage $ComfyDir
    try {
        $zip = $null
        if ($SourceComfyDir -and [IO.File]::Exists((Join-Path $SourceComfyDir "$relative\__init__.py"))) {
            Info "Copying $name..."
            $inner = Join-Path $stage $name
            Copy-RuntimeFiles (Join-Path $SourceComfyDir $relative) $inner
        } else {
            $zip = Join-Path $Downloads "$name.zip"
            Get-File $url $zip $sha
            Expand-Archive -LiteralPath $zip -DestinationPath $stage -Force
            $folders = @(Get-ChildItem -LiteralPath $stage -Directory)
            if ($folders.Count -ne 1) { Fail "Unexpected $name layout." }
            $inner = $folders[0].FullName
        }
        if (-not [IO.File]::Exists((Join-Path $inner "__init__.py"))) { Fail "Unexpected $name layout." }
        [IO.Directory]::CreateDirectory((Split-Path $target)) | Out-Null
        Move-StagedDirectory $inner $target
        if ($zip) { Remove-Item -LiteralPath $zip }
    } finally { Remove-InstallStage $ComfyDir $stage }
    Ok "$name installed."
}

Write-Host "Xync-image-upscale installer" -ForegroundColor Magenta
Info "ComfyUI folder: $ComfyDir"

# ---------- 1. Checks ----------
Step "Checking this PC"
if (-not (Get-Command curl.exe -ErrorAction SilentlyContinue)) { Fail "curl.exe was not found. Windows 10 1803 or newer is required." }

$vramGB = 0
$smi = Get-Command nvidia-smi.exe -ErrorAction SilentlyContinue
if ($Desktop) {
    Ok "Native CUDA preflight passed."
    foreach ($source in $SourceComfyDir, $SourceRuntimeDir) {
        if (-not $source) { continue }
        $src = [IO.Path]::GetFullPath($source).TrimEnd('\') + "\"
        $dest = [IO.Path]::GetFullPath((Join-Path $Root "..")).TrimEnd('\') + "\"
        if ($src.StartsWith($dest, [StringComparison]::OrdinalIgnoreCase) -or
            $dest.StartsWith($src, [StringComparison]::OrdinalIgnoreCase)) {
            Fail "The setup source and destination must be separate folders."
        }
    }
    if ($SourceComfyDir -and (-not [IO.File]::Exists((Join-Path $SourceComfyDir "python_embeded\python.exe")) -or
        -not [IO.File]::Exists((Join-Path $SourceComfyDir "ComfyUI\main.py")))) {
        Fail "The supplied ComfyUI Portable source is incomplete. Run setup without the local source."
    }
} elseif ($smi) {
    $gpu = (& nvidia-smi.exe --query-gpu=name,memory.total --format=csv,noheader,nounits | Select-Object -First 1)
    $name, $mem = $gpu -split ",\s*"
    $vramGB = [math]::Round([double]$mem / 1024, 1)
    Ok "GPU: $name ($vramGB GB)"
    if ($vramGB -lt 12) { Warn "Less than 12 GB of graphics memory. Use the INT8 model or small images." }
} else {
    Warn "nvidia-smi not found. An NVIDIA GPU with a current driver is required."
}

# Work out what still needs downloading so we can check disk space first.
$needComfy = -not (Test-PortableRuntime $ComfyDir)
if ($needComfy) { Assert-InstallTarget $ComfyDir }
$wantInt8 = $IncludeInt8.IsPresent
if (-not $wantInt8 -and -not $SkipInt8 -and $vramGB -gt 0 -and $vramGB -lt 14) {
    $answer = Read-Host "   Your GPU has $vramGB GB. Also download the smaller INT8 model (4 GB) as a fallback? [y/N]"
    $wantInt8 = $answer -match "^(y|yes)$"
}
$modelsToGet = @($Models | Where-Object { -not $_.Optional -or $wantInt8 })
$engineBytes = 0L
foreach ($model in $modelsToGet) {
    $file = Join-Path $ComfyDir "ComfyUI\models\$($model.Folder)\$($model.Name)"
    $engineBytes += Get-RemainingBytes $file $model.Size
}
$modelDirectory = Join-Path $Root ".runtime\models"
$appBytes = 0L
foreach ($model in $PhotoModels) {
    $appBytes += Get-RemainingBytes (Join-Path $modelDirectory $model.Name) $model.Size
}
if ($needComfy) {
    $engineBytes += 6GB
    if (-not $SourceComfyDir) {
        $archive = Join-Path $Downloads (Split-Path $ComfyUrl -Leaf)
        $appBytes += Get-RemainingBytes $archive $ComfySize
    }
}
if ([IO.Path]::GetPathRoot($ComfyDir) -eq [IO.Path]::GetPathRoot($Root)) {
    Test-InstallSpace $ComfyDir ($engineBytes + $appBytes)
} else {
    Test-InstallSpace $ComfyDir $engineBytes
    Test-InstallSpace $Root $appBytes
}

# ---------- 2. ComfyUI Portable ----------
Step "ComfyUI Portable"
if (-not $needComfy) {
    Ok "Already installed."
} else {
    # The archive has a fixed top-level name. Stage on the destination drive
    # so a custom -ComfyDir cannot overwrite a sibling portable installation.
    $parent = Split-Path $ComfyDir
    $work = New-InstallStage $parent
    try {
        $stage = Join-Path $work "ComfyUI_windows_portable"
        if ($SourceComfyDir) {
            Copy-PortableRuntime $SourceComfyDir $stage
        } else {
            Get-File $ComfyUrl $archive $ComfySha $ComfySize
            $seven = Join-Path $Downloads "7zr-26.06.exe"
            Get-File $SevenZipUrl $seven $SevenZipSha 600064
            Info "Extracting ComfyUI Portable..."
            & $seven x $archive "-o$work" -y | Out-Null
            if ($LASTEXITCODE -ne 0) { Fail "ComfyUI extraction failed. Check free disk space and run setup again." }
        }
        if (-not (Test-PortableRuntime $stage)) {
            Fail "The ComfyUI Portable layout is incomplete. Check your source and try again."
        }
        Move-StagedDirectory $stage $ComfyDir
    } finally { Remove-InstallStage $parent $work }
    if (-not $SourceComfyDir) { Remove-Item -LiteralPath $archive, $seven }
    Ok "Installed."
}

# ---------- 3. Kandinsky node pack ----------
Step "Kandinsky ImageSR 2.0 nodes"
Install-NodePack "ComfyUI-Kandinsky-ImageSR2" $NodeUrl $NodeSha

# comfy-kitchen ships with recent ComfyUI; the node pack needs 0.2.36 or newer.
$kitchen = & $Python -s -c "import importlib.metadata as m, importlib.util as u; print(m.version('comfy-kitchen') if u.find_spec('comfy_kitchen') else '0.0.0')"
if ($LASTEXITCODE -ne 0 -or -not $kitchen -or [version]($kitchen -replace '[^0-9.].*$', '') -lt [version]"0.2.36") {
    Info "Installing comfy-kitchen 0.2.36 or newer..."
    & $Python @pip "comfy-kitchen==0.2.42"
    if ($LASTEXITCODE -ne 0) { Fail "Could not install comfy-kitchen." }
}
Ok "comfy-kitchen $(& $Python -c "import importlib.metadata as m; print(m.version('comfy-kitchen'))")"

& $Python -s -c "import importlib.util as u; raise SystemExit(0 if u.find_spec('onnxruntime') else 1)"
if ($LASTEXITCODE -ne 0) {
    Info "Installing ONNX Runtime for DDColor..."
    & $Python @pip "onnxruntime==1.32.0"
    if ($LASTEXITCODE -ne 0) { Fail "Could not install ONNX Runtime." }
}
& $Python -s -c "import importlib.util as u; raise SystemExit(0 if u.find_spec('cv2') else 1)"
if ($LASTEXITCODE -ne 0) {
    Info "Installing OpenCV for photo editing..."
    & $Python @pip "opencv-python-headless==5.1.0.95"
    if ($LASTEXITCODE -ne 0) { Fail "Could not install OpenCV." }
}

if ($Desktop) {
    Step "Testing CUDA"
    # Exercise an actual kernel before downloading the large model checkpoints.
    & $Python -s -c @'
import torch, av, aiohttp, cv2, onnxruntime, PIL, safetensors
if not torch.cuda.is_available():
    raise SystemExit('PyTorch could not initialize CUDA.')
probe = torch.ones(8, device='cuda', dtype=torch.float16)
if probe.sum().item() != 8:
    raise SystemExit('CUDA calculation failed.')
sm = torch.cuda.get_device_capability()
print('PyTorch', torch.__version__, 'CUDA', torch.version.cuda, 'on', torch.cuda.get_device_name(), 'SM', sm)
print('Compiled architectures:', torch.cuda.get_arch_list())
if sm[0] < 8:
    import torch.nn.functional as F
    inputs = torch.ones((1,1,16,32), device='cuda', dtype=torch.float16)
    if not F.scaled_dot_product_attention(inputs, inputs, inputs).isfinite().all().item():
        raise SystemExit('CUDA attention test failed.')
'@
    if ($LASTEXITCODE -ne 0) { Fail "CUDA runtime test failed. Check the NVIDIA driver and runtime dependencies." }
}

if ($IncludeVideo) {
    Step "Video nodes"
    $wanNodes = Join-Path $ComfyDir "ComfyUI\comfy_extras\nodes_wan.py"
    if (-not (Select-String -LiteralPath $wanNodes -Pattern "class RelayVSRConditioning" -Quiet)) {
        Fail "This ComfyUI build needs an update to include RelayVSR."
    }
    if ($Desktop -and $env:XYNC_GPU_NAME -match '\bGTX\b') {
        Info "Skipping RTX-only video effects on this graphics card."
    } else {
        $vfxUrl = "https://codeload.github.com/Comfy-Org/ComfyUI_Nvidia_VFX_Nodes/zip/38d790ded00650681fa3645362efe28c8560cf40"
        Install-NodePack "ComfyUI_Nvidia_VFX_Nodes" $vfxUrl "84cab81198addab7af3de652b6af8b3413b9ffed9f3ba418f8b59245c97f6322"
        & $Python -s -c "import importlib.util as u; raise SystemExit(0 if u.find_spec('nvvfx') else 1)"
        if ($LASTEXITCODE -ne 0) {
            # Portable Python cannot load the PyPI stub through pip's isolated build environment.
            $vfxWheel = "https://pypi.nvidia.com/nvidia-vfx/nvidia_vfx-0.2.0.0-cp312-abi3-win_amd64.whl#sha256=cebaa12411f7e22b39293205c5c4d07b8073d14ca1e0e7727ee4375207a36445"
            & $Python @pip $vfxWheel
            if ($LASTEXITCODE -ne 0) { Fail "Could not install NVIDIA Video Effects." }
            & $Python -s -c "import nvvfx; assert hasattr(nvvfx, 'TrueHDR')"
            if ($LASTEXITCODE -ne 0) { Fail "NVIDIA Video Effects could not load." }
        }
    }
    if ($Desktop) {
        $bin = Join-Path $Root ".runtime\bin"
        $env:PATH = "$bin;$env:PATH"
        if (-not (Get-Command ffmpeg.exe -ErrorAction SilentlyContinue)) {
            Info "Installing a private FFmpeg for video export..."
            $wheel = "https://files.pythonhosted.org/packages/2c/c6/fa760e12a2483469e2bf5058c5faff664acf66cadb4df2ad6205b016a73d/imageio_ffmpeg-0.6.0-py3-none-win_amd64.whl#sha256=02fa47c83703c37df6bfe4896aab339013f62bf02c5ebf2dce6da56af04ffc0a"
            & $Python @pip $wheel
            if ($LASTEXITCODE -ne 0) { Fail "Could not install FFmpeg." }
            [IO.Directory]::CreateDirectory($bin) | Out-Null
            & $Python -s -c "import imageio_ffmpeg as f, shutil, sys; shutil.copyfile(f.get_ffmpeg_exe(), sys.argv[1])" (Join-Path $bin "ffmpeg.exe")
            if ($LASTEXITCODE -ne 0) { Fail "Could not prepare FFmpeg." }
        }
        & ffmpeg.exe -version | Out-Null
        if ($LASTEXITCODE -ne 0) { Fail "FFmpeg could not run." }
    } elseif (-not (Get-Command ffmpeg.exe -ErrorAction SilentlyContinue)) {
        Warn "Video export needs FFmpeg on PATH."
    }
    Ok "Video dependencies installed."
}

# ---------- 4. Models ----------
Step "Models"
foreach ($model in ($modelsToGet + $PhotoModels)) {
    $file = if ($model.Folder) {
        Join-Path $ComfyDir "ComfyUI\models\$($model.Folder)\$($model.Name)"
    } else {
        Join-Path $modelDirectory $model.Name
    }
    $present = [IO.File]::Exists($file) -and (Get-Item -LiteralPath $file).Length -eq $model.Size
    if ($present -and -not $Verify) { Ok "$($model.Name) (already present)"; continue }
    $source = if ($model.Folder -and $SourceComfyDir) {
        Join-Path $SourceComfyDir "ComfyUI\models\$($model.Folder)\$($model.Name)"
    } elseif (-not $model.Folder -and $SourceRuntimeDir) {
        Join-Path $SourceRuntimeDir "models\$($model.Name)"
    }
    Info "$($model.Name) ($(GB $model.Size))"
    Get-File $model.Url $file $model.Sha $model.Size $source
    Ok "$($model.Name) (verified)"
}

if ((Test-Path -LiteralPath $Downloads) -and -not (Get-ChildItem -LiteralPath $Downloads -Force)) {
    Remove-Item -LiteralPath $Downloads
}

Step "GPU AVIF exporter"
& (Join-Path $Root "install-avif.ps1") -SourceRuntimeDir $SourceRuntimeDir

Step "Large image previews"
$previewLibs = Join-Path $Root ".runtime\preview-libs"
if ($SourceRuntimeDir -and [IO.Directory]::Exists((Join-Path $SourceRuntimeDir "preview-libs"))) {
    Copy-RuntimeFiles (Join-Path $SourceRuntimeDir "preview-libs") $previewLibs
} else {
    & $Python @pip --no-build-isolation --upgrade --target $previewLibs "pyvips[binary]==3.2.0"
    if ($LASTEXITCODE -ne 0) { Fail "Could not install the History preview library." }
}
if ($Desktop) {
    & $Python -s -c "import sys; sys.path.insert(0,sys.argv[1]); import server; server.create_app()" $Root
    if ($LASTEXITCODE -ne 0) { Fail "The desktop runtime failed to load. Check the setup log." }
    Step "Done"
    Ok "Xync Upscale is ready."
    exit 0
}

Step "Done"
Ok "Xync-image-upscale is ready. Double-click 'Start Upscale.bat' to launch it."
if ($ComfyDir -ne [IO.Path]::GetFullPath((Join-Path $Root "..\ComfyUI_windows_portable_nvidia\ComfyUI_windows_portable"))) {
    Warn "ComfyUI is in a custom folder. Set UPSCALE_COMFY_DIR=$ComfyDir before starting."
}
