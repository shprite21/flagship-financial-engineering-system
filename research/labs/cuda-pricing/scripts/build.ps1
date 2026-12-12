param(
    [switch]$CpuOnly,
    [string]$Architecture = 'native',
    [string]$BuildDirectory = 'build'
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Push-Location $root
try {
    # Refresh CUDA variables after a toolkit installation in the same terminal session.
    if (-not $CpuOnly) {
        foreach ($entry in [Environment]::GetEnvironmentVariables('Machine').GetEnumerator()) {
            if ($entry.Key -like 'CUDA_PATH*') {
                [Environment]::SetEnvironmentVariable($entry.Key, $entry.Value, 'Process')
            }
        }
        if ($env:CUDA_PATH) { $env:PATH = "$env:CUDA_PATH\bin;$env:CUDA_PATH\bin\x64;$env:PATH" }
    }
    $cmake = Get-Command cmake -ErrorAction SilentlyContinue
    if ($cmake) { $cmakePath = $cmake.Source }
    elseif (Test-Path '.tools/python/cmake/data/bin/cmake.exe') {
        $cmakePath = Join-Path $root '.tools/python/cmake/data/bin/cmake.exe'
    } else { throw 'Install CMake 3.24 or newer and add it to PATH.' }
    $cuda = if ($CpuOnly) { 'OFF' } else { 'ON' }
    & $cmakePath -S . -B $BuildDirectory -G 'Visual Studio 17 2022' -A x64 "-DMC_ENABLE_CUDA=$cuda" "-DCMAKE_CUDA_ARCHITECTURES=$Architecture"
    if ($LASTEXITCODE -ne 0) { throw 'CMake configuration failed.' }
    & $cmakePath --build $BuildDirectory --config Release --parallel
    if ($LASTEXITCODE -ne 0) { throw 'Build failed.' }
    $ctest = Join-Path (Split-Path $cmakePath) 'ctest.exe'
    & $ctest --test-dir $BuildDirectory -C Release --output-on-failure
    if ($LASTEXITCODE -ne 0) { throw 'Tests failed.' }
} finally { Pop-Location }
