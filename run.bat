@echo off
setlocal enabledelayedexpansion
cd /d "%~dp0"

if not exist ".env" (
  if exist ".env.example" (
    copy /y ".env.example" ".env" >nul
    echo [HamtaChat] Created .env from .env.example
  )
)

for %%D in (db uploads vectors models-config logs knowledge-packs backups) do (
  if not exist "data\%%D" mkdir "data\%%D"
)

if not exist ".venv\Scripts\python.exe" (
  echo [HamtaChat] Creating Python virtual environment...
  where py >nul 2>nul
  if %errorlevel%==0 (
    py -3.12 -m venv .venv 2>nul || py -3.11 -m venv .venv 2>nul || python -m venv .venv
  ) else (
    python -m venv .venv
  )
  if exist "wheelhouse" (
    echo [HamtaChat] Installing from offline wheelhouse...
    .venv\Scripts\pip.exe install --no-index --find-links=wheelhouse -r requirements.txt
  ) else (
    echo [HamtaChat] Installing Python dependencies...
    .venv\Scripts\pip.exe install -r requirements.txt
  )
)

if not exist "app\static\index.html" (
  where npm >nul 2>nul
  if %errorlevel%==0 (
    echo [HamtaChat] Building frontend bundle...
    pushd app\frontend
    call npm ci && call npm run build
    popd
  )
)

if "%PORT%"=="" set PORT=8080
if "%HOST%"=="" set HOST=0.0.0.0
echo [HamtaChat] Starting server on http://%HOST%:%PORT%
.venv\Scripts\uvicorn.exe app.backend.main:app --host %HOST% --port %PORT%
