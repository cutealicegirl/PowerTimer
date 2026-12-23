@echo off
setlocal
rem 构建顺序：build.cmd（dotnet 编译与 publish）→ build-installer.cmd（NSIS 打包）。
rem 版本同步第 6 处，必须与 App.xaml.cs 的 App.Version 一致。
set "PRODUCT_VER=3.0.0"
set "BASE=%~dp0.."
set "APP=%BASE%\src\PowerTimer.App\PowerTimer.App.csproj"
set "OUT=%BASE%\publish"
set "NSI=%BASE%\installer\PowerTimer.nsi"

echo [1/3] Building PowerTimer %PRODUCT_VER% (WPF / .NET 8)
dotnet build "%APP%" -c Release --nologo || exit /b 1

echo [2/3] Publishing framework-dependent binaries to %OUT%
dotnet publish "%APP%" -c Release -o "%OUT%" --nologo || exit /b 1

echo [3/3] Building NSIS installer
if not exist "%BASE%\installer\output" mkdir "%BASE%\installer\output"
makensis /V2 "%NSI%" || exit /b 1
dir /b "%BASE%\installer\output\PowerTimer-Setup-%PRODUCT_VER%.exe"
endlocal
