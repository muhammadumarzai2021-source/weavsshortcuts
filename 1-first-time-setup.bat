@echo off
rem Run this ONCE. It connects this folder to a GitHub repository where the releases are kept.
cd /d "%~dp0"
echo.
echo === weavesShortcuts: first-time setup ===
call "%~dp00-check-tools.bat" || exit /b 1

echo.
echo Step 1 of 3: GitHub login
set GHUSER=
for /f "delims=" %%u in ('gh api user --jq .login 2^>nul') do set GHUSER=%%u
if defined GHUSER (
  echo You are already logged in to GitHub as %GHUSER%. Nothing to do here.
) else (
  echo Could not read the GitHub account. Run this script again.
  pause
  exit /b 1
)

echo.
echo Step 2 of 3: the repository
if exist .git (
  git remote get-url origin >nul 2>nul && (
    for /f "delims=" %%r in ('git remote get-url origin') do echo This folder is already connected to %%r
    echo Nothing more to set up. Run 2-publish.bat to publish.
    pause
    exit /b 0
  )
) else (
  git init -b main
)
set REPO=
set /p REPO=Type a name for the new repository, for example weaves-shortcuts, then press Enter: 
if not defined REPO (echo No name given. Run the script again. & pause & exit /b 1)
set VIS=
set /p VIS=Type private or public, then press Enter [private]: 
if not defined VIS set VIS=private
set "REPO=%REPO: =-%"
set "VIS=%VIS: =%"
if /i not "%VIS%"=="public" set VIS=private
echo Creating the %VIS% repository %REPO% ...
gh repo create "%REPO%" --%VIS% --source . --remote origin > setup-message.txt 2>&1
if errorlevel 1 (
  echo.
  echo The repository could not be created. GitHub said:
  type setup-message.txt
  echo.
  echo Your login details:
  gh auth status 2>&1
  echo.
  echo Common reasons: the name is already used on your account, or the login token has no permission to make repositories ^(it needs the "repo" permission^).
  echo If you logged in with a token, make a new one with 0-check-tools: run "gh auth logout", then run this script again and choose the token option.
  pause
  exit /b 1
)
type setup-message.txt
del setup-message.txt >nul 2>nul

echo Step 3 of 3: access for the office computers
if /i "%VIS%"=="private" goto :privatetoken
echo The repository is public, so no token is needed.
goto :finish

:privatetoken
echo The repository is private, so each office computer needs a read-only token to look for updates.
echo Make one: https://github.com/settings/personal-access-tokens/new
echo Choose "Only select repositories", pick %REPO%, and give the permission "Contents: Read-only".
start "" "https://github.com/settings/personal-access-tokens/new"
set TOKEN=
set /p TOKEN=Paste the token here and press Enter: 
if not defined TOKEN goto :finish
>update-token.txt echo %TOKEN%

:finish
echo.
echo Done. The repository is https://github.com/%GHUSER%/%REPO%
echo Now run 2-publish.bat to publish the add-on.
pause
