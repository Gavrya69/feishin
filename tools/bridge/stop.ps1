$ErrorActionPreference = 'Stop'
$BridgeRoot = $PSScriptRoot
$PidFile = Join-Path $BridgeRoot 'data\bridge.pid'
$Python = Join-Path $BridgeRoot '.venv\Scripts\python.exe'

. (Join-Path $BridgeRoot 'scripts\service-common.ps1')
$WindowsService = Get-FeishinBridgeWindowsService
if ($WindowsService -and -not (Test-FeishinBridgeServiceOwnership -BridgeRoot $BridgeRoot)) {
    throw 'Служба FeishinBridge зарегистрирована из другой папки. Не буду управлять неизвестной службой.'
}
if ($WindowsService) {
    if ($WindowsService.Status -ne 'Stopped') {
        Invoke-FeishinBridgeWrapper -BridgeRoot $BridgeRoot -Command 'stop'
        for ($Attempt = 0; $Attempt -lt 280; $Attempt++) {
            $CurrentService = Get-Service -Name 'FeishinBridge' -ErrorAction SilentlyContinue
            if (-not $CurrentService -or $CurrentService.Status -eq 'Stopped') { break }
            Start-Sleep -Milliseconds 250
        }
    }
    $FinalService = Get-Service -Name 'FeishinBridge' -ErrorAction SilentlyContinue
    if ($FinalService -and $FinalService.Status -ne 'Stopped') {
        throw "Служба FeishinBridge не остановилась. Текущее состояние: $($FinalService.Status)."
    }
    Write-Host 'Служба FeishinBridge остановлена.' -ForegroundColor Green
    exit 0
}

if (-not (Test-Path $PidFile)) {
    Write-Host 'PID-файл Bridge не найден. Управляемый экземпляр не запущен.' -ForegroundColor Yellow
    Write-Host 'Если сервис запущен через run.ps1, останови его сочетанием Ctrl+C в том окне.'
    exit 0
}

$SavedPid = 0
$SavedPidText = (Get-Content $PidFile -Raw).Trim()
if (-not [int]::TryParse($SavedPidText, [ref]$SavedPid) -or $SavedPid -le 0) {
    Remove-Item $PidFile -Force -ErrorAction SilentlyContinue
    throw 'PID-файл повреждён; удалил его. Проверь, работает ли Bridge, и повтори запуск.'
}

$ProcessInfo = Get-CimInstance Win32_Process -Filter "ProcessId = $SavedPid" -ErrorAction SilentlyContinue
if (-not $ProcessInfo) {
    Remove-Item $PidFile -Force -ErrorAction SilentlyContinue
    Write-Host 'Bridge уже остановлен; удалён устаревший PID-файл.' -ForegroundColor Yellow
    exit 0
}

$ExpectedPython = [System.IO.Path]::GetFullPath($Python)
$IsManagedBridge = $false
if ($ProcessInfo.ExecutablePath -and $ProcessInfo.CommandLine -and (Test-Path $Python)) {
    $SamePython = [string]::Equals(
        [System.IO.Path]::GetFullPath($ProcessInfo.ExecutablePath),
        $ExpectedPython,
        [System.StringComparison]::OrdinalIgnoreCase
    )
    $IsManagedBridge = $SamePython -and ($ProcessInfo.CommandLine -match '(?i)-m\s+(uvicorn\s+bridge\.main:app|bridge\.runner)')
}

if (-not $IsManagedBridge) {
    Remove-Item $PidFile -Force -ErrorAction SilentlyContinue
    throw "PID $SavedPid больше не принадлежит Feishin Bridge. Чужой процесс не завершал; PID-файл удалён."
}

$BaseUrl = 'http://127.0.0.1:8765'
$Token = $env:BRIDGE_API_TOKEN
if (-not $Token) {
    $EnvFile = Join-Path $BridgeRoot '.env'
    if (Test-Path $EnvFile) {
        $TokenLine = Get-Content $EnvFile | Where-Object { $_ -match '^\s*BRIDGE_API_TOKEN\s*=' } | Select-Object -Last 1
        if ($TokenLine) {
            $Token = ($TokenLine -replace '^\s*BRIDGE_API_TOKEN\s*=\s*', '').Trim()
            if (($Token.StartsWith('"') -and $Token.EndsWith('"')) -or ($Token.StartsWith("'") -and $Token.EndsWith("'"))) {
                $Token = $Token.Substring(1, $Token.Length - 2)
            }
        }
    }
}
if (-not $Token) {
    $TokenFile = Join-Path $BridgeRoot 'data\api-token.txt'
    if (Test-Path $TokenFile) { $Token = (Get-Content $TokenFile -Raw).Trim() }
}

$GracefulRequested = $false
if ($Token) {
    try {
        $Response = Invoke-RestMethod -Method Post -Uri "$BaseUrl/api/v1/bridge/shutdown" -Headers @{ 'X-Bridge-Token' = $Token } -TimeoutSec 3
        $GracefulRequested = [bool]$Response.requested
    } catch {
        Write-Host 'Graceful shutdown не подтверждён; проверю завершение процесса перед принудительным остановом.' -ForegroundColor Yellow
    }
}

if ($GracefulRequested) {
    for ($Attempt = 0; $Attempt -lt 120; $Attempt++) {
        if (-not (Get-Process -Id $SavedPid -ErrorAction SilentlyContinue)) { break }
        Start-Sleep -Milliseconds 250
    }
}

if (Get-Process -Id $SavedPid -ErrorAction SilentlyContinue) {
    Write-Host 'Bridge не завершился штатно за отведённое время; останавливаю процесс принудительно.' -ForegroundColor Yellow
    Stop-Process -Id $SavedPid -Force
    for ($Attempt = 0; $Attempt -lt 20; $Attempt++) {
        if (-not (Get-Process -Id $SavedPid -ErrorAction SilentlyContinue)) { break }
        Start-Sleep -Milliseconds 250
    }
}

if (Get-Process -Id $SavedPid -ErrorAction SilentlyContinue) {
    throw "Не удалось остановить Bridge (PID $SavedPid). Проверь права процесса."
}

Remove-Item $PidFile -Force -ErrorAction SilentlyContinue
Write-Host 'Feishin Bridge остановлен.' -ForegroundColor Green
