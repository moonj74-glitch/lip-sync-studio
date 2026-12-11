@echo off
setlocal EnableExtensions
title Lip Sync Studio - setup
cd /d "%~dp0"

echo.
echo === Lip Sync Studio setup ===
echo.

set "BASEPY="
where py >nul 2>nul && set "BASEPY=py -3"
if not defined BASEPY (
  where python >nul 2>nul && set "BASEPY=python"
)
if not defined BASEPY (
  echo Python isn't installed. Follow step 1 in README, then run install.bat again.
  pause
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  echo Making a private Python folder for Lip Sync Studio ^(.venv^)...
  %BASEPY% -m venv .venv
  if errorlevel 1 (
    echo Couldn't make the .venv folder.
    pause
    exit /b 1
  )
)
echo Installing Pillow ^(the picture library^)...
".venv\Scripts\python.exe" -m pip install --upgrade pip >nul
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 (
  echo Pillow didn't install. Check your internet connection and try again.
  pause
  exit /b 1
)

echo.
echo Checking the helper programs:
".venv\Scripts\python.exe" -m lipsync.check
echo.
pause
