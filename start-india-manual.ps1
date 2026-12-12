param([ValidateRange(1,65535)][int]$Port=5273,[ValidateRange(1,65535)][int]$GatewayPort=5274)
# Compatibility entry point. The canonical launcher configures the India workspace.
& (Join-Path $PSScriptRoot 'start-flagship.ps1') -Port $Port -GatewayPort $GatewayPort
