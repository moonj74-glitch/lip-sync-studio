@echo off
setlocal EnableExtensions
title Lip Sync Studio - cut a mouth set
cd /d "%~dp0"

set "WORK=C:\Users\jason\Dropbox\AAA - Music Videos\CLAUDE WORK\Lip Sync"
set "PY=%~dp0.venv\Scripts\python.exe"
if not exist "%PY%" (
  echo Lip Sync Studio isn't set up yet. Double-click install.bat first.
  pause
  exit /b 1
)

echo.
echo Makes a shot's mouth set from nine pictures of the same frame that differ only at the mouth.
echo The pictures' names must end in X, A, B, C, D, E, F, G and H, for example "Guitar A.png".
echo.
set "SRC=%~1"
if "%SRC%"=="" set /p "SRC=Drag the folder with the nine pictures here, then press Enter: "
if not defined SRC goto no_folder
set "SRC=%SRC:"=%"
if "%SRC%"=="" goto no_folder
set /p "NAME=Type a name for the new shot folder (it goes in the Lip Sync work folder), then press Enter: "
if not defined NAME goto no_name
set "NAME=%NAME:"=%"
if "%NAME%"=="" goto no_name
echo.
"%PY%" -m lipsync.cutmouths "%SRC%" "%WORK%\%NAME%"
set "RC=%ERRORLEVEL%"
echo.
if "%RC%"=="0" (
  echo Done. Look at mouth_sheet.png in "%WORK%\%NAME%", then add the song, lyrics.txt and the start and end to shot.json.
) else (
  echo The mouth set wasn't made. Read the PROBLEM line above.
)
echo.
pause
exit /b %RC%

:no_folder
echo No folder given.
pause
exit /b 1

:no_name
echo No shot name given.
pause
exit /b 1
