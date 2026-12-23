$ErrorActionPreference = 'Stop'
$BridgeRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$Python = Join-Path $BridgeRoot '.venv\Scripts\python.exe'

if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) {
    throw "Python виртуального окружения Bridge не найден: $Python. Сначала установи Bridge через start.ps1."
}

$service = Get-Service -Name 'FeishinBridge' -ErrorAction SilentlyContinue
if ($service -and $service.Status -ne 'Stopped') {
    throw "Сначала останови Bridge: .\tools\bridge\stop.ps1 (текущее состояние: $($service.Status))."
}

Write-Host 'Обновляю yt-dlp и компоненты решения YouTube JavaScript challenge в окружении Bridge...' -ForegroundColor Cyan

function Invoke-CapturedProcess {
    param(
        [Parameter(Mandatory = $true)][string]$FilePath,
        [Parameter(Mandatory = $true)][string[]]$ArgumentList,
        [Parameter(Mandatory = $true)][string]$StdoutPath,
        [Parameter(Mandatory = $true)][string]$StderrPath
    )

    # Start-Process отделяет stderr дочерней программы от error stream PowerShell 5.1.
    # Это предотвращает NativeCommandError даже если pip пишет диагностический вывод в stderr.
    $process = Start-Process -FilePath $FilePath `
        -ArgumentList $ArgumentList `
        -PassThru -Wait -NoNewWindow `
        -RedirectStandardOutput $StdoutPath `
        -RedirectStandardError $StderrPath `
        -WorkingDirectory $BridgeRoot
    return $process.ExitCode
}

function Write-CapturedOutput {
    param(
        [string]$StdoutPath,
        [string]$StderrPath
    )

    if (Test-Path -LiteralPath $StdoutPath) {
        Get-Content -LiteralPath $StdoutPath | ForEach-Object { Write-Host $_ }
    }
    if (Test-Path -LiteralPath $StderrPath) {
        Get-Content -LiteralPath $StderrPath | ForEach-Object { Write-Host $_ -ForegroundColor DarkGray }
    }
}

$runId = [guid]::NewGuid().ToString('N')
$logs = @{
    pipOut = Join-Path $env:TEMP "feishin-ytdlp-$runId-pip.stdout.log"
    pipErr = Join-Path $env:TEMP "feishin-ytdlp-$runId-pip.stderr.log"
    verOut = Join-Path $env:TEMP "feishin-ytdlp-$runId-version.stdout.log"
    verErr = Join-Path $env:TEMP "feishin-ytdlp-$runId-version.stderr.log"
    runtimeOut = Join-Path $env:TEMP "feishin-ytdlp-$runId-runtime.stdout.log"
    runtimeErr = Join-Path $env:TEMP "feishin-ytdlp-$runId-runtime.stderr.log"
}

$completed = $false
try {
    $pipExitCode = Invoke-CapturedProcess -FilePath $Python `
        -ArgumentList @('-m', 'pip', 'install', '--upgrade', 'yt-dlp[default]>=2026.12.12') `
        -StdoutPath $logs.pipOut -StderrPath $logs.pipErr
    Write-CapturedOutput -StdoutPath $logs.pipOut -StderrPath $logs.pipErr
    if ($pipExitCode -ne 0) {
        throw "Не удалось обновить yt-dlp[default] (код pip: $pipExitCode). Проверь доступ к PyPI или настройки pip-прокси. Логи: $($logs.pipOut), $($logs.pipErr)"
    }

    $versionExitCode = Invoke-CapturedProcess -FilePath $Python `
        -ArgumentList @('-m', 'yt_dlp', '--version') `
        -StdoutPath $logs.verOut -StderrPath $logs.verErr
    # ReadAllText возвращает пустую строку для пустого файла; Get-Content -Raw в Windows
    # PowerShell 5.1 возвращает $null, после чего вызов .Trim() приводит к исключению.
    $version = ''
    if (Test-Path -LiteralPath $logs.verOut -PathType Leaf) {
        $version = [System.IO.File]::ReadAllText($logs.verOut)
        if ($null -eq $version) { $version = '' }
        $version = $version.Trim()
    }

    $versionError = ''
    if (Test-Path -LiteralPath $logs.verErr -PathType Leaf) {
        $versionError = [System.IO.File]::ReadAllText($logs.verErr)
        if ($null -eq $versionError) { $versionError = '' }
        $versionError = $versionError.Trim()
    }
    if ($versionExitCode -ne 0 -or -not $version) {
        throw "Обновление завершилось, но yt-dlp не запускается (код: $versionExitCode): $versionError"
    }
    Write-Host "yt-dlp обновлён: $version" -ForegroundColor Green

    $runtimeExitCode = Invoke-CapturedProcess -FilePath $Python `
        -ArgumentList @('-m', 'bridge.services.youtube_tools', '--check-runtime') `
        -StdoutPath $logs.runtimeOut -StderrPath $logs.runtimeErr
    Write-CapturedOutput -StdoutPath $logs.runtimeOut -StderrPath $logs.runtimeErr
    if ($runtimeExitCode -eq 0) {
        Write-Host 'Совместимый JavaScript runtime найден.' -ForegroundColor Green
    } else {
        Write-Warning 'Не найден поддерживаемый JavaScript runtime. Deno не обязателен: установи Node.js 22+ или укажи BRIDGE_YTDLP_JS_RUNTIME в tools/bridge/.env. Подробности выведены выше.'
    }

    Write-Host 'Проверка обновления yt-dlp завершена.' -ForegroundColor Green
    $completed = $true
}
finally {
    if ($completed) {
        foreach ($tempFile in $logs.Values) {
            Remove-Item -LiteralPath $tempFile -Force -ErrorAction SilentlyContinue
        }
    } else {
        Write-Warning ('Диагностические логи сохранены в TEMP: ' + (($logs.Values | Where-Object { Test-Path -LiteralPath $_ }) -join '; '))
    }
}
