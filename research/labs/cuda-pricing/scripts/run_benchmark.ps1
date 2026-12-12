param([int]$Repeats = 10, [string]$Backend = 'both', [string]$BuildDirectory = 'build')
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Push-Location $root
try {
    $cudaPath = [Environment]::GetEnvironmentVariable('CUDA_PATH', 'Machine')
    if ($cudaPath) { $env:PATH = "$cudaPath\bin;$cudaPath\bin\x64;$env:PATH" }
    New-Item -ItemType Directory -Force -Path results | Out-Null
    $exe = Join-Path $BuildDirectory 'Release/mc_benchmark.exe'
    if (-not (Test-Path $exe)) { throw 'Build the project first with scripts/build.ps1.' }
    & $exe --backend $Backend --repeats $Repeats --csv results/benchmark.csv
    if ($LASTEXITCODE -ne 0) { throw 'Benchmark failed.' }
} finally { Pop-Location }
