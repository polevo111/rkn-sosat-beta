param(
    [Parameter(Mandatory=$true)][string]$EngineRoot,
    [Parameter(Mandatory=$true)][string]$StrategyPath,
    [Parameter(Mandatory=$true)][string]$StatePath
)
$ErrorActionPreference = 'Stop'
$stateDir = Split-Path -Parent $StatePath
New-Item -ItemType Directory -Force -Path $stateDir | Out-Null
try {
    $engineExe = (Resolve-Path (Join-Path $EngineRoot 'bin\winws2.exe')).Path
    $strategy = (Resolve-Path $StrategyPath).Path
    if (!(Test-Path $strategy) -or (Split-Path -Parent $strategy) -ne (Resolve-Path $EngineRoot).Path) {
        throw 'Путь выбранного профиля находится вне папки компонента.'
    }
    $service = Get-Service -Name 'zapret' -ErrorAction SilentlyContinue
    if ($service -and $service.Status -eq 'Running') { throw 'Уже работает другая служба обхода. Остановите её, чтобы избежать конфликта.' }
    # Keep the app's gaming-safe behavior even if the user previously enabled
    # the upstream wide-port Game Filter.
    $gameFlag = Join-Path $EngineRoot 'utils\game_filter.enabled'
    if (Test-Path $gameFlag) { Remove-Item -LiteralPath $gameFlag -Force }
    $existing = @(Get-CimInstance Win32_Process -Filter "Name='winws2.exe'" -ErrorAction SilentlyContinue |
        Where-Object { $_.ExecutablePath -eq $engineExe })
    if ($existing.Count -gt 0) { throw 'Компонент уже запущен. Остановите текущий запуск в том приложении, которым его включили.' }

    if (Test-Path $StatePath) { Remove-Item -LiteralPath $StatePath -Force }
    # The upstream batch calls a helper that may change the machine-wide TCP
    # timestamp setting. This GUI skips that optional tweak and the updater.
    $runId = [guid]::NewGuid().ToString('N')
    $runner = Join-Path $EngineRoot ('tspu-assistant-run-' + $runId + '.bat')
    $runLog = Join-Path $stateDir ('start-' + $runId + '.log')
    $content = Get-Content -LiteralPath $strategy -Raw -Encoding UTF8
    $content = [regex]::Replace($content, '(?im)^[ \t]*call service\.bat status_zapret[ \t]*$', 'rem Не меняем общие настройки TCP')
    $content = [regex]::Replace($content, '(?im)^[ \t]*call service\.bat check_updates[ \t]*$', 'rem Проверка обновлений выполняется приложением')
    $utf8NoBom = New-Object -TypeName System.Text.UTF8Encoding -ArgumentList @($false)
    [System.IO.File]::WriteAllText($runner, $content, $utf8NoBom)

    # Keep the temporary BAT file until after the child has had time to open it.
    # Previously it was deleted as soon as cmd.exe was spawned, which could race
    # with cmd.exe and prevent the strategy from starting at all.
    $quoted = 'set "NO_UPDATE_CHECK=1" && call "' + $runner + '" >> "' + $runLog + '" 2>&1'
    Start-Process -FilePath $env:ComSpec -ArgumentList @('/d','/c',$quoted) -WorkingDirectory $EngineRoot -WindowStyle Hidden | Out-Null

    $process = $null
    for ($i=0; $i -lt 50 -and !$process; $i++) {
        Start-Sleep -Milliseconds 400
        $process = Get-CimInstance Win32_Process -Filter "Name='winws2.exe'" -ErrorAction SilentlyContinue |
            Where-Object { $_.ExecutablePath -eq $engineExe } | Select-Object -First 1
    }
    if (!$process) {
        $tail = if (Test-Path $runLog) { (Get-Content -LiteralPath $runLog -Tail 25 -ErrorAction SilentlyContinue) -join "`n" } else { '(журнал запуска пуст)' }
        throw "Профиль не запустил сетевой компонент. Журнал запуска: $runLog`n$tail"
    }
    @{status='running'; pid=[int]$process.ProcessId; strategy=(Split-Path -Leaf $strategy); exe=$engineExe} |
        ConvertTo-Json | Set-Content -LiteralPath $StatePath -Encoding UTF8
} catch {
    @{status='error'; message=$_.Exception.Message} | ConvertTo-Json | Set-Content -LiteralPath $StatePath -Encoding UTF8
    exit 1
}
