@echo off
chcp 65001 >nul
setlocal
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\install_pistoncup.ps1" %*
set "EXITCODE=%ERRORLEVEL%"
echo.
if not "%EXITCODE%"=="0" (
    echo [HATA / ERROR] Kurulum tamamlanamadi. Detaylar: "%~dp0install_log.txt"
    echo.
)
pause
exit /b %EXITCODE%
