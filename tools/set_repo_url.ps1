[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$BaseUrl,
    [string]$RepoRoot = (Split-Path -Parent $PSScriptRoot)
)

$ErrorActionPreference = 'Stop'

$addonXml = Join-Path $RepoRoot 'repository.thoxtv\addon.xml'
if (-not (Test-Path $addonXml)) { throw "addon.xml introuvable : $addonXml" }

$base = $BaseUrl.TrimEnd('/')
$content = Get-Content -Raw $addonXml
$content = [regex]::Replace($content, 'https?://[^<"\s]+/ThoxTV', { $base })
Set-Content -Path $addonXml -Value $content -Encoding UTF8 -NoNewline

Write-Host "URL du dépôt mise à jour : $base"
Write-Host "  info     : $base/zips/addons.xml"
Write-Host "  checksum : $base/zips/addons.xml.md5"
Write-Host "  datadir  : $base/zips/"
Write-Host ""
Write-Host "Relance generate_repo.py puis commite."
