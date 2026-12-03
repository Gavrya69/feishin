$ErrorActionPreference = 'Stop'
$BridgeRoot = $PSScriptRoot
$PidFile = Join-Path $BridgeRoot 'data\bridge.pid'
$Python = Join-Path $BridgeRoot '.venv\Scripts\python.exe'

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
    $IsManagedBridge = $SamePython -and ($ProcessInfo.CommandLine -match '(?i)-m\s+uvicorn\s+bridge\.main:app')
}

if (-not $IsManagedBridge) {
    Remove-Item $PidFile -Force -ErrorAction SilentlyContinue
    throw "PID $SavedPid больше не принадлежит Feishin Bridge. Чужой процесс не завершал; PID-файл удалён."
}

Stop-Process -Id $SavedPid -Force
for ($Attempt = 0; $Attempt -lt 20; $Attempt++) {
    if (-not (Get-Process -Id $SavedPid -ErrorAction SilentlyContinue)) { break }
    Start-Sleep -Milliseconds 250
}

if (Get-Process -Id $SavedPid -ErrorAction SilentlyContinue) {
    throw "Не удалось остановить Bridge (PID $SavedPid). Проверь права процесса."
}

Remove-Item $PidFile -Force -ErrorAction SilentlyContinue
Write-Host 'Feishin Bridge остановлен.' -ForegroundColor Green
