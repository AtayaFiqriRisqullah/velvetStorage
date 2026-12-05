@echo off
setlocal enabledelayedexpansion
cd /d "%~dp0"

echo [1/3] Installing Velvet Storage build dependencies...
python -m pip install -r requirements.txt pyinstaller
if errorlevel 1 exit /b 1

echo [2/3] Building Velvet Storage Windows executable...
python -m PyInstaller --noconfirm --clean VelvetStorage.spec
if errorlevel 1 exit /b 1

echo [3/3] Creating release archive dist\Velvet-Storage-win64.zip...
if exist "dist\Velvet-Storage-win64.zip" del "dist\Velvet-Storage-win64.zip"
powershell -NoProfile -Command "Compress-Archive -Path 'dist\Velvet Storage' -DestinationPath 'dist\Velvet-Storage-win64.zip' -Force"
if errorlevel 1 exit /b 1

echo.
echo Done!
echo   Executable : dist\Velvet Storage\Velvet Storage.exe
echo   Release zip: dist\Velvet-Storage-win64.zip
endlocal
