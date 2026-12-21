@echo off
rem Double-click this to write diagnose.txt (environment, Spotify session, window state).
cd /d "%~dp0"
title Spotify Lyrics Overlay - diagnose
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" diagnose.py
) else (
    python diagnose.py
)
echo.
echo Report written to:
echo   %~dp0diagnose.txt
echo.
pause
