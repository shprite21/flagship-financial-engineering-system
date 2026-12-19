# Build the checkout-only WebView2 host without installing or changing machine settings.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$SdkPackage,
    [Parameter(Mandatory)][ValidatePattern('^[A-Za-z0-9_-]{1,70}$')][string]$BuildName
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$root = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '../..')).Path
$folder = Join-Path $root "outputs/verification/$BuildName"
$node = (Get-Command node.exe -CommandType Application | Select-Object -First 1).Source
$framework = Join-Path $env:SystemRoot 'Microsoft.NET/Framework64/v4.0.30319'
$finder = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio/Installer/vswhere.exe'
$csc = & $finder -latest -products '*' -find 'MSBuild\**\Bin\Roslyn\csc.exe' | Select-Object -First 1
if (-not $csc -or -not (Test-Path -LiteralPath $framework)) { throw 'Visual Studio C# tools and .NET Framework x64 are required.' }
$build = (Get-Content -LiteralPath (Join-Path $root 'apps/web/dist/server/BUILD_ID') -Raw).Trim()
if ($build -cnotmatch '^[A-Za-z0-9_-]{1,100}$') { throw 'Missing or invalid production build.' }
$package = (Resolve-Path -LiteralPath $SdkPackage).Path
$expected = 'CE932A5FC2E49A050839434EEC3D31F8FF0B7CB8E2FFCC79CB541B256F4B1F2B'
if ((Get-FileHash -LiteralPath $package -Algorithm SHA256).Hash -ne $expected) { throw 'WebView2 1.0.4402.50 package digest mismatch.' }
$stage = New-Item -ItemType Directory -Path $folder
Add-Type -AssemblyName System.IO.Compression.FileSystem
$zip = [IO.Compression.ZipFile]::OpenRead($package)
try {
    foreach ($entry in @('lib/net462/Microsoft.Web.WebView2.Core.dll','lib/net462/Microsoft.Web.WebView2.WinForms.dll',
                         'runtimes/win-x64/native/WebView2Loader.dll','LICENSE.txt')) {
        $name = [IO.Path]::GetFileName($entry)
        $file = Join-Path $folder $name
        [IO.Compression.ZipFileExtensions]::ExtractToFile($zip.GetEntry($entry), $file)
        if ($name.EndsWith('.dll')) {
            $sig = Get-AuthenticodeSignature -LiteralPath $file
            if ($sig.Status -ne 'Valid' -or $sig.SignerCertificate.Subject -notmatch '^CN=Microsoft Corporation,') {
                throw "Unverified WebView2 library $name"
            }
        }
    }
} finally { $zip.Dispose() }

# Bind this developer binary to the built site and this checkout's service and engine sources.
$sources = & git -C $root ls-files --cached --others --exclude-standard -- 'apps/engine/*.py' 'apps/engine/monument/*.json' 'apps/engine/requirements.lock.txt' 'apps/engine/pyproject.toml' 'apps/gateway/*.mjs'
if ($LASTEXITCODE -ne 0 -or 'apps/engine/serve.py' -notin $sources) { throw 'Engine source inventory unavailable.' }
$dist = Get-ChildItem -LiteralPath (Join-Path $root 'apps/web/dist') -Recurse -Force -File |
    ForEach-Object { $_.FullName.Substring($root.Length+1).Replace('\','/') }
$inputs = [ordered]@{}
$paths = @($dist) + @('apps/web/scripts/serve-built.mjs','apps/web/scripts/desktop-service.mjs') + @($sources)
foreach ($path in ($paths | Sort-Object -Unique)) {
    if ($path -match '/(tests|evidence_tests)/') { continue }
    $file = Get-Item -Force -LiteralPath (Join-Path $root $path)
    if ($file.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw "Unexpected reparse point for $path" }
    $inputs[$path] = (Get-FileHash -LiteralPath $file.FullName).Hash
}
$manifest = Join-Path $folder 'runtime.json'
$inputs | ConvertTo-Json -Compress | Set-Content -LiteralPath $manifest -Encoding ascii
$stamp = Join-Path $folder 'Build.cs'
$values = [ordered]@{
    Root = $root
    Node = $node
    NodeHash = (Get-FileHash -LiteralPath $node).Hash
    ManifestHash = (Get-FileHash -LiteralPath $manifest).Hash
    Web = $build
    Logo = (Join-Path $root 'apps/web/dist/client/monument.png')
    LogoHash = $inputs['apps/web/dist/client/monument.png']
}
$fields = foreach ($pair in $values.GetEnumerator()) {
    'internal const string ' + $pair.Key + ' = @"' + $pair.Value.Replace('"','""') + '";'
}
Set-Content -LiteralPath $stamp -Value (@('internal static class Build {') + $fields + @('}')) -Encoding utf8
$exe = Join-Path $folder 'FES.exe'
$options = @('/noconfig','/nostdlib+','/nologo','/target:winexe','/platform:x64','/deterministic+',
    '/optimize+','/warnaserror+','/langversion:latest',"/out:$exe",("/win32manifest:" + (Join-Path $PSScriptRoot 'app.manifest')))
foreach ($lib in 'mscorlib','System','System.Core','System.Drawing','System.Windows.Forms','System.Web.Extensions') {
    $options += '/reference:' + (Join-Path $framework "$lib.dll")
}
foreach ($lib in 'Core','WinForms') { $options += '/reference:' + (Join-Path $folder "Microsoft.Web.WebView2.$lib.dll") }
$files = Get-ChildItem -LiteralPath $PSScriptRoot -Filter '*.cs' -File | Sort-Object Name | Select-Object -ExpandProperty FullName
& $csc @options $stamp @files
if ($LASTEXITCODE -ne 0) { throw 'Desktop host compilation failed.' }
$receipt = [ordered]@{
    mode = 'synthetic developer build'
    build = $build
    sdk = '1.0.4402.50'
    packageSha256 = $expected
    compiler = (& $csc -version)
    node = (& $node -v)
    signature = (Get-AuthenticodeSignature -LiteralPath $exe).Status.ToString()
    files = [ordered]@{}
}
foreach ($file in (Get-ChildItem -LiteralPath $folder -File | Sort-Object Name)) {
    $receipt.files[$file.Name] = (Get-FileHash -LiteralPath $file.FullName).Hash
}
$receipt | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath (Join-Path $folder 'build.json') -Encoding utf8
Write-Output $exe
