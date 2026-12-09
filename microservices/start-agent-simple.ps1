Write-Host "🚀 Starting Travel Logistics Agent..." -ForegroundColor Cyan
Write-Host ""

Set-Location $PSScriptRoot

# Start the agent
Write-Host "Starting service..." -ForegroundColor Yellow
& docker-compose up -d travel-logistics-agent

Write-Host ""
Write-Host "⏳ Waiting for agent to start..." -ForegroundColor Yellow
Start-Sleep -Seconds 10

Write-Host ""
Write-Host "🔍 Checking status..." -ForegroundColor Cyan
& docker-compose ps travel-logistics-agent

Write-Host ""
Write-Host "🏥 Checking health..." -ForegroundColor Cyan
try {
    $health = Invoke-RestMethod -Uri "http://localhost:8010/health" -TimeoutSec 5
    Write-Host "✅ Agent is running!" -ForegroundColor Green
    $health | ConvertTo-Json
} catch {
    Write-Host "⚠️  Agent may still be starting. Check logs:" -ForegroundColor Yellow
    Write-Host "   docker-compose logs travel-logistics-agent" -ForegroundColor Gray
}

Write-Host ""
Write-Host "Press any key to continue..."
$null = $Host.UI.RawUI.ReadKey("NoEcho,IncludeKeyDown")
