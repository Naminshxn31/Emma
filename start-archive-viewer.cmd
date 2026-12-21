@echo off
rem Double-click to look through the project computer's copy of the scan booth's guests (their scan pictures)
rem on THIS computer only: opens http://127.0.0.1:8006/ in the browser (scripts\archive_viewer.py, owner 9 Dec 2026:
rem "ทำเป็นลิ้งให้ดูหน่อย จะได้ดูง่ายๆ"). Close this window to stop it. Nothing leaves this computer.
chcp 65001 >nul
title Emma - Guest photos (this computer only)
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Cannot find .venv\Scripts\python.exe -- run this from the condo-voice folder.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" scripts\archive_viewer.py
pause
