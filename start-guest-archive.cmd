@echo off
rem Double-click to keep the project computer's copy of the scan booth's guests
rem (app\guest_archive.py, owner 29 Nov 2026: "ให้ส่งมาที่เครื่องนี้ด้วย จะได้เก็บไว้ด้วย").
rem Leave this window open while the booth is scanning: the booth queues and sends
rem again until this computer answers. Kept in data\faces\archive (one folder per guest).
rem Only guests who agreed to notice v3 are sent. The first start may ask Windows
rem Firewall to allow Python on private networks: allow it, or the booth cannot reach this.
chcp 65001 >nul
title Emma - Guest archive
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Cannot find .venv\Scripts\python.exe -- run this from the condo-voice folder.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" scripts\guest_archive.py check
echo.
".venv\Scripts\python.exe" scripts\guest_archive.py serve
pause
