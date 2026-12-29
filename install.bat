@echo off
setlocal EnableExtensions
title FreeCode setup
cd /d "%~dp0"
set "ROOT=%~dp0"
if "%ROOT:~-1%"=="\" set "ROOT=%ROOT:~0,-1%"
set "QUIET="
if /i "%~1"=="/quiet" set "QUIET=1"

echo.
echo   ================================================
echo     FreeCode  -  free AI coding agent  -  install
echo   ================================================
echo.

rem ---------------------------------------------------------------- find Python 3.9+
set "PY="
where py >nul 2>nul
if not errorlevel 1 (
  py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)" >nul 2>nul
  if not errorlevel 1 set "PY=py -3"
)
if defined PY goto havepy

for /f "delims=" %%P in ('where python 2^>nul') do call :trypy "%%P"
if defined PY goto havepy

for %%D in ("%USERPROFILE%\anaconda3" "%USERPROFILE%\miniconda3" "%LOCALAPPDATA%\anaconda3" "%LOCALAPPDATA%\miniconda3" "%ProgramData%\anaconda3" "%ProgramData%\miniconda3" "%USERPROFILE%\Anaconda3" "C:\anaconda3" "C:\miniconda3" "%USERPROFILE%\scoop\apps\python\current") do (
  if exist "%%~D\python.exe" call :trypy "%%~D\python.exe"
)
if defined PY goto havepy
for /d %%D in ("%LOCALAPPDATA%\Programs\Python\Python3*") do (
  if exist "%%~D\python.exe" call :trypy "%%~D\python.exe"
)
if defined PY goto havepy

echo   Python 3.9+ was not found. Trying to install Python 3.12 with winget...
where winget >nul 2>nul
if errorlevel 1 goto nopython
winget install -e --id Python.Python.3.12 --scope user --accept-package-agreements --accept-source-agreements
for /d %%D in ("%LOCALAPPDATA%\Programs\Python\Python3*") do (
  if exist "%%~D\python.exe" call :trypy "%%~D\python.exe"
)
if not defined PY goto nopython

:havepy
echo   Using Python: %PY%
%PY% --version

rem ---------------------------------------------------------------- virtual environment + dependencies
set "VPY=%ROOT%\.venv\Scripts\python.exe"
if exist "%VPY%" goto havevenv
echo.
echo   Creating a private Python environment in .venv ...
%PY% -m venv "%ROOT%\.venv"
if exist "%VPY%" goto havevenv
echo   Could not create a virtual environment - installing into your Python instead.
set "VPY=%PY:"=%"
if "%PY%"=="py -3" for /f "delims=" %%E in ('py -3 -c "import sys; print(sys.executable)"') do set "VPY=%%E"
%PY% -m pip install --user -r "%ROOT%\requirements.txt" --disable-pip-version-check
if errorlevel 1 goto pipfail
goto deps_ok

:havevenv
echo.
echo   Installing dependencies (rich, prompt_toolkit) ...
"%VPY%" -m pip install --upgrade pip --quiet --disable-pip-version-check >nul 2>nul
"%VPY%" -m pip install -r "%ROOT%\requirements.txt" --quiet --disable-pip-version-check
if errorlevel 1 goto pipfail

:deps_ok
rem ---------------------------------------------------------------- launcher on PATH
if not exist "%ROOT%\bin" mkdir "%ROOT%\bin"
> "%ROOT%\bin\freecode.cmd" echo @echo off
>> "%ROOT%\bin\freecode.cmd" echo set PYTHONUTF8=1
>> "%ROOT%\bin\freecode.cmd" echo "%VPY%" "%ROOT%\run_freecode.py" %%*
echo   Created %ROOT%\bin\freecode.cmd

powershell -NoProfile -ExecutionPolicy Bypass -Command "$b = '%ROOT%\bin'; $p = [Environment]::GetEnvironmentVariable('Path','User'); if (-not $p) { $p = '' }; if (($p -split ';') -notcontains $b) { [Environment]::SetEnvironmentVariable('Path', ($p.TrimEnd(';') + ';' + $b).TrimStart(';'), 'User'); Write-Host '  Added FreeCode to your PATH (open a NEW terminal to use the freecode command).' } else { Write-Host '  FreeCode is already on your PATH.' }"
set "PATH=%ROOT%\bin;%PATH%"

rem ---------------------------------------------------------------- Desktop + Start menu shortcuts
powershell -NoProfile -ExecutionPolicy Bypass -Command "$w = New-Object -ComObject WScript.Shell; foreach ($dir in @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs'))) { $s = $w.CreateShortcut((Join-Path $dir 'FreeCode.lnk')); $s.TargetPath = '%ROOT%\FreeCode.bat'; $s.WorkingDirectory = '%USERPROFILE%'; $s.IconLocation = '%ROOT%\assets\freecode.ico'; $s.Description = 'FreeCode - free AI coding agent'; $s.Save() }; Write-Host '  Created FreeCode shortcuts on your Desktop and in the Start menu.'"

rem ---------------------------------------------------------------- optional right-click menu
echo.
if defined QUIET goto addmenu
choice /c YN /t 20 /d Y /m "  Add 'Open FreeCode here' to the folder right-click menu"
if errorlevel 2 goto skipmenu
:addmenu
powershell -NoProfile -ExecutionPolicy Bypass -File "%ROOT%\scripts\context-menu.ps1" -Launcher "%ROOT%\bin\freecode.cmd" -Icon "%ROOT%\assets\freecode.ico"
:skipmenu

rem ---------------------------------------------------------------- default projects folder
if not exist "%USERPROFILE%\FreeCodeProjects" mkdir "%USERPROFILE%\FreeCodeProjects"

rem ---------------------------------------------------------------- API keys
echo.
if not defined QUIET "%VPY%" "%ROOT%\run_freecode.py" setup

echo.
echo   ================================================
echo     Done!  How to start vibe coding:
echo.
echo      * Double-click the FreeCode icon on your Desktop (or FreeCode.bat)
echo      * or right-click any folder  -^>  "Open FreeCode here"
echo      * or open a NEW terminal in your project and type:  freecode
echo.
echo     Test your keys/models any time:  freecode doctor
echo   ================================================
echo.
if not defined QUIET pause
exit /b 0

rem ---------------------------------------------------------------- helpers
:trypy
if defined PY exit /b 0
echo %~1 | findstr /i "WindowsApps" >nul && exit /b 0
"%~1" -c "import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)" >nul 2>nul
if not errorlevel 1 set "PY="%~1""
exit /b 0

:nopython
echo.
echo   Python 3.9 or newer is required but was not found.
echo   Install it from https://www.python.org/downloads/  (tick "Add python.exe to PATH"),
echo   then run install.bat again.
echo.
if not defined QUIET pause
exit /b 1

:pipfail
echo.
echo   Installing dependencies failed. Check your internet connection and run install.bat again.
echo   (Manual install:  "%VPY%" -m pip install rich prompt_toolkit)
echo.
if not defined QUIET pause
exit /b 1
