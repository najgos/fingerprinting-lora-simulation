@echo off
rem Double-click to start the simulator.
rem The first start creates a virtual environment and installs the packages (a few minutes).
rem The environment lives in a short path under %LOCALAPPDATA%, because Qt has file paths too long
rem for Windows when the project sits in a deep folder (e.g. an unpacked GitHub ZIP in Downloads).
rem When requirements.txt changes (a new version of the simulator), the packages are installed again.
cd /d "%~dp0"
set "VENV=%LOCALAPPDATA%\lora-fingerprinting-sim\venv"

if exist "%VENV%\Scripts\python.exe" goto :check

:create
set "PY="
for %%v in (3 3.14 3.13 3.12 3.11) do if not defined PY py -%%v -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>nul && set "PY=py -%%v"
if not defined PY python -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>nul && set "PY=python"
if not defined PY goto :nopython
echo Creating the virtual environment in %VENV% ...
%PY% -m venv "%VENV%" || goto :failed

:check
"%VENV%\Scripts\python.exe" -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>nul || goto :oldvenv
fc /b requirements.txt "%VENV%\requirements.txt" >nul 2>nul && goto :start
echo Installing packages ...
"%VENV%\Scripts\python.exe" -m pip install --disable-pip-version-check -r requirements.txt || goto :failed
copy /y requirements.txt "%VENV%\requirements.txt" >nul

:start
start "" "%VENV%\Scripts\pythonw.exe" -m lorasim window
exit /b 0

:oldvenv
echo The environment in %VENV% uses Python older than 3.11; creating it again ...
rmdir /s /q "%VENV%" || goto :failed
goto :create

:nopython
echo Python 3.11 or newer was not found.
echo Install it from https://www.python.org and tick "Add python.exe to PATH", then run this file again.
pause
exit /b 1

:failed
echo Setting up failed, see the messages above.
pause
exit /b 1
