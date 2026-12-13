@echo off
rem Launch the YiRiYiMianXiang workbench (web UI + API). Close this window to stop it.
cd /d "%~dp0"
title YiRiYiMianXiang
set PYTHONIOENCODING=utf-8
".venv\Scripts\python.exe" app.py %*
pause
