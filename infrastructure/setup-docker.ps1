#Requires -RunAsAdministrator
<#
    Устанавливает Docker Desktop без интерактивного мастера.
    Запускать ПОСЛЕ перезагрузки, когда WSL2 уже включён.

    Запуск (из обычного PowerShell):
        Start-Process powershell -Verb RunAs -ArgumentList `
            '-NoProfile','-ExecutionPolicy','Bypass','-File','C:\Users\User\Projects\ProjectA\infrastructure\setup-docker.ps1'

    Затем:
        Start-Process 'C:\Program Files\Docker\Docker\Docker Desktop.exe'
        # дождаться, пока Docker Engine запустится (~1-2 мин)
        docker version
#>

$ErrorActionPreference = 'Stop'
$log = Join-Path $PSScriptRoot 'setup-docker.log'
Start-Transcript -Path $log -Force | Out-Null

try {
    $installer = Join-Path $env:TEMP 'DockerDesktopInstaller.exe'
    $url = 'https://desktop.docker.com/win/main/amd64/Docker%20Desktop%20Installer.exe'

    Write-Host '=== Скачивание Docker Desktop (~700 МБ) ==='
    if (-not (Test-Path $installer)) {
        Invoke-WebRequest -Uri $url -OutFile $installer -UseBasicParsing
    }

    Write-Host '=== Установка ==='
    & $installer install --quiet --accept-license

    Write-Host ''
    Write-Host '=== Готово. Запустите Docker Desktop вручную. ==='
    Write-Host 'C:\Program Files\Docker\Docker\Docker Desktop.exe'
}
finally {
    Stop-Transcript | Out-Null
}
