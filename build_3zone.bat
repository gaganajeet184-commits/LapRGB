@echo off
setlocal
cd /d "%~dp0"

where py >nul 2>&1
if not errorlevel 1 (
    set "PY=py -3"
) else (
    set "PY=python"
)

echo ============================================================
echo  LapRGB 3-Zone - experimental build
echo ============================================================
echo Python: %PY%
echo.

%PY% -m PyInstaller --version >nul 2>&1
if errorlevel 1 (
    echo PyInstaller is not installed. Installing build requirements...
    %PY% -m pip install -r requirements-build.txt
    if errorlevel 1 goto :failed
)

%PY% -m PyInstaller LapRGB-3Zone.spec --noconfirm --clean
if errorlevel 1 goto :failed

if not exist "dist\LapRGB 3-Zone.exe" (
    echo.
    echo Build finished but "dist\LapRGB 3-Zone.exe" was not created.
    goto :failed
)

echo.
echo Build OK: "dist\LapRGB 3-Zone.exe"
for %%F in ("dist\LapRGB 3-Zone.exe") do echo Size: %%~zF bytes
echo.
echo 3-ZONE BUILD IS EXPERIMENTAL. Test it on supported hardware first.
pause
exit /b 0

:failed
echo.
echo BUILD FAILED. Read the messages above.
pause
exit /b 1
