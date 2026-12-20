param(
    [Parameter(Mandatory=$true)][string]$EngineRoot,
    [Parameter(Mandatory=$true)][string]$StatePath,
    [Parameter(Mandatory=$true)][string]$ResultPath,
    [Parameter(Mandatory=$false)][string]$FallbackStrategy = 'general.bat'
)
$ErrorActionPreference = 'Stop'
$stateDir = Split-Path -Parent $StatePath
New-Item -ItemType Directory -Force -Path $stateDir | Out-Null
$utf8NoBom = New-Object -TypeName System.Text.UTF8Encoding -ArgumentList @($false)
$engineExe = [System.IO.Path]::GetFullPath((Join-Path $EngineRoot 'bin\winws2.exe'))
$activePid = 0
$previousPid = 0
$previousStrategy = $null
$previousWasRunning = $false
$previousStopped = $false
$bestStrategy = $null
$bestChecks = $null
$bestElapsed = [double]::MaxValue
$bestPartialStrategy = $null
$bestPartialScore = -1
$bestPartialElapsed = [double]::MaxValue
$records = @()

function Write-JsonFile([string]$Path, $Value) {
    $json = ConvertTo-Json -InputObject $Value -Depth 8
    [System.IO.File]::WriteAllText($Path, $json, $utf8NoBom)
}

function Get-EngineProcesses {
    @(Get-CimInstance Win32_Process -Filter "Name='winws2.exe'" -ErrorAction SilentlyContinue)
}

function Get-EngineProcessById([int]$Id) {
    if ($Id -le 0) { return $null }
    Get-CimInstance Win32_Process -Filter "ProcessId=$Id" -ErrorAction SilentlyContinue
}

function Stop-OwnedProcess([int]$Id) {
    $proc = Get-EngineProcessById $Id
    if (-not $proc) { return }
    if ($proc.Name -ne 'winws2.exe' -or -not $proc.ExecutablePath -or
        [System.IO.Path]::GetFullPath($proc.ExecutablePath) -ne $engineExe) {
        throw "Отказ от остановки неизвестного процесса (PID $Id): путь не совпадает с установленным компонентом."
    }
    Stop-Process -Id $Id -Force
    for ($i=0; $i -lt 40; $i++) {
        $remaining = @(Get-EngineProcesses)
        if ($remaining.Count -eq 0) { return }
        $unexpected = @($remaining | Where-Object {
            [int]$_.ProcessId -ne $Id -or -not $_.ExecutablePath -or
            [System.IO.Path]::GetFullPath($_.ExecutablePath) -ne $engineExe
        })
        if ($unexpected.Count -gt 0) {
            throw 'Пока работал профиль, обнаружился дополнительный процесс winws2.exe. Автоподбор остановлен и не будет завершать чужой процесс.'
        }
        Start-Sleep -Milliseconds 250
    }
    throw "Процесс компонента (PID $Id) не остановился вовремя; следующий профиль не запускается."
}

function Start-Profile([string]$StrategyPath, [string]$LogPath) {
    $runner = Join-Path $EngineRoot ('autopick-' + [guid]::NewGuid().ToString('N') + '.bat')
    $content = Get-Content -LiteralPath $StrategyPath -Raw -Encoding UTF8
    $content = [regex]::Replace($content, '(?im)^[ \t]*call service\.bat status_zapret[ \t]*$', 'rem Не меняем общие настройки TCP')
    $content = [regex]::Replace($content, '(?im)^[ \t]*call service\.bat check_updates[ \t]*$', 'rem Обновления не запускаются во время автоподбора')
    [System.IO.File]::WriteAllText($runner, $content, $utf8NoBom)
    $quoted = 'set "NO_UPDATE_CHECK=1" && call "' + $runner + '" >> "' + $LogPath + '" 2>&1'
    Start-Process -FilePath $env:ComSpec -ArgumentList @('/d','/c',$quoted) `
        -WorkingDirectory $EngineRoot -WindowStyle Hidden | Out-Null

    $proc = $null
    for ($i=0; $i -lt 30 -and !$proc; $i++) {
        Start-Sleep -Milliseconds 400
        $proc = Get-EngineProcesses | Where-Object {
            $_.ExecutablePath -and [System.IO.Path]::GetFullPath($_.ExecutablePath) -eq $engineExe
        } | Select-Object -First 1
    }
    if ($proc) {
        Start-Sleep -Milliseconds 300
        Remove-Item -LiteralPath $runner -Force -ErrorAction SilentlyContinue
        return $proc
    }
    # Preserve runner and log on failure for diagnostics.
    return $null
}

function Test-Url([string]$Name, [string]$Url, [string]$Expected) {
    $timer = [System.Diagnostics.Stopwatch]::StartNew()
    try {
        $output = & curl.exe --noproxy '*' --connect-timeout 3 --max-time 5 -sS -L `
            -o NUL -w '%{http_code}|%{time_total}' $Url 2>$null
        $exitCode = $LASTEXITCODE
    } catch {
        $output = ''
        $exitCode = 1
    }
    $timer.Stop()
    $text = ($output | Out-String).Trim()
    $code = 0
    $curlTime = $timer.Elapsed.TotalSeconds
    if ($text -match '^(?<code>\d{3})\|(?<time>[0-9.]+)$') {
        $code = [int]$matches['code']
        $curlTime = [double]$matches['time']
    }
    $ok = $false
    if ($exitCode -eq 0 -and $code -ge 200 -and $code -lt 500) {
        if ($Expected -eq '200') { $ok = ($code -eq 200) }
        elseif ($Expected -eq '200-204') { $ok = ($code -eq 200 -or $code -eq 204) }
        else { $ok = $true }
    }
    return [PSCustomObject]@{ name=$Name; ok=$ok; code=$code; seconds=[Math]::Round($curlTime, 3) }
}

function Test-TelegramBridge {
    $proxyPath = Join-Path $env:LOCALAPPDATA 'RknSosat\telegram\TgWsProxy_windows.exe'
    $proxyPath = [System.IO.Path]::GetFullPath($proxyPath)
    $proxyProcess = Get-CimInstance Win32_Process -Filter "Name='TgWsProxy_windows.exe'" -ErrorAction SilentlyContinue |
        Where-Object { $_.ExecutablePath -and [System.IO.Path]::GetFullPath($_.ExecutablePath) -eq $proxyPath } |
        Select-Object -First 1
    if (-not $proxyProcess) { return $false }
    $client = New-Object System.Net.Sockets.TcpClient
    try {
        $pending = $client.BeginConnect('127.0.0.1', 1443, $null, $null)
        if (-not $pending.AsyncWaitHandle.WaitOne(700)) { return $false }
        $client.EndConnect($pending)
        return $true
    } catch { return $false }
    finally { $client.Close() }
}

function Restore-Previous {
    if (-not $previousWasRunning -or -not $previousStrategy) { return $false }
    $path = Join-Path $EngineRoot $previousStrategy
    if (-not (Test-Path -LiteralPath $path)) { return $false }
    $logPath = Join-Path $stateDir 'autopick-restore.log'
    $proc = Start-Profile $path $logPath
    if ($proc) {
        $script:activePid = [int]$proc.ProcessId
        Write-JsonFile $StatePath @{status='running'; pid=$script:activePid; strategy=$previousStrategy; exe=$engineExe}
        return $true
    }
    return $false
}

try {
    if (-not (Test-Path -LiteralPath $engineExe)) { throw 'Не найден установленный winws2.exe.' }
    if (-not (Get-Command curl.exe -ErrorAction SilentlyContinue)) { throw 'Не найден curl.exe, нужный для проверки сайтов.' }
    $service = Get-Service -Name 'zapret' -ErrorAction SilentlyContinue
    if ($service -and $service.Status -eq 'Running') {
        throw 'Обнаружена отдельная служба zapret. Автоподбор не будет останавливать её.'
    }

    $previous = $null
    if (Test-Path -LiteralPath $StatePath) {
        try { $previous = Get-Content -LiteralPath $StatePath -Raw | ConvertFrom-Json } catch { $previous = $null }
    }
    if ($previous -and $previous.status -eq 'running' -and $previous.pid) {
        $oldProc = Get-EngineProcessById ([int]$previous.pid)
        if ($oldProc -and $oldProc.Name -eq 'winws2.exe' -and $oldProc.ExecutablePath -and
            [System.IO.Path]::GetFullPath($oldProc.ExecutablePath) -eq $engineExe) {
            $previousWasRunning = $true
            $previousPid = [int]$previous.pid
            $previousStrategy = [string]$previous.strategy
        }
    }

    $allRunning = Get-EngineProcesses
    foreach ($proc in $allRunning) {
        $pathMatches = $proc.ExecutablePath -and [System.IO.Path]::GetFullPath($proc.ExecutablePath) -eq $engineExe
        if ($pathMatches) {
            if (-not $previousWasRunning -or [int]$proc.ProcessId -ne $previousPid) {
                throw "Найден работающий компонент, которым эта операция не управляет (PID $($proc.ProcessId)). Он не будет остановлен."
            }
        } else {
            throw "Найден другой процесс winws2.exe (PID $($proc.ProcessId)). Автоподбор не будет его затрагивать."
        }
    }

    if ($previousWasRunning) {
        Stop-OwnedProcess $previousPid
        $previousStopped = $true
    }
    Remove-Item -LiteralPath $StatePath -Force -ErrorAction SilentlyContinue
    Write-JsonFile $ResultPath @{status='testing'; index=0; total=0; candidate='Подготовка'; message='Подготовка проверки'}

    $gameFlag = Join-Path $EngineRoot 'utils\game_filter.enabled'
    if (Test-Path -LiteralPath $gameFlag) { Remove-Item -LiteralPath $gameFlag -Force }
    $profiles = @(Get-ChildItem -LiteralPath $EngineRoot -Filter 'general*.bat' -File |
        Sort-Object { [regex]::Replace($_.Name, '(\d+)', { $args[0].Value.PadLeft(8, '0') }) })
    if ($profiles.Count -eq 0) { throw 'В папке компонента не найдено ни одного профиля general*.bat.' }

    $telegramBridge = Test-TelegramBridge
    $index = 0
    foreach ($profile in $profiles) {
        $index++
        Write-JsonFile $ResultPath @{status='testing'; index=$index; total=$profiles.Count; candidate=$profile.Name; message="Проверяю профиль $index из $($profiles.Count)"}
        $runLog = Join-Path $stateDir ('autopick-' + [guid]::NewGuid().ToString('N') + '.log')
        $proc = $null
        try { $proc = Start-Profile $profile.FullName $runLog } catch { $proc = $null }
        if (-not $proc) {
            $records += [PSCustomObject]@{strategy=$profile.Name; started=$false; discord=$false; youtube=$false; video=$false; elapsed=0}
            continue
        }
        $activePid = [int]$proc.ProcessId
        $checks = @(
            (Test-Url 'Discord API' 'https://discord.com/api/v10/gateway' '200'),
            (Test-Url 'YouTube' 'https://www.youtube.com/generate_204' '200-204'),
            (Test-Url 'YouTube video host' 'https://redirector.googlevideo.com/' 'reachable')
        )
        $okDiscord = [bool]$checks[0].ok
        $okYoutube = [bool]$checks[1].ok
        $okVideo = [bool]$checks[2].ok
        $elapsed = [double](($checks | Measure-Object -Property seconds -Sum).Sum)
        $partialScore = [int]$okDiscord + [int]$okYoutube + [int]$okVideo
        if ($partialScore -gt $bestPartialScore -or
            ($partialScore -eq $bestPartialScore -and $elapsed -lt $bestPartialElapsed)) {
            $bestPartialStrategy = $profile.Name
            $bestPartialScore = $partialScore
            $bestPartialElapsed = $elapsed
        }
        Stop-OwnedProcess $activePid
        $activePid = 0
        $records += [PSCustomObject]@{
            strategy=$profile.Name; started=$true; discord=$okDiscord; youtube=$okYoutube;
            video=$okVideo; elapsed=[Math]::Round($elapsed,3); checks=$checks
        }
        if ($okDiscord -and $okYoutube -and $okVideo -and $elapsed -lt $bestElapsed) {
            $bestStrategy = $profile.Name
            $bestChecks = $checks
            $bestElapsed = $elapsed
        }
    }

    if ($bestStrategy) {
        $bestPath = Join-Path $EngineRoot $bestStrategy
        $bestLog = Join-Path $stateDir 'autopick-selected.log'
        $bestProc = Start-Profile $bestPath $bestLog
        if (-not $bestProc) { throw "Проверки прошли, но не удалось повторно запустить выбранный профиль: $bestStrategy" }
        $activePid = [int]$bestProc.ProcessId
        Write-JsonFile $StatePath @{status='running'; pid=$activePid; strategy=$bestStrategy; exe=$engineExe}
        $message = "Выбран профиль $bestStrategy. Discord, YouTube и видеосервер прошли проверку; суммарный отклик $bestElapsed с."
        if ($telegramBridge) {
            $message += ' Локальный порт моста Telegram отвечает; соединение самого Telegram Desktop отдельно не подтверждено.'
        } else {
            $message += ' Мост Telegram на 127.0.0.1:1443 сейчас не отвечает; он не влияет на выбор сетевого профиля.'
        }
        Write-JsonFile $ResultPath @{status='done'; strategy=$bestStrategy; elapsed=$bestElapsed; checks=$bestChecks; telegramBridge=$telegramBridge; message=$message; records=$records}
    } else {
        # These endpoint probes are only a heuristic. If none passes every
        # check, keep the previously working profile (or the user's current
        # choice) instead of treating a probe failure as proof that it is broken.
        $fallbackCandidates = @()
        if ($previousWasRunning -and $previousStrategy) { $fallbackCandidates += $previousStrategy }
        if ($FallbackStrategy) { $fallbackCandidates += $FallbackStrategy }
        if ($bestPartialStrategy) { $fallbackCandidates += $bestPartialStrategy }
        if (Test-Path -LiteralPath (Join-Path $EngineRoot 'general.bat')) { $fallbackCandidates += 'general.bat' }
        $fallbackCandidates = @($fallbackCandidates | Select-Object -Unique)
        $restored = $false
        $fallback = $null
        foreach ($candidate in $fallbackCandidates) {
            if ($previousWasRunning -and $candidate -eq $previousStrategy) {
                try { $restored = Restore-Previous } catch { $restored = $false }
                if ($restored) { $fallback = $candidate; break }
                continue
            }
            $fallbackPath = Join-Path $EngineRoot $candidate
            if (-not (Test-Path -LiteralPath $fallbackPath)) { continue }
            $fallbackLog = Join-Path $stateDir ('autopick-fallback-' + [guid]::NewGuid().ToString('N') + '.log')
            $fallbackProc = Start-Profile $fallbackPath $fallbackLog
            if ($fallbackProc) {
                $activePid = [int]$fallbackProc.ProcessId
                $fallback = $candidate
                Write-JsonFile $StatePath @{status='running'; pid=$activePid; strategy=$fallback; exe=$engineExe}
                $restored = $true
                break
            }
        }
        if (-not $restored) { throw 'Автопроверка не смогла запустить прежний профиль или лучший частично проверенный профиль.' }
        $message = "Автопроверка не смогла подтвердить все адреса. Это не доказывает, что профиль не работает. Оставлен включён профиль: $fallback. Проверь сервисы вручную."
        if ($telegramBridge) { $message += ' Локальный порт моста Telegram отвечает; вход в Telegram Desktop этой проверкой не подтверждается.' }
        else { $message += ' Локальный мост Telegram не отвечает на порту 1443.' }
        Write-JsonFile $ResultPath @{status='fallback'; strategy=$fallback; message=$message; telegramBridge=$telegramBridge; records=$records}
    }
} catch {
    $errorMessage = $_.Exception.Message
    if ($activePid -gt 0) {
        try { Stop-OwnedProcess $activePid } catch {}
        $activePid = 0
    }
    $restored = $false
    if ($previousWasRunning -and -not $previousStopped) {
        # The old process was never confirmed stopped; leave its state file intact.
        $restored = $true
    } elseif ($previousWasRunning -and $previousStopped) {
        try { $restored = Restore-Previous } catch { $restored = $false }
    }
    if (-not $restored -and (-not $previousWasRunning -or $previousStopped)) {
        Remove-Item -LiteralPath $StatePath -Force -ErrorAction SilentlyContinue
    }
    Write-JsonFile $ResultPath @{status='error'; message=$errorMessage; restored=$restored; records=$records}
    exit 1
}
