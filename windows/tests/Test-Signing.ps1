param([string]$Installer, [string]$ReleaseVersion)
$ErrorActionPreference = 'Stop'
$directory = Join-Path $PSScriptRoot '..\..\release\signpath'
$targets = @{ desktop='Xync Upscale.exe'; setup='Xync-Upscale-Setup-x64.exe' }
foreach ($key in $targets.Keys) {
    [xml]$config = Get-Content -LiteralPath "$directory\$key.xml" -Raw
    $item = $config.'artifact-configuration'
    $pe = $item.'zip-file'.'pe-file'
    if ($item.NamespaceURI -cne 'http://signpath.io/artifact-configuration/v1' -or
        $item.parameters.parameter.name -cne 'version' -or $item.parameters.parameter.required -cne 'true' -or
        $item.'zip-file'.ChildNodes.Count -ne 1 -or $pe.path -cne $targets[$key] -or
        $pe.'original-filename' -cne $targets[$key] -or $pe.'product-name' -cne 'Xync Upscale' -or
        $pe.'product-version' -cne '${version}' -or $pe.'file-version' -cne '${version}' -or
        $pe.'authenticode-sign'.'hash-algorithm' -cne 'sha256') {
        throw "Unexpected SignPath rules for $key."
    }
}
# The local installer has not yet been submitted. No credentials or network signing required.
try {
    & "$directory\Test-Authenticode.ps1" -Signed $Installer -Original $Installer -Version $ReleaseVersion -CertificateSHA256 ('0' * 64)
    throw 'An unsigned installer passed the production signature check.'
} catch {
    if ($_.Exception.Message -notlike 'A trusted, timestamped embedded*') { throw }
}
Write-Host 'PASS SignPath metadata rules and rejection of an unsigned installer.'
