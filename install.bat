@echo off
rem ===== artroom (geurimgongbang) install: python venv + packages =====
rem English only in this file: Korean comments break under some code pages.
setlocal
cd /d "%~dp0"
echo.
echo [artroom install] folder: %CD%
echo.

rem --- 1. find Python 3.11 or 3.12 (py launcher first, then python on PATH) ---
set "PYCMD="
for %%v in (3.11 3.12) do (
  if not defined PYCMD (
    py -%%v -c "import sys" >nul 2>&1 && set "PYCMD=py -%%v"
  )
)
if not defined PYCMD (
  python -c "import sys; v=sys.version_info; raise SystemExit(0 if (v.major,v.minor) in ((3,11),(3,12)) else 1)" >nul 2>&1 && set "PYCMD=python"
)
if not defined PYCMD (
  echo Python 3.11 or 3.12 was not found.
  echo   Install it from https://www.python.org/downloads/release/python-3119/  (Windows installer 64-bit^)
  echo   During install tick "Add python.exe to PATH" ^(or just keep the "py launcher"^), then run this file again.
  echo   Python 3.13 is NOT supported yet by some packages used here.
  pause
  exit /b 1
)
echo using: %PYCMD%

rem --- 2. venv ---
if not exist ".venv\Scripts\python.exe" (
  echo creating .venv ...
  %PYCMD% -m venv .venv || (echo venv failed & pause & exit /b 1)
)
set "VPY=%CD%\.venv\Scripts\python.exe"
"%VPY%" -m pip install --upgrade pip wheel >nul

rem --- 3. torch (CUDA 12.4 build; falls back to CPU build if the CUDA index fails) ---
echo installing torch ^(this is ~2.5 GB, takes a while^) ...
"%VPY%" -c "import torch" >nul 2>&1
if errorlevel 1 (
  "%VPY%" -m pip install torch torchvision --index-url https://download.pytorch.org/whl/cu124
  if errorlevel 1 (
    echo CUDA torch failed, installing CPU torch instead ^(censor will run on CPU, slower^) ...
    "%VPY%" -m pip install torch torchvision || (echo torch failed & pause & exit /b 1)
  )
)

rem --- 4. the rest ---
echo installing packages from requirements.txt ...
"%VPY%" -m pip install -r requirements.txt || (echo pip failed & pause & exit /b 1)

rem --- 5. check ---
"%VPY%" -c "import PIL, numpy, cv2, onnxruntime, ultralytics, torch; print('packages OK ? torch', torch.__version__, '? cuda', torch.cuda.is_available())" || (echo import check failed & pause & exit /b 1)
if not exist "log" mkdir log
echo.
echo ===== done =====
echo   next 1: ComfyUI + models  ->  run  comfy_install.bat   (or point the setup page at a ComfyUI portable you already have)
echo   next 2: start             ->  run  the start .bat ^(the one whose name ends with "start"^), the browser opens the setup page on first run
echo.
pause
exit /b 0

