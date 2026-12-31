@echo off
rem ELN 2.0 web mode: serve locally and open the default browser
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

echo [2/2] Starting ELN 2.0 (web mode)
set "PY=C:\Users\super\miniconda3\python.exe"
if not exist "%PY%" for %%I in (python.exe) do set "PY=%%~$PATH:I"
if not exist "%PY%" set "PY=python.exe"
"%PY%" "%~dp0backend\web.py" %*
echo.
pause
exit /b 0

:fail
echo.
echo Build failed. Check that Node and Python are in PATH.
pause
exit /b 1
