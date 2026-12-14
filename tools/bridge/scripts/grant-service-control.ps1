[CmdletBinding()]
param(
    [string]$UserSid = '',
    [string]$ResultLogPath = ''
)

$ErrorActionPreference = 'Stop'
$BridgeRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
if ([string]::IsNullOrWhiteSpace($ResultLogPath)) {
    $ResultLogPath = Join-Path $env:TEMP 'FeishinBridge-service-permissions.log'
}

# Сохраняем SID исходного пользователя до запроса UAC: он может отличаться
# от SID повышенного процесса, если UAC запущен с другими учётными данными.
if ([string]::IsNullOrWhiteSpace($UserSid)) {
    $UserSid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
}

$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = [Security.Principal.WindowsPrincipal]::new($identity)
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    try {
        Remove-Item -LiteralPath $ResultLogPath -Force -ErrorAction SilentlyContinue
        $powershell = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
        $quotedScript = '"' + $PSCommandPath + '"'
        $quotedLog = '"' + $ResultLogPath + '"'
        $arguments = "-NoProfile -ExecutionPolicy Bypass -File $quotedScript -UserSid $UserSid -ResultLogPath $quotedLog"
        $elevated = Start-Process -FilePath $powershell -Verb RunAs -ArgumentList $arguments -Wait -PassThru
        $result = if (Test-Path -LiteralPath $ResultLogPath) { Get-Content -LiteralPath $ResultLogPath -Raw } else { 'Повышенный процесс не создал журнал результата.' }
        if ($elevated.ExitCode -ne 0 -or $result -notmatch '(?m)^SUCCESS:') {
            throw "Не удалось выдать права службе FeishinBridge (код $($elevated.ExitCode)). $result"
        }
        Write-Host $result.Trim() -ForegroundColor Green
        Write-Host 'Теперь повтори .\start.ps1 или .\stop.ps1 в обычном PowerShell.' -ForegroundColor Green
        exit 0
    }
    catch {
        Write-Error "Ошибка настройки прав службы: $($_.Exception.Message)"
        exit 1
    }
}

try {
    . (Join-Path $PSScriptRoot 'service-common.ps1')
    Grant-FeishinBridgeServiceControl -BridgeRoot $BridgeRoot -UserSid $UserSid
    $sidNow = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
    $logText = "SUCCESS: права состояния/запуска/остановки FeishinBridge проверены для SID $UserSid. Повышенный процесс: $sidNow."
    Set-Content -LiteralPath $ResultLogPath -Value $logText -Encoding UTF8
    Write-Host $logText -ForegroundColor Green
    exit 0
}
catch {
    $logText = "FAILED: $($_.Exception.Message)`r`n`r`nSID пользователя: $UserSid`r`nВремя: $(Get-Date -Format o)"
    try { Set-Content -LiteralPath $ResultLogPath -Value $logText -Encoding UTF8 } catch { }
    [Console]::Error.WriteLine($logText)
    exit 1
}
