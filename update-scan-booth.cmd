@echo off
rem Double-click after downloading emma-scan-booth-update.zip (no need to unzip it):
rem replaces the booth's program only -- never .env, the guests in data\faces\booth,
rem the screen's sign-in in data\booth-screen, python\ or the face model.
rem Drop a zip on this file to use that one. "update-scan-booth.cmd undo" = the version before.
rem Every rule is in scripts\booth_update.py.
rem
rem The update replaces THIS file while it runs, and cmd.exe reads a batch file from disk line by line at a
rem saved position (review 28 Nov: after the update it ran half a line of the new file and skipped the check).
rem So everything from the updater on is ONE block: cmd reads a block whole before running it, and the block
rem ends in "exit /b" -- nothing after it is ever read from the new file.
chcp 65001 >nul
title Emma - Update scan booth
rem A path typed or dropped here is the caller's: made full before cd moves to the kit folder.
set "UPDATE_ARG=%~1"
if not "%~1"=="" if /i not "%~1"=="undo" set "UPDATE_ARG=%~f1"
cd /d "%~dp0"

if not exist "python\python.exe" (
  echo.
  echo This updates an unzipped emma-scan-booth kit only: no python\python.exe in this folder.
  echo.
  pause
  exit /b 1
)

(
  "python\python.exe" scripts\booth_update.py "%UPDATE_ARG%"
  if errorlevel 3 (
    echo.
    pause
    exit /b 0
  )
  if errorlevel 1 (
    echo.
    echo  Not updated.
    pause
    exit /b 1
  )
  echo.
  "python\python.exe" scripts\booth_app.py --check
  echo.
  echo ------------------------------------------------------------------
  echo  Done. Start the booth again: double-click start-scan-booth.cmd
  echo ------------------------------------------------------------------
  pause
  exit /b 0
)
