$Startup = [Environment]::GetFolderPath('Startup')
$VbsPath = Join-Path $Startup 'Feishin Bridge.vbs'
if (Test-Path $VbsPath) {
    Remove-Item $VbsPath
    Write-Host 'Автозапуск Feishin Bridge удалён.' -ForegroundColor Green
} else {
    Write-Host 'Ярлык автозапуска не найден.'
}
