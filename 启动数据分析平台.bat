@echo off
setlocal
cd /d "%~dp0"

where powershell >nul 2>nul
if errorlevel 1 goto no_ps

powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0_launcher.ps1"
if errorlevel 1 goto failed
exit /b 0

:no_ps
echo.
echo [ERROR] Windows PowerShell not found.
echo This platform requires Windows PowerShell 5.1 or later.
echo.
pause
exit /b 1

:failed
echo.
echo Launcher reported an error. Details: _launcher.log in this folder.
echo.
pause
exit /b 1
