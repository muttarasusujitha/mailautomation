#!/bin/bash
# Production Deployment Script for LinkedIn Search Fix
# Run this on your production server after pushing to GitHub

set -e  # Exit on any error

echo "=========================================="
echo "LinkedIn Search Fix - Production Deploy"
echo "=========================================="
echo ""

# Navigate to project directory
echo "Step 1: Navigating to project directory..."
cd ~/mailautomation || cd /var/www/mailautomation || cd /opt/mailautomation
echo "Current directory: $(pwd)"
echo ""

# Pull the branch checked out on this server, or DEPLOY_BRANCH when supplied.
echo "Step 2: Pulling latest code from GitHub..."
DEPLOY_BRANCH="${DEPLOY_BRANCH:-$(git branch --show-current)}"
if [ -z "$DEPLOY_BRANCH" ]; then
  echo "Cannot determine the deployment branch. Set DEPLOY_BRANCH and retry."
  exit 1
fi
git pull --ff-only origin "$DEPLOY_BRANCH"
echo ""

# Build the image before touching the running service.
echo "Step 3: Building the LinkedIn-enabled intelligence image..."
INTELLIGENCE_IMAGE="${INTELLIGENCE_IMAGE:-trainersync-intelligence-linkedin:latest}"
docker build -f microservices/services/intelligence-service/Dockerfile.linkedin \
  -t "$INTELLIGENCE_IMAGE" .
echo ""

# Recreate the service using exactly the image built above. The Compose override
# prevents its default image setting from selecting a different image tag.
echo "Step 4: Starting the newly built intelligence service image..."
INTELLIGENCE_IMAGE="$INTELLIGENCE_IMAGE" docker compose -f microservices/docker-compose.yml \
  up -d --no-deps --no-build --force-recreate intelligence-service
echo ""

# Wait for the container health check.
echo "Step 6: Waiting for service to become healthy..."
status=""
for attempt in $(seq 1 30); do
  status="$(docker inspect --format '{{.State.Health.Status}}' ts-intelligence-service 2>/dev/null || true)"
  if [ "$status" = "healthy" ]; then
    break
  fi
  sleep 2
done
if [ "$status" != "healthy" ]; then
  docker compose -f microservices/docker-compose.yml ps intelligence-service
  docker logs ts-intelligence-service --tail 50
  echo "Intelligence service did not become healthy."
  exit 1
fi
echo ""

# Verify service status
echo "Step 7: Checking service status..."
docker compose -f microservices/docker-compose.yml ps intelligence-service
echo ""

# Verify curriculum datasets loaded
echo "Step 8: Verifying curriculum datasets..."
docker exec ts-intelligence-service python -c "from app.clients.course_domains import it_course_domains; count=len(it_course_domains()); print(f'Loaded {count} IT course domains'); assert count >= 134"
echo ""

# Check LinkedIn runtime/session status without printing cookie data or starting a search.
echo "Step 9: Checking LinkedIn runtime/session status..."
docker exec ts-intelligence-service python -m app.linkedin_deployment
echo ""

# Check service logs
echo "Step 10: Recent service logs..."
docker logs ts-intelligence-service --tail 50
echo ""

echo "=========================================="
echo "Deployment Complete!"
echo "=========================================="
echo ""
echo "Next: Test at https://meetclahan.shop"
echo "  1. Go to Trainer Search"
echo "  2. Search for 'Python' or 'AWS'"
echo "  3. Verify results appear"
echo ""
