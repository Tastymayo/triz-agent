# scripts/start.ps1
# Запуск ТРИЗ-Агента одной командой: Docker-стек + Streamlit + браузер.
# Обычно вызывается двойным кликом по start.cmd в корне проекта.

param(
    [switch]$Build,
    [switch]$NoBrowser
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$composeFile = Join-Path $root "infrastructure\docker-compose.yml"
$python = Join-Path $root ".venv\Scripts\python.exe"
$runDir = Join-Path $root ".run"
$uiUrl = "http://localhost:8501"
$apiHealthUrl = "http://localhost:8000/health"

function Write-Step([string]$text) {
    Write-Host ""
    Write-Host "== $text ==" -ForegroundColor Cyan
}

# docker/docker compose пишут прогресс в stderr. При
# $ErrorActionPreference = "Stop" PowerShell превращает это в
# NativeCommandError, поэтому все вызовы docker идут через обёртку.
function Invoke-Docker {
    param([Parameter(ValueFromRemainingArguments = $true)][string[]]$Arguments)
    $previous = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        & docker @Arguments
        $script:DockerExitCode = $LASTEXITCODE
    }
    finally {
        $ErrorActionPreference = $previous
    }
}

function Test-DockerEngine {
    $previous = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        & docker info *> $null
        return ($LASTEXITCODE -eq 0)
    }
    catch {
        return $false
    }
    finally {
        $ErrorActionPreference = $previous
    }
}

function Test-TcpPort([int]$port) {
    $client = New-Object System.Net.Sockets.TcpClient
    try {
        $client.Connect("127.0.0.1", $port)
        return $true
    }
    catch {
        return $false
    }
    finally {
        $client.Close()
    }
}

function Wait-Http([string]$url, [int]$seconds) {
    $deadline = (Get-Date).AddSeconds($seconds)
    while ((Get-Date) -lt $deadline) {
        try {
            $response = Invoke-WebRequest -UseBasicParsing -Uri $url -TimeoutSec 5
            if ($response.StatusCode -ge 200 -and $response.StatusCode -lt 500) {
                return $true
            }
        }
        catch {
            # Сервис ещё стартует.
        }
        Start-Sleep -Seconds 3
    }
    return $false
}

# Docker CLI на этой машине не всегда прописан в PATH.
$dockerBin = "C:\Program Files\Docker\Docker\resources\bin"
if ((Test-Path $dockerBin) -and ($env:Path -notlike "*$dockerBin*")) {
    $env:Path = "$dockerBin;$env:Path"
}

Write-Step "Проверка Docker"
if (-not (Test-DockerEngine)) {
    $dockerDesktop = "C:\Program Files\Docker\Docker\Docker Desktop.exe"
    if (-not (Test-Path $dockerDesktop)) {
        throw "Docker Desktop не найден. Установите его и повторите запуск."
    }

    Write-Host "Docker Engine не запущен, открываю Docker Desktop..."
    Start-Process -FilePath $dockerDesktop | Out-Null

    $deadline = (Get-Date).AddSeconds(240)
    while ((Get-Date) -lt $deadline) {
        if (Test-DockerEngine) { break }
        Start-Sleep -Seconds 4
    }
    if (-not (Test-DockerEngine)) {
        throw "Docker Engine не запустился за 4 минуты. Откройте Docker Desktop вручную и повторите."
    }
}
Write-Host "Docker готов."

Write-Step "Запуск контейнеров"
$upArgs = @("compose", "-f", $composeFile, "up", "-d")
if ($Build) { $upArgs += "--build" }
Invoke-Docker @upArgs
$exit = $script:DockerExitCode
if ($exit -ne 0) {
    throw "docker compose up завершился с ошибкой (код $exit)."
}
Write-Step "Ожидание API"
if (-not (Wait-Http $apiHealthUrl 300)) {
    throw "API не ответил за 5 минут. Посмотрите логи: docker compose -f infrastructure\docker-compose.yml logs app"
}
Write-Host "API доступен: http://localhost:8000/docs"

Write-Step "Запуск Streamlit"
if (Test-TcpPort 8501) {
    Write-Host "Streamlit уже слушает порт 8501."
}
else {
    if (-not (Test-Path $python)) {
        throw "Не найден .venv\Scripts\python.exe. Сначала выполните: python -m poetry install"
    }

    New-Item -ItemType Directory -Force -Path $runDir | Out-Null
    $streamlitArgs = @(
        "-m", "streamlit", "run", "streamlit_app\app.py",
        "--server.port", "8501",
        "--server.headless", "true"
    )
    $process = Start-Process -FilePath $python `
        -ArgumentList $streamlitArgs `
        -WorkingDirectory $root `
        -WindowStyle Hidden `
        -RedirectStandardOutput (Join-Path $runDir "streamlit.out.log") `
        -RedirectStandardError (Join-Path $runDir "streamlit.err.log") `
        -PassThru
    Set-Content -Path (Join-Path $runDir "streamlit.pid") -Value $process.Id -Encoding ASCII

    if (-not (Wait-Http $uiUrl 90)) {
        throw "Streamlit не ответил за 90 секунд. Логи: .run\streamlit.err.log"
    }
}
Write-Host "Интерфейс доступен: $uiUrl"

if (-not $NoBrowser) {
    Start-Process $uiUrl
}

Write-Host ""
Write-Host "ТРИЗ-Агент запущен." -ForegroundColor Green
Write-Host "  UI:       $uiUrl"
Write-Host "  API:      http://localhost:8000/docs"
Write-Host "  Nginx:    http://localhost/health"
Write-Host "  Остановка: stop.cmd"
