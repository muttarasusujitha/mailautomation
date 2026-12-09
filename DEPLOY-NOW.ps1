#!/usr/bin/env pwsh
#
# Deploy LinkedIn Search Fix - Windows PowerShell Version
# Run this script to deploy to production
#

$ErrorActionPreference = 'Stop'

Write-Host ""
Write-Host "========================================" -ForegroundColor Cyan
Write-Host "LinkedIn Search Fix - Deployment Script" -ForegroundColor Cyan
Write-Host "========================================" -ForegroundColor Cyan
Write-Host ""

# Colors
function Write-Success { param($msg) Write-Host "[OK] $msg" -ForegroundColor Green }
function Write-Error { param($msg) Write-Host "[ERROR] $msg" -ForegroundColor Red }
function Write-Info { param($msg) Write-Host ">> $msg" -ForegroundColor Yellow }
function Write-Step { param($msg) Write-Host "`n[$msg]" -ForegroundColor Cyan }

# Check if we're in the right directory
if (-not (Test-Path "microservices/docker-compose.yml")) {
    Write-Error "Run this script from the project root directory"
    exit 1
}

Write-Step "Step 1: Checking Current Status"
Write-Info "Checking Docker services..."

try {
    $services = docker ps --format "table {{.Names}}`t{{.Status}}" | Select-String "intelligence|gateway|auth"
    Write-Host $services
    Write-Success "Docker is running"
} catch {
    Write-Error "Docker is not running or not accessible"
    exit 1
}

Write-Step "Step 2: Building Updated Intelligence Service"
Write-Info "Building Docker image with LinkedIn support and local datasets..."

try {
    docker build -f microservices/services/intelligence-service/Dockerfile.linkedin `
        -t trainersync-intelligence-linkedin:local . 2>&1 | Out-Null
    
    if ($LASTEXITCODE -ne 0) {
        Write-Error "Docker build failed"
        docker build -f microservices/services/intelligence-service/Dockerfile.linkedin `
            -t trainersync-intelligence-linkedin:local .
        exit 1
    }
    Write-Success "Docker image built successfully"
} catch {
    Write-Error "Build failed: $_"
    exit 1
}

Write-Step "Step 3: Stopping Current Intelligence Service"
Write-Info "Stopping ts-intelligence-service..."

try {
    Push-Location microservices
    docker compose stop intelligence-service 2>&1 | Out-Null
    Write-Success "Service stopped"
} catch {
    Write-Error "Failed to stop service: $_"
    Pop-Location
    exit 1
}

Write-Step "Step 4: Starting Updated Service"
Write-Info "Starting intelligence service with new image..."

try {
    docker compose up -d --no-deps intelligence-service 2>&1 | Out-Null
    Write-Success "Service started"
} catch {
    Write-Error "Failed to start service: $_"
    Pop-Location
    exit 1
} finally {
    Pop-Location
}

Write-Step "Step 5: Waiting for Service to Initialize"
Write-Info "Waiting 15 seconds for service to be ready..."
Start-Sleep -Seconds 15

Write-Step "Step 6: Verifying Deployment"

# Check if service is healthy
Write-Info "Checking service health..."
$healthCheck = docker ps --format "table {{.Names}}`t{{.Status}}" | Select-String "intelligence.*healthy"
if ($healthCheck) {
    Write-Success "Intelligence service is healthy"
} else {
    Write-Error "Intelligence service is not healthy"
    Write-Info "Checking logs..."
    docker logs ts-intelligence-service --tail 50
    exit 1
}

# Check LinkedIn session
Write-Info "Checking LinkedIn session..."
try {
    $cookieCount = docker exec ts-intelligence-service python -c @"
from app.clients.linkedin_session import load_session
from app.clients.linkedin_browser import profile_path
print(len(load_session(profile_path())))
"@ 2>$null
    
    if ([int]$cookieCount -gt 0) {
        Write-Success "LinkedIn session active ($cookieCount cookies)"
    } else {
        Write-Host "⚠ LinkedIn session may need re-authentication" -ForegroundColor Yellow
    }
} catch {
    Write-Host "⚠ Could not verify LinkedIn session" -ForegroundColor Yellow
}

# Check curriculum
Write-Info "Checking curriculum datasets..."
try {
    $domainCount = docker exec ts-intelligence-service python -c @"
from app.clients.course_domains import it_course_domains
print(len(it_course_domains()))
"@ 2>$null
    
    if ([int]$domainCount -gt 100) {
        Write-Success "Curriculum loaded ($domainCount domains)"
    } else {
        Write-Error "Curriculum loading failed"
        exit 1
    }
} catch {
    Write-Error "Failed to verify curriculum: $_"
    exit 1
}

# Check gateway
Write-Info "Checking gateway..."
$gatewayCheck = docker ps --format "table {{.Names}}`t{{.Status}}" | Select-String "gateway.*healthy"
if ($gatewayCheck) {
    Write-Success "Gateway is healthy"
} else {
    Write-Host "⚠ Gateway may need restart" -ForegroundColor Yellow
    Write-Info "Restarting gateway..."
    docker compose -f microservices/docker-compose.yml restart gateway 2>&1 | Out-Null
    Start-Sleep -Seconds 10
}

Write-Host ""
Write-Host "========================================" -ForegroundColor Green
Write-Host "         Deployment Complete!           " -ForegroundColor Green
Write-Host "========================================" -ForegroundColor Green
Write-Host ""

Write-Host "Next Steps:" -ForegroundColor Cyan
Write-Host "1. Test locally: http://localhost:5174" -ForegroundColor White
Write-Host "2. Navigate to LinkedIn Search" -ForegroundColor White
Write-Host "3. Try searching for trainers (e.g., 'Python')" -ForegroundColor White
Write-Host ""
Write-Host "For production deployment:" -ForegroundColor Cyan
Write-Host "- Commit changes to Git" -ForegroundColor White
Write-Host "- Push to your repository" -ForegroundColor White
Write-Host "- Deploy on production server" -ForegroundColor White
Write-Host ""
Write-Host "Check logs: docker logs ts-intelligence-service --tail 100" -ForegroundColor Gray
Write-Host ""

# Show final status
Write-Step "Service Status Summary"
docker ps --format "table {{.Names}}`t{{.Status}}" | Select-String "intelligence|gateway|auth|frontend"

Write-Host ""
Write-Success "Local deployment successful! LinkedIn Search is ready to use."
Write-Host ""
