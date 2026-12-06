[CmdletBinding()]
param(
    [switch]$RestoreUserAutostart,
    [switch]$RemoveWrapperFiles
)

$ErrorActionPreference = 'Stop'
$BridgeRoot = (Resolve-Path (Split-Path -Parent $PSScriptRoot)).Path
$ServiceName = 'FeishinBridge'
$ServiceExe = Join-Path $BridgeRoot 'FeishinBridge.exe'
. (Join-Path $PSScriptRoot 'service-common.ps1')

$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = [Security.Principal.WindowsPrincipal]::new($identity)
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'Для удаления службы открой PowerShell от имени администратора и повтори команду.'
}

$cimService = Get-CimInstance Win32_Service -Filter "Name='$ServiceName'" -ErrorAction SilentlyContinue
if ($cimService) {
    $expected = [System.IO.Path]::GetFullPath($ServiceExe)
    $actual = Get-FeishinBridgeServiceExecutableFromPath -PathName $cimService.PathName
    if (-not $actual -or -not [string]::Equals([System.IO.Path]::GetFullPath($actual), $expected, [System.StringComparison]::OrdinalIgnoreCase)) {
        throw "Служба '$ServiceName' зарегистрирована не из '$ServiceExe'. Не буду останавливать или удалять неизвестную службу."
    }
    if (-not (Test-Path -LiteralPath $ServiceExe -PathType Leaf)) {
        throw "Служба $ServiceName существует, но wrapper отсутствует: $ServiceExe. Не удаляю её автоматически."
    }

    $service = Get-Service -Name $ServiceName
    if ($service.Status -ne 'Stopped') {
        Invoke-FeishinBridgeWrapper -BridgeRoot $BridgeRoot -Command 'stop'
        for ($Attempt = 0; $Attempt -lt 320; $Attempt++) {
            $service = Get-Service -Name $ServiceName -ErrorAction SilentlyContinue
            if (-not $service -or $service.Status -eq 'Stopped') { break }
            Start-Sleep -Milliseconds 250
        }
        $service = Get-Service -Name $ServiceName -ErrorAction SilentlyContinue
        if ($service -and $service.Status -ne 'Stopped') {
            throw "Не удалось остановить службу FeishinBridge. Текущее состояние: $($service.Status)."
        }
    }
    Invoke-FeishinBridgeWrapper -BridgeRoot $BridgeRoot -Command 'uninstall'
    Write-Host 'Служба FeishinBridge удалена. База, кэш, .env и логи сохранены.' -ForegroundColor Green
}
else {
    Write-Host 'Служба FeishinBridge не зарегистрирована.' -ForegroundColor Yellow
}

if ($RestoreUserAutostart) {
    & (Join-Path $BridgeRoot 'scripts\install-autostart.ps1')
}

if ($RemoveWrapperFiles) {
    foreach ($path in @($ServiceExe, (Join-Path $BridgeRoot 'FeishinBridge.xml'))) {
        if (Test-Path -LiteralPath $path) { Remove-Item -LiteralPath $path -Force }
    }
}
