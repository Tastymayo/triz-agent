#Requires -RunAsAdministrator
<#
    Включает WSL2 и платформу виртуальных машин на Windows 10/11.
    Требуются права администратора и перезагрузка после выполнения.

    Запуск (из обычного PowerShell):
        Start-Process powershell -Verb RunAs -ArgumentList `
            '-NoProfile','-ExecutionPolicy','Bypass','-File','C:\Users\User\Projects\ProjectA\infrastructure\setup-wsl.ps1'

    После перезагрузки:
        wsl --update
        wsl --set-default-version 2
        wsl --status
#>

$ErrorActionPreference = 'Stop'
$log = Join-Path $PSScriptRoot 'setup-wsl.log'
Start-Transcript -Path $log -Force | Out-Null

try {
    Write-Host '=== Включение компонентов WSL2 ==='

    foreach ($feature in @(
            'Microsoft-Windows-Subsystem-Linux',
            'VirtualMachinePlatform',
            'HypervisorPlatform'
        )) {
        Write-Host "--- $feature ---"
        dism.exe /online /enable-feature /featurename:$feature /all /norestart
    }

    Write-Host ''
    Write-Host '=== Готово. Нужна перезагрузка. ==='
    Write-Host 'После перезагрузки выполните:'
    Write-Host '    wsl --update'
    Write-Host '    wsl --set-default-version 2'
    Write-Host '    wsl --status'
}
finally {
    Stop-Transcript | Out-Null
}
