@echo off
rem Builds the .nvda-addon file in this folder without publishing it.
cd /d "%~dp0"
call "%~dp00-check-tools.bat" || exit /b 1
%PYTHON% release.py
pause
