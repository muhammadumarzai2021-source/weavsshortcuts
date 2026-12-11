@echo off
rem Puts the read-only GitHub token into update-token.txt (needed only if the repository is private).
cd /d "%~dp0"
echo.
echo === weavesShortcuts: token for updates ===
echo The office computers use this token only to READ the releases of your repository.
echo.
echo 1. A page opens. Sign in to GitHub if asked.
echo 2. Token name: weaves updates. Expiration: choose a long one (or No expiration).
echo 3. Repository access: "Only select repositories", then pick weavsshortcuts.
echo 4. Permissions, Repository permissions: Contents = Read-only.
echo 5. Press "Generate token" and copy it. It starts with github_pat_
start "" "https://github.com/settings/personal-access-tokens/new"
echo.
:ask
set TOKEN=
set /p TOKEN=Paste the token here and press Enter: 
if not defined TOKEN goto :ask
if /i not "%TOKEN:~0,11%"=="github_pat_" if /i not "%TOKEN:~0,4%"=="ghp_" (
  echo That is not a token. A token starts with github_pat_ . Copy it again from the GitHub page.
  goto :ask
)
>update-token.txt echo %TOKEN%
set TOKEN=
echo.
echo Saved. Now run 2-publish.bat so the new add-on carries it.
pause
