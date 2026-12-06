$ErrorActionPreference = 'Stop'
$BridgeRoot = $PSScriptRoot
$PidFile = Join-Path $BridgeRoot 'data\bridge.pid'
$Python = Join-Path $BridgeRoot '.venv\Scripts\python.exe'
$BaseUrl = 'http://127.0.0.1:8765'

. (Join-Path $PSScriptRoot 'scripts\service-common.ps1')
$WindowsService = Get-FeishinBridgeWindowsService
if ($WindowsService -and -not (Test-FeishinBridgeServiceOwnership -BridgeRoot $BridgeRoot)) {
    throw 'Служба FeishinBridge зарегистрирована из другой папки. Не буду управлять неизвестной службой.'
}
if ($WindowsService) {
    try {
        $Health = Invoke-RestMethod -Uri "$BaseUrl/health" -TimeoutSec 2
        if ($WindowsService.Status -ne 'Running' -or $Health.status -ne 'ok') {
            throw "Состояние службы: $($WindowsService.Status); health: $($Health.status)"
        }
        Write-Host "Feishin Bridge работает как Windows Service ($($WindowsService.Status)): $BaseUrl" -ForegroundColor Green
        Write-Host "API: $BaseUrl/docs"
        exit 0
    } catch {
        Write-Host "Служба FeishinBridge не готова. Состояние: $($WindowsService.Status). Проверь data\logs\bridge.log и data\logs\service." -ForegroundColor Red
        exit 1
    }
}

if (-not (Test-Path $PidFile)) {
    Write-Host 'Bridge не запущен через start.ps1.' -ForegroundColor Yellow
    exit 1
}

$SavedPid = 0
if (-not [int]::TryParse((Get-Content $PidFile -Raw).Trim(), [ref]$SavedPid) -or $SavedPid -le 0) {
    Write-Host 'PID-файл повреждён. Запусти stop.ps1 для очистки.' -ForegroundColor Yellow
    exit 1
}

$ProcessInfo = Get-CimInstance Win32_Process -Filter "ProcessId = $SavedPid" -ErrorAction SilentlyContinue
$IsManagedBridge = $false
if ($ProcessInfo -and $ProcessInfo.ExecutablePath -and $ProcessInfo.CommandLine -and (Test-Path $Python)) {
    $SamePython = [string]::Equals(
        [System.IO.Path]::GetFullPath($ProcessInfo.ExecutablePath),
        [System.IO.Path]::GetFullPath($Python),
        [System.StringComparison]::OrdinalIgnoreCase
    )
    $IsManagedBridge = $SamePython -and ($ProcessInfo.CommandLine -match '(?i)-m\s+(uvicorn\s+bridge\.main:app|bridge\.runner)')
}

if (-not $IsManagedBridge) {
    Write-Host 'Процесс Bridge не найден; PID-файл устарел.' -ForegroundColor Yellow
    exit 1
}

try {
    $Health = Invoke-RestMethod -Uri "$BaseUrl/health" -TimeoutSec 2
    if ($Health.status -ne 'ok') { throw 'Health endpoint вернул неизвестное состояние.' }
    Write-Host "Bridge работает (PID $SavedPid): $BaseUrl" -ForegroundColor Green
    Write-Host "API: $BaseUrl/docs"
} catch {
    Write-Host "Процесс найден (PID $SavedPid), но API не отвечает. Проверь tools\bridge\data\logs." -ForegroundColor Red
    exit 1
}
