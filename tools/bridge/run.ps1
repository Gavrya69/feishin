$ErrorActionPreference = 'Stop'
$BridgeRoot = $PSScriptRoot
Set-Location $BridgeRoot

. (Join-Path $BridgeRoot 'scripts\service-common.ps1')
$WindowsService = Get-FeishinBridgeWindowsService
if ($WindowsService) {
    if (-not (Test-FeishinBridgeServiceOwnership -BridgeRoot $BridgeRoot)) {
        throw 'Служба FeishinBridge зарегистрирована из другой папки. Не буду запускать второй экземпляр.'
    }
    throw 'FeishinBridge уже зарегистрирован как Windows Service. Для запуска используй .\tools\bridge\start.ps1, чтобы не создать второй экземпляр.'
}

. (Join-Path $BridgeRoot 'scripts\prepare.ps1')
$Python = Initialize-BridgeEnvironment -BridgeRoot $BridgeRoot
if (-not $Python) { exit 0 }

Write-Host 'Запускаю Feishin Bridge в текущем окне. Для остановки нажми Ctrl+C.' -ForegroundColor Cyan
& $Python -m bridge.runner
exit $LASTEXITCODE
