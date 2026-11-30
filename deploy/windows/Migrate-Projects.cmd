@echo off
setlocal DisableDelayedExpansion
if not exist "%~dp0.python311\python.exe" (
  echo Missing bundled Python. Run this file from a fully extracted AAS portable package.
  if "%~1"=="" pause
  exit /b 1
)
if "%~1"=="" goto pick
"%~dp0.python311\python.exe" -B "%~dp0scripts\migrate_diagnostic_projects.py" --source "%~1" --target "%~dp0."
exit /b %ERRORLEVEL%
:pick
"%~dp0.python311\python.exe" -B "%~dp0scripts\migrate_diagnostic_projects.py" --target "%~dp0."
set "RC=%ERRORLEVEL%"
pause
exit /b %RC%
