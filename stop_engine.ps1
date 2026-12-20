param(
    [Parameter(Mandatory=$true)][string]$EngineRoot,
    [Parameter(Mandatory=$true)][string]$StatePath
)
$ErrorActionPreference = 'Stop'
if (!(Test-Path $StatePath)) { exit 0 }
try {
    $state = Get-Content -LiteralPath $StatePath -Raw | ConvertFrom-Json
    $expected = (Resolve-Path (Join-Path $EngineRoot 'bin\winws2.exe')).Path
    if ($state.status -ne 'running' -or [string]::IsNullOrWhiteSpace([string]$state.pid)) {
        Remove-Item -LiteralPath $StatePath -Force
        exit 0
    }
    $proc = Get-CimInstance Win32_Process -Filter "ProcessId=$($state.pid)" -ErrorAction SilentlyContinue
    if ($proc -and $proc.Name -eq 'winws2.exe' -and $proc.ExecutablePath -eq $expected -and $state.exe -eq $expected) {
        Stop-Process -Id ([int]$state.pid) -Force
        Start-Sleep -Milliseconds 500
    }
    Remove-Item -LiteralPath $StatePath -Force
} catch {
    throw "Не удалось безопасно остановить компонент: $($_.Exception.Message)"
}
