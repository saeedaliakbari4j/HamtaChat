@echo off
setlocal
cd /d "%~dp0"

if not exist "logs" mkdir "logs"
for %%D in (db uploads vectors models-config logs knowledge-packs backups) do (
  if not exist "data\%%D" mkdir "data\%%D"
)

set "STAMP="
for /f "usebackq delims=" %%I in (`powershell -NoProfile -Command "Get-Date -Format yyyyMMdd_HHmmss" 2^>nul`) do set "STAMP=%%I"
if "%STAMP%"=="" set "STAMP=run"
set "LOG_FILE=logs\run_%STAMP%.log"
set "LATEST_LOG=logs\latest.log"

echo [HamtaChat] Starting at %DATE% %TIME% > "%LOG_FILE%"
echo [HamtaChat] Working dir: %CD% >> "%LOG_FILE%"
echo [HamtaChat] Log file: %CD%\%LOG_FILE%

if not exist ".env" (
  if exist ".env.example" (
    copy /y ".env.example" ".env" >nul
    echo [HamtaChat] Created .env from .env.example >> "%LOG_FILE%"
    echo [HamtaChat] Created .env from .env.example
  )
)

rem 1) True zero-install portable mode (self-contained Python + site-packages in .\runtime)
if exist "runtime\python.exe" goto :run_embedded

rem 2) Developer / raw-repo fallback (.venv or offline .\wheelhouse)
if not exist ".venv\Scripts\python.exe" goto :create_venv
goto :check_deps

:run_embedded
echo [HamtaChat] Using bundled portable Python runtime (100%% offline, zero-install).
echo [HamtaChat] Using bundled portable Python runtime (runtime\python.exe). >> "%LOG_FILE%"
set "PYTHONNOUSERSITE=1"
"runtime\python.exe" scripts\launch.py --log-file "%LOG_FILE%"
if errorlevel 1 goto :fail
goto :clean_exit

:create_venv
echo [HamtaChat] Finding Python 3.11+ interpreter...
echo [HamtaChat] Finding Python 3.11+ interpreter... >> "%LOG_FILE%"
set "PY_CMD="
py -3.12 -c "import sys" >nul 2>&1
if not errorlevel 1 set "PY_CMD=py -3.12"
if "%PY_CMD%"=="" (
  py -3.11 -c "import sys" >nul 2>&1
  if not errorlevel 1 set "PY_CMD=py -3.11"
)
if "%PY_CMD%"=="" (
  py -3 -c "import sys" >nul 2>&1
  if not errorlevel 1 set "PY_CMD=py -3"
)
if "%PY_CMD%"=="" (
  python -c "import sys" >nul 2>&1
  if not errorlevel 1 set "PY_CMD=python"
)
if "%PY_CMD%"=="" (
  echo [HamtaChat] ERROR: Bundled runtime\python.exe is missing and Python 3.11+ was not found.
  echo [HamtaChat] Download HamtaChat-windows-portable-v*.zip from GitHub Releases for zero-install execution.
  echo [HamtaChat] ERROR: No Python 3.11+ found and runtime\python.exe missing. >> "%LOG_FILE%"
  goto :fail
)

echo [HamtaChat] Creating virtual environment using %PY_CMD%...
echo [HamtaChat] Creating virtual environment using %PY_CMD%... >> "%LOG_FILE%"
%PY_CMD% -m venv .venv >> "%LOG_FILE%" 2>&1
if errorlevel 1 (
  echo [HamtaChat] ERROR: Failed to create .venv virtual environment.
  goto :fail
)

:check_deps
".venv\Scripts\python.exe" -c "import fastapi, uvicorn, sqlalchemy, aiosqlite" >nul 2>&1
if not errorlevel 1 goto :check_frontend

if exist "wheelhouse" (
  echo [HamtaChat] Installing dependencies from offline wheelhouse...
  echo [HamtaChat] Installing dependencies from offline wheelhouse... >> "%LOG_FILE%"
  ".venv\Scripts\python.exe" -m pip install --no-index --find-links=wheelhouse -r requirements.txt >> "%LOG_FILE%" 2>&1
) else (
  echo [HamtaChat] Installing Python dependencies from requirements.txt...
  echo [HamtaChat] Installing Python dependencies from requirements.txt... >> "%LOG_FILE%"
  ".venv\Scripts\python.exe" -m pip install -r requirements.txt >> "%LOG_FILE%" 2>&1
)
if errorlevel 1 (
  echo [HamtaChat] ERROR: Dependency installation failed (no internet and no .\runtime or .\wheelhouse).
  echo [HamtaChat] Tip: Use HamtaChat-windows-portable-v*.zip from GitHub Releases (includes Python + all packages).
  echo [HamtaChat] ERROR: pip install failed. >> "%LOG_FILE%"
  goto :fail
)

:check_frontend
if not exist "app\static\index.html" (
  if exist "app\frontend\package.json" (
    where npm >nul 2>&1
    if not errorlevel 1 (
      echo [HamtaChat] Building frontend bundle...
      echo [HamtaChat] Building frontend bundle... >> "%LOG_FILE%"
      pushd app\frontend
      call npm ci >> "..\..\%LOG_FILE%" 2>&1
      if not errorlevel 1 call npm run build >> "..\..\%LOG_FILE%" 2>&1
      popd
      if errorlevel 1 (
        echo [HamtaChat] ERROR: Frontend build failed.
        goto :fail
      )
    )
  )
)

".venv\Scripts\python.exe" scripts\launch.py --log-file "%LOG_FILE%"
if errorlevel 1 goto :fail

:clean_exit
copy /y "%LOG_FILE%" "%LATEST_LOG%" >nul 2>&1
echo [HamtaChat] Server stopped cleanly. Log saved to %LOG_FILE%
if not "%HAMTACHAT_NO_PAUSE%"=="1" pause
exit /b 0

:fail
copy /y "%LOG_FILE%" "%LATEST_LOG%" >nul 2>&1
echo.
echo ====================================================================
echo [HamtaChat] Startup FAILED! See full log: %CD%\%LOG_FILE%
echo [HamtaChat] Latest log copy: %CD%\%LATEST_LOG%
echo ====================================================================
powershell -NoProfile -Command "if (Test-Path '%LOG_FILE%') { Get-Content -Tail 25 '%LOG_FILE%' }" 2>nul
echo.
if not "%HAMTACHAT_NO_PAUSE%"=="1" pause
exit /b 1
