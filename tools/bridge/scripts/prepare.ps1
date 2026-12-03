function Initialize-BridgeEnvironment {
    param(
        [Parameter(Mandatory = $true)]
        [string]$BridgeRoot
    )

    $BridgeRoot = (Resolve-Path $BridgeRoot).Path
    $VenvPath = Join-Path $BridgeRoot '.venv'
    $Python = Join-Path $VenvPath 'Scripts\python.exe'
    $Requirements = Join-Path $BridgeRoot 'requirements.txt'
    $EnvFile = Join-Path $BridgeRoot '.env'
    $EnvExample = Join-Path $BridgeRoot '.env.example'

    if (-not (Test-Path $Python)) {
        $SystemPython = Get-Command python -CommandType Application -ErrorAction SilentlyContinue
        if (-not $SystemPython) {
            throw 'Python не найден. Установи Python 3.10+ и добавь его в PATH.'
        }

        & $SystemPython.Source -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)' 2>$null
        if ($LASTEXITCODE -ne 0) {
            throw 'Нужен Python версии 3.10 или новее.'
        }

        Write-Host 'Создаю виртуальное окружение Python...' -ForegroundColor Cyan
        & $SystemPython.Source -m venv $VenvPath 2>&1 | Out-Host
        if ($LASTEXITCODE -ne 0 -or -not (Test-Path $Python)) {
            throw 'Не удалось создать виртуальное окружение Python.'
        }

        Write-Host 'Устанавливаю зависимости Bridge...' -ForegroundColor Cyan
        & $Python -m pip install -r $Requirements 2>&1 | Out-Host
        if ($LASTEXITCODE -ne 0) {
            throw 'Не удалось установить зависимости Python.'
        }
    } else {
        & $Python -c 'import fastapi, uvicorn, httpx, mutagen, pydantic_settings' 2>$null
        if ($LASTEXITCODE -ne 0) {
            Write-Host 'Проверяю и устанавливаю зависимости Bridge...' -ForegroundColor Cyan
            & $Python -m pip install -r $Requirements 2>&1 | Out-Host
            if ($LASTEXITCODE -ne 0) {
                throw 'Не удалось установить зависимости Python.'
            }
        }
    }

    if (-not (Test-Path $EnvFile)) {
        Copy-Item $EnvExample $EnvFile
        Write-Host "Создан $EnvFile. Настрой BRIDGE_MUSIC_ROOTS и параметры Syncthing, затем запусти скрипт повторно." -ForegroundColor Yellow
        return $null
    }

    return $Python
}
