@echo off
rem intelscraperstudio launcher for Windows. Double-click to start.
setlocal
cd /d "%~dp0"

where python >nul 2>nul
if errorlevel 1 (
  echo Python 3.11 or newer is required.
  echo Install it from https://www.python.org/downloads/ and tick "Add python.exe to PATH".
  pause
  exit /b 1
)
where ffmpeg >nul 2>nul
if errorlevel 1 (
  echo FFmpeg is required. Install it by running this in a terminal:
  echo     winget install Gyan.FFmpeg
  echo Then close and reopen this window.
  pause
  exit /b 1
)

python -c "import struct, sys; sys.exit(0 if struct.calcsize('P') == 8 and sys.version_info >= (3, 11) else 1)" >nul 2>nul
if errorlevel 1 (
  echo This app needs 64-bit Python 3.11 or newer. The Python on this PC is:
  python -c "import platform; print('   ', platform.python_version(), platform.architecture()[0])"
  echo Install the "Windows installer (64-bit)" from https://www.python.org/downloads/windows/
  pause
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  echo First run: setting things up. This takes a few minutes...
  python -m venv .venv
  if errorlevel 1 goto fail
)
rem Tells the app that this window starts it again when Restart is pressed.
set "ISS_LAUNCHER=1"
set "ISS_AGAIN="
:start
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q -r requirements.txt
if errorlevel 1 goto fail
rem Content search is optional: skip it quietly where its packages don't exist for this Python yet.
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q -r requirements-search.txt >nul 2>nul
if errorlevel 1 (
  echo Note: content search is not available for this Python version. Everything else works.
  echo       To get it, use Python 3.14 or earlier ^(see README, "Run it on Windows"^).
)
rem The offline voice for voiceovers is optional too: Windows' own voice is used without it.
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q -r requirements-voice.txt >nul 2>nul
rem So is listening for speech ^(A-roll and B-roll^).
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q -r requirements-speech.txt >nul 2>nul
rem And uploading stock exports by SFTP, which stays off until you switch it on.
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q -r requirements-upload.txt >nul 2>nul

set "PYTHONPATH=%~dp0engine"
".venv\Scripts\python.exe" -m iss serve %* %ISS_AGAIN%
rem Exit code 3 means Restart was pressed in the app.
if errorlevel 4 exit /b 0
if errorlevel 3 goto again
exit /b 0

:again
echo Restarting...
set "ISS_AGAIN=--no-browser"
goto start

:fail
echo Setup failed. See the messages above.
pause
exit /b 1
