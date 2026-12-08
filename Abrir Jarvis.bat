@echo off
cd /d "%~dp0jarvis"
start "" pythonw app.py %*
