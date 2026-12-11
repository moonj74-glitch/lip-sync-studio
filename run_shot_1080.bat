@echo off
rem Same as run_shot.bat, but makes a 1080p video.
setlocal
set "LSS_EXTRA=--1080"
call "%~dp0run_shot.bat" %1
