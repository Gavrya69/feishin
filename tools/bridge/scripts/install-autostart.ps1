$ErrorActionPreference = 'Stop'
$BridgeRoot = Split-Path -Parent $PSScriptRoot
if (Get-Service -Name 'FeishinBridge' -ErrorAction SilentlyContinue) {
    throw 'FeishinBridge уже установлена как Windows Service. Не создаю параллельный VBS-автозапуск.'
}
$StartScript = Join-Path $BridgeRoot 'start.ps1'
if (-not (Test-Path $StartScript)) {
    throw 'Не найден start.ps1 в папке Bridge.'
}
if (-not (Test-Path (Join-Path $BridgeRoot '.env'))) {
    throw 'Сначала запусти start.ps1 и настрой .env.'
}

$Startup = [Environment]::GetFolderPath('Startup')
$VbsPath = Join-Path $Startup 'Feishin Bridge.vbs'
$PowerShellPath = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
$BridgeEscaped = $BridgeRoot.Replace('"', '""')
$PowerShellEscaped = $PowerShellPath.Replace('"', '""')
$StartScriptEscaped = $StartScript.Replace('"', '""')
$Script = @"
Set shell = CreateObject("WScript.Shell")
shell.CurrentDirectory = "$BridgeEscaped"
shell.Run """$PowerShellEscaped"" -NoProfile -ExecutionPolicy Bypass -File ""$StartScriptEscaped""", 0, False
"@
Set-Content -Path $VbsPath -Value $Script -Encoding Unicode
Write-Host "Автозапуск Bridge установлен: $VbsPath" -ForegroundColor Green
