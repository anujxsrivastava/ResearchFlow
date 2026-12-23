@echo off
rem Starts the ResearchFlow CSV workspace. The first run sets everything up
rem (needs Python 3.11 or newer, and internet once); later runs start in seconds.
cd /d "%~dp0"
set "PYCMD="
py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>nul && set "PYCMD=py -3"
if not defined PYCMD python -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>nul && set "PYCMD=python"
if not defined PYCMD goto :nopython
".venv\Scripts\python.exe" -c "import sie" >nul 2>nul
if errorlevel 1 (
  echo First run: setting up. This takes a few minutes and needs internet once.
  if not exist ".venv\Scripts\python.exe" %PYCMD% -m venv .venv
  if not exist ".venv\Scripts\python.exe" goto :fail
  ".venv\Scripts\python.exe" -m pip install --quiet --force-reinstall --no-deps -e ".[modeling]" || goto :fail
  ".venv\Scripts\python.exe" -m pip install --quiet -e ".[modeling]" || goto :fail
  ".venv\Scripts\python.exe" -c "import sie" >nul 2>nul || goto :fail
)
".venv\Scripts\python.exe" -m sie.cli workspace serve
if errorlevel 1 goto :fail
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
echo Setup failed. If the message says "being used by another process", close every window running the workspace and VS Code terminals, then double-click this file again.
pause
exit /b 1
