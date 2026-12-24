@echo off
rem Stop only the artroom server started from THIS folder (ComfyUI stays). Start again with the other bat.
cd /d "%~dp0"
powershell -NoProfile -Command "$here=(Get-Location).Path; Get-CimInstance Win32_Process | Where-Object { $_.Name -match '^python' -and $_.CommandLine -match 'server\.py' -and $_.CommandLine -like ('*' + $here + '*') } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force; Write-Host ('server stopped ' + $_.ProcessId) }"
ping -n 2 127.0.0.1 >nul

