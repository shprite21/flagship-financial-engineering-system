# Output exactly one executable path. Do not fall through to another Node
# when the first PATH entry disagrees with the toolchain used by npm.
param([ValidateRange(1, 65535)][int]$RequiredMajor = 24, [switch]$ExactMajor)
$ErrorActionPreference = 'Stop'
$requirement = if ($ExactMajor) { "$RequiredMajor.x" } else { "$RequiredMajor or newer" }
$name = if ([Environment]::OSVersion.Platform -eq 'Win32NT') { 'node.exe' } else { 'node' }
$first = Get-Command -Name $name -CommandType Application -All -ErrorAction SilentlyContinue |
    Select-Object -First 1
if (-not $first) { throw "Node $requirement is required; $name was not found on PATH." }
$path = $first.Source
$version = & $path --version
if ($LASTEXITCODE -ne 0) { throw "Could not query Node at '$path' (exit $LASTEXITCODE)." }
if ($version -isnot [string] -or $version -notmatch '^v(\d+)\.\d+\.\d+(?:[-+][0-9A-Za-z.+-]+)?$') {
    throw "Invalid Node version at '$path': '$version'."
}
$major = [int]$Matches[1]
if ($major -lt $RequiredMajor -or ($ExactMajor -and $major -ne $RequiredMajor)) {
    throw "Expected Node $requirement at '$path', got '$version'. Check PATH precedence."
}
Write-Host "Verification runtime: $path ($version)"
return $path
