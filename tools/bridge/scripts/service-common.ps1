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
    $wrapper = Get-FeishinBridgeWrapperPath -BridgeRoot $BridgeRoot
    & $wrapper $Command
    $exitCode = $LASTEXITCODE
    if ($exitCode -ne 0) {
        throw "WinSW завершился с кодом $exitCode при команде '$Command'."
    }
}
