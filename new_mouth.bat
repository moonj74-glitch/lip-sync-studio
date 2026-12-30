@echo off
setlocal EnableExtensions
title Lip Sync Studio
cd /d "%~dp0"

rem The new-mouth program has its own Python folder. Set LSS_MUSETALK_PY if yours is somewhere else.
set "PY=%LSS_MUSETALK_PY%"
if not defined PY set "PY=%~dp0.venv-musetalk\Scripts\python.exe"
if not exist "%PY%" (
  echo.
  echo The new-mouth part of Lip Sync Studio isn't set up on this computer yet.
  echo See "Setting up" in engines\musetalk\README.md.
  echo.
  pause
  exit /b 1
)

"%PY%" -m singer %*
if errorlevel 1 pause
