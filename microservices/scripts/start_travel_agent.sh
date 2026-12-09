#!/bin/bash

# Travel Logistics Agent - Quick Start Script

set -e

echo "=============================================="
echo "🚀 Starting Travel Logistics Agent"
echo "=============================================="
echo ""

# Change to microservices directory
cd "$(dirname "$0")/.."

# Check if docker-compose is available
if ! command -v docker-compose &> /dev/null; then
    echo "❌ docker-compose not found. Please install Docker Compose."
    exit 1
fi

# Check if .env exists
if [ ! -f .env ]; then
    echo "⚠️  .env file not found. Creating from .env.example..."
    cp .env.example .env
    echo "✅ Created .env file. Please configure it before running."
    exit 1
fi

# Start MongoDB and Redis (dependencies)
echo "📦 Starting dependencies (MongoDB, Redis)..."
docker-compose up -d mongo redis

# Wait for MongoDB to be ready
echo "⏳ Waiting for MongoDB to be ready..."
sleep 5

# Start the travel logistics agent
echo "🛫 Starting travel-logistics-agent..."
docker-compose up -d travel-logistics-agent

# Wait for agent to be ready
echo "⏳ Waiting for agent to start..."
sleep 3

# Check health
echo ""
echo "🔍 Checking agent health..."
HEALTH_RESPONSE=$(curl -s http://localhost:8010/health || echo "")

if [ -z "$HEALTH_RESPONSE" ]; then
    echo "❌ Agent is not responding. Checking logs..."
    docker-compose logs --tail=50 travel-logistics-agent
    exit 1
fi

echo "✅ Agent is running!"
echo ""
echo "$HEALTH_RESPONSE" | python3 -m json.tool 2>/dev/null || echo "$HEALTH_RESPONSE"

echo ""
echo "=============================================="
echo "✅ Travel Logistics Agent Started Successfully"
echo "=============================================="
echo ""
echo "📊 Service Info:"
echo "   - Health Check: http://localhost:8010/health"
echo "   - API Base URL: http://localhost:8010/api/v1/agent-orchestrator"
echo ""
echo "🛠️  Next Steps:"
echo "   1. Run test suite:"
echo "      python scripts/test_travel_agent.py"
echo ""
echo "   2. Trigger agent manually:"
echo "      ./scripts/trigger_travel_agent.sh"
echo ""
echo "   3. View logs:"
echo "      docker-compose logs -f travel-logistics-agent"
echo ""
echo "   4. Check documentation:"
echo "      cat TRAVEL_AGENT_SETUP.md"
echo ""
