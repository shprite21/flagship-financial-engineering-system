param([string]$Csv = 'results/benchmark.csv', [string]$Output = 'results/plots')
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$previousPythonPath = $env:PYTHONPATH
Push-Location $root
try {
    $bundledPython = Join-Path $env:USERPROFILE '.cache/codex-runtimes/codex-primary-runtime/dependencies/python/python.exe'
    if (Test-Path $bundledPython) { $python = $bundledPython }
    else { $python = (Get-Command python -ErrorAction Stop).Source }
    if (Test-Path '.tools/python/matplotlib') {
        $env:PYTHONPATH = "$(Join-Path $root '.tools/python');$previousPythonPath"
    }
    & $python scripts/plot_results.py $Csv --output $Output
    if ($LASTEXITCODE -ne 0) { throw 'Plotting failed. Ensure Matplotlib is installed.' }
} finally {
    $env:PYTHONPATH = $previousPythonPath
    Pop-Location
}
