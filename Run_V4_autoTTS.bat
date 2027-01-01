@echo off
setlocal
rem Change this path to the installed TuneLab Q executable.
set "TUNELAB_EXE=C:\Users\YOUR_NAME\Desktop\TuneLab Q 1.4.0\TuneLab Q.exe"
set "V4_AUTOTTS_HOME=C:\V4_autoTTS"
where python >nul 2>nul
if errorlevel 1 (
  echo Python was not found. Install Python 3.10 or newer and enable Add Python to PATH.
  pause
  exit /b 1
)
if not exist "%TUNELAB_EXE%" (
  echo Edit TUNELAB_EXE in this BAT file to point to TuneLab Q.exe.
  pause
  exit /b 1
)
python "%~dp0v4_autotts.py"
if errorlevel 1 pause
endlocal
