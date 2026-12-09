# Trigger Travel Logistics Agent - Manual Run (PowerShell)

param(
    [switch]$DryRun
)

Set-Location $PSScriptRoot\..

# Get internal service token
$envContent = Get-Content .env
$tokenLine = $envContent | Where-Object { $_ -match "^INTERNAL_SERVICE_TOKEN=" }

if (-not $tokenLine) {
    Write-Host "❌ INTERNAL_SERVICE_TOKEN not found in .env" -ForegroundColor Red
    exit 1
}

$INTERNAL_TOKEN = $tokenLine -replace "^INTERNAL_SERVICE_TOKEN=", ""

Write-Host "🚀 Triggering Travel Logistics Agent..." -ForegroundColor Cyan
Write-Host ""

$dryRunParam = if ($DryRun) { "true" } else { "false" }

if ($DryRun) {
    Write-Host "🧪 Running in DRY RUN mode (preview only)" -ForegroundColor Yellow
}

# Trigger the agent
try {
    $headers = @{
        "X-Internal-Service-Token" = $INTERNAL_TOKEN
    }
    
    $uri = "http://localhost:8010/api/v1/agent-orchestrator/run?limit=25&dry_run=$dryRunParam"
    
    $response = Invoke-RestMethod -Uri $uri -Method Post -Headers $headers -TimeoutSec 30
    
    Write-Host "📊 Agent Response:" -ForegroundColor Cyan
    Write-Host ""
    $response | ConvertTo-Json -Depth 10
    Write-Host ""
    
    if ($response.success) {
        Write-Host "✅ Agent run completed successfully!" -ForegroundColor Green
        
        Write-Host ""
        Write-Host "📈 Summary:" -ForegroundColor Cyan
        Write-Host "   - Decisions Created: $($response.created)"
        Write-Host "   - Actions Executed: $($response.executed)"
        Write-Host "   - Pending Approval: $($response.pending_payment_approval)"
    } else {
        Write-Host "⚠️  Agent run may have encountered issues" -ForegroundColor Yellow
    }
    
} catch {
    Write-Host "❌ No response from agent. Is the service running?" -ForegroundColor Red
    Write-Host "   Check status: docker-compose ps travel-logistics-agent" -ForegroundColor Yellow
    Write-Host ""
    Write-Host "Error details: $($_.Exception.Message)" -ForegroundColor Red
    exit 1
}

Write-Host ""
Write-Host "💡 To view decisions:" -ForegroundColor Cyan
Write-Host "   Invoke-RestMethod -Uri 'http://localhost:8010/api/v1/agent-orchestrator/decisions?agent_role=travel_logistics_agent' | ConvertTo-Json"
Write-Host ""
