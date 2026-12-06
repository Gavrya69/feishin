$ErrorActionPreference = 'Stop'
$BridgeRoot = $PSScriptRoot
Set-Location $BridgeRoot

. (Join-Path $BridgeRoot 'scripts\prepare.ps1')
$Python = Initialize-BridgeEnvironment -BridgeRoot $BridgeRoot
if (-not $Python) { exit 0 }

Write-Host 'Запускаю Feishin Bridge в текущем окне. Для остановки нажми Ctrl+C.' -ForegroundColor Cyan
& $Python -m bridge.runner
exit $LASTEXITCODE
