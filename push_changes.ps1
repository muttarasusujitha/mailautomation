# PhonePe Booking Integration - Git Push Script

Write-Host "============================================" -ForegroundColor Cyan
Write-Host "🚀 Pushing PhonePe Booking Integration" -ForegroundColor Cyan
Write-Host "============================================" -ForegroundColor Cyan
Write-Host ""

Set-Location $PSScriptRoot

Write-Host "Checking Git status..." -ForegroundColor Yellow
git status
Write-Host ""

Write-Host "============================================" -ForegroundColor Cyan
Write-Host "Files to be committed:" -ForegroundColor Cyan
Write-Host "============================================" -ForegroundColor Cyan
git status --short
Write-Host ""

$confirm = Read-Host "Do you want to continue? (y/n)"
if ($confirm -ne 'y') {
    Write-Host "Cancelled." -ForegroundColor Yellow
    exit
}

Write-Host ""
Write-Host "Creating feature branch..." -ForegroundColor Yellow
$branchExists = git branch --list feature/phonepe-booking-integration
if ($branchExists) {
    Write-Host "Branch exists, switching to it..." -ForegroundColor Yellow
    git checkout feature/phonepe-booking-integration
} else {
    git checkout -b feature/phonepe-booking-integration
}

Write-Host ""
Write-Host "Adding all files..." -ForegroundColor Yellow
git add .

Write-Host ""
Write-Host "Committing changes..." -ForegroundColor Yellow
$commitMessage = @"
feat: Add PhonePe payment integration for real travel bookings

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

The travel agent now books real tickets through PhonePe.
"@

git commit -m $commitMessage

if ($LASTEXITCODE -ne 0) {
    Write-Host ""
    Write-Host "⚠️  Commit failed. Check errors above." -ForegroundColor Red
    pause
    exit
}

Write-Host ""
Write-Host "============================================" -ForegroundColor Cyan
Write-Host "Pushing to remote..." -ForegroundColor Cyan
Write-Host "============================================" -ForegroundColor Cyan
git push origin feature/phonepe-booking-integration

if ($LASTEXITCODE -ne 0) {
    Write-Host ""
    Write-Host "⚠️  Push failed. Trying with --set-upstream..." -ForegroundColor Yellow
    git push --set-upstream origin feature/phonepe-booking-integration
}

if ($LASTEXITCODE -eq 0) {
    Write-Host ""
    Write-Host "============================================" -ForegroundColor Green
    Write-Host "✅ Successfully Pushed!" -ForegroundColor Green
    Write-Host "============================================" -ForegroundColor Green
    Write-Host ""
    Write-Host "Next steps:" -ForegroundColor Cyan
    Write-Host "  1. Go to your repository on GitHub/GitLab"
    Write-Host "  2. Create a Pull Request from 'feature/phonepe-booking-integration'"
    Write-Host "  3. Review changes"
    Write-Host "  4. Merge to main branch"
    Write-Host ""
    Write-Host "Or to merge locally:" -ForegroundColor Yellow
    Write-Host "  git checkout main"
    Write-Host "  git merge feature/phonepe-booking-integration"
    Write-Host "  git push origin main"
    Write-Host ""
} else {
    Write-Host ""
    Write-Host "❌ Push failed. Check your git configuration and remote access." -ForegroundColor Red
    Write-Host ""
}

Write-Host "Press any key to continue..."
$null = $Host.UI.RawUI.ReadKey("NoEcho,IncludeKeyDown")
