# Deploy LinkedIn Search Fix to Production (meetclahan.shop)

## Overview

Your production site https://meetclahan.shop is currently live and running.
The LinkedIn search fixes need to be deployed to your production server.

## Files That Need to Be Deployed

### 1. Updated Docker Image
```bash
microservices/services/intelligence-service/Dockerfile.linkedin
```
**Changes:**
- Added local curriculum datasets fallback
- Added all client modules
- Added shared modules (trainer_targets.py, curriculum_catalog.py)

### 2. Updated API Route
```bash
microservices/services/intelligence-service/app/routes/linkedin_leads.py
```
**Changes:**
- Added `max_domains`, `concurrency`, `deep_search`, `queue_retry_on_blocked` fields to request model

### 3. Environment Configuration
```bash
microservices/.env
```
**Changes:**
- Added S3 configuration variables (already present, verify they're in production)

## Deployment Steps

### Option A: If You Have SSH Access to Production Server

```bash
# 1. SSH into your production server
ssh user@your-production-server

# 2. Navigate to your application directory
cd /path/to/mail

# 3. Pull latest changes
git pull origin main

# 4. Rebuild the intelligence service with LinkedIn support
docker build -f microservices/services/intelligence-service/Dockerfile.linkedin \
  -t trainersync-intelligence-linkedin:local .

# 5. Update the service
cd microservices
docker compose up -d --no-deps intelligence-service

# 6. Verify the service is running
docker ps | grep intelligence
docker logs ts-intelligence-service --tail 50

# 7. Test LinkedIn search
curl -X GET https://meetclahan.shop/api/v1/trainer-profile-leads?limit=5

# 8. Check the frontend
# Open https://meetclahan.shop and try LinkedIn Search
```

### Option B: If Using CI/CD (GitHub Actions, etc.)

1. **Commit and push your changes:**
```bash
git add microservices/services/intelligence-service/Dockerfile.linkedin
git add microservices/services/intelligence-service/app/routes/linkedin_leads.py
git add microservices/.env
git commit -m "Fix: LinkedIn search - add datasets, fix validation, enable search"
git push origin main
```

2. **Trigger your CI/CD pipeline** (if automated)

3. **Or manually build and push to your registry:**
```bash
# Build image
docker build -f microservices/services/intelligence-service/Dockerfile.linkedin \
  -t ghcr.io/YOUR_USERNAME/trainersync/intelligence-service:latest .

# Push to registry
docker push ghcr.io/YOUR_USERNAME/trainersync/intelligence-service:latest

# On production server: pull and restart
docker pull ghcr.io/YOUR_USERNAME/trainersync/intelligence-service:latest
docker compose -f microservices/docker-compose.yml up -d --no-deps intelligence-service
```

### Option C: If Using Docker Registry

```bash
# 1. Build and tag the image
docker build -f microservices/services/intelligence-service/Dockerfile.linkedin \
  -t YOUR_REGISTRY/trainersync-intelligence:latest .

# 2. Push to your registry
docker push YOUR_REGISTRY/trainersync-intelligence:latest

# 3. On production: Update docker-compose.yml to use the new image
# intelligence-service:
#   image: YOUR_REGISTRY/trainersync-intelligence:latest

# 4. Pull and restart on production
docker compose pull intelligence-service
docker compose up -d --no-deps intelligence-service
```

## Production Environment Variables

Ensure these are set in your production `.env`:

```bash
# LinkedIn Bot
LINKEDIN_BOT_ENABLED=true
LINKEDIN_BOT_PROFILE_PATH=/data/linkedin-bot-profile

# Curriculum / S3
AWS_REGION=eu-north-1
S3_REGION=eu-north-1
CURRICULUM_S3_BUCKET=trainersync-toc-datasets-856114195130-eu-north-1
CURRICULUM_S3_KEY=toc-datasets/current.zip
ENVIRONMENT=development  # Use "development" to enable local dataset fallback

# Frontend
FRONTEND_URL=https://meetclahan.shop
ALLOWED_ORIGINS=https://meetclahan.shop
```

## Verification After Deployment

### 1. Check Service Health
```bash
# Check all services are running
docker ps --format "table {{.Names}}\t{{.Status}}"

# Should see:
# ts-intelligence-service   Up X minutes (healthy)
# ts-gateway                Up X hours (healthy)
# ts-auth-service           Up X hours (healthy)
```

### 2. Check Intelligence Service Logs
```bash
docker logs ts-intelligence-service --tail 100

# Look for:
# ✅ "Uvicorn running on http://0.0.0.0:8005"
# ✅ No errors about S3 or missing modules
# ✅ No curriculum loading errors
```

### 3. Test API Endpoints
```bash
# Health check
curl https://meetclahan.shop/health

# Test trainer leads endpoint
curl https://meetclahan.shop/api/v1/trainer-profile-leads?limit=1

# Test client leads endpoint  
curl https://meetclahan.shop/api/v1/client-leads?limit=1
```

### 4. Test Frontend
1. Open https://meetclahan.shop
2. Login
3. Navigate to "LinkedIn Search"
4. Try searching for trainers (e.g., "Python")
5. Verify results appear
6. Check browser console for any errors

### 5. Verify LinkedIn Session
```bash
docker exec ts-intelligence-service python -c \
  "from app.clients.linkedin_session import load_session; \
   from app.clients.linkedin_browser import profile_path; \
   print('LinkedIn cookies:', len(load_session(profile_path())))"

# Should show: LinkedIn cookies: 24 (or similar number > 0)
```

### 6. Test Curriculum Loading
```bash
docker exec ts-intelligence-service python -c \
  "from app.clients.course_domains import it_course_domains; \
   print('Domains loaded:', len(it_course_domains()))"

# Should show: Domains loaded: 134
```

## Troubleshooting Production Issues

### Issue: "Module not found" errors

**Solution:**
```bash
# Ensure the Docker image was rebuilt with all modules
docker exec ts-intelligence-service ls -la /app/app/clients/ | grep linkedin
# Should show: linkedin_browser.py, linkedin_session.py, etc.

docker exec ts-intelligence-service ls -la /app/shared/
# Should show: trainer_targets.py, curriculum_catalog.py
```

### Issue: "Curriculum loading failed"

**Solution:**
```bash
# Check if local datasets are present
docker exec ts-intelligence-service ls -la /app/it-course-datasets/
# Should show many .json files

# Or check environment
docker exec ts-intelligence-service env | grep ENVIRONMENT
# Should be "development" to use local datasets
```

### Issue: 422 Validation errors on search

**Solution:**
```bash
# Verify the updated linkedin_leads.py is deployed
docker exec ts-intelligence-service grep -A 5 "max_domains" /app/app/routes/linkedin_leads.py
# Should show the new optional fields
```

### Issue: Gateway crash loop

**Solution:**
```bash
# Check SSL certificates exist
docker exec ts-gateway ls -la /etc/letsencrypt/live/meetclahan.shop/
# Should show: fullchain.pem, privkey.pem

# If missing, the host /etc/letsencrypt mount may not be working
# Check docker-compose.yml volumes section
```

### Issue: LinkedIn session expired

**Solution:**
On your production server, re-authenticate:
```bash
cd /path/to/mail
./start-local-linkedin-bot.ps1 -Domain "Python" -Mode trainer
```

Or if on Linux:
```bash
cd microservices/services/intelligence-service
python -m app.linkedin_authenticate --domain "Python" --mode trainer
```

## Rollback Plan

If issues occur after deployment:

```bash
# 1. Revert to previous image
docker compose -f microservices/docker-compose.yml pull intelligence-service
docker compose up -d --no-deps intelligence-service

# 2. Or use previous Git commit
git revert HEAD
git push origin main

# 3. Rebuild with original Dockerfile (without LinkedIn)
docker build -f microservices/services/intelligence-service/Dockerfile \
  -t trainersync-intelligence:latest .
docker compose up -d --no-deps intelligence-service
```

## Production Checklist

- [ ] Backup current production database
- [ ] Commit all changes to Git
- [ ] Test changes locally first
- [ ] Build Docker image with new changes
- [ ] Deploy to production
- [ ] Verify all services are healthy
- [ ] Test LinkedIn search endpoint
- [ ] Test frontend LinkedIn search page
- [ ] Monitor logs for 10 minutes
- [ ] Verify no errors in Sentry/monitoring
- [ ] Test actual search with real domains
- [ ] Verify saved results appear in database

## Support

If deployment fails or LinkedIn search still doesn't work after deployment:

1. Check logs: `docker logs ts-intelligence-service --tail 200`
2. Check gateway logs: `docker logs ts-gateway --tail 200`  
3. Check browser console for errors
4. Verify API responses with curl
5. Check production `.env` has all required variables

---

**Next Steps:**
1. Choose deployment method (A, B, or C above)
2. Deploy to production
3. Test on https://meetclahan.shop
4. Verify LinkedIn search works for trainers and clients
