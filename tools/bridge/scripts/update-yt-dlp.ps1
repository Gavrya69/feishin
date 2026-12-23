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
& $Python -m pip install --upgrade 'yt-dlp>=2026.12.12' yt-dlp-ejs 2>&1 | Out-Host
if ($LASTEXITCODE -ne 0) {
    throw 'Не удалось обновить yt-dlp/yt-dlp-ejs. Проверь доступ к PyPI или настройки pip-прокси.'
}

$version = & $Python -m yt_dlp --version 2>&1
if ($LASTEXITCODE -ne 0) {
    throw "Обновление завершилось, но yt-dlp не запускается: $($version -join ' ')"
}
Write-Host "yt-dlp обновлён: $($version -join ' ')" -ForegroundColor Green

$denoCommand = Get-Command deno.exe -CommandType Application -ErrorAction SilentlyContinue
if (-not $denoCommand) { $denoCommand = Get-Command deno -CommandType Application -ErrorAction SilentlyContinue }
if ($denoCommand) {
    $denoOutput = @(& $denoCommand.Source --version 2>&1)
    $denoVersion = ($denoOutput | Select-Object -First 1).ToString()
    $versionMatch = [regex]::Match($denoVersion, '(?i)deno\s+(\d+\.\d+\.\d+)')
    if ($versionMatch.Success -and [version]$versionMatch.Groups[1].Value -lt [version]'2.3.0') {
        Write-Warning "Обнаружен Deno $($versionMatch.Groups[1].Value), но yt-dlp требует Deno 2.3.0 или новее. Обнови Deno."
    } else {
        Write-Host "Deno обнаружен: $($denoCommand.Source) ($denoVersion)" -ForegroundColor Green
    }
} else {
    Write-Warning 'Deno не найден в PATH текущего пользователя. yt-dlp может не получить аудиоформаты YouTube. Установи Deno 2.3+ с https://docs.deno.com/runtime/getting_started/installation/ либо укажи полный путь в tools/bridge/.env: BRIDGE_YTDLP_JS_RUNTIME=C:/path/to/deno.exe'
}
