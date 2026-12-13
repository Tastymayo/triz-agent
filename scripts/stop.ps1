# scripts/stop.ps1
# Остановка ТРИЗ-Агента: Streamlit и контейнеры Docker Compose.

param(
    [switch]$StopDockerDesktop
)

$root = Split-Path -Parent $PSScriptRoot
$composeFile = Join-Path $root "infrastructure\docker-compose.yml"
$runDir = Join-Path $root ".run"
$pidFile = Join-Path $runDir "streamlit.pid"

Write-Host "Останавливаю Streamlit..." -ForegroundColor Cyan
$stopped = $false

if (Test-Path $pidFile) {
    $streamlitPid = 0
    [void][int]::TryParse((Get-Content $pidFile -Raw).Trim(), [ref]$streamlitPid)
    if ($streamlitPid -gt 0) {
        $process = Get-Process -Id $streamlitPid -ErrorAction SilentlyContinue
        if ($process) {
            Stop-Process -Id $streamlitPid -Force -ErrorAction SilentlyContinue
            $stopped = $true
        }
    }
    Remove-Item $pidFile -Force -ErrorAction SilentlyContinue
}

# На случай, если PID-файла нет: ищем именно процесс Streamlit, не трогая
# текущий PowerShell.
$candidates = Get-CimInstance Win32_Process -ErrorAction SilentlyContinue |
    Where-Object {
        $_.Name -match "^python(\.exe)?$" -and
        $_.CommandLine -and
        $_.CommandLine -like "*streamlit*" -and
        $_.CommandLine -like "*streamlit_app\app.py*" -and
        $_.ProcessId -ne $PID
    }
foreach ($candidate in $candidates) {
    Stop-Process -Id $candidate.ProcessId -Force -ErrorAction SilentlyContinue
    $stopped = $true
}

if ($stopped) {
    Write-Host "Streamlit остановлен."
}
else {
    Write-Host "Запущенный Streamlit не найден."
}

$dockerBin = "C:\Program Files\Docker\Docker\resources\bin"
if ((Test-Path $dockerBin) -and ($env:Path -notlike "*$dockerBin*")) {
    $env:Path = "$dockerBin;$env:Path"
}

# docker compose пишет прогресс в stderr — PowerShell показывает это красным.
# Обёртка глушит такие строки, не скрывая реальных ошибок (код возврата).
function Invoke-DockerQuiet {
    param([Parameter(ValueFromRemainingArguments = $true)][string[]]$Arguments)
    $previous = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        & docker @Arguments *> $null
        $script:DockerExitCode = $LASTEXITCODE
    }
    finally {
        $ErrorActionPreference = $previous
    }
}

Write-Host "Останавливаю контейнеры..." -ForegroundColor Cyan
try {
    Invoke-DockerQuiet info
    if ($script:DockerExitCode -eq 0) {
        Invoke-DockerQuiet compose -f $composeFile stop
        if ($script:DockerExitCode -eq 0) {
            Write-Host "Контейнеры остановлены." -ForegroundColor Green
        }
        else {
            Write-Host "docker compose stop завершился с ошибкой (код $script:DockerExitCode)."
        }
    }
    else {
        Write-Host "Docker Engine не запущен — контейнеры уже остановлены."
    }
}
catch {
    Write-Host "Docker недоступен — контейнеры уже остановлены."
}

if ($StopDockerDesktop) {
    Write-Host "Закрываю Docker Desktop..." -ForegroundColor Cyan
    Get-Process "Docker Desktop" -ErrorAction SilentlyContinue |
        Stop-Process -Force -ErrorAction SilentlyContinue
}

Write-Host ""
Write-Host "ТРИЗ-Агент остановлен." -ForegroundColor Green
