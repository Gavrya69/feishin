function Get-FeishinBridgeWindowsService {
    Get-Service -Name 'FeishinBridge' -ErrorAction SilentlyContinue
}

function Get-FeishinBridgeServiceExecutableFromPath {
    param([AllowNull()][string]$PathName)
    if ([string]::IsNullOrWhiteSpace($PathName)) { return $null }

    $options = [System.Text.RegularExpressions.RegexOptions]::IgnoreCase
    $match = [regex]::Match($PathName, '^\s*"(?<path>[^"]+?\.exe)"', $options)
    if (-not $match.Success) {
        $match = [regex]::Match($PathName, '^\s*(?<path>.+?\.exe)(?:\s|$)', $options)
    }
    if ($match.Success) { return $match.Groups['path'].Value }
    return $null
}

function Test-FeishinBridgeServiceOwnership {
    param([Parameter(Mandatory = $true)][string]$BridgeRoot)

    $service = Get-CimInstance Win32_Service -Filter "Name='FeishinBridge'" -ErrorAction SilentlyContinue
    if (-not $service) { return $false }

    $expected = [System.IO.Path]::GetFullPath((Join-Path $BridgeRoot 'FeishinBridge.exe'))
    $actual = Get-FeishinBridgeServiceExecutableFromPath -PathName $service.PathName
    if (-not $actual) { return $false }
    try { $actual = [System.IO.Path]::GetFullPath($actual) } catch { return $false }
    return [string]::Equals($actual, $expected, [System.StringComparison]::OrdinalIgnoreCase)
}

function Wait-FeishinBridgeServiceState {
    param(
        [Parameter(Mandatory = $true)][ValidateSet('Running','Stopped')][string]$DesiredState,
        [Parameter(Mandatory = $false)][ValidateRange(1,300)][int]$TimeoutSeconds = 90
    )

    $deadline = [DateTime]::UtcNow.AddSeconds($TimeoutSeconds)
    do {
        $service = Get-Service -Name 'FeishinBridge' -ErrorAction SilentlyContinue
        if (-not $service) { return $null }
        if ([string]$service.Status -eq $DesiredState) { return $service }
        Start-Sleep -Milliseconds 500
    } while ([DateTime]::UtcNow -lt $deadline)

    return Get-Service -Name 'FeishinBridge' -ErrorAction SilentlyContinue
}

function Start-FeishinBridgeService {
    param([Parameter(Mandatory = $true)][string]$BridgeRoot)

    if (-not (Test-FeishinBridgeServiceOwnership -BridgeRoot $BridgeRoot)) {
        throw 'Служба FeishinBridge не принадлежит текущей папке проекта. Не буду запускать неизвестную службу.'
    }
    $service = Get-Service -Name 'FeishinBridge' -ErrorAction SilentlyContinue
    if (-not $service) { throw 'Служба FeishinBridge не зарегистрирована. Установи её через scripts\install-service.ps1.' }

    if ($service.Status -eq 'Running') {
        Write-Host 'Служба FeishinBridge уже запущена.' -ForegroundColor Green
        return
    }
    if ($service.Status -eq 'StartPending') {
        $service = Wait-FeishinBridgeServiceState -DesiredState 'Running' -TimeoutSeconds 75
        if ($service -and $service.Status -eq 'Running') { return }
        throw "Служба FeishinBridge застряла в состоянии $($service.Status). Проверь data\logs\service и data\logs\bridge.log."
    }
    if ($service.Status -eq 'StopPending') {
        $service = Wait-FeishinBridgeServiceState -DesiredState 'Stopped' -TimeoutSeconds 90
        if (-not $service -or $service.Status -ne 'Stopped') {
            throw "Служба FeishinBridge не завершила остановку (состояние: $($service.Status)). Не отправляю повторную команду Start."
        }
    }
    if ($service.Status -eq 'Paused') {
        try { Resume-Service -Name 'FeishinBridge' -ErrorAction Stop }
        catch { throw "Не удалось возобновить службу FeishinBridge: $($_.Exception.Message). Для выдачи прав запусти grant-service-control.ps1." }
    } else {
        try { Start-Service -Name 'FeishinBridge' -ErrorAction Stop }
        catch {
            $latest = Get-Service -Name 'FeishinBridge' -ErrorAction SilentlyContinue
            if ($latest -and $latest.Status -eq 'StartPending') {
                $latest = Wait-FeishinBridgeServiceState -DesiredState 'Running' -TimeoutSeconds 75
                if ($latest -and $latest.Status -eq 'Running') { return }
            }
            if (Test-FeishinBridgeAccessDenied -ErrorRecord $_) {
                throw "Нет права запускать службу FeishinBridge. Один раз выполни .\tools\bridge\scripts\grant-service-control.ps1; после этого запуск и остановка будут работать из обычного PowerShell. Исходная ошибка: $($_.Exception.Message)"
            }
            throw "Не удалось запустить службу FeishinBridge (состояние: $($latest.Status)): $($_.Exception.Message)"
        }
    }

    $service = Wait-FeishinBridgeServiceState -DesiredState 'Running' -TimeoutSeconds 75
    if (-not $service -or $service.Status -ne 'Running') {
        throw "Служба FeishinBridge не запустилась за 75 секунд (состояние: $($service.Status)). Проверь data\logs\service и data\logs\bridge.log."
    }
}

function Stop-FeishinBridgeOwnedProcessTree {
    param([Parameter(Mandatory = $true)][string]$BridgeRoot)

    $serviceInfo = Get-CimInstance Win32_Service -Filter "Name='FeishinBridge'" -ErrorAction SilentlyContinue
    if (-not $serviceInfo -or [int]$serviceInfo.ProcessId -le 0) {
        throw 'Не удалось определить PID службы FeishinBridge для аварийного завершения.'
    }

    $expectedExe = [System.IO.Path]::GetFullPath((Join-Path $BridgeRoot 'FeishinBridge.exe'))
    $configuredExe = Get-FeishinBridgeServiceExecutableFromPath -PathName $serviceInfo.PathName
    if (-not $configuredExe) { throw 'Не удалось проверить путь исполняемого файла службы; процесс не завершён.' }
    $configuredExe = [System.IO.Path]::GetFullPath($configuredExe)
    if (-not [string]::Equals($configuredExe, $expectedExe, [System.StringComparison]::OrdinalIgnoreCase)) {
        throw "Путь службы изменился ($configuredExe); аварийно завершать процесс не буду."
    }

    $wrapperProcess = Get-CimInstance Win32_Process -Filter "ProcessId=$([int]$serviceInfo.ProcessId)" -ErrorAction SilentlyContinue
    if (-not $wrapperProcess -or -not $wrapperProcess.ExecutablePath) {
        throw 'Не удалось подтвердить исполняемый файл процесса службы; аварийное завершение отменено.'
    }
    $actualExe = [System.IO.Path]::GetFullPath([string]$wrapperProcess.ExecutablePath)
    if (-not [string]::Equals($actualExe, $expectedExe, [System.StringComparison]::OrdinalIgnoreCase)) {
        throw "PID службы принадлежит '$actualExe', а не FeishinBridge.exe. Процесс не завершён."
    }

    Write-Warning 'Служба не остановилась штатно за отведённое время. Завершаю только подтверждённое дерево процессов FeishinBridge.'
    $taskkill = Join-Path $env:SystemRoot 'System32\taskkill.exe'
    $output = & $taskkill /PID ([string][int]$serviceInfo.ProcessId) /T /F 2>&1
    $exitCode = $LASTEXITCODE
    if ($exitCode -ne 0) {
        throw "Не удалось аварийно завершить FeishinBridge (taskkill, код $exitCode). Если процесс завис под SYSTEM, открой PowerShell от имени администратора и повтори .\tools\bridge\stop.ps1. Вывод: $($output -join ' ')"
    }
}

function Stop-FeishinBridgeService {
    param([Parameter(Mandatory = $true)][string]$BridgeRoot)

    if (-not (Test-FeishinBridgeServiceOwnership -BridgeRoot $BridgeRoot)) {
        throw 'Служба FeishinBridge не принадлежит текущей папке проекта. Не буду останавливать неизвестную службу.'
    }
    $service = Get-Service -Name 'FeishinBridge' -ErrorAction SilentlyContinue
    if (-not $service) {
        Write-Host 'Служба FeishinBridge не зарегистрирована.' -ForegroundColor Yellow
        return
    }
    if ($service.Status -eq 'Stopped') {
        Write-Host 'Служба FeishinBridge уже остановлена.' -ForegroundColor Green
        return
    }

    $sc = Join-Path $env:SystemRoot 'System32\sc.exe'
    $lastControlOutput = @()
    # sc.exe отправляет STOP асинхронно: PowerShell не зависает внутри Stop-Service,
    # ожидающего завершения службы. На старте Windows повторяем только ограниченное число раз.
    for ($attempt = 0; $attempt -lt 12; $attempt++) {
        $service = Get-Service -Name 'FeishinBridge' -ErrorAction SilentlyContinue
        if (-not $service -or $service.Status -eq 'Stopped' -or $service.Status -eq 'StopPending') { break }
        if ($service.Status -notin @('Running', 'StartPending')) {
            throw "Нельзя безопасно остановить FeishinBridge из состояния $($service.Status)."
        }

        $lastControlOutput = @(& $sc stop 'FeishinBridge' 2>&1)
        $controlCode = $LASTEXITCODE
        $service = Get-Service -Name 'FeishinBridge' -ErrorAction SilentlyContinue
        if ($service -and $service.Status -in @('Stopped', 'StopPending')) { break }

        if ($controlCode -ne 0 -and $service -and $service.Status -eq 'Running') {
            $message = $lastControlOutput -join ' '
            if ($message -match '(?i)access is denied|отказано в доступе|ошибка 5') {
                throw "Нет права останавливать службу FeishinBridge. Выполни grant-service-control.ps1. Ошибка: $message"
            }
        }
        Start-Sleep -Milliseconds 500
    }

    $service = Wait-FeishinBridgeServiceState -DesiredState 'Stopped' -TimeoutSeconds 75
    if ($service -and $service.Status -eq 'Stopped') {
        Write-Host 'Служба FeishinBridge остановлена.' -ForegroundColor Green
        return
    }

    # Recovery is bounded and verifies the exact WinSW executable before taskkill /T.
    Stop-FeishinBridgeOwnedProcessTree -BridgeRoot $BridgeRoot
    $service = Wait-FeishinBridgeServiceState -DesiredState 'Stopped' -TimeoutSeconds 15
    if (-not $service -or $service.Status -ne 'Stopped') {
        throw "FeishinBridge не остановилась после аварийного завершения дерева процессов (состояние: $($service.Status)). Вывод sc.exe: $($lastControlOutput -join ' ')"
    }
    Write-Host 'Служба FeishinBridge остановлена после аварийного завершения зависшего процесса.' -ForegroundColor Yellow
}

function Test-FeishinBridgeControlAce {
    param(
        [Parameter(Mandatory = $true)][string]$Dacl,
        [Parameter(Mandatory = $true)][string]$UserSid
    )

    $requiredMask = 0x34 # SERVICE_QUERY_STATUS | SERVICE_START | SERVICE_STOP
    $aceMatches = [regex]::Matches($Dacl, '\(([^()]*)\)')
    foreach ($match in $aceMatches) {
        $parts = $match.Groups[1].Value.Split(';')
        if ($parts.Length -lt 6 -or $parts[0] -ne 'A' -or $parts[5] -ne $UserSid) { continue }

        $rights = $parts[2]
        [long]$mask = 0
        if ($rights -match '^0x[0-9A-Fa-f]+$') {
            try { $mask = [Convert]::ToInt64($rights.Substring(2), 16) } catch { continue }
        } else {
            # SDDL service access aliases; ignore unrelated rights but recognize
            # all three permissions required by Start-Service/Stop-Service.
            for ($offset = 0; $offset + 1 -lt $rights.Length; $offset += 2) {
                $token = $rights.Substring($offset, 2)
                switch ($token) {
                    'LC' { $mask = $mask -bor 0x4 }
                    'RP' { $mask = $mask -bor 0x10 }
                    'WP' { $mask = $mask -bor 0x20 }
                    'CC' { $mask = $mask -bor 0x1 }
                    'DC' { $mask = $mask -bor 0x2 }
                    'SW' { $mask = $mask -bor 0x8 }
                    'DT' { $mask = $mask -bor 0x40 }
                    'LO' { $mask = $mask -bor 0x80 }
                    'CR' { $mask = $mask -bor 0x100 }
                    'SD' { $mask = $mask -bor 0x10000 }
                    'RC' { $mask = $mask -bor 0x20000 }
                    'WD' { $mask = $mask -bor 0x40000 }
                    'WO' { $mask = $mask -bor 0x80000 }
                }
            }
        }
        if (($mask -band $requiredMask) -eq $requiredMask) { return $true }
    }
    return $false
}

function Grant-FeishinBridgeServiceControl {
    param(
        [Parameter(Mandatory = $true)][string]$BridgeRoot,
        [Parameter(Mandatory = $true)][string]$UserSid
    )

    if (-not (Test-FeishinBridgeServiceOwnership -BridgeRoot $BridgeRoot)) {
        throw 'Служба FeishinBridge не принадлежит текущей папке проекта; права не изменены.'
    }
    if ($UserSid -notmatch '^S-\d-\d+(?:-\d+)+$') {
        throw "Некорректный SID пользователя: $UserSid"
    }

    $sc = Join-Path $env:SystemRoot 'System32\sc.exe'
    $showOutput = & $sc sdshow 'FeishinBridge' 2>&1
    if ($LASTEXITCODE -ne 0) {
        throw "Не удалось прочитать права службы FeishinBridge (sc.exe sdshow, код $LASTEXITCODE): $($showOutput -join ' ')"
    }

    $sddlLine = $showOutput |
        ForEach-Object { ([string]$_).Trim() } |
        Where-Object { $_ -match '^(?:O:|G:|D:|S:)' } |
        Select-Object -Last 1
    if (-not $sddlLine) {
        $joined = ($showOutput -join "`n")
        $match = [regex]::Match($joined, '(?m)^\s*((?:O:|G:|D:).+)$')
        if ($match.Success) { $sddlLine = $match.Groups[1].Value.Trim() }
    }
    if (-not $sddlLine) {
        throw "Не удалось извлечь SDDL дескриптор службы FeishinBridge. Вывод sc.exe: $($showOutput -join ' ')"
    }

    $daclStart = $sddlLine.IndexOf('D:', [System.StringComparison]::OrdinalIgnoreCase)
    if ($daclStart -lt 0) { throw "В SDDL службы отсутствует DACL: $sddlLine" }
    $saclStart = $sddlLine.IndexOf('S:', $daclStart + 2, [System.StringComparison]::OrdinalIgnoreCase)
    if ($saclStart -ge 0) { $daclEnd = $saclStart } else { $daclEnd = $sddlLine.Length }
    $daclBodyStart = $daclStart + 2
    $dacl = $sddlLine.Substring($daclBodyStart, $daclEnd - $daclBodyStart)
    if ($dacl.StartsWith('NO_ACCESS_CONTROL', [System.StringComparison]::OrdinalIgnoreCase)) {
        throw 'У службы FeishinBridge отключён DACL. Автоматически менять такую конфигурацию небезопасно.'
    }
    if ($dacl -notmatch '\(') { throw "Не удалось найти ACE в DACL службы: $sddlLine" }

    if (Test-FeishinBridgeControlAce -Dacl $dacl -UserSid $UserSid) {
        Write-Host "Права запроса состояния, запуска и остановки уже выданы SID $UserSid." -ForegroundColor Green
        return
    }

    # Добавляем только QUERY_STATUS (0x4), START (0x10) и STOP (0x20).
    # SDDL разбирается как текст, чтобы избежать несовместимости типов
    # .NET security-объектов между версиями Windows PowerShell.
    $aceToAdd = "(A;;0x34;;;$UserSid)"
    $insertAt = $dacl.Length
    $aceMatches = [regex]::Matches($dacl, '\(([^()]*)\)')
    foreach ($aceMatch in $aceMatches) {
        $parts = $aceMatch.Groups[1].Value.Split(';')
        if ($parts.Length -ge 2 -and $parts[1].Contains('ID')) {
            # Explicit ACEs precede inherited ACEs in a canonical DACL.
            $insertAt = $aceMatch.Index
            break
        }
    }
    $updatedDacl = $dacl.Insert($insertAt, $aceToAdd)
    $updatedSddl = $sddlLine.Substring(0, $daclBodyStart) + $updatedDacl + $sddlLine.Substring($daclEnd)

    $setOutput = & $sc sdset 'FeishinBridge' $updatedSddl 2>&1
    if ($LASTEXITCODE -ne 0) {
        throw "Не удалось обновить права службы FeishinBridge (sc.exe sdset, код $LASTEXITCODE): $($setOutput -join ' ')"
    }

    $verifyOutput = & $sc sdshow 'FeishinBridge' 2>&1
    if ($LASTEXITCODE -ne 0) { throw "Права записаны, но контрольное чтение sdshow завершилось ошибкой: $($verifyOutput -join ' ')" }
    $verifySddl = $verifyOutput |
        ForEach-Object { ([string]$_).Trim() } |
        Where-Object { $_ -match '^(?:O:|G:|D:|S:)' } |
        Select-Object -Last 1
    if (-not $verifySddl) { throw "Не удалось проверить сохранённые права службы: $($verifyOutput -join ' ')" }
    $verifyDaclStart = $verifySddl.IndexOf('D:', [System.StringComparison]::OrdinalIgnoreCase)
    if ($verifyDaclStart -lt 0) { throw "Контрольный SDDL не содержит DACL: $verifySddl" }
    $verifySaclStart = $verifySddl.IndexOf('S:', $verifyDaclStart + 2, [System.StringComparison]::OrdinalIgnoreCase)
    if ($verifySaclStart -ge 0) { $verifyDaclEnd = $verifySaclStart } else { $verifyDaclEnd = $verifySddl.Length }
    $verifyDacl = $verifySddl.Substring($verifyDaclStart + 2, $verifyDaclEnd - ($verifyDaclStart + 2))
    if (-not (Test-FeishinBridgeControlAce -Dacl $verifyDacl -UserSid $UserSid)) {
        throw "Windows не подтвердил выдачу прав SERVICE_QUERY_STATUS/START/STOP для SID $UserSid. Контрольный SDDL: $verifySddl"
    }

    Write-Host "Разрешены запрос состояния, запуск и остановка FeishinBridge для SID $UserSid." -ForegroundColor Green
}

function Test-FeishinBridgeAccessDenied {
    param([Parameter(Mandatory = $true)][System.Management.Automation.ErrorRecord]$ErrorRecord)
    $message = [string]$ErrorRecord.Exception.Message
    return ($message -match '(?i)access is denied|отказано в доступе|доступ запрещ|не удалось открыть службу|cannot open .* service|service.*computer')
}

function Get-FeishinBridgeWrapperPath {
    param([Parameter(Mandatory = $true)][string]$BridgeRoot)
    $path = Join-Path $BridgeRoot 'FeishinBridge.exe'
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
        throw "Не найден WinSW wrapper: $path. Повтори install-service.ps1."
    }
    return $path
}

function Invoke-FeishinBridgeWrapper {
    param(
        [Parameter(Mandatory = $true)][string]$BridgeRoot,
        [Parameter(Mandatory = $true)][ValidateSet('install','uninstall','start','stop','restart','status')][string]$Command
    )

    switch ($Command) {
        'start' { Start-FeishinBridgeService -BridgeRoot $BridgeRoot; return }
        'stop' { Stop-FeishinBridgeService -BridgeRoot $BridgeRoot; return }
        'restart' {
            Stop-FeishinBridgeService -BridgeRoot $BridgeRoot
            Start-FeishinBridgeService -BridgeRoot $BridgeRoot
            return
        }
        'status' {
            $service = Get-Service -Name 'FeishinBridge' -ErrorAction SilentlyContinue
            if ($service) { $service; return }
            throw 'Служба FeishinBridge не зарегистрирована.'
        }
        default { }
    }

    $wrapper = Get-FeishinBridgeWrapperPath -BridgeRoot $BridgeRoot
    & $wrapper $Command
    $exitCode = $LASTEXITCODE
    if ($exitCode -ne 0) {
        throw "WinSW завершился с кодом $exitCode при команде '$Command'."
    }
}
