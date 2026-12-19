@echo off
rem Builds the add-on and publishes it as a GitHub release.
rem Every computer that has the add-on finds it by itself and offers to install it.
cd /d "%~dp0"
echo.
echo === weavesShortcuts: publish a new version ===
if not exist .git (echo Run 1-first-time-setup.bat first. & pause & exit /b 1)
call "%~dp00-check-tools.bat" || exit /b 1
echo.
echo What changed (from whats-new.txt; the users see this after updating):
echo -----
type whats-new.txt
echo -----
echo Press Enter to use it, or type one new line instead.
set NOTES=
set /p NOTES=What changed: 
echo.
for /f "tokens=2 delims== " %%v in ('findstr /b /c:"version" manifest.ini') do set CURVER=%%v
echo Version in the files: %CURVER%
echo Press Enter to let the script decide: it publishes %CURVER% if that was never published,
echo otherwise it raises the last number (for example 3.4.0 to 3.4.1).
echo   1 = raise the last number   2 = raise the middle number   3 = raise the first number
set KIND=
set /p KIND=Choose [Enter]: 
set BUMP=--bump auto
if "%KIND%"=="1" set BUMP=--bump patch
if "%KIND%"=="2" set BUMP=--bump minor
if "%KIND%"=="3" set BUMP=--bump major
if defined NOTES (
  %PYTHON% release.py %BUMP% --publish --notes "%NOTES%"
) else (
  %PYTHON% release.py %BUMP% --publish
)
if errorlevel 1 (echo. & echo Publishing failed, see the message above. & pause & exit /b 1)
echo.
echo Published. The download link is copied to the clipboard and shown in download-link.txt.
echo The office computers will see it within a few hours (or at once with: NVDA settings, Weaves shortcuts, Check for updates now).
pause
