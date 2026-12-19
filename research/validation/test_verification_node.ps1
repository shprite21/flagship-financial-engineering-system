# Run with Node 24 or newer installed; no Pester or elevated symlink permissions needed.
$ErrorActionPreference = 'Stop'
$resolve = Join-Path $PSScriptRoot 'resolve_verification_node.ps1'
$installed = & $resolve
$originalPath = $env:PATH
$scratch = Join-Path ([IO.Path]::GetTempPath()) ('fes-node-path-' + [guid]::NewGuid().ToString('N'))
$preferredDir = Join-Path $scratch 'preferred Node runtime'
$emptyDir = Join-Path $scratch 'empty'
function Assert-Rejected([scriptblock]$Run, [string]$ExpectedMessage) {
    try { $null = & $Run }
    catch {
        if ($_.Exception.Message -notlike $ExpectedMessage) { throw }
        return
    }
    throw "Expected rejection: $ExpectedMessage"
}
try {
    $null = New-Item -ItemType Directory -Path $preferredDir, $emptyDir -Force
    $preferred = Join-Path $preferredDir ([IO.Path]::GetFileName($installed))
    Copy-Item -LiteralPath $installed -Destination $preferred
    $env:PATH = $preferredDir + [IO.Path]::PathSeparator + $originalPath
    $selected = & $resolve
    if ($selected -isnot [string] -or $selected -ne $preferred) {
        throw "Expected one PATH-priority executable '$preferred', got '$selected'."
    }
    # The actual suite invokes the path with the call operator, not a shell string.
    $ran = & $selected -p 'process.versions.node'
    if ($LASTEXITCODE -ne 0 -or $ran -notmatch '^(\d+)\.') { throw "Selected runtime did not run: $ran" }
    $major = [int]$Matches[1]
    if ($major -lt 24) { throw "Expected Node 24 or newer, got $ran" }
    # The same executable must satisfy a lower minimum and its exact CI major,
    # but neither a higher minimum nor a different pinned CI major.
    $null = & $resolve -RequiredMajor ($major - 1)
    $null = & $resolve -RequiredMajor $major -ExactMajor
    Assert-Rejected { & $resolve -RequiredMajor ($major + 1) } 'Expected Node *or newer*'
    Assert-Rejected { & $resolve -RequiredMajor ($major - 1) -ExactMajor } 'Expected Node *.x at*'
    $env:PATH = $emptyDir
    Assert-Rejected { & $resolve } '*not found on PATH*'
} finally {
    $env:PATH = $originalPath
    if (Test-Path -LiteralPath $scratch) {
        $target = (Resolve-Path -LiteralPath $scratch).Path
        $root = (Resolve-Path -LiteralPath ([IO.Path]::GetTempPath())).Path
        if ((Split-Path -Parent $target).TrimEnd([IO.Path]::DirectorySeparatorChar) -ne $root.TrimEnd([IO.Path]::DirectorySeparatorChar) -or
            (Split-Path -Leaf $target) -notmatch '^fes-node-path-[0-9a-f]{32}$' -or
            (Get-Item -LiteralPath $target).Attributes -band [IO.FileAttributes]::ReparsePoint) {
            throw 'Unexpected Node test directory'
        }
        Remove-Item -LiteralPath $target -Recurse -Force
    }
}
Write-Output 'Node verification preflight regression checks passed.'
