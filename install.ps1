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
#>
param(
    [string]$ComfyDir = $env:UPSCALE_COMFY_DIR,
    [switch]$IncludeInt8,
    [switch]$SkipInt8,
    [switch]$IncludeRSFNet,
    [switch]$IncludeDeMoE,
    [switch]$IncludeVideo,
    [switch]$Verify
)

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"   # Invoke-WebRequest is very slow with the progress bar on PS 5.1
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

$Root = $PSScriptRoot
if (-not $ComfyDir) { $ComfyDir = Join-Path $Root "..\ComfyUI_windows_portable_nvidia\ComfyUI_windows_portable" }
$ComfyDir = [IO.Path]::GetFullPath($ComfyDir)
$Downloads = Join-Path $Root ".install"
$Python = Join-Path $ComfyDir "python_embeded\python.exe"
$NodeDir = Join-Path $ComfyDir "ComfyUI\custom_nodes\ComfyUI-Kandinsky-ImageSR2"

$ComfyUrl = "https://github.com/comfyanonymous/ComfyUI/releases/latest/download/ComfyUI_windows_portable_nvidia.7z"
$NodeUrl = "https://github.com/NidAll/ComfyUI-Kandinsky-ImageSR2/archive/refs/heads/main.zip"
$SevenZipUrl = "https://www.7-zip.org/a/7zr.exe"

$Models = @(
    @{ Name = "kandinsky-imagesr-2.0-bf16.safetensors"; Folder = "diffusion_models"; Size = 7959813424; Optional = $false
       Sha = "ec462e8879e464bf53e69414ea883907a5b8a143f8e979dbe63316720fdfc717"
       Url = "https://huggingface.co/NidAll/Kandinsky-ImageSR-2.0-ComfyUI/resolve/main/kandinsky-imagesr-2.0-bf16.safetensors" },
    @{ Name = "ae.safetensors"; Folder = "vae"; Size = 335304388; Optional = $false
       Sha = "afc8e28272cd15db3919bacdb6918ce9c1ed22e96cb12c4d5ed0fba823529e38"
       Url = "https://huggingface.co/Comfy-Org/Lumina_Image_2.0_Repackaged/resolve/main/split_files/vae/ae.safetensors" },
    @{ Name = "birefnet.safetensors"; Folder = "background_removal"; Size = 444473596; Optional = $false
       Sha = "9ab37426bf4de0567af6b5d21b16151357149139362e6e8992021b8ce356a154"
       Url = "https://huggingface.co/Comfy-Org/BiRefNet/resolve/main/background_removal/birefnet.safetensors" },
    @{ Name = "kandinsky-imagesr-2.0-int8-convrot.safetensors"; Folder = "diffusion_models"; Size = 4032334688; Optional = $true
       Sha = "fcc47f8ec15c32a1241acb5254b8a473b4ce4b7c59e4a1d9c5e6b383178e4b49"
       Url = "https://huggingface.co/NidAll/Kandinsky-ImageSR-2.0-ComfyUI/resolve/main/kandinsky-imagesr-2.0-int8-convrot.safetensors" }
)
if ($IncludeVideo) {
    $videoModels = Get-Content -LiteralPath (Join-Path $Root "video-models.json") -Raw | ConvertFrom-Json
    $Models += @($videoModels | ForEach-Object {
        @{ Name = Split-Path $_.path -Leaf; Folder = Split-Path $_.path -Parent
           Size = $_.size; Sha = $_.sha256; Url = $_.url; Optional = $false }
    })
}
$PhotoModels = @(
    @{ Name = "ddcolor_paper_tiny.onnx"; Size = 121324284
       Sha = "324c626acebe624c3f10fcdf1ca85f3c1ba9e896f1457b2ad5072237e34b5c87"
       Url = "https://huggingface.co/ipsilondev/ddcolor-onnx/resolve/main/ddcolor_paper_tiny.onnx" },
    @{ Name = "face_detection_yunet_2023mar.onnx"; Size = 232589
       Sha = "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4"
       Url = "https://huggingface.co/opencv/face_detection_yunet/resolve/main/face_detection_yunet_2023mar.onnx" }
)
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

function Get-File($url, $target) {
    # curl.exe ships with Windows 10 1803+; -C - resumes an interrupted download.
    $part = "$target.part"
    New-Item -ItemType Directory -Force (Split-Path $target) | Out-Null
    & curl.exe -L --fail --retry 5 --retry-delay 3 -C - --progress-bar -o $part $url
    if ($LASTEXITCODE -ne 0) { Fail "Download failed (curl exit $LASTEXITCODE): $url`n       Run the installer again to resume." }
    Move-Item -Force $part $target
}

function Test-Hash($path, $sha) {
    Info "Checking SHA-256 of $(Split-Path $path -Leaf)..."
    return (Get-FileHash -Algorithm SHA256 $path).Hash.ToLower() -eq $sha
}

Write-Host "Xync-image-upscale installer" -ForegroundColor Magenta
Info "ComfyUI folder: $ComfyDir"

# ---------- 1. Checks ----------
Step "Checking this PC"
if (-not (Get-Command curl.exe -ErrorAction SilentlyContinue)) { Fail "curl.exe was not found. Windows 10 1803 or newer is required." }

$vramGB = 0
$smi = Get-Command nvidia-smi.exe -ErrorAction SilentlyContinue
if ($smi) {
    $gpu = (& nvidia-smi.exe --query-gpu=name,memory.total --format=csv,noheader,nounits | Select-Object -First 1)
    $name, $mem = $gpu -split ",\s*"
    $vramGB = [math]::Round([double]$mem / 1024, 1)
    Ok "GPU: $name ($vramGB GB)"
    if ($vramGB -lt 12) { Warn "Less than 12 GB of graphics memory. Use the INT8 model or small images." }
} else {
    Warn "nvidia-smi not found. An NVIDIA GPU with a current driver is required."
}

# Work out what still needs downloading so we can check disk space first.
$needComfy = -not (Test-Path $Python)
$needNode = -not (Test-Path (Join-Path $NodeDir "__init__.py"))
$wantInt8 = $IncludeInt8.IsPresent
if (-not $wantInt8 -and -not $SkipInt8 -and $vramGB -gt 0 -and $vramGB -lt 14) {
    $answer = Read-Host "   Your GPU has $vramGB GB. Also download the smaller INT8 model (4 GB) as a fallback? [y/N]"
    $wantInt8 = $answer -match "^(y|yes)$"
}
$modelsToGet = @($Models | Where-Object { -not $_.Optional -or $wantInt8 })
$missing = @($modelsToGet | Where-Object {
    $file = Join-Path $ComfyDir "ComfyUI\models\$($_.Folder)\$($_.Name)"
    -not ((Test-Path $file) -and (Get-Item $file).Length -eq $_.Size)
})
$modelDirectory = Join-Path $Root ".runtime\models"
$photoMissing = @($PhotoModels | Where-Object {
    $file = Join-Path $modelDirectory $_.Name
    -not ((Test-Path $file) -and (Get-Item $file).Length -eq $_.Size)
})

[double]$needed = 0
foreach ($model in $missing) { $needed += $model.Size }
foreach ($model in $photoMissing) { $needed += $model.Size }
if ($needComfy) { $needed += 8GB }   # ~2 GB archive + ~6 GB extracted
$drive = Get-PSDrive -Name ([IO.Path]::GetPathRoot($ComfyDir).Substring(0, 1))
$free = $drive.Free
Info "Needs about $(GB $needed) free; drive $($drive.Name): has $(GB $free)."
if ($needed -gt 0 -and $free -lt ($needed + 1GB)) {
    Fail "Not enough disk space on drive $($drive.Name):. Free up at least $(GB ($needed + 1GB - $free)) and run again."
}

# ---------- 2. ComfyUI Portable ----------
Step "ComfyUI Portable"
if (-not $needComfy) {
    Ok "Already installed."
} else {
    $archive = Join-Path $Downloads "ComfyUI_windows_portable_nvidia.7z"
    if (-not (Test-Path $archive)) {
        Info "Downloading ComfyUI Portable (about 2 GB)..."
        Get-File $ComfyUrl $archive
    }
    $seven = @("$env:ProgramFiles\7-Zip\7z.exe", "${env:ProgramFiles(x86)}\7-Zip\7z.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
    if (-not $seven) {
        $seven = Join-Path $Downloads "7zr.exe"
        if (-not (Test-Path $seven)) { Info "Downloading the 7-Zip extractor from 7-zip.org..."; Get-File $SevenZipUrl $seven }
    }
    $parent = Split-Path $ComfyDir
    New-Item -ItemType Directory -Force $parent | Out-Null
    Info "Extracting to $parent ..."
    & $seven x $archive "-o$parent" -y | Out-Null
    if ($LASTEXITCODE -ne 0) { Fail "Extraction failed. Delete $archive and run again." }
    if (-not (Test-Path $Python)) {
        Fail "ComfyUI was extracted but $Python was not found. The archive layout may have changed."
    }
    Remove-Item -Force $archive
    Ok "Installed."
}

# ---------- 3. Kandinsky node pack ----------
Step "Kandinsky ImageSR 2.0 nodes"
if (-not $needNode) {
    Ok "Already installed."
} else {
    $zip = Join-Path $Downloads "kandinsky-nodes.zip"
    $unpack = Join-Path $Downloads "kandinsky-nodes"
    Info "Downloading node pack from GitHub..."
    Get-File $NodeUrl $zip
    if (Test-Path $unpack) { Remove-Item -Recurse -Force $unpack }
    Expand-Archive -Path $zip -DestinationPath $unpack
    $inner = Get-ChildItem $unpack -Directory | Select-Object -First 1
    if (-not $inner -or -not (Test-Path (Join-Path $inner.FullName "__init__.py"))) { Fail "Unexpected node pack layout." }
    New-Item -ItemType Directory -Force (Split-Path $NodeDir) | Out-Null
    Move-Item $inner.FullName $NodeDir
    Remove-Item -Recurse -Force $unpack, $zip
    Ok "Installed."
}

# comfy-kitchen ships with recent ComfyUI; the node pack needs 0.2.36 or newer.
$kitchen = & $Python -c "import importlib.metadata as m; print(m.version('comfy-kitchen'))" 2>$null
if ($LASTEXITCODE -ne 0 -or -not $kitchen -or [version]($kitchen -replace '[^0-9.].*$', '') -lt [version]"0.2.36") {
    Info "Installing comfy-kitchen 0.2.36 or newer..."
    & $Python -s -m pip install --no-warn-script-location "comfy-kitchen>=0.2.36"
    if ($LASTEXITCODE -ne 0) { Fail "Could not install comfy-kitchen." }
}
Ok "comfy-kitchen $(& $Python -c "import importlib.metadata as m; print(m.version('comfy-kitchen'))")"

& $Python -s -c "import importlib.util as u; raise SystemExit(0 if u.find_spec('onnxruntime') else 1)"
if ($LASTEXITCODE -ne 0) {
    Info "Installing ONNX Runtime for DDColor..."
    & $Python -s -m pip install --no-warn-script-location onnxruntime
    if ($LASTEXITCODE -ne 0) { Fail "Could not install ONNX Runtime." }
}
& $Python -s -c "import importlib.util as u; raise SystemExit(0 if u.find_spec('cv2') else 1)"
if ($LASTEXITCODE -ne 0) {
    Info "Installing OpenCV for photo editing..."
    & $Python -s -m pip install --no-warn-script-location opencv-python-headless
    if ($LASTEXITCODE -ne 0) { Fail "Could not install OpenCV." }
}

if ($IncludeVideo) {
    Step "Video nodes"
    $wanNodes = Join-Path $ComfyDir "ComfyUI\comfy_extras\nodes_wan.py"
    if (-not (Select-String -LiteralPath $wanNodes -Pattern "class RelayVSRConditioning" -Quiet)) {
        Fail "This ComfyUI build needs an update to include RelayVSR."
    }
    $vfxNode = Join-Path $ComfyDir "ComfyUI\custom_nodes\ComfyUI_Nvidia_VFX_Nodes"
    if (-not (Test-Path -LiteralPath (Join-Path $vfxNode "__init__.py"))) {
        $revision = "38d790ded00650681fa3645362efe28c8560cf40"
        $videoSetup = Join-Path $Downloads ("vfx-" + [guid]::NewGuid().ToString("N"))
        $videoArchive = Join-Path $videoSetup "nodes.zip"
        Get-File "https://codeload.github.com/Comfy-Org/ComfyUI_Nvidia_VFX_Nodes/zip/$revision" $videoArchive
        Expand-Archive -LiteralPath $videoArchive -DestinationPath $videoSetup
        Move-Item -LiteralPath (Join-Path $videoSetup "ComfyUI_Nvidia_VFX_Nodes-$revision") -Destination $vfxNode
        Remove-Item -LiteralPath $videoArchive
        Remove-Item -LiteralPath $videoSetup
    }
    & $Python -s -c "import nvvfx; assert hasattr(nvvfx, 'TrueHDR')"
    if ($LASTEXITCODE -ne 0) {
        # Portable Python cannot load the PyPI stub through pip's isolated build environment.
        $vfxWheel = "https://pypi.nvidia.com/nvidia-vfx/nvidia_vfx-0.2.0.0-cp312-abi3-win_amd64.whl#sha256=cebaa12411f7e22b39293205c5c4d07b8073d14ca1e0e7727ee4375207a36445"
        & $Python -s -m pip install --no-warn-script-location $vfxWheel
        if ($LASTEXITCODE -ne 0) { Fail "Could not install NVIDIA Video Effects." }
    }
    if (-not (Get-Command ffmpeg.exe -ErrorAction SilentlyContinue)) {
        Warn "Video export needs FFmpeg on PATH."
    }
    Ok "RelayVSR and NVIDIA RTX HDR nodes are available."
}

# ---------- 4. Models ----------
Step "Models"
foreach ($model in ($modelsToGet + $PhotoModels)) {
    $file = if ($model.Folder) {
        Join-Path $ComfyDir "ComfyUI\models\$($model.Folder)\$($model.Name)"
    } else {
        Join-Path $modelDirectory $model.Name
    }
    $present = (Test-Path $file) -and (Get-Item $file).Length -eq $model.Size
    if ($present -and -not $Verify) { Ok "$($model.Name) (already present)"; continue }
    if ($present -and (Test-Hash $file $model.Sha)) { Ok "$($model.Name) (verified)"; continue }
    if ($present) { Warn "$($model.Name) is corrupted. Downloading it again."; Remove-Item -Force $file }
    Info "Downloading $($model.Name) ($(GB $model.Size))..."
    Get-File $model.Url $file
    if ((Get-Item $file).Length -ne $model.Size -or -not (Test-Hash $file $model.Sha)) {
        Remove-Item -Force $file
        Fail "$($model.Name) failed verification and was deleted. Run the installer again."
    }
    Ok "$($model.Name) (downloaded and verified)"
}

if ((Test-Path $Downloads) -and -not (Get-ChildItem $Downloads -Recurse -File -Force)) {
    Remove-Item -Recurse -Force $Downloads -ErrorAction SilentlyContinue
}

Step "GPU AVIF exporter"
& (Join-Path $Root "install-avif.ps1")

Step "Large image previews"
$previewLibs = Join-Path $Root ".runtime\preview-libs"
& $Python -s -m pip install --upgrade --target $previewLibs --no-warn-script-location "pyvips[binary]==3.2.0"
if ($LASTEXITCODE -ne 0) { Fail "Could not install the History preview library." }

Step "Done"
Ok "Xync-image-upscale is ready. Double-click 'Start Upscale.bat' to launch it."
if ($ComfyDir -ne [IO.Path]::GetFullPath((Join-Path $Root "..\ComfyUI_windows_portable_nvidia\ComfyUI_windows_portable"))) {
    Warn "ComfyUI is in a custom folder. Set UPSCALE_COMFY_DIR=$ComfyDir before starting."
}
