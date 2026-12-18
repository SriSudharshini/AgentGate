@echo off
setlocal
cd /d "%~dp0"
title AgentGate

rem Outside OneDrive, so it is not uploaded, and outside AppData, because Python from the
rem Microsoft Store silently redirects files written there.
set "VENV=%USERPROFILE%\.agentgate\venv"

set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY where python >nul 2>nul && set "PY=python"
if not defined PY (
  echo Python was not found. Install Python 3.10 or newer from https://www.python.org/downloads/
  echo and tick "Add python.exe to PATH" in the installer. Then run this file again.
  pause
  exit /b 1
)
%PY% -c "import sys; sys.exit(sys.version_info < (3, 10))"
if errorlevel 1 (
  echo AgentGate needs Python 3.10 or newer.
  pause
  exit /b 1
)

if not exist "%VENV%\Scripts\python.exe" (
  echo First run: creating the environment. This takes a few minutes.
  %PY% -m venv "%VENV%" || goto :failed
)
fc /b requirements.txt "%VENV%\installed.txt" >nul 2>nul
if errorlevel 1 (
  "%VENV%\Scripts\python.exe" -m pip install --disable-pip-version-check -r requirements.txt || goto :failed
  copy /y requirements.txt "%VENV%\installed.txt" >nul
)

if "%~1"=="" (
  "%VENV%\Scripts\python.exe" -m workspace serve --open
) else (
  "%VENV%\Scripts\python.exe" -m workspace %*
)
if errorlevel 1 pause
exit /b

:failed
echo.
echo Setup failed. Check your internet connection and the message above, then run this file again.
pause
exit /b 1
