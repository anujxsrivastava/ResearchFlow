@echo off
rem Starts the ResearchFlow CSV workspace. The first run sets everything up
rem (needs Python 3.11 or newer, and internet once); later runs start in seconds.
cd /d "%~dp0"
set "PYCMD="
py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>nul && set "PYCMD=py -3"
if not defined PYCMD python -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>nul && set "PYCMD=python"
if not defined PYCMD goto :nopython
if not exist ".venv\Scripts\sie.exe" (
  echo First run: setting up. This takes a few minutes and needs internet once.
  %PYCMD% -m venv .venv || goto :fail
  ".venv\Scripts\python.exe" -m pip install --quiet -e ".[modeling]" || goto :fail
)
".venv\Scripts\sie.exe" workspace serve
echo.
echo The workspace has stopped. You can close this window.
pause
exit /b 0
:nopython
echo Python 3.11 or newer is needed. Get it from https://www.python.org/downloads/
echo In the installer tick "Add python.exe to PATH", then double-click this file again.
pause
exit /b 1
:fail
echo Setup failed. Read the message above, fix it, then double-click this file again.
pause
exit /b 1
