@echo off
cd /d "%~dp0"
echo [1/2] Creating Python environment...
set PY=
where py >nul 2>nul && set PY=py -3
if "%PY%"=="" where python >nul 2>nul && set PY=python
if "%PY%"=="" (
  echo Python was not found. Install Python 3.10 or later from https://www.python.org/downloads/
  echo and check "Add python.exe to PATH" in the installer. Then run this file again.
  pause
  exit /b 1
)
if exist venv rmdir /s /q venv
%PY% -m venv venv
if errorlevel 1 (
  echo Failed to create the virtual environment.
  pause
  exit /b 1
)
call venv\Scripts\activate.bat
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
if errorlevel 1 (
  echo Failed to install packages.
  pause
  exit /b 1
)
echo [2/2] Getting OCR engines from NDL ^(git is required^)...
where git >nul 2>nul
if errorlevel 1 (
  echo git was not found. Install Git for Windows from https://git-scm.com/download/win and run this file again.
  pause
  exit /b 1
)
if not exist engines\ndlocr-lite git clone https://github.com/ndl-lab/ndlocr-lite.git engines\ndlocr-lite
if not exist engines\ndlkotenocr-lite git clone https://github.com/ndl-lab/ndlkotenocr-lite.git engines\ndlkotenocr-lite
echo ^(Engine package lists are not used: their pinned versions can be unavailable. The packages are in requirements.txt.^)
echo.
echo Done. Start the app with run.bat
pause
