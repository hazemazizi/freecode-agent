@echo off
setlocal EnableExtensions
cd /d "%~dp0"
set "ROOT=%~dp0"
if "%ROOT:~-1%"=="\" set "ROOT=%ROOT:~0,-1%"
echo.
echo   This removes FreeCode's PATH entry, shortcuts, right-click menu entry, notification
echo   registration and private Python environment.
echo   Your projects are not touched.
choice /c YN /m "  Continue"
if errorlevel 2 exit /b 0
powershell -NoProfile -ExecutionPolicy Bypass -Command "$b = '%ROOT%\bin'; $p = [Environment]::GetEnvironmentVariable('Path','User'); if ($p) { $n = (($p -split ';') | Where-Object { $_ -and $_ -ne $b }) -join ';'; [Environment]::SetEnvironmentVariable('Path', $n, 'User') }; Write-Host '  PATH entry removed.'"
powershell -NoProfile -ExecutionPolicy Bypass -File "%ROOT%\scripts\context-menu.ps1" -Launcher x -Remove
powershell -NoProfile -ExecutionPolicy Bypass -Command "foreach ($dir in @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs'))) { $f = Join-Path $dir 'FreeCode.lnk'; if (Test-Path $f) { Remove-Item $f -Force } }; Write-Host '  Shortcuts removed.'"
reg delete "HKCU\Software\Classes\AppUserModelId\FreeCode.Agent" /f >nul 2>&1
if exist "%ROOT%\.venv" rmdir /s /q "%ROOT%\.venv"
if exist "%ROOT%\bin" rmdir /s /q "%ROOT%\bin"
choice /c YN /m "  Also delete your saved API keys, settings and conversation history (%USERPROFILE%\.freecode)"
if errorlevel 2 goto done
if exist "%USERPROFILE%\.freecode" rmdir /s /q "%USERPROFILE%\.freecode"
:done
echo   FreeCode uninstalled. You can now delete this folder.
pause
