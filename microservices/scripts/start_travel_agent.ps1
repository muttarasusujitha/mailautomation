# Travel Logistics Agent - Quick Start Script (PowerShell)

Write-Host "==============================================" -ForegroundColor Cyan
Write-Host "🚀 Starting Travel Logistics Agent" -ForegroundColor Cyan
Write-Host "==============================================" -ForegroundColor Cyan
Write-Host ""

# Change to microservices directory
Set-Location $PSScriptRoot\..

# Check if docker-compose is available
if (-not (Get-Command docker-compose -ErrorAction SilentlyContinue)) {
    Write-Host "❌ docker-compose not found. Please install Docker Compose." -ForegroundColor Red
    exit 1
}

# Check if .env exists
if (-not (Test-Path .env)) {
    Write-Host "⚠️  .env file not found. Creating from .env.example..." -ForegroundColor Yellow
    Copy-Item .env.example .env
    Write-Host "✅ Created .env file. Please configure it before running." -ForegroundColor Green
    exit 1
}

# Start MongoDB and Redis (dependencies)
Write-Host "📦 Starting dependencies (MongoDB, Redis)..." -ForegroundColor Cyan
docker-compose up -d mongo redis

# Wait for MongoDB to be ready
Write-Host "⏳ Waiting for MongoDB to be ready..." -ForegroundColor Yellow
Start-Sleep -Seconds 5

# Start the travel logistics agent
Write-Host "🛫 Starting travel-logistics-agent..." -ForegroundColor Cyan
docker-compose up -d travel-logistics-agent

# Wait for agent to be ready
Write-Host "⏳ Waiting for agent to start..." -ForegroundColor Yellow
Start-Sleep -Seconds 3

# Check health
Write-Host ""
Write-Host "🔍 Checking agent health..." -ForegroundColor Cyan

try {
    $healthResponse = Invoke-RestMethod -Uri "http://localhost:8010/health" -Method Get -TimeoutSec 5
    
    Write-Host "✅ Agent is running!" -ForegroundColor Green
    Write-Host ""
    $healthResponse | ConvertTo-Json
    
} catch {
    Write-Host "❌ Agent is not responding. Checking logs..." -ForegroundColor Red
    docker-compose logs --tail=50 travel-logistics-agent
    exit 1
}

Write-Host ""
Write-Host "==============================================" -ForegroundColor Green
Write-Host "✅ Travel Logistics Agent Started Successfully" -ForegroundColor Green
Write-Host "==============================================" -ForegroundColor Green
Write-Host ""
Write-Host "📊 Service Info:" -ForegroundColor Cyan
Write-Host "   - Health Check: http://localhost:8010/health"
Write-Host "   - API Base URL: http://localhost:8010/api/v1/agent-orchestrator"
Write-Host ""
Write-Host "🛠️  Next Steps:" -ForegroundColor Yellow
Write-Host "   1. Run test suite:"
Write-Host "      python scripts/test_travel_agent.py"
Write-Host ""
Write-Host "   2. Trigger agent manually:"
Write-Host "      .\scripts\trigger_travel_agent.ps1"
Write-Host ""
Write-Host "   3. View logs:"
Write-Host "      docker-compose logs -f travel-logistics-agent"
Write-Host ""
Write-Host "   4. Check documentation:"
Write-Host "      Get-Content TRAVEL_AGENT_SETUP.md"
Write-Host ""
