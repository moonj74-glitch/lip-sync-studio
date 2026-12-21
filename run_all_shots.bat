@echo off
setlocal EnableExtensions
title Lip Sync Studio - all shots
cd /d "%~dp0"

rem ---- Your shot folders live here (change this line if you move them) ----
set "WORK=C:\Users\jason\Dropbox\AAA - Music Videos\CLAUDE WORK\Lip Sync"

set "PY=%~dp0.venv\Scripts\python.exe"
if not exist "%PY%" (
  echo.
  echo Lip Sync Studio isn't set up yet. Double-click install.bat first.
  echo.
  pause
  exit /b 1
)

rem Drag a folder of shot folders onto this file, or run it as is to use the work folder.
set "ROOT=%~1"
if "%ROOT%"=="" set "ROOT=%WORK%"
set "ROOT=%ROOT:"=%"
if not exist "%ROOT%" (
  echo.
  echo Couldn't find the folder "%ROOT%"
  pause
  exit /b 1
)

echo.
echo Making every shot in "%ROOT%"
echo Shots already made, with nothing changed since, are skipped.
echo.
"%PY%" -m lipsync --all "%ROOT%" %LSS_EXTRA%
set "RC=%ERRORLEVEL%"
echo.
if "%RC%"=="0" (
  echo All shots finished.
) else (
  echo Some shots didn't finish. Look for PROBLEM in the summary above.
)
echo.
pause
exit /b %RC%
