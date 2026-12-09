#!/bin/bash

# Trigger Travel Logistics Agent - Manual Run

set -e

cd "$(dirname "$0")/.."

# Get internal service token
INTERNAL_TOKEN=$(grep "INTERNAL_SERVICE_TOKEN=" .env | cut -d= -f2)

if [ -z "$INTERNAL_TOKEN" ]; then
    echo "❌ INTERNAL_SERVICE_TOKEN not found in .env"
    exit 1
fi

echo "🚀 Triggering Travel Logistics Agent..."
echo ""

# Check if dry run is requested
DRY_RUN="false"
if [ "$1" == "--dry-run" ]; then
    DRY_RUN="true"
    echo "🧪 Running in DRY RUN mode (preview only)"
fi

# Trigger the agent
RESPONSE=$(curl -s -X POST \
    "http://localhost:8010/api/v1/agent-orchestrator/run?limit=25&dry_run=${DRY_RUN}" \
    -H "X-Internal-Service-Token: ${INTERNAL_TOKEN}")

# Check if response is valid
if [ -z "$RESPONSE" ]; then
    echo "❌ No response from agent. Is the service running?"
    echo "   Check status: docker-compose ps travel-logistics-agent"
    exit 1
fi

# Pretty print the response
echo "📊 Agent Response:"
echo ""
echo "$RESPONSE" | python3 -m json.tool 2>/dev/null || echo "$RESPONSE"
echo ""

# Parse key metrics
SUCCESS=$(echo "$RESPONSE" | python3 -c "import sys, json; print(json.load(sys.stdin).get('success', False))" 2>/dev/null || echo "false")

if [ "$SUCCESS" == "True" ]; then
    echo "✅ Agent run completed successfully!"
    
    CREATED=$(echo "$RESPONSE" | python3 -c "import sys, json; print(json.load(sys.stdin).get('created', 0))" 2>/dev/null || echo "0")
    EXECUTED=$(echo "$RESPONSE" | python3 -c "import sys, json; print(json.load(sys.stdin).get('executed', 0))" 2>/dev/null || echo "0")
    PENDING=$(echo "$RESPONSE" | python3 -c "import sys, json; print(json.load(sys.stdin).get('pending_payment_approval', 0))" 2>/dev/null || echo "0")
    
    echo ""
    echo "📈 Summary:"
    echo "   - Decisions Created: $CREATED"
    echo "   - Actions Executed: $EXECUTED"
    echo "   - Pending Approval: $PENDING"
else
    echo "⚠️  Agent run may have encountered issues"
fi

echo ""
echo "💡 To view decisions:"
echo "   curl http://localhost:8010/api/v1/agent-orchestrator/decisions?agent_role=travel_logistics_agent"
echo ""
