# Run on Windows. Do not execute or import a candidate binary to validate it.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Signed,
    [Parameter(Mandatory)][string]$Original,
    [Parameter(Mandatory)][string]$Version,
    [Parameter(Mandatory)][string]$CertificateSHA256
)
$ErrorActionPreference = 'Stop'
$file = Get-Item -LiteralPath $Signed
$source = Get-Item -LiteralPath $Original
if ($file.Name -cnotin @('Xync Upscale.exe','Xync-Upscale-Setup-x64.exe') -or $source.Name -cne $file.Name -or
    $CertificateSHA256 -notmatch '\A[0-9a-f]{64}\z' -or $file.Length -gt 40MB -or $source.Length -gt 40MB) {
    throw 'Unexpected signing input or missing signer certificate pin.'
}
$signature = Get-AuthenticodeSignature -LiteralPath $file.FullName
if ($signature.Status -ne 'Valid' -or $signature.SignatureType -ne 'Authenticode' -or !$signature.TimeStamperCertificate) {
    throw 'A trusted, timestamped embedded Authenticode signature is required.'
}
$sha = [Security.Cryptography.SHA256]::Create()
try {
    $pin = [BitConverter]::ToString($sha.ComputeHash($signature.SignerCertificate.RawData)).Replace('-','')
    if ($pin -ne $CertificateSHA256) { throw 'Unexpected signing certificate.' }
    $info = $file.VersionInfo
    if ($info.ProductName -cne 'Xync Upscale' -or $info.CompanyName -cne 'Xync' -or
        $info.OriginalFilename -cne $file.Name -or $info.ProductVersion -cne "$Version.0" -or $info.FileVersion -cne "$Version.0") {
        throw 'Signed file metadata does not match the release.'
    }

    # These x64 csc outputs are aligned PE32+ files without a prior certificate.
    # Signing may update the PE checksum, set the certificate directory and append its bytes.
    $before = [IO.File]::ReadAllBytes($source.FullName)
    $after = [IO.File]::ReadAllBytes($file.FullName)
    $pe = [BitConverter]::ToInt32($before, 60)
    $optional = $pe + 24
    $checksum = $optional + 64
    $cert = $optional + 112 + 4 * 8
    if ([BitConverter]::ToUInt32($before, $pe) -ne 0x4550 -or
        [BitConverter]::ToUInt16($before, $optional) -ne 0x20b -or
        [BitConverter]::ToUInt64($before, $cert) -ne 0 -or $after.Length -le $before.Length -or
        [BitConverter]::ToUInt32($after, $cert) -ne $before.Length -or
        [BitConverter]::ToUInt32($after, $cert + 4) -ne ($after.Length - $before.Length)) {
        throw 'Unexpected executable layout after signing.'
    }
    [Array]::Copy($before, $checksum, $after, $checksum, 4)
    [Array]::Copy($before, $cert, $after, $cert, 8)
    if ([BitConverter]::ToString($sha.ComputeHash($before)) -cne
        [BitConverter]::ToString($sha.ComputeHash($after, 0, $before.Length))) {
        throw 'Signed executable differs from the original build.'
    }
} finally { $sha.Dispose() }
Write-Host "Verified $($file.Name) $Version and its timestamped signature."
