$ErrorActionPreference = 'Stop'
function Test-WebView {
    $id = '{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}'
    foreach ($store in "HKLM:\SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\$id", "HKCU:\Software\Microsoft\EdgeUpdate\Clients\$id") {
        $version = (Get-ItemProperty -LiteralPath $store -Name pv -ErrorAction SilentlyContinue).pv
        if ($version -and [version]$version -ge [version]'131.0') { return $true }
    }
    return $false
}
function Test-VisualRuntime {
    $runtime = Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\x64' -ErrorAction SilentlyContinue
    return ($runtime.Installed -eq 1 -and $runtime.Minor -ge 29 -and
        [IO.File]::Exists("$env:WINDIR\System32\msvcp140.dll") -and [IO.File]::Exists("$env:WINDIR\System32\vcruntime140_1.dll"))
}
function Install-MicrosoftComponent($name, $url, $arguments) {
    Write-Output "Installing $name..."
    $installer = Join-Path ([IO.Path]::GetTempPath()) ("Xync-" + [guid]::NewGuid().ToString('N') + '.exe')
    try {
        & "$env:WINDIR\System32\curl.exe" --disable -fsSL --retry 3 --proto '=https' -o $installer $url
        if ($LASTEXITCODE) { throw "Could not download $name." }
        $signature = Get-AuthenticodeSignature -LiteralPath $installer
        if ($signature.Status -ne 'Valid' -or $signature.SignerCertificate.GetNameInfo('SimpleName',$false) -ne 'Microsoft Corporation') {
            throw "$name signature verification failed."
        }
        $proc = Start-Process -FilePath $installer -ArgumentList $arguments -WindowStyle Hidden -Wait -PassThru
        if ($proc.ExitCode -eq 3010) { throw "Restart Windows and run Xync Setup again to finish installing $name." }
        if ($proc.ExitCode -ne 0) { throw "Install $name, then run setup again (exit $($proc.ExitCode))." }
    } finally {
        Remove-Item -LiteralPath $installer -ErrorAction SilentlyContinue
    }
}
if (-not (Test-VisualRuntime)) {
    Install-MicrosoftComponent 'Microsoft Visual C++ x64' 'https://aka.ms/vc14/vc_redist.x64.exe' @('/install','/passive','/norestart')
    if (-not (Test-VisualRuntime)) { throw 'Install Microsoft Visual C++ Redistributable x64 and try again.' }
}
if (-not (Test-WebView)) {
    Install-MicrosoftComponent 'Microsoft Edge WebView2' 'https://go.microsoft.com/fwlink/p/?LinkId=2124703' @('/silent','/install')
    if (-not (Test-WebView)) { throw 'Install Microsoft Edge WebView2 Runtime and try again.' }
}
Write-Output 'Microsoft Visual C++ x64 and WebView2 are ready.'
