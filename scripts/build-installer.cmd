@echo off
setlocal
set "BASE=%~dp0.."
set "NSI=%BASE%\installer\PowerTimer.nsi"
set "OUT=%BASE%\installer\output"
if not exist "%OUT%" mkdir "%OUT%"
echo Building NSIS installer from %NSI%
makensis /V2 "%NSI%" || exit /b 1
echo Installer output:
dir /b "%OUT%\*.exe"
endlocal
