@echo off
setlocal
rem PowerTimer 构建入口：版本同步第 6 处，必须与 src/version.py 一致。
set "PRODUCT_VER=2.0.0"
set "BASE=%~dp0.."
set "PY=%BASE%\runtime\python.exe"

echo [1/3] Python compile check (%PRODUCT_VER%)
"%PY%" -m py_compile "%BASE%\app.py" "%BASE%\src\*.py" || exit /b 1

echo [2/3] Consistency verify
"%PY%" "%BASE%\scripts\verify.py" || exit /b 1

echo [3/3] Installer (if makensis is available)
where makensis >nul 2>nul
if errorlevel 1 (
  echo     makensis not found, skip NSIS packaging.
) else (
  call "%BASE%\scripts\build-installer.cmd" || exit /b 1
)
echo Build done: %PRODUCT_VER%
endlocal
