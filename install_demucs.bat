@echo off
setlocal EnableExtensions
title Lip Sync Studio - optional vocal separator
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Run install.bat first.
  pause
  exit /b 1
)
echo.
echo Installing Demucs, the free vocal separator. It's a big download ^(about 1 GB^),
echo so this can take a while. You only need it when you don't have a vocal-only track.
echo.
".venv\Scripts\python.exe" -m pip install "torch<2.9" "torchaudio<2.9" demucs soundfile
if errorlevel 1 (
  echo Demucs didn't install. See "If Demucs won't install" in README.
  pause
  exit /b 1
)
echo.
".venv\Scripts\python.exe" -m lipsync.check
pause
