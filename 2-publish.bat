@echo off
rem Builds the add-on, raises the version and publishes it as a GitHub release.
rem Every computer that has the add-on will find it by itself and offer to install it.
cd /d "%~dp0"
echo.
echo === weavesShortcuts: publish a new version ===
if not exist .git (echo Run 1-first-time-setup.bat first. & pause & exit /b 1)
call "%~dp00-check-tools.bat" || exit /b 1
set /p NOTES=What changed? (one line, shown to the users): 
echo.
echo Raise the version number so the other computers see an update:
echo   1 = patch (3.0.0 to 3.0.1)   2 = minor (3.0.0 to 3.1.0)   3 = major   4 = do not change
set /p KIND=Choose 1, 2, 3 or 4 [1]: 
if "%KIND%"=="" set KIND=1
set BUMP=
if "%KIND%"=="1" set BUMP=--bump patch
if "%KIND%"=="2" set BUMP=--bump minor
if "%KIND%"=="3" set BUMP=--bump major
%PYTHON% release.py %BUMP% --publish --notes "%NOTES%"
if errorlevel 1 (echo. & echo Publishing failed, see the message above. & pause & exit /b 1)
echo.
echo Published. The links are printed above.
echo The office computers will see it within a few hours (or at once with: NVDA settings, Weaves shortcuts, Check for updates now).
pause
