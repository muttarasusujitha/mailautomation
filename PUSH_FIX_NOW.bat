@echo off
echo ========================================
echo   FIX GitHub Actions Pipeline
echo ========================================
echo.
echo This will push the workflow fix to GitHub
echo.
pause

cd /d "%~dp0"

echo.
echo Pushing to GitHub...
git push origin main

if %errorlevel% equ 0 (
    echo.
    echo ========================================
    echo   SUCCESS! Fix pushed to GitHub
    echo ========================================
    echo.
    echo GitHub Actions will deploy in ~12 minutes
    echo.
    echo Watch progress:
    echo https://github.com/muttarasusujitha/mailautomation/actions
    echo.
) else (
    echo.
    echo ========================================
    echo   Push failed!
    echo ========================================
    echo.
    echo Use VSCode instead:
    echo 1. Open VSCode
    echo 2. Press Ctrl+Shift+G
    echo 3. Click "Sync Changes"
    echo.
)

pause
