$ErrorActionPreference='Stop'
$projectRoot=Split-Path -Parent $PSScriptRoot
$startupRoot=[Environment]::GetFolderPath('Startup')
$shell=New-Object -ComObject WScript.Shell
$link=$shell.CreateShortcut((Join-Path $startupRoot 'GabiOS Hafıza.lnk'))
$link.TargetPath=Join-Path $projectRoot '.venv\Scripts\python.exe'
$link.Arguments='"'+(Join-Path $projectRoot 'scripts\launch.py')+'" --no-browser'
$link.WorkingDirectory=$projectRoot
$link.WindowStyle=7
$link.Description='GabiOS ortak hafıza servisi; durum konsolu görev çubuğundan açılabilir.'
$link.Save()
Write-Output 'GabiOS login startup installed with an accessible, minimized service console. No hidden process launched.'
