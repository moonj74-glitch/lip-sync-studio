@echo off
setlocal EnableExtensions
title Lip Sync Studio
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

set "SHOT=%~1"
if not "%SHOT%"=="" goto have_shot

echo.
echo Shot folders in "%WORK%":
if exist "%WORK%" (dir /b /ad "%WORK%") else (echo   ^(that folder doesn't exist yet^))
echo.
set /p "SHOT=Type a shot folder name from the list, or drag a shot folder here, then press Enter: "

:have_shot
if not defined SHOT goto no_shot
rem Remove any quotes that came with a dragged folder.
set "SHOT=%SHOT:"=%"
if "%SHOT%"=="" (
  echo No shot folder given.
  pause
  exit /b 1
)
if exist "%SHOT%\shot.json" goto run
if exist "%WORK%\%SHOT%\shot.json" (
  set "SHOT=%WORK%\%SHOT%"
  goto run
)
echo.
echo Couldn't find a shot.json in "%SHOT%"
echo or in "%WORK%\%SHOT%".
pause
exit /b 1

:no_shot
echo No shot folder given.
pause
exit /b 1

:run
echo.
"%PY%" -m lipsync "%SHOT%" %LSS_EXTRA%
set "RC=%ERRORLEVEL%"
echo.
if "%RC%"=="0" (
  echo Finished. Your video is in "%SHOT%\output"
) else (
  echo The shot didn't finish. Read the PROBLEM line above.
)
echo.
pause
exit /b %RC%
