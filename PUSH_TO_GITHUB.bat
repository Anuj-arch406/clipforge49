@echo off
cd /d "%~dp0"
echo Pushing CLIPFORGE to https://github.com/Anuj-arch406/clipforge49 ...
if not exist ".git" git init
git add -A
git commit -m "fix rust build v2"
git branch -M main
git remote remove origin >nul 2>&1
git remote add origin https://github.com/Anuj-arch406/clipforge49.git
git push --set-upstream origin main --force
echo.
echo If you see "main -> main" above, the push worked.
echo Now open https://github.com/Anuj-arch406/clipforge49/actions and Run workflow.
pause
