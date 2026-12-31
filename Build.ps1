$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
Push-Location $PSScriptRoot
try {
    # Setup needs a Python to fetch everything else. This is the official embeddable build.
    $python = 'build/python'
    if (-not (Test-Path "$python/python.exe")) {
        New-Item -ItemType Directory -Force $python | Out-Null
        [Net.ServicePointManager]::SecurityProtocol = 'Tls12'
        Invoke-WebRequest -UseBasicParsing 'https://www.python.org/ftp/python/3.13.14/python-3.13.14-embed-amd64.zip' -OutFile build/python.zip
        if ((Get-FileHash build/python.zip).Hash -ne '90B4E5B9898B72D744650524BFF92377C367F44BD5FBD09E3148656C080AD907') { throw 'Python checksum mismatch.' }
        Expand-Archive build/python.zip $python -Force
        [IO.File]::WriteAllText("$PSScriptRoot/$python/python313._pth", "python313.zip`n.`nLib\site-packages`n..\app`nimport site`n")
    }
    $inno = 'build/inno'
    if (-not (Test-Path "$inno/tools/ISCC.exe")) {
        [Net.ServicePointManager]::SecurityProtocol = 'Tls12'
        New-Item -ItemType Directory -Force build | Out-Null
        Invoke-WebRequest -UseBasicParsing 'https://www.nuget.org/api/v2/package/Tools.InnoSetup/6.2.2' -OutFile build/inno.zip
        if ((Get-FileHash build/inno.zip).Hash -ne '15F31F2524D9B62F7BB228FF60ED1437CDA566CADB7A9EB760E83D4CC24FBC9F') { throw 'Inno Setup checksum mismatch.' }
        Expand-Archive build/inno.zip $inno -Force
    }
    & 'C:/Windows/Microsoft.NET/Framework64/v4.0.30319/csc.exe' /nologo /target:winexe /platform:x64 '/out:src/Xync Upscale.exe' /win32icon:src/logo.ico /resource:src/logo.ico,logo.ico /reference:src/Microsoft.Web.WebView2.Core.dll /reference:src/Microsoft.Web.WebView2.WinForms.dll /reference:System.Windows.Forms.dll /reference:System.Drawing.dll Studio.cs Hardware.cs
    if ($LASTEXITCODE -ne 0) { throw 'Xync Upscale launcher compilation failed.' }
    & build/inno/tools/ISCC.exe /Qp Studio.iss
    if ($LASTEXITCODE -ne 0) { throw 'Installer packaging failed.' }
    $name = 'Xync-Upscale-Setup-x64.exe'
    $hash = (Get-FileHash "dist/$name").Hash.ToLowerInvariant()
    [IO.File]::WriteAllText("$PSScriptRoot/dist/$name.sha256", "$hash  $name`n")
} finally {
    Pop-Location
}
