@echo off
rem Double-click this to run the overlay with a visible console.
rem If it fails, the error stays on screen and is also written to error.log.
cd /d "%~dp0"
title Spotify Lyrics Overlay - debug
echo ============================================
echo  Spotify Lyrics Overlay (debug)
echo ============================================
echo.
echo Python:
".venv\Scripts\python.exe" -V
echo.
echo Closing this window does NOT stop the overlay; use Ctrl+Shift+Q to quit.
echo Streaming log below (also written to run.log)...
echo --------------------------------------------
".venv\Scripts\python.exe" main.py --debug
set EXITCODE=%errorlevel%
echo --------------------------------------------
echo Exited with code %EXITCODE%.
if exist error.log (
    echo.
    echo ---- error.log ----
    type error.log
)
echo.
pause
