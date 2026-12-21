@echo off
setlocal
cd /d "%~dp0"
title Spotify Lyrics Overlay - start here
echo ==================================================
echo   Spotify Lyrics Overlay - start here
echo ==================================================
echo.

if not exist ".venv\Scripts\python.exe" (
    echo [1/4] Creating the Python environment...
    python -m venv .venv 2>nul
    if not exist ".venv\Scripts\python.exe" (
        echo       'python' not found, trying the Python launcher...
        py -3 -m venv .venv
    )
    if not exist ".venv\Scripts\python.exe" goto failed
) else (
    echo [1/4] Python environment found.
)
echo.

echo [2/4] Checking packages...
".venv\Scripts\python.exe" -c "import PySide6.QtWidgets, requests, winrt.windows.media.control" >nul 2>&1
if errorlevel 1 (
    echo       Installing requirements, this can take a minute...
    ".venv\Scripts\python.exe" -m pip install --upgrade pip
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt
    if errorlevel 1 goto failed
) else (
    echo       Packages OK.
)
echo.

echo [3/4] Self-test: a red box should appear for 6 seconds.
echo       (If you do not see a red box, tell me - that is the clue.)
echo --------------------------------------------------
".venv\Scripts\python.exe" selftest.py
echo --------------------------------------------------
echo.

echo [4/4] Starting the overlay with logging...
echo       Leave this window open. Quit the overlay with Ctrl+Shift+Q.
echo --------------------------------------------------
".venv\Scripts\python.exe" main.py --debug
echo --------------------------------------------------
echo Overlay exited with code %errorlevel%.
if exist error.log (
    echo.
    echo ---- error.log ----
    type error.log
)
echo.
echo Done. If the overlay never appeared, tell me what this window says.
pause
exit /b 0

:failed
echo.
echo Setup failed - copy this window's text and tell me.
pause
exit /b 1
