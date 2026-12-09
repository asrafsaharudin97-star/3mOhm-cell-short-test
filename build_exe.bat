@echo off
REM =====================================================================
REM Build standalone Windows executable (without console window)
REM Output: dist\CellShortAutomation.exe
REM =====================================================================
setlocal

echo Checking PyInstaller...
python -m PyInstaller --version >nul 2>&1
if errorlevel 1 (
    echo PyInstaller not found. Installing PyInstaller...
    python -m pip install --upgrade pyinstaller
    if errorlevel 1 (
        echo ERROR: Failed to install PyInstaller.
        pause
        exit /b 1
    )
)

echo Building CellShortAutomation.exe (no console)...
python -m PyInstaller ^
    --noconfirm ^
    --clean ^
    --onefile ^
    --windowed ^
    --noconsole ^
    --name "CellShortAutomation" ^
    --hidden-import "matplotlib.backends.backend_tkagg" ^
    --hidden-import "openpyxl" ^
    --hidden-import "pyvisa" ^
    --collect-submodules "drivers" ^
    --collect-submodules "ui" ^
    main_gui.py

if errorlevel 1 (
    echo.
    echo BUILD FAILED. Please review the error messages above.
    pause
    exit /b 1
)

echo.
echo =====================================================================
echo BUILD SUCCESSFUL!
echo Executable created at: dist\CellShortAutomation.exe
echo =====================================================================
pause
