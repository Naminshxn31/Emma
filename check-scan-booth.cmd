@echo off
rem Double-click to check the scan booth machine and its link to the robot,
rem without opening the camera (docs\emma-scan-booth-rehearsal.md step 4).
rem Every line [ ok ] = ready to rehearse.
chcp 65001 >nul
title Emma - Check scan booth
cd /d "%~dp0"

rem python\python.exe = the kit for another PC (scripts\pack_scan_booth.py); else the repo's venv.
set "PY=.venv\Scripts\python.exe"
if exist "python\python.exe" set "PY=python\python.exe"

if not exist "%PY%" (
  echo.
  echo Cannot find python\python.exe or .venv\Scripts\python.exe
  echo Run this from the condo-voice folder with the virtualenv set up,
  echo or from an unzipped emma-scan-booth kit, not from inside the zip.
  echo.
  pause
  exit /b 1
)

call "%PY%" scripts\booth_app.py --check
echo.
echo ------------------------------------------------------------------
echo  This only CHECKS. The booth itself is not running yet.
echo  To use it: double-click start-scan-booth.cmd and leave that window open.
echo  (owner's first try, 23 Nov: ran this one, and the check-in page showed no button)
echo ------------------------------------------------------------------
rem One line: after the key press cmd never reads on -- an update may have replaced this file meanwhile.
pause & exit /b 0
