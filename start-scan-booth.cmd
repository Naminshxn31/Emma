@echo off
rem Double-click to open the guests' face-scan booth (docs\emma-scan-booth-rehearsal.md).
rem The screen opens FULL SCREEN by itself (Chrome, else Edge, in its own profile
rem data\booth-screen): the check-in page when BOOTH_RETURN_URL is set (it opens the
rem booth in the same window when a guest presses "ให้ Emma จำหน้า"), else the booth.
rem Leave this window open. Staff leave full screen with Alt+F4 (keyboard or Parsec);
rem double-click this file again to bring the screen back. BOOTH_KIOSK=off = old way.
rem It checks this machine and the robot first; a line marked [ !! ] is what
rem to fix before guests scan (the scan still opens, saves wait for the robot).
rem
rem chcp 65001: the notice and the names are Thai.
chcp 65001 >nul
title Emma - Scan booth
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

echo Close Camera Hub and any browser tab using the camera first --
echo a camera can only be held by one program at a time.
echo.
call "%PY%" scripts\booth_app.py --check
echo.

rem scripts\booth_run.py runs the booth and, in a kit, updates it by itself while no guest is at it (8 Dec 2026):
rem it may replace THIS file while it runs. cmd.exe reads a batch file line by line at a saved position, so the rest
rem is ONE block -- read whole before it runs -- that ends in "exit /b": nothing after it is ever read from a new file.
(
  call "%PY%" scripts\booth_run.py
  echo.
  echo This window's booth program has ended - a booth running in another window keeps running.
  pause
  exit /b 0
)
