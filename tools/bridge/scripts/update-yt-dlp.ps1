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

# Не перенаправляем stderr pip в поток PowerShell: при $ErrorActionPreference=Stop
# штатные сообщения pip могут превратиться в terminating NativeCommandError.
$runId = [guid]::NewGuid().ToString('N')
$pipStdout = Join-Path $env:TEMP "feishin-ytdlp-$runId.stdout.log"
$pipStderr = Join-Path $env:TEMP "feishin-ytdlp-$runId.stderr.log"
$versionStdout = Join-Path $env:TEMP "feishin-ytdlp-$runId.version.log"
$versionStderr = Join-Path $env:TEMP "feishin-ytdlp-$runId.version-error.log"

try {
    & $Python -m pip install --upgrade 'yt-dlp>=2026.12.12' yt-dlp-ejs 1> $pipStdout 2> $pipStderr
    $pipExitCode = $LASTEXITCODE

    if (Test-Path -LiteralPath $pipStdout) {
        Get-Content -LiteralPath $pipStdout | ForEach-Object { Write-Host $_ }
    }
    if (Test-Path -LiteralPath $pipStderr) {
        Get-Content -LiteralPath $pipStderr | ForEach-Object { Write-Host $_ -ForegroundColor DarkGray }
    }
    if ($pipExitCode -ne 0) {
        throw "Не удалось обновить yt-dlp/yt-dlp-ejs (код pip: $pipExitCode). Проверь доступ к PyPI или настройки pip-прокси."
    }

    & $Python -m yt_dlp --version 1> $versionStdout 2> $versionStderr
    $versionExitCode = $LASTEXITCODE
    $version = if (Test-Path -LiteralPath $versionStdout) { (Get-Content -LiteralPath $versionStdout -Raw).Trim() } else { '' }
    $versionError = if (Test-Path -LiteralPath $versionStderr) { (Get-Content -LiteralPath $versionStderr -Raw).Trim() } else { '' }
    if ($versionExitCode -ne 0) {
        throw "Обновление завершилось, но yt-dlp не запускается: $versionError"
    }
    Write-Host "yt-dlp обновлён: $version" -ForegroundColor Green

    $denoCommand = Get-Command deno.exe -CommandType Application -ErrorAction SilentlyContinue
    if (-not $denoCommand) { $denoCommand = Get-Command deno -CommandType Application -ErrorAction SilentlyContinue }
    if ($denoCommand) {
        $denoStdout = Join-Path $env:TEMP "feishin-ytdlp-$runId.deno.log"
        $denoStderr = Join-Path $env:TEMP "feishin-ytdlp-$runId.deno-error.log"
        & $denoCommand.Source --version 1> $denoStdout 2> $denoStderr
        $denoExitCode = $LASTEXITCODE
        $denoVersion = if (Test-Path -LiteralPath $denoStdout) { (Get-Content -LiteralPath $denoStdout | Select-Object -First 1).ToString() } else { '' }
        $versionMatch = [regex]::Match($denoVersion, '(?i)deno\s+(\d+\.\d+\.\d+)')
        if ($denoExitCode -ne 0) {
            Write-Warning "Не удалось запустить Deno: $(if (Test-Path -LiteralPath $denoStderr) { (Get-Content -LiteralPath $denoStderr -Raw).Trim() })"
        } elseif ($versionMatch.Success -and [version]$versionMatch.Groups[1].Value -lt [version]'2.3.0') {
            Write-Warning "Обнаружен Deno $($versionMatch.Groups[1].Value), но yt-dlp требует Deno 2.3.0 или новее. Обнови Deno."
        } else {
            Write-Host "Deno обнаружен: $($denoCommand.Source) ($denoVersion)" -ForegroundColor Green
        }
    } else {
        Write-Warning 'Deno не найден в PATH текущего пользователя. yt-dlp может не получить аудиоформаты YouTube. Установи Deno 2.3+ с https://docs.deno.com/runtime/getting_started/installation/ либо укажи полный путь в tools/bridge/.env: BRIDGE_YTDLP_JS_RUNTIME=C:/path/to/deno.exe'
    }
}
finally {
    foreach ($tempFile in @($pipStdout, $pipStderr, $versionStdout, $versionStderr, (Join-Path $env:TEMP "feishin-ytdlp-$runId.deno.log"), (Join-Path $env:TEMP "feishin-ytdlp-$runId.deno-error.log"))) {
        Remove-Item -LiteralPath $tempFile -Force -ErrorAction SilentlyContinue
    }
}
