# FES and Monument Windows developer preview

This checkout contains an x64 .NET Framework WinForms host and a [local desktop service](../web/scripts/desktop-service.mjs). It targets the existing FES site and one shared local Python engine. Both entries use synthetic Monument data. Account, provider and execution routes are restricted. The service creates a fresh verification directory on every run. It cannot attach to an installed profile or supervise a trading account.

**Native launch remains unverified.** On 18 December 2026 Windows Application Control blocked the first unsigned executable before startup. The two final builds compiled reproducibly. Browser tests used the actual desktop service with separate Edge processes. Use the [local browser preview](../../docs/monument-chain.md#local-preview-of-the-production-build) on this machine. Keep application control in force. The next native test needs a trusted build on an authorized Windows system. See [Microsoft's signing guidance](https://learn.microsoft.com/en-us/windows/apps/develop/smart-app-control/code-signing-for-smart-app-control).

## Build inputs

The checkout build uses the existing Python 3.12 virtual environment, Node 24, the built vinext/Sites output, x64 .NET Framework, Roslyn from Visual Studio 2022 Build Tools, and the [Microsoft WebView2 SDK 1.0.4402.50](https://www.nuget.org/packages/Microsoft.Web.WebView2/1.0.4402.50). The build does not install dependencies or create shortcuts. Supply the original NuGet package as a file. The script pins its SHA-256, verifies Microsoft signatures for the two managed libraries and the native x64 loader, and copies the supplied SDK license. The host relies on an existing [Evergreen WebView2 runtime](https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/distribution). Runtime deployment, redistribution review for a full release, offline installation and a signed installer remain open.

From the checkout root in PowerShell, set `$sdk` to the absolute path of the pinned package. Build the web application once, then compile against those exact files. Choose fresh directory names for each run.

```powershell
Push-Location apps/web
try {
    node node_modules/vinext/dist/cli.js build
    if ($LASTEXITCODE -ne 0) { throw 'Web build failed' }
} finally { Pop-Location }
$first = 'host-' + [guid]::NewGuid().ToString('N')
$second = 'host-' + [guid]::NewGuid().ToString('N')
& ./apps/desktop/build.ps1 -SdkPackage $sdk -BuildName $first
& ./apps/desktop/build.ps1 -SdkPackage $sdk -BuildName $second
```

Each output is under `outputs/verification/<name>`. Keep its DLLs, license and manifest together. `Build.cs` is generated locally and contains machine-specific paths. The binary binds the checkout location, Node path and digest, site build ID, original Monument logo and runtime manifest hash. The [host](Service.cs) checks the pinned inputs before spawning Node. Rebuild after changing inputs. The manifest covers built assets and selected service and engine sources. It does not certify the operating system, interpreter or third-party dependency trees. A deterministic comparison requires the same checkout path, runtime, compiler and already built site.

## Lifecycle and restrictions

- The default entry and `--fes` request FES. `--monument` requests the separate Monument window. The [activation code](Activation.cs) uses a per-user checkout mutex and a user-restricted named pipe. The two ends check the peer's session and executable path. The pipe accepts a one-byte entry choice. An incompatible peer receives no URL or access token. Both windows have distinct [taskbar identities](https://learn.microsoft.com/en-us/windows/win32/properties/props-system-appusermodel-id).
- The .NET process launches a specific Node binary over redirected standard streams. The request contains a protocol number, frontend build ID and single-use challenge. Unexpected fields, a second command and mismatched versions fail. The service starts separate ephemeral IPv4 loopback listeners for the site, callbacks and private engine. The runtime receipt requires both HTML entry points, the authenticated synthetic profile and an idle monitor. The challenge response stays in the inherited pipe. The browser receives no engine credentials.
- The [WebView2 window](DesktopWindow.cs) uses a fresh browser directory. The native code restricts origins, new windows, frame navigation, permission requests and JSON downloads. Host objects, web messages, browser extensions and password saving are disabled. Readiness waits for the active workspace. See [WebView2 security guidance](https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/security).
- Closing the final preview asks for confirmation. Closing the owner's pipe drains the service. Loss of the engine ends the session. Reopen into a new isolated preview. The previous snapshot exports remain usable with the matching installation. Browser preferences and journals do not migrate between these origins. Persistent accounts, a stable installed origin, background execution, safe position handling, updates and recovery need separate qualification.

## Independent checks

At the repository root run `& ./research/validation/verify_monument_downloads.ps1` in a fresh PowerShell process. It compiles the standalone [filename check](MonumentDownload.cs) and tests the ten local JSON download routes, including attribution, breadth, correlation and variance exports. The host separately requires the active loopback origin. A digest in a route must match the suggested filename. Dated report URLs carry a timestamp, so only the report filename format can be checked before download.

From `apps/web` use the existing local Playwright module and Edge for the browser steps. The tests never need an account.

```powershell
node --test scripts/verify-desktop-service.mjs scripts/verify-local-build.mjs
node scripts/verify-desktop-session.mjs
node scripts/verify-desktop-session.mjs --fes-first
```

The browser commands print a fresh profile's `browser` directory. Each run downloads the synthetic correlation study, checks its suggested name and verifies its link to the snapshot. Its parent directory contains the readiness and shutdown receipts. Use those two parent paths as `$one` and `$two`. From the checkout root run the independent reader against both builds.

```powershell
& apps/engine/.venv/Scripts/python.exe -B research/validation/verify_desktop_build.py "outputs/verification/$first" "outputs/verification/$second" --sessions $one $two
```

The reader compares the binaries, checks PE headers and manifest binding, rehashes the local inputs and compares browser receipts. It never runs an executable. The service measurements cover process start through the stated event and a separate shutdown duration. Node peak resident memory excludes Python and Edge.

When a trusted build is available, the host accepts `--verify=<32 lowercase hexadecimal characters>` for two hidden preview windows with a unique test identity. Inspect the exit code, `outputs/verification/desktop-run-<id>/result.json`, both screen captures and the matching service shutdown receipt. Missing evidence or a blocked process cannot count as a successful launch. Interactive activation, accessibility, high DPI, taskbar grouping, install, upgrade and uninstall must still be verified separately.

### Verify an approved native preview

On an authorized Windows machine with the pinned build and WebView2 runtime,
obtain the signed build, expected publisher thumbprint and post-signing
executable hash through your normal trusted channel. Do not disable Application
Control, install certificates through this workflow, share a private signing
key, or assume an unsigned checkout build is approved.

Run from the matching repository checkout:

```powershell
& ./research/validation/run_trusted_desktop_native.ps1 -Executable $exe -ExpectedSignerThumbprint $publisher -ExpectedExecutableSha256 $signedHash
```

The wrapper checks the executable hash, its signer, and the adjacent Microsoft SDK
library signatures before launching only the
synthetic two-window verification mode with a six-minute ceiling. Use the stable
Evergreen WebView2 channel; prerelease version strings do not satisfy this gate.
The reader checks the exit code, distinct structurally valid PNG byte streams
(not their visual contents), and matching server startup/shutdown receipts. Keep the complete run folders private; the output is compact
and contains no market data, secrets or credentials. The standalone receipt
reader does not establish signer trust, process attestation or interactive
installed-platform behavior. Accessibility, DPI, taskbar and signed
installation/upgrade/recovery need their own acceptance evidence.
