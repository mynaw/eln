@echo off
rem ELN 2.0 launcher: build missing assets, then open the desktop window
setlocal
cd /d "%~dp0"

if not exist "frontend\dist\index.html" (
  echo [1/2] Building frontend...
  pushd frontend
  call npm install --no-audit --no-fund || goto fail
  call npm run build || goto fail
  popd
)

if not exist "ketcher\dist\index.html" (
  echo [1/2] Building Ketcher...
  pushd ketcher
  if not exist node_modules call npm install --no-audit --no-fund || goto fail
  call npm run build || goto fail
  popd
)

echo [2/2] Starting ELN 2.0
set "PYW=C:\Users\super\miniconda3\pythonw.exe"
if not exist "%PYW%" for %%I in (pythonw.exe) do set "PYW=%%~$PATH:I"
if not exist "%PYW%" set "PYW=python.exe"
start "" "%PYW%" "%~dp0backend\shell.py" %*
exit /b 0

:fail
echo.
echo Build failed. Check that Node and Python are in PATH.
pause
exit /b 1
