#!/bin/bash
#
# Deploy LinkedIn Search Fix to Production
# Run this script on your production server
#

set -e

echo "=================================="
echo "LinkedIn Search Fix - Production Deploy"
echo "=================================="
echo ""

# Colors
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

# Check if running on production server
if [ ! -f "microservices/docker-compose.yml" ]; then
    echo -e "${RED}Error: Run this script from the project root directory${NC}"
    exit 1
fi

echo -e "${YELLOW}Step 1: Pulling latest changes...${NC}"
git pull origin main || {
    echo -e "${RED}Warning: Git pull failed. Continuing with local changes...${NC}"
}

echo ""
echo -e "${YELLOW}Step 2: Building intelligence service with LinkedIn support...${NC}"
docker build -f microservices/services/intelligence-service/Dockerfile.linkedin \
    -t trainersync-intelligence-linkedin:local \
    . || {
    echo -e "${RED}Error: Docker build failed${NC}"
    exit 1
}

echo ""
echo -e "${YELLOW}Step 3: Stopping current intelligence service...${NC}"
cd microservices
docker compose stop intelligence-service

echo ""
echo -e "${YELLOW}Step 4: Starting updated intelligence service...${NC}"
docker compose up -d --no-deps intelligence-service

echo ""
echo -e "${YELLOW}Step 5: Waiting for service to be ready...${NC}"
sleep 10

echo ""
echo -e "${YELLOW}Step 6: Verifying deployment...${NC}"

# Check service is running
if docker ps | grep -q "ts-intelligence-service.*healthy"; then
    echo -e "${GREEN}✓ Intelligence service is running and healthy${NC}"
else
    echo -e "${RED}✗ Intelligence service is not healthy${NC}"
    docker logs ts-intelligence-service --tail 50
    exit 1
fi

# Check LinkedIn session
COOKIE_COUNT=$(docker exec ts-intelligence-service python -c \
    "from app.clients.linkedin_session import load_session; \
     from app.clients.linkedin_browser import profile_path; \
     print(len(load_session(profile_path())))" 2>/dev/null || echo "0")

if [ "$COOKIE_COUNT" -gt 0 ]; then
    echo -e "${GREEN}✓ LinkedIn session active ($COOKIE_COUNT cookies)${NC}"
else
    echo -e "${YELLOW}⚠ LinkedIn session may need re-authentication${NC}"
fi

# Check curriculum
DOMAIN_COUNT=$(docker exec ts-intelligence-service python -c \
    "from app.clients.course_domains import it_course_domains; \
     print(len(it_course_domains()))" 2>/dev/null || echo "0")

if [ "$DOMAIN_COUNT" -gt 100 ]; then
    echo -e "${GREEN}✓ Curriculum loaded ($DOMAIN_COUNT domains)${NC}"
else
    echo -e "${RED}✗ Curriculum loading failed${NC}"
    exit 1
fi

echo ""
echo -e "${GREEN}=================================="
echo "Deployment Complete!"
echo "==================================${NC}"
echo ""
echo "Next steps:"
echo "1. Test at https://meetclahan.shop"
echo "2. Navigate to LinkedIn Search"
echo "3. Try searching for trainers"
echo ""
echo "Check logs: docker logs ts-intelligence-service --tail 100"
echo ""
