@echo off
setlocal EnableExtensions
set "ROOT=%~dp0"
if "%ROOT:~-1%"=="\" set "ROOT=%ROOT:~0,-1%"
if not exist "%ROOT%\bin\freecode.cmd" (
  echo FreeCode is not installed yet - running install.bat first...
  call "%ROOT%\install.bat"
)
if not exist "%ROOT%\bin\freecode.cmd" exit /b 1
title FreeCode
if "%~1"=="" (
  rem no folder dropped on this file: let the user pick or create a project
  cd /d "%USERPROFILE%"
  call "%ROOT%\bin\freecode.cmd" --pick-project
) else (
  cd /d "%~1"
  call "%ROOT%\bin\freecode.cmd"
)
if errorlevel 1 pause
