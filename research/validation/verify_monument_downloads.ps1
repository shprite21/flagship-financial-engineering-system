# Exercise the desktop file naming contract without starting WebView2 or a host.
$ErrorActionPreference = 'Stop'
$source = (Resolve-Path -LiteralPath "$PSScriptRoot/../../apps/desktop/MonumentDownload.cs").Path
Add-Type -Path $source
$root = 'http://127.0.0.1:5273/integrations/engine/api/research/monument/'
$key = 'a' * 64
$json = 'application/json'
$routes = [ordered]@{
    "snapshots/$key/export" = ''
    "tapes/$key/export" = 'tape-'
    "surfaces/$key/export" = 'surface-'
    "forecasts/$key/export" = 'forecast-'
    "attributions/$key/export" = 'attribution-'
    "breadth/$key/export" = 'breadth-'
    "correlation/$key/export" = 'correlation-'
    "decisions/$key/export" = 'decision-'
    "momentum/$key/export" = 'momentum-'
    "direction/$key/export" = 'direction-'
    "variance/$key/export" = 'variance-'
    "monitor/export/$key" = 'capture-'
    'coverage/as-of/2026-12-14T05:00:00Z' = 'reports-'
}
foreach ($route in $routes.Keys) {
    $url = $root + $route
    $name = 'monument-' + $routes[$route] + $key + '.json'
    if (-not [MonumentDownload]::Matches($url, $json, $name)) { throw "Missing export $route" }
    if ([MonumentDownload]::Matches($url, 'text/html', $name) -or
        [MonumentDownload]::Matches($url + '?extra', $json, $name) -or
        [MonumentDownload]::Matches($url + '#part', $json, $name) -or
        [MonumentDownload]::Matches($url, $json, $name + '.txt') -or
        [MonumentDownload]::Matches($url, $json, 'monument-other-' + $key + '.json') -or
        [MonumentDownload]::Matches($root + "other/$key/export", $json, $name)) {
        throw "Unexpected download accepted for $route"
    }
    if ($route.Contains($key) -and [MonumentDownload]::Matches($url, $json, $name.Replace($key, ('b' * 64)))) {
        throw "Wrong key accepted for $route"
    }
}
Write-Output "Verified $($routes.Count) desktop download routes and filenames."
