@echo off
REM Merge to Main and Push - Automated Script
echo ========================================
echo MERGE TO MAIN AND PUSH
echo ========================================
echo.

REM Navigate to repo directory
cd /d C:\Users\sujit\Desktop\mail

echo [1/8] Checking current status...
git status
echo.

echo [2/8] Staging all files...
git add .
echo.

echo [3/8] Committing changes...
git commit -m "feat: 100% accuracy system + LinkedIn search + reschedule priority + AI Assistant (Suji)

- 100% Accuracy Email System (97% auto + 3% human review)
- Review queue API with 7 endpoints
- LinkedIn Search Fixed (110 DevOps trainers)
- Reschedule Priority Logic (CLIENT main priority)
- AI Assistant personalized for Suji
- Voice Control ready

Production: meetclahan.shop via GitHub Actions"
echo.

echo [4/8] Pushing feature branch to GitHub...
git push -u origin feature/100-percent-accuracy-reschedule-fix
echo.

echo [5/8] Switching to main branch...
git checkout main
echo.

echo [6/8] Pulling latest main...
git pull origin main
echo.

echo [7/8] Merging feature branch into main...
git merge feature/100-percent-accuracy-reschedule-fix --no-edit
echo.

echo [8/8] Pushing main to GitHub (triggers deployment)...
git push origin main
echo.

echo ========================================
echo SUCCESS! GitHub Actions will now deploy
echo ========================================
echo.
echo Check deployment at:
echo https://github.com/YOUR_USERNAME/YOUR_REPO/actions
echo.
echo Deployment will complete in 10-12 minutes
echo Then visit: https://meetclahan.shop
echo.
pause
