@echo off
rem Called by the other scripts. Installs Git, the GitHub CLI and Python by itself when one is missing.
rem Leaves PYTHON set to the command that starts Python.

set "PATH=%PATH%;%ProgramFiles%\Git\cmd;%ProgramFiles%\GitHub CLI;%LocalAppData%\Programs\Git\cmd;%LocalAppData%\Programs\Python\Python312;%LocalAppData%\Programs\Python\Python312\Scripts;%LocalAppData%\Programs\Python\Python313;%LocalAppData%\Programs\Python\Python313\Scripts"

git --version >nul 2>nul
if errorlevel 1 (
  call :install Git.Git "Git" "https://git-scm.com/download/win" || exit /b 1
  set "PATH=%PATH%;%ProgramFiles%\Git\cmd"
  git --version >nul 2>nul || goto :again
)

gh --version >nul 2>nul
if errorlevel 1 (
  call :install GitHub.cli "The GitHub CLI" "https://cli.github.com" || exit /b 1
  set "PATH=%PATH%;%ProgramFiles%\GitHub CLI"
  gh --version >nul 2>nul || goto :again
)

set PYTHON=
python -c "import sys" >nul 2>nul && set PYTHON=python
if not defined PYTHON (
  py -3 -c "import sys" >nul 2>nul && set "PYTHON=py -3"
)
if not defined PYTHON (
  call :install Python.Python.3.12 "Python" "https://www.python.org/downloads/" || exit /b 1
  python -c "import sys" >nul 2>nul && set PYTHON=python
)
if not defined PYTHON (
  py -3 -c "import sys" >nul 2>nul && set "PYTHON=py -3"
)
if not defined PYTHON goto :again

rem Git needs a name for the commits it makes
for /f "delims=" %%a in ('git config --global user.email 2^>nul') do set HAVEMAIL=%%a
if not defined HAVEMAIL (
  git config --global user.email "%USERNAME%@users.noreply.github.com"
  git config --global user.name "%USERNAME%"
)
gh auth status >nul 2>nul
if errorlevel 1 call :login || exit /b 1
exit /b 0

:login
echo.
echo You are not logged in to GitHub yet.
echo   1 = log in with the browser (a short code is shown; it is also copied, paste it with Ctrl+V)
echo   2 = paste a token instead (use this if the browser does not work)
set CHOICE=1
set /p CHOICE=Choose 1 or 2 [1]: 
if "%CHOICE%"=="2" goto :tokenlogin
echo.
echo Opening the GitHub code page. If no browser window appears, open this address yourself:
echo     https://github.com/login/device
start "" "https://github.com/login/device"
gh auth login --hostname github.com --git-protocol https --web --clipboard --skip-ssh-key
gh auth status >nul 2>nul && exit /b 0
echo Login did not work. Run the script again and choose 2 to use a token.
pause
exit /b 1

:tokenlogin
echo.
echo Make a token: open https://github.com/settings/tokens/new?scopes=repo,workflow^&description=weavesShortcuts
echo Press the green Generate token button at the bottom and copy the token that is shown.
start "" "https://github.com/settings/tokens/new?scopes=repo,workflow&description=weavesShortcuts"
set GHTOKEN=
set /p GHTOKEN=Paste the token here and press Enter: 
if not defined GHTOKEN (echo No token given. & pause & exit /b 1)
echo %GHTOKEN%| gh auth login --hostname github.com --git-protocol https --with-token
set GHTOKEN=
gh auth status >nul 2>nul && exit /b 0
echo The token was not accepted.
pause
exit /b 1

:again
echo.
echo Everything needed was installed, but this window cannot see the new programs yet.
echo Close this window and double-click the script again. It will carry on from here.
pause
exit /b 1

:install
echo.
echo %~2 is missing. Installing it now. If Windows asks "Do you want to allow this app to make changes", answer Yes.
where winget >nul 2>nul
if errorlevel 1 (
  echo This computer cannot install it by itself ^(winget is missing^). Opening the download page.
  start "" "%~3"
  echo Install %~2 from that page, then run this script again.
  pause
  exit /b 1
)
winget install -e --id %1 --silent --accept-package-agreements --accept-source-agreements
exit /b 0
