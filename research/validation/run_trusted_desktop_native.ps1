[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Executable,
    [Parameter(Mandatory)][ValidatePattern('^[0-9A-Fa-f]{40}$')][string]$ExpectedSignerThumbprint,
    [Parameter(Mandatory)][ValidatePattern('^[0-9A-Fa-f]{64}$')][string]$ExpectedExecutableSha256
)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '../..')).Path
$exe = (Resolve-Path -LiteralPath $Executable).Path
if ([IO.Path]::GetFileName($exe) -cne 'FES.exe') { throw 'Select the authorized FES.exe.' }
if ((Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash -ne $ExpectedExecutableSha256) {
    throw 'The executable does not match the expected post-signing SHA-256.'
}
$signature = Get-AuthenticodeSignature -LiteralPath $exe
if ($signature.Status -ne 'Valid' -or $null -eq $signature.SignerCertificate -or
    $signature.SignerCertificate.Thumbprint -ne $ExpectedSignerThumbprint) {
    throw 'This check needs the exact authorized Authenticode signer. No policy was changed.'
}
foreach ($library in @('Microsoft.Web.WebView2.Core.dll', 'Microsoft.Web.WebView2.WinForms.dll', 'WebView2Loader.dll')) {
    $sdkFile = Join-Path (Split-Path -Parent $exe) $library
    $sdkSignature = Get-AuthenticodeSignature -LiteralPath $sdkFile
    if ($sdkSignature.Status -ne 'Valid' -or $null -eq $sdkSignature.SignerCertificate -or
        $sdkSignature.SignerCertificate.Subject -notmatch '^CN=Microsoft Corporation,') {
        throw "Unverified Microsoft WebView2 library: $library"
    }
}
$python = Join-Path $root 'apps/engine/.venv/Scripts/python.exe'
$build = (Get-Content -LiteralPath (Join-Path $root 'apps/web/dist/server/BUILD_ID') -Raw).Trim()
if ($build -cnotmatch '^[0-9A-Za-z_-]{1,128}$') { throw 'Build identity is unavailable.' }
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) { throw 'Set up the local locked engine first.' }
$id = [guid]::NewGuid().ToString('N')
$p = Start-Process -FilePath $exe -WorkingDirectory $root -ArgumentList "--verify=$id" -PassThru
try {
    if (-not $p.WaitForExit(360000)) {
        throw 'Native preview timed out. Close it normally before retrying. No success was recorded.'
    }
    $exitCode = $p.ExitCode
} finally {
    $p.Dispose()
}
$readerArgs = @('-B', (Join-Path $PSScriptRoot 'verify_desktop_native_receipt.py'), (Join-Path $root 'outputs/verification'), '--id', $id, '--build', $build, '--exit-code', $exitCode)
& $python @readerArgs
if ($LASTEXITCODE -ne 0) { throw 'Native preview receipt validation failed.' }
