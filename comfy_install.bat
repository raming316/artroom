@echo off
rem ===== ComfyUI portable + SnapRef node + models =====
rem Usage:  comfy_install.bat [target folder]     default target: %~dp0..\ComfyUI_windows_portable  (next to the artroom folder)
rem Needs: curl (Windows 10/11 built-in), tar with 7z support (Windows 11) or 7-Zip for the portable archive, git for the SnapRef node (optional).
rem English only in this file.
setlocal
cd /d "%~dp0"
set "VPY=%CD%\.venv\Scripts\python.exe"
if not exist "%VPY%" (echo run install.bat first ^(.venv missing^) & pause & exit /b 1)

set "TARGET=%~1"
if "%TARGET%"=="" set "TARGET=%~dp0..\ComfyUI_windows_portable"
for %%I in ("%TARGET%") do set "TARGET=%%~fI"
echo ComfyUI folder: %TARGET%

rem --- 1. ComfyUI portable (GPL-3.0, github.com/comfyanonymous/ComfyUI) ---
if exist "%TARGET%\ComfyUI\main.py" (
  echo ComfyUI already there, skipping download.
) else (
  set "ARCHIVE=%~dp0ComfyUI_windows_portable_nvidia.7z"
  if not exist "%~dp0ComfyUI_windows_portable_nvidia.7z" (
    echo downloading ComfyUI portable ^(about 1.9 GB^) ...
    curl -L --retry 5 -C - -o "%~dp0ComfyUI_windows_portable_nvidia.7z" "https://github.com/Comfy-Org/ComfyUI/releases/download/v0.50.0/ComfyUI_windows_portable_nvidia.7z"
    if errorlevel 1 (echo download failed & pause & exit /b 1)
  )
  echo extracting ...
  for %%I in ("%TARGET%\..") do set "PARENT=%%~fI"
  mkdir "%TARGET%" 2>nul
  rem the archive contains a top folder "ComfyUI_windows_portable"; extract into a temp dir then move
  mkdir "%~dp0_extract" 2>nul
  tar -xf "%~dp0ComfyUI_windows_portable_nvidia.7z" -C "%~dp0_extract" 2>nul
  if errorlevel 1 (
    where 7z >nul 2>&1 && 7z x -y -o"%~dp0_extract" "%~dp0ComfyUI_windows_portable_nvidia.7z"
  )
  if not exist "%~dp0_extract\ComfyUI_windows_portable\ComfyUI\main.py" (
    echo could not extract the 7z. Install 7-Zip ^(https://www.7-zip.org^) and extract
    echo   %~dp0ComfyUI_windows_portable_nvidia.7z
    echo   so that %TARGET%\ComfyUI\main.py exists, then run this file again.
    pause
    exit /b 1
  )
  robocopy "%~dp0_extract\ComfyUI_windows_portable" "%TARGET%" /E /MOVE /NFL /NDL /NJH /NJS >nul
  rmdir /s /q "%~dp0_extract" 2>nul
)

rem --- 2. SnapRef custom node (Apache-2.0, github.com/ArcAnima/SnapRef) ---
set "NODES=%TARGET%\ComfyUI\custom_nodes"
if exist "%NODES%\snapref\__init__.py" (
  echo SnapRef node already there.
) else (
  where git >nul 2>&1
  if errorlevel 1 (
    echo git not found: downloading SnapRef as zip ...
    curl -L --retry 5 -o "%~dp0snapref.zip" "https://github.com/ArcAnima/SnapRef/archive/refs/heads/main.zip" || (echo SnapRef download failed & pause & exit /b 1)
    "%VPY%" -c "import zipfile,sys,shutil,pathlib; z=zipfile.ZipFile(sys.argv[1]); z.extractall(sys.argv[2]); src=next(pathlib.Path(sys.argv[2]).glob('SnapRef-*/comfyui_nodes/snapref')); dst=pathlib.Path(sys.argv[3])/'snapref'; shutil.copytree(src,dst,dirs_exist_ok=True); print('SnapRef node ->',dst)" "%~dp0snapref.zip" "%~dp0_snapref_tmp" "%NODES%" || (echo SnapRef unpack failed & pause & exit /b 1)
    rmdir /s /q "%~dp0_snapref_tmp" 2>nul
    del "%~dp0snapref.zip" 2>nul
  ) else (
    git clone --depth 1 https://github.com/ArcAnima/SnapRef "%~dp0_snapref_tmp" || (echo git clone failed & pause & exit /b 1)
    robocopy "%~dp0_snapref_tmp\comfyui_nodes\snapref" "%NODES%\snapref" /E /NFL /NDL /NJH /NJS >nul
    rmdir /s /q "%~dp0_snapref_tmp" 2>nul
  )
  if exist "%NODES%\snapref\requirements.txt" "%TARGET%\python_embeded\python.exe" -m pip install -r "%NODES%\snapref\requirements.txt"
)

rem --- 3. models (official sources only; see fetch_models.py for the list and licenses) ---
echo.
echo downloading models into %TARGET%\ComfyUI\models  ^(about 12 GB total^) ...
"%VPY%" -I "%~dp0fetch_models.py" "%TARGET%\ComfyUI\models"
echo.
echo ===== done =====
echo   setup page: ComfyUI folder = %TARGET%
echo   optional:   censor\ntd11_anime_nsfw_segm_v5-variant1.pt from https://civitai.com/models/1313556 ^(login needed^)
pause
exit /b 0

