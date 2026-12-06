[CmdletBinding()]
param(
    [string]$WinSWPath = '',
    [switch]$NoStart
)

$ErrorActionPreference = 'Stop'
$BridgeRoot = (Resolve-Path (Split-Path -Parent $PSScriptRoot)).Path
$ServiceName = 'FeishinBridge'
$ServiceExe = Join-Path $BridgeRoot 'FeishinBridge.exe'
$ServiceXml = Join-Path $BridgeRoot 'FeishinBridge.xml'
$LegacyPidFile = Join-Path $BridgeRoot 'data\bridge.pid'
$VbsPath = Join-Path ([Environment]::GetFolderPath('Startup')) 'Feishin Bridge.vbs'

. (Join-Path $PSScriptRoot 'service-common.ps1')

$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = [Security.Principal.WindowsPrincipal]::new($identity)
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'Для установки службы открой PowerShell от имени администратора и повтори команду.'
}

if (-not (Test-Path -LiteralPath $ServiceXml -PathType Leaf)) {
    throw "Не найден файл конфигурации WinSW: $ServiceXml"
}

# Подготовка окружения заранее: Windows SCM не должен создавать venv или устанавливать pip-пакеты.
. (Join-Path $BridgeRoot 'scripts\prepare.ps1')
$Python = Initialize-BridgeEnvironment -BridgeRoot $BridgeRoot
if (-not $Python) {
    throw 'Сначала заполни tools\bridge\.env, затем повтори установку службы.'
}

# Caddy.exe — веб-сервер, не Windows Service Wrapper. Для Bridge используется
# отдельный WinSW. Сначала пробуем явно переданный путь или подтверждённый WinSW
# из FeishinWeb; если его нет (обычный сценарий при прямом запуске caddy.exe),
# скачиваем закреплённый релиз и проверяем SHA-256 перед использованием.
$WinSWPathExplicit = -not [string]::IsNullOrWhiteSpace($WinSWPath)
$DownloadedWinSWPath = $null
$WinSWVersion = '2.14.2'
$WinSWDownloadUrl = 'https://github.com/winsw/winsw/releases/download/v2.14.2/WinSW-x64.exe'
$WinSWSha256 = '77BC980A0AD882ADA588D7682AD4281FCDF4A540E6DD599E35D3A28D1F622448'

function Test-IsWinSWExecutable {
    param([Parameter(Mandatory = $true)][string]$Path)
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) { return $false }
    $info = [System.Diagnostics.FileVersionInfo]::GetVersionInfo($Path)
    if ($info.ProductName -and $info.ProductName -notmatch '(?i)WinSW|Windows Service Wrapper') { return $false }
    if ($info.FileMajorPart -gt 0 -and $info.FileMajorPart -ne 2) { return $false }
    return [bool]($info.ProductName -match '(?i)WinSW|Windows Service Wrapper' -or $info.FileMajorPart -eq 2)
}

function Get-VerifiedWinSW {
    param(
        [Parameter(Mandatory = $true)][string]$Url,
        [Parameter(Mandatory = $true)][string]$ExpectedSha256,
        [Parameter(Mandatory = $true)][string]$Version
    )

    $downloadDirectory = Join-Path ([System.IO.Path]::GetTempPath()) 'FeishinBridge-setup'
    $downloadPath = Join-Path $downloadDirectory "WinSW-x64-v$Version.exe"
    New-Item -ItemType Directory -Force -Path $downloadDirectory | Out-Null

    if (Test-Path -LiteralPath $downloadPath -PathType Leaf) {
        $cachedHash = (Get-FileHash -LiteralPath $downloadPath -Algorithm SHA256).Hash
        if ($cachedHash -eq $ExpectedSha256) {
            try { Unblock-File -LiteralPath $downloadPath -ErrorAction SilentlyContinue } catch { }
            return $downloadPath
        }
        Remove-Item -LiteralPath $downloadPath -Force
    }

    Write-Host "WinSW 2.x не найден. Загружаю официальный WinSW v$Version..." -ForegroundColor Cyan
    $oldProtocol = [Net.ServicePointManager]::SecurityProtocol
    try {
        [Net.ServicePointManager]::SecurityProtocol = $oldProtocol -bor [Net.SecurityProtocolType]::Tls12
        Invoke-WebRequest -Uri $Url -OutFile $downloadPath -UseBasicParsing -TimeoutSec 120
    }
    catch {
        Remove-Item -LiteralPath $downloadPath -Force -ErrorAction SilentlyContinue
        throw "Не удалось скачать WinSW с официального релиза. Проверь интернет или скачай WinSW-x64.exe вручную и передай -WinSWPath. Подробности: $($_.Exception.Message)"
    }
    finally {
        [Net.ServicePointManager]::SecurityProtocol = $oldProtocol
    }

    $actualHash = (Get-FileHash -LiteralPath $downloadPath -Algorithm SHA256).Hash
    if ($actualHash -ne $ExpectedSha256) {
        Remove-Item -LiteralPath $downloadPath -Force -ErrorAction SilentlyContinue
        throw "SHA-256 скачанного WinSW не совпал. Ожидался $ExpectedSha256, получен $actualHash. Файл удалён; установка отменена."
    }

    # Проверили точный официальный SHA-256 — удаляем Internet Zone marker, если он добавлен Windows.
    try { Unblock-File -LiteralPath $downloadPath -ErrorAction SilentlyContinue } catch { }
    return $downloadPath
}

if ($WinSWPathExplicit) {
    if (-not (Test-Path -LiteralPath $WinSWPath -PathType Leaf)) {
        throw "Указанный WinSW не найден: $WinSWPath"
    }
    $WinSWPath = (Resolve-Path -LiteralPath $WinSWPath).Path
    if (-not (Test-IsWinSWExecutable -Path $WinSWPath)) {
        throw "Файл '$WinSWPath' не распознан как WinSW 2.x. caddy.exe — это веб-сервер, его нельзя передавать в -WinSWPath."
    }
}
else {
    $candidatePath = $null
    $FeishinWeb = Get-CimInstance Win32_Service -Filter "Name='FeishinWeb'" -ErrorAction SilentlyContinue
    if ($FeishinWeb) {
        $candidatePath = Get-FeishinBridgeServiceExecutableFromPath -PathName $FeishinWeb.PathName
        if ($candidatePath -and (Test-IsWinSWExecutable -Path $candidatePath)) {
            $WinSWPath = (Resolve-Path -LiteralPath $candidatePath).Path
            Write-Host "Использую существующий WinSW: $WinSWPath" -ForegroundColor Cyan
        }
        elseif ($candidatePath) {
            Write-Host "Служба FeishinWeb указывает на '$candidatePath', но это не WinSW. Не изменяю Caddy; загружу отдельный wrapper для Bridge." -ForegroundColor Yellow
        }
    }

    if (-not $WinSWPath) {
        $DownloadedWinSWPath = Get-VerifiedWinSW -Url $WinSWDownloadUrl -ExpectedSha256 $WinSWSha256 -Version $WinSWVersion
        $WinSWPath = $DownloadedWinSWPath
    }
}

$WinSWPath = (Resolve-Path -LiteralPath $WinSWPath).Path
if ([string]::Equals($WinSWPath, $ServiceExe, [System.StringComparison]::OrdinalIgnoreCase)) {
    throw 'WinSWPath указывает на целевой FeishinBridge.exe. Укажи отдельный исходный WinSW 2.x.'
}

$sourceInfo = [System.Diagnostics.FileVersionInfo]::GetVersionInfo($WinSWPath)
if ($sourceInfo.ProductName -and $sourceInfo.ProductName -notmatch '(?i)WinSW|Windows Service Wrapper') {
    throw "Файл '$WinSWPath' не похож на WinSW (ProductName: $($sourceInfo.ProductName))."
}
if ($sourceInfo.FileMajorPart -gt 0 -and $sourceInfo.FileMajorPart -ne 2) {
    throw "Нужен WinSW 2.x, а у '$WinSWPath' обнаружена версия $($sourceInfo.FileVersion)."
}
if ($sourceInfo.FileMajorPart -eq 0 -and -not $DownloadedWinSWPath) {
    Write-Warning 'Не удалось определить версию WinSW по метаданным файла; путь был явно указан пользователем.'
}

$ExistingCimService = Get-CimInstance Win32_Service -Filter "Name='$ServiceName'" -ErrorAction SilentlyContinue
$PreviousServiceRunning = $false
$PreviousServiceBackedUp = $false
$LegacyProcessWasRunning = $false
$BackupDir = Join-Path ([System.IO.Path]::GetTempPath()) ("FeishinBridge-install-" + [guid]::NewGuid().ToString('N'))

function Test-BridgePortAvailable {
    $listener = $null
    try {
        $listener = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Loopback, 8765)
        $listener.Start()
        return $true
    }
    catch {
        return $false
    }
    finally {
        if ($listener) { $listener.Stop() }
    }
}

if ($ExistingCimService) {
    $ExpectedExe = [System.IO.Path]::GetFullPath($ServiceExe)
    $ExistingExe = Get-FeishinBridgeServiceExecutableFromPath -PathName $ExistingCimService.PathName
    if (-not $ExistingExe -or -not [string]::Equals([System.IO.Path]::GetFullPath($ExistingExe), $ExpectedExe, [System.StringComparison]::OrdinalIgnoreCase)) {
        throw "Служба '$ServiceName' уже существует, но принадлежит другому исполняемому файлу: $($ExistingCimService.PathName). Не изменяю её."
    }
    if (-not (Test-Path -LiteralPath $ServiceExe -PathType Leaf)) {
        throw "Служба '$ServiceName' существует, но WinSW wrapper отсутствует: $ServiceExe. Не изменяю регистрацию службы."
    }
    $PreviousServiceRunning = $ExistingCimService.State -ne 'Stopped'
    New-Item -ItemType Directory -Force -Path $BackupDir | Out-Null
    Copy-Item -LiteralPath $ServiceExe -Destination (Join-Path $BackupDir 'FeishinBridge.exe')
    Copy-Item -LiteralPath $ServiceXml -Destination (Join-Path $BackupDir 'FeishinBridge.xml')
    $PreviousServiceBackedUp = $true
}
elseif (Test-Path -LiteralPath $LegacyPidFile) {
    $legacy = Get-Content -LiteralPath $LegacyPidFile -Raw -ErrorAction SilentlyContinue
    $legacyPid = 0
    if ([int]::TryParse(([string]$legacy).Trim(), [ref]$legacyPid) -and $legacyPid -gt 0) {
        $LegacyProcessWasRunning = [bool](Get-Process -Id $legacyPid -ErrorAction SilentlyContinue)
    }
}

try {
    if ($ExistingCimService) {
        Write-Host 'Обнаружена существующая служба FeishinBridge; сохраняю резервную копию и обновляю wrapper.' -ForegroundColor Yellow
        if ($PreviousServiceRunning) {
            & $ServiceExe stop
            $exitCode = $LASTEXITCODE
            if ($exitCode -ne 0) { throw "Не удалось остановить существующую службу (WinSW exit code $exitCode)." }
            for ($Attempt = 0; $Attempt -lt 320; $Attempt++) {
                $current = Get-Service -Name $ServiceName -ErrorAction SilentlyContinue
                if (-not $current -or $current.Status -eq 'Stopped') { break }
                Start-Sleep -Milliseconds 250
            }
            $current = Get-Service -Name $ServiceName -ErrorAction SilentlyContinue
            if ($current -and $current.Status -ne 'Stopped') {
                throw "Существующая служба не остановилась. Текущее состояние: $($current.Status)."
            }
        }
        & $ServiceExe uninstall
        $exitCode = $LASTEXITCODE
        if ($exitCode -ne 0) { throw "Не удалось удалить регистрацию существующей службы (WinSW exit code $exitCode)." }
    }
    elseif (Test-Path -LiteralPath $LegacyPidFile) {
        # Переводим старый user-mode процесс под управление SCM до занятия порта службой.
        & (Join-Path $BridgeRoot 'stop.ps1')
        if (Test-Path -LiteralPath $LegacyPidFile) {
            throw 'После stop.ps1 остался PID-файл. Не буду запускать второй экземпляр Bridge.'
        }
    }

    if (-not (Test-BridgePortAvailable)) {
        $existingHealth = $null
        try { $existingHealth = Invoke-RestMethod -Uri 'http://127.0.0.1:8765/health' -TimeoutSec 2 } catch { }
        if ($existingHealth -and $existingHealth.service -eq 'feishin-bridge') {
            throw 'Порт 8765 всё ещё занят работающим Bridge. Останови его через stop.ps1 или Ctrl+C в окне run.ps1 и повтори установку, чтобы не создать второй экземпляр.'
        }
        throw 'Порт 8765 уже занят другим процессом. Не буду регистрировать службу, пока порт не освободится.'
    }

    New-Item -ItemType Directory -Force -Path (Join-Path $BridgeRoot 'data\logs\service') | Out-Null
    Copy-Item -LiteralPath $WinSWPath -Destination $ServiceExe -Force
    if ($DownloadedWinSWPath) { Write-Host "Используется отдельный WinSW v$WinSWVersion; Caddy не изменяется." -ForegroundColor Cyan }

    $installedInfo = [System.Diagnostics.FileVersionInfo]::GetVersionInfo($ServiceExe)
    Write-Host "WinSW wrapper: $ServiceExe ($($installedInfo.FileVersion))" -ForegroundColor Cyan

    & $ServiceExe install
    $exitCode = $LASTEXITCODE
    if ($exitCode -ne 0) { throw "WinSW install завершился с кодом $exitCode." }

    if (-not $NoStart) {
        Start-Service -Name $ServiceName
        $Ready = $false
        for ($Attempt = 0; $Attempt -lt 60; $Attempt++) {
            $service = Get-Service -Name $ServiceName -ErrorAction SilentlyContinue
            if ($service -and $service.Status -eq 'Running') {
                try {
                    $health = Invoke-RestMethod -Uri 'http://127.0.0.1:8765/health' -TimeoutSec 2
                    if ($health.status -eq 'ok' -and $health.service -eq 'feishin-bridge') {
                        $Ready = $true
                        break
                    }
                } catch { }
            }
            Start-Sleep -Seconds 1
        }
        if (-not $Ready) {
            $state = (Get-Service -Name $ServiceName -ErrorAction SilentlyContinue).Status
            throw "Служба установлена, но Bridge не прошёл health-check (состояние: $state). Смотри data\logs\bridge.log и data\logs\service."
        }
    }

    # Старый Startup VBS удаляется только после успешной регистрации новой службы.
    if (Test-Path -LiteralPath $VbsPath) {
        Remove-Item -LiteralPath $VbsPath -Force
        Write-Host 'Удалён старый пользовательский VBS-автозапуск.' -ForegroundColor Green
    }

    Write-Host "Служба '$ServiceName' установлена с типом запуска Automatic." -ForegroundColor Green
    if ($NoStart) {
        Write-Host 'Служба установлена, но не запущена по параметру -NoStart. Запуск: .\tools\bridge\start.ps1' -ForegroundColor Yellow
    } else {
        Write-Host 'Bridge отвечает: http://127.0.0.1:8765/health' -ForegroundColor Green
    }
    Write-Host 'Учётная запись службы по умолчанию — LocalSystem. Проверь доступ к BRIDGE_MUSIC_ROOTS и BRIDGE_DATA_DIR.' -ForegroundColor Yellow

    if ($PreviousServiceBackedUp -and (Test-Path -LiteralPath $BackupDir)) {
        Remove-Item -LiteralPath $BackupDir -Recurse -Force -ErrorAction SilentlyContinue
    }
}
catch {
    $failure = $_
    Write-Warning 'Установка службы не завершилась. Пытаюсь восстановить прежнее состояние Bridge.'

    try {
        $currentService = Get-Service -Name $ServiceName -ErrorAction SilentlyContinue
        if ($currentService -and (Test-Path -LiteralPath $ServiceExe -PathType Leaf)) {
            if ($currentService.Status -ne 'Stopped') {
                try { & $ServiceExe stop | Out-Null } catch { }
                for ($Attempt = 0; $Attempt -lt 280; $Attempt++) {
                    $currentService = Get-Service -Name $ServiceName -ErrorAction SilentlyContinue
                    if (-not $currentService -or $currentService.Status -eq 'Stopped') { break }
                    Start-Sleep -Milliseconds 250
                }
            }
            & $ServiceExe uninstall | Out-Null
        }
    } catch {
        Write-Warning "Не удалось удалить частично установленную службу: $($_.Exception.Message)"
    }

    if ($PreviousServiceBackedUp) {
        try {
            Copy-Item -LiteralPath (Join-Path $BackupDir 'FeishinBridge.exe') -Destination $ServiceExe -Force
            Copy-Item -LiteralPath (Join-Path $BackupDir 'FeishinBridge.xml') -Destination $ServiceXml -Force
            & $ServiceExe install
            if ($LASTEXITCODE -ne 0) { throw "WinSW rollback install завершился с кодом $LASTEXITCODE." }
            if ($PreviousServiceRunning) {
                Start-Service -Name $ServiceName
            }
            Write-Warning 'Предыдущая версия службы восстановлена.'
            Remove-Item -LiteralPath $BackupDir -Recurse -Force -ErrorAction SilentlyContinue
        } catch {
            Write-Warning "Не удалось восстановить предыдущую службу. Резервная копия сохранена: $BackupDir. Ошибка: $($_.Exception.Message)"
        }
    }
    elseif ($LegacyProcessWasRunning) {
        try {
            & (Join-Path $BridgeRoot 'start.ps1')
        } catch {
            Write-Warning "Не удалось восстановить старый пользовательский запуск Bridge: $($_.Exception.Message)"
        }
    }
    throw $failure
}
