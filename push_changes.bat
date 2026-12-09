@echo off
echo ============================================
echo 🚀 Pushing PhonePe Booking Integration
echo ============================================
echo.

cd /d %~dp0

echo Checking Git status...
git status
echo.

echo ============================================
echo Files to be committed:
echo ============================================
git status --short
echo.

set /p confirm="Do you want to continue? (y/n): "
if /i not "%confirm%"=="y" (
    echo Cancelled.
    pause
    exit /b
)

echo.
echo Creating feature branch...
git checkout -b feature/phonepe-booking-integration 2>nul
if errorlevel 1 (
    echo Branch may already exist, switching to it...
    git checkout feature/phonepe-booking-integration
)

echo.
echo Adding all files...
git add .

echo.
echo Committing changes...
git commit -m "feat: Add PhonePe payment integration for real travel bookings

- Add PhonePe payment gateway integration
- Add bus booking system with seat blocking
- Add flight booking via Amadeus API
- Add booking executor for automated purchases
- Add REST API endpoints at /api/v1/travel/*
- Enhance travel agent to execute real bookings
- Add comprehensive test suite and docs (13 files, 100+ KB)

Features:
- Flight and bus booking
- PhonePe payment processing
- Automatic ticket generation
- Payment callbacks and refunds

The travel agent now books real tickets through PhonePe."

if errorlevel 1 (
    echo.
    echo ⚠️  Commit failed. Check errors above.
    pause
    exit /b
)

echo.
echo ============================================
echo Pushing to remote...
echo ============================================
git push origin feature/phonepe-booking-integration

if errorlevel 1 (
    echo.
    echo ⚠️  Push failed. You may need to set upstream:
    echo     git push --set-upstream origin feature/phonepe-booking-integration
    echo.
    pause
    exit /b
)

echo.
echo ============================================
echo ✅ Successfully Pushed!
echo ============================================
echo.
echo Next steps:
echo   1. Go to your repository on GitHub/GitLab
echo   2. Create a Pull Request from 'feature/phonepe-booking-integration'
echo   3. Review changes
echo   4. Merge to main branch
echo.
echo Or to merge locally:
echo   git checkout main
echo   git merge feature/phonepe-booking-integration
echo   git push origin main
echo.
pause
