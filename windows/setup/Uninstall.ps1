# Registered only for the current Windows user. No GPU or working engine needed.
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Windows.Forms
$title = 'Uninstall Xync Upscale'
$key = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\XyncUpscale'
$app = (Get-Item -LiteralPath $PSScriptRoot).FullName
$root = Split-Path -LiteralPath $app
$created = $false
$guard = [Threading.Mutex]::new($true, 'Local\XyncUpscale.Install', [ref]$created)
try {
    if (-not $created) { throw 'Close Xync Upscale Setup first.' }
    $active = $null
    if ([Threading.Mutex]::TryOpenExisting('Local\XyncUpscale.Desktop',[ref]$active)) {
        $active.Dispose()
        throw 'Please close Xync Upscale before uninstalling.'
    }
    if ((Get-ItemProperty -LiteralPath $key).InstallLocation -ne $root -or
        (Split-Path $root -Leaf) -ne 'Xync Upscale' -or $app -ne (Join-Path $root 'app') -or
        (Get-Content -LiteralPath "$root\.xync-desktop" -Raw) -ne 'Xync-Upscale-9d173269-fd89-4efb-abe5-75f543990cc8') {
        throw 'The installation folder could not be verified.'
    }
    $owned = @("$root\ComfyUI_windows_portable","$root\profile","$app\.runtime","$app\.install",
               "$app\__pycache__","$app\comfy_nodes\xync_chroma\__pycache__")
    $files = foreach ($relative in Get-Content -LiteralPath "$root\package.txt") {
        $file = [IO.Path]::GetFullPath((Join-Path $app $relative))
        if (-not $file.StartsWith("$app\", [StringComparison]::OrdinalIgnoreCase) -or
            $file.Substring($app.Length+1) -match '^(input|output)\\') { throw 'Invalid package manifest.' }
        $file
    }
    foreach ($path in @($root,$app) + $owned + $files) {
        if ((Test-Path -LiteralPath $path) -and ((Get-Item -LiteralPath $path -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            throw "Unexpected link at $path. No files have been removed."
        }
    }
    $question = "Remove Xync Upscale, its private engine and downloaded models? Your images and videos will remain in $app."
    if ([Windows.Forms.MessageBox]::Show($question,$title,'YesNo','Question','Button2') -ne 'Yes') { return }
    Set-Location -LiteralPath $env:TEMP
    $shell = New-Object -ComObject WScript.Shell
    foreach ($folder in 'Programs','DesktopDirectory') {
        $link = Join-Path ([Environment]::GetFolderPath($folder)) 'Xync Upscale.lnk'
        if ((Test-Path -LiteralPath $link) -and $shell.CreateShortcut($link).TargetPath -eq "$app\Xync Upscale.exe") {
            Remove-Item -LiteralPath $link -Force
        }
    }
    foreach ($path in $owned) {
        if (-not [IO.Directory]::Exists($path)) { continue }
        try { [IO.Directory]::Delete($path,$true) }
        catch [UnauthorizedAccessException] {
            # Some release archives include read-only library files.
            Get-ChildItem -LiteralPath $path -File -Recurse -Force -ReadOnly | ForEach-Object { $_.IsReadOnly = $false }
            [IO.Directory]::Delete($path,$true)
        }
    }
    foreach ($file in $files + @("$app\desktop.log","$app\comfy.log","$app\analytics.jsonl","$root\setup.log","$root\update.log")) {
        if ($file -ne $PSCommandPath -and [IO.File]::Exists($file)) { [IO.File]::Delete($file) }
    }
    Remove-Item -LiteralPath $key
    [IO.File]::Delete("$root\package.txt")
    [IO.File]::Delete($PSCommandPath)
    foreach ($path in 'web','workflows','windows','docs\licenses','docs','comfy_nodes\xync_chroma','comfy_nodes','input','output','') {
        $dir = if ($path) { Join-Path $app $path } else { $app }
        if ([IO.Directory]::Exists($dir) -and -not [IO.Directory]::GetFileSystemEntries($dir).Length) { [IO.Directory]::Delete($dir) }
    }
    if ([IO.Directory]::GetFileSystemEntries($root).Length -eq 1) {
        [IO.File]::Delete("$root\.xync-desktop")
        [IO.Directory]::Delete($root)
    }
    [void][Windows.Forms.MessageBox]::Show('Xync Upscale has been uninstalled.',$title)
} catch {
    [void][Windows.Forms.MessageBox]::Show($_.Exception.Message,$title,'OK','Error')
    exit 1
} finally {
    $guard.Dispose()
}
