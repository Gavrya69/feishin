$ErrorActionPreference = 'Stop'
$BridgeRoot = $PSScriptRoot
Set-Location $BridgeRoot

$HostAddress = '127.0.0.1'
$Port = 8765
$DataDir = Join-Path $BridgeRoot 'data'
$LogDir = Join-Path $DataDir 'logs'
$PidFile = Join-Path $DataDir 'bridge.pid'
$StdOutLog = Join-Path $LogDir 'console.out.log'
$StdErrLog = Join-Path $LogDir 'console.err.log'

# If installed as a Windows Service, control WinSW instead of starting a second user process.
. (Join-Path $BridgeRoot 'scripts\service-common.ps1')
$WindowsService = Get-FeishinBridgeWindowsService
if ($WindowsService -and -not (Test-FeishinBridgeServiceOwnership -BridgeRoot $BridgeRoot)) {
    throw 'Служба FeishinBridge зарегистрирована из другой папки. Не буду управлять неизвестной службой.'
}
if ($WindowsService) {
    if ($WindowsService.Status -ne 'Running') {
        Invoke-FeishinBridgeWrapper -BridgeRoot $BridgeRoot -Command 'start'
    }
    $Ready = $false
    for ($Attempt = 0; $Attempt -lt 60; $Attempt++) {
        try {
            $Health = Invoke-RestMethod -Uri "http://${HostAddress}:$Port/health" -TimeoutSec 2
            if ($Health.status -eq 'ok') { $Ready = $true; break }
        } catch { }
        Start-Sleep -Milliseconds 500
    }
    if (-not $Ready) {
        $State = (Get-Service -Name 'FeishinBridge' -ErrorAction SilentlyContinue).Status
        throw "Служба FeishinBridge не ответила на health-check (состояние: $State). Проверь data\logs\bridge.log и data\logs\service."
    }
    Write-Host "Feishin Bridge работает как Windows Service: http://${HostAddress}:$Port" -ForegroundColor Green
    exit 0
}

. (Join-Path $BridgeRoot 'scripts\prepare.ps1')
$Python = Initialize-BridgeEnvironment -BridgeRoot $BridgeRoot
if (-not $Python) { exit 0 }

New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
$PythonFullPath = [System.IO.Path]::GetFullPath($Python)

# PID-файл проверяется вместе с путём Python и командной строкой, чтобы случайно не завершить чужой процесс.
if (Test-Path $PidFile) {
    $SavedPidText = (Get-Content $PidFile -Raw).Trim()
    $SavedPid = 0
    if ([int]::TryParse($SavedPidText, [ref]$SavedPid) -and $SavedPid -gt 0) {
        $SavedProcess = Get-CimInstance Win32_Process -Filter "ProcessId = $SavedPid" -ErrorAction SilentlyContinue
        $IsBridgeProcess = $false
        if ($SavedProcess -and $SavedProcess.ExecutablePath -and $SavedProcess.CommandLine) {
            $SamePython = [string]::Equals(
                [System.IO.Path]::GetFullPath($SavedProcess.ExecutablePath),
                $PythonFullPath,
                [System.StringComparison]::OrdinalIgnoreCase
            )
            $IsBridgeProcess = $SamePython -and ($SavedProcess.CommandLine -match '(?i)-m\s+(uvicorn\s+bridge\.main:app|bridge\.runner)')
        }

        if ($IsBridgeProcess) {
            try {
                $Health = Invoke-RestMethod -Uri "http://${HostAddress}:$Port/health" -TimeoutSec 2
                if ($Health.status -eq 'ok') {
                    Write-Host "Feishin Bridge уже работает (PID $SavedPid): http://${HostAddress}:$Port" -ForegroundColor Green
                    exit 0
                }
            } catch {
                throw "Процесс Bridge (PID $SavedPid) существует, но API не отвечает. Проверь логи: $StdErrLog"
            }
        }
    }
    Remove-Item $PidFile -Force -ErrorAction SilentlyContinue
}

# Не запускаем второй экземпляр, если порт занят неизвестным процессом.
$PortProbe = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Parse($HostAddress), $Port)
try {
    $PortProbe.Start()
} catch {
    throw "Порт $Port уже занят. Не буду завершать неизвестный процесс; проверь, что слушает этот порт."
} finally {
    $PortProbe.Stop()
}

# Перед запуском сохраняем логи предыдущего процесса, чтобы файлы перенаправления были новыми.
$Stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
foreach ($LogFile in @($StdOutLog, $StdErrLog)) {
    if (Test-Path $LogFile) {
        Move-Item -Path $LogFile -Destination "$LogFile.$Stamp.bak" -Force
    }
}

$Process = Start-Process -FilePath $Python `
    -ArgumentList @('-m', 'bridge.runner') `
    -WorkingDirectory $BridgeRoot `
    -WindowStyle Hidden `
    -RedirectStandardOutput $StdOutLog `
    -RedirectStandardError $StdErrLog `
    -PassThru

Set-Content -Path $PidFile -Value $Process.Id -Encoding ascii
$Ready = $false
for ($Attempt = 0; $Attempt -lt 30; $Attempt++) {
    $CurrentProcess = Get-Process -Id $Process.Id -ErrorAction SilentlyContinue
    if (-not $CurrentProcess) { break }

    try {
        $Health = Invoke-RestMethod -Uri "http://${HostAddress}:$Port/health" -TimeoutSec 2
        if ($Health.status -eq 'ok') {
            $Ready = $true
            break
        }
    } catch { }

    Start-Sleep -Milliseconds 500
}

if (-not $Ready) {
    $CurrentProcess = Get-Process -Id $Process.Id -ErrorAction SilentlyContinue
    if ($CurrentProcess) {
        Stop-Process -Id $Process.Id -Force -ErrorAction SilentlyContinue
    }
    Remove-Item $PidFile -Force -ErrorAction SilentlyContinue
    $RecentErrors = if (Test-Path $StdErrLog) { (Get-Content $StdErrLog -Tail 30 -ErrorAction SilentlyContinue) -join [Environment]::NewLine } else { 'Файл ошибок пока не создан.' }
    throw "Feishin Bridge не запустился. Лог ошибок: $StdErrLog`n$RecentErrors"
}

Write-Host "Feishin Bridge запущен (PID $($Process.Id)): http://${HostAddress}:$Port" -ForegroundColor Green
Write-Host "API: http://${HostAddress}:$Port/docs"
Write-Host "Остановить: .\stop.ps1 (с корректным завершением фоновых задач)"
