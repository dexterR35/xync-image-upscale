# Run windows/build.ps1 first to cache the WebView2 SDK. Only the standard
# library of Python 3 is used to render the real workspace templates. Pass
# -LiveOrigin http://127.0.0.1:PORT only for a throwaway test app because it
# will store the synthetic source and one new result in the app's library.
param([string]$Python = 'python.exe', [switch]$KeepRun, [string]$LiveOrigin)
$ErrorActionPreference = 'Stop'
$root = (Get-Item -LiteralPath $PSScriptRoot).Parent.Parent.Parent.FullName
$sdk = Join-Path $root '.install\build\webview2'
$csc = Join-Path $env:SystemRoot 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
$run = Join-Path $PSScriptRoot ('run-' + [Guid]::NewGuid().ToString('N'))
[IO.Directory]::CreateDirectory($run) | Out-Null
try {
    $render = @'
import pathlib, sys
sys.path.insert(0, sys.argv[1])
from workspace import workspace_page
for video, name in [(False, 'image'), (True, 'video')]:
    pathlib.Path(sys.argv[2], name + '.html').write_text(workspace_page(video=video, desktop=True), encoding='utf-8')
'@
    if ($LiveOrigin) {
        if ($LiveOrigin -notmatch '^http://127\.0\.0\.1:\d{1,5}/?$') { throw 'Use an explicit local test port.' }
        [IO.File]::WriteAllText("$run\origin.txt", $LiveOrigin.TrimEnd('/'))
    } else {
        & $Python -I -B -c $render $root $run
        if ($LASTEXITCODE) { throw 'Unable to render workspace HTML.' }
    }
    $flags = @('/nologo','/platform:x64','/codepage:65001','/r:System.Drawing.dll','/r:System.Windows.Forms.dll',
               '/r:System.Web.Extensions.dll',"/out:$run\Check.exe")
    foreach ($dll in 'Microsoft.Web.WebView2.Core.dll','Microsoft.Web.WebView2.WinForms.dll') {
        Copy-Item -LiteralPath "$sdk\lib\net462\$dll" -Destination $run
        $flags += "/r:$run\$dll"
    }
    Copy-Item -LiteralPath "$sdk\runtimes\win-x64\native\WebView2Loader.dll" -Destination $run
    & $csc @flags "$PSScriptRoot\QueueTest.cs"
    if ($LASTEXITCODE) { throw 'Unable to compile the WebView2 test host.' }
    $process = Start-Process -FilePath "$run\Check.exe" -WindowStyle Hidden -WorkingDirectory $run -PassThru -RedirectStandardOutput "$run\results.log" -RedirectStandardError "$run\error.log"
    $null = $process.Handle
    $timeout = if ($LiveOrigin) { 600000 } else { 90000 }
    if (-not $process.WaitForExit($timeout)) {
        $process.Kill()
        throw 'Test host timed out.'
    }
    $process.WaitForExit()
    Get-Content -LiteralPath "$run\results.log"
    Get-Content -LiteralPath "$run\error.log"
    if ($process.ExitCode -ne 0) { throw 'The queue recovery checks failed.' }
} finally {
    if ($KeepRun) { Write-Output "Test output in $run" }
    else {
        $path = (Resolve-Path -LiteralPath $run).Path
        if ((Split-Path $path) -eq $PSScriptRoot -and (Split-Path $path -Leaf) -match '^run-[a-f0-9]{32}$') {
            # WebView2 can take a moment to release its private profile.
            for ($i = 0; $i -lt 10 -and (Test-Path -LiteralPath $path); $i++) {
                Start-Sleep -Milliseconds 250
                Remove-Item -LiteralPath $path -Recurse -Force -ErrorAction SilentlyContinue
            }
        }
    }
}
