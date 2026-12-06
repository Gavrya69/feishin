[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot '..\..\..')).Path
$HistoryDirectory = Join-Path $ProjectRoot 'docs\changelog'
New-Item -ItemType Directory -Force -Path $HistoryDirectory | Out-Null

# Move older patch notes out of the project root. If the archive already
# contains the same file, remove only the byte-identical root duplicate.
Get-ChildItem -LiteralPath $ProjectRoot -File -Filter 'README-YouTube-*.txt' | ForEach-Object {
    $source = $_.FullName
    $destination = Join-Path $HistoryDirectory $_.Name
    if (-not (Test-Path -LiteralPath $destination)) {
        Move-Item -LiteralPath $source -Destination $destination
        Write-Host "Moved $($_.Name) to docs\changelog."
    } else {
        $sourceHash = (Get-FileHash -LiteralPath $source -Algorithm SHA256).Hash
        $destinationHash = (Get-FileHash -LiteralPath $destination -Algorithm SHA256).Hash
        if ($sourceHash -eq $destinationHash) {
            Remove-Item -LiteralPath $source
            Write-Host "Removed duplicate root copy of $($_.Name)."
        } else {
            Write-Warning "Both root and docs\changelog contain different versions of $($_.Name); the root copy was preserved."
        }
    }
}

# Delete the obsolete modal component only when no other source file refers to
# its module or exported handlers. This guards against accidental regressions.
$UnusedComponent = Join-Path $ProjectRoot 'src\renderer\features\youtube\components\youtube-category-modals.tsx'
if (Test-Path -LiteralPath $UnusedComponent) {
    $sourceRoot = Join-Path $ProjectRoot 'src'
    $references = Get-ChildItem -LiteralPath $sourceRoot -Recurse -File |
        Where-Object { $_.FullName -ne $UnusedComponent -and $_.Extension -in @('.ts', '.tsx', '.js', '.jsx') } |
        Select-String -Pattern 'youtube-category-modals|openCreateYoutubeCategoryModal|openDeleteYoutubeCategoryModal'
    if ($references) {
        Write-Warning 'The old category modal still has references and was not deleted.'
        $references | ForEach-Object { Write-Host $_.ToString() }
    } else {
        Remove-Item -LiteralPath $UnusedComponent
        Write-Host 'Removed unreferenced youtube-category-modals.tsx.'
    }
}

Write-Host 'Stage 4 documentation cleanup complete.'
