param(
    [Parameter(Mandatory=$true)][string]$TargetRoot,
    [Parameter(Mandatory=$true)][string]$StateRoot
)
$ErrorActionPreference = 'Stop'
$version = '2.0.0'
$url = 'https://github.com/Flowseal/zapret-discord-youtube/releases/download/2.0.0/zapret-discord-youtube-2.0.0.zip'
$expected = 'd684dd566ff286a4c4fc5615e06455058859f01e98142e2853468a9509ac3d70'
New-Item -ItemType Directory -Force -Path $StateRoot | Out-Null
$statusPath = Join-Path $StateRoot 'install-status.json'
$temp = Join-Path $env:TEMP ('tspu-engine-' + [guid]::NewGuid().ToString('N'))
try {
    New-Item -ItemType Directory -Force -Path $temp | Out-Null
    $archive = Join-Path $temp 'engine.zip'
    Invoke-WebRequest -Uri $url -OutFile $archive -UseBasicParsing -TimeoutSec 90
    $actual = (Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($actual -ne $expected) { throw "Контрольная сумма SHA-256 не совпала. Установка отменена." }

    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $zip = [System.IO.Compression.ZipFile]::OpenRead($archive)
    try {
        foreach ($entry in $zip.Entries) {
            $name = $entry.FullName.Replace('\','/')
            $parts = $name.Split('/')
            if ($name.StartsWith('/') -or $name -match '^[A-Za-z]:' -or ($parts -contains '..')) {
                throw "Архив содержит небезопасный путь: $name"
            }
            $unixType = ($entry.ExternalAttributes -shr 16) -band 0xF000
            if ($unixType -eq 0xA000) { throw "В архиве обнаружена запрещённая символическая ссылка: $name" }
        }
    } finally { $zip.Dispose() }

    $unpack = Join-Path $temp 'unpacked'
    Expand-Archive -LiteralPath $archive -DestinationPath $unpack -Force
    $source = Join-Path $unpack 'zapret-discord-youtube-2.0.0'
    if (!(Test-Path (Join-Path $source 'bin\winws2.exe'))) { throw 'В архиве не найден обязательный исполняемый файл компонента.' }
    $targetParent = Split-Path -Parent $TargetRoot
    New-Item -ItemType Directory -Force -Path $targetParent | Out-Null
    $stage = Join-Path $targetParent ('engine-new-' + [guid]::NewGuid().ToString('N'))
    Copy-Item -LiteralPath $source -Destination $stage -Recurse
    $gameFlag = Join-Path $stage 'utils\game_filter.enabled'
    if (Test-Path $gameFlag) { Remove-Item -LiteralPath $gameFlag -Force }

    $backup = Join-Path $targetParent 'engine-old'
    if (Test-Path $backup) { Remove-Item -LiteralPath $backup -Recurse -Force }
    if (Test-Path $TargetRoot) { Move-Item -LiteralPath $TargetRoot -Destination $backup }
    try { Move-Item -LiteralPath $stage -Destination $TargetRoot }
    catch {
        if (Test-Path $backup) { Move-Item -LiteralPath $backup -Destination $TargetRoot }
        throw
    }
    if (Test-Path $backup) { Remove-Item -LiteralPath $backup -Recurse -Force }
    @{status='ok'; version=$version; sha256=$actual} | ConvertTo-Json | Set-Content -LiteralPath $statusPath -Encoding UTF8
} catch {
    @{status='error'; message=$_.Exception.Message} | ConvertTo-Json | Set-Content -LiteralPath $statusPath -Encoding UTF8
    exit 1
} finally {
    if (Test-Path $temp) { Remove-Item -LiteralPath $temp -Recurse -Force -ErrorAction SilentlyContinue }
}
