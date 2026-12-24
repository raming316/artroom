@echo off
rem Start artroom (geurimgongbang): starts the server hidden if it is not running, then opens the browser.
rem Port: read from config.json (default 8200). English only in this file.
cd /d "%~dp0"
set "PORT=8200"
if exist config.json (
  for /f "usebackq delims=" %%p in (`powershell -NoProfile -Command "try { (Get-Content -Raw -Encoding UTF8 'config.json' | ConvertFrom-Json).port } catch { 8200 }"`) do set "PORT=%%p"
)
if "%PORT%"=="" set "PORT=8200"
powershell -NoProfile -Command "$c=New-Object Net.Sockets.TcpClient; try { $c.Connect('127.0.0.1',%PORT%); exit 0 } catch { exit 1 }" >nul 2>&1
if %errorlevel%==0 goto open
wscript "%~dp0_start.vbs"
echo starting server on port %PORT% ...
for /l %%i in (1,1,30) do (
  powershell -NoProfile -Command "$c=New-Object Net.Sockets.TcpClient; try { $c.Connect('127.0.0.1',%PORT%); exit 0 } catch { exit 1 }" >nul 2>&1
  if not errorlevel 1 goto open
  ping -n 2 127.0.0.1 >nul
)
echo server did not start. see log\server.log  (did you run install.bat?)
pause
exit /b 1
:open
start "" http://127.0.0.1:%PORT%/
exit /b 0

