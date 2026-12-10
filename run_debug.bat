@echo off
setlocal
cd /d "%~dp0"

where py >nul 2>&1
if not errorlevel 1 (
    set "PY=py -3"
) else (
    set "PY=python"
)

echo Starting LapRGB in debug mode (no UAC prompt).
echo Log file: %%LOCALAPPDATA%%\LapRGB\logs\app.log
echo Close the app window or press Ctrl+C here to stop.
echo.

%PY% main.py --debug --no-elevate
echo.
echo App exited.
pause
