# Hash directly from a stream. The setup host does not need module auto-loading
# or enough managed memory to hold an entire checkpoint.
function Get-InstallHash([string]$Path) {
    $stream = [IO.File]::OpenRead($Path)
    try {
        $algorithm = [Security.Cryptography.SHA256]::Create()
        try {
            return [BitConverter]::ToString($algorithm.ComputeHash($stream)).Replace('-', '')
        } finally { $algorithm.Dispose() }
    } finally { $stream.Dispose() }
}
