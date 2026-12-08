# Production Verification Checklist

After deploying to production, verify each step:

## 1. Service Health Check

SSH to production server:
```bash
docker compose -f microservices/docker-compose.yml ps
```

**Expected:** All services show "Up" status, especially `ts-intelligence-service`

---

## 2. Curriculum Datasets Loaded

```bash
docker exec ts-intelligence-service python -c "from app.clients.course_domains import it_course_domains; print(len(it_course_domains()))"
```

**Expected:** `134` or more domains loaded

---

## 3. LinkedIn Runtime and Session Status

```bash
docker exec ts-intelligence-service python -m app.linkedin_deployment
```

**Expected:** Runtime reports ready. `saved_unverified` means a session cookie is stored but has not been verified against LinkedIn; it does not prove live search access. `sign_in_required`, `verification_required`, or `rate_limited` means account collection is unavailable until that state is addressed.

---

## 4. API Endpoint Health

```bash
curl -X POST https://meetclahan.shop/api/v1/linkedin/search/trainers \
  -H "Content-Type: application/json" \
  -d '{"keywords": ["Python"], "location": "United States", "max_results": 5}'
```

**Expected:** HTTP 200 with JSON response containing trainer profiles

---

## 5. Frontend Test (MOST IMPORTANT)

1. Open browser: https://meetclahan.shop
2. Navigate to **Trainer Search** page
3. Enter search keywords: `Python`
4. Click **Search**
5. **Expected:** List of Python trainers with profiles

6. Navigate to **Client Search** page
7. Enter search keywords: `AWS`
8. Click **Search**
9. **Expected:** List of LinkedIn posts from potential clients

---

## 6. Check Service Logs (If Issues)

```bash
# Intelligence service logs
docker logs ts-intelligence-service --tail 100

# Gateway logs
docker logs ts-gateway --tail 100

# API logs
docker logs ts-api --tail 100
```

---

## Common Issues & Fixes

### Issue: 500 Internal Server Error
**Check:** Intelligence service logs for errors
**Fix:** Restart service: `docker compose -f microservices/docker-compose.yml restart intelligence-service`

### Issue: 422 Validation Error
**Check:** API logs, verify linkedin_leads.py has optional fields
**Fix:** Rebuild and restart using the exact image tag Compose will run:
```bash
docker build -f microservices/services/intelligence-service/Dockerfile.linkedin -t trainersync-intelligence-linkedin:latest .
INTELLIGENCE_IMAGE=trainersync-intelligence-linkedin:latest docker compose -f microservices/docker-compose.yml up -d --no-deps --no-build --force-recreate intelligence-service
```

### Issue: No datasets loaded (0 domains)
**Check:** Dockerfile.linkedin has COPY command for datasets
**Fix:** Verify datasets exist: `ls microservices/services/trainer-service/app/datasets_compact/ | wc -l` should show 157 files

### Issue: LinkedIn session expired
**Check:** Cookie count is 0 or very low
**Fix:** Re-authenticate LinkedIn session (see LinkedIn setup docs)

---

## Success Criteria

✅ All Docker services running (green status)
✅ 134+ curriculum domains loaded
✅ 20+ LinkedIn cookies active
✅ API returns 200 for trainer search
✅ Frontend shows search results
✅ No errors in service logs

---

## Rollback Plan (If Deploy Fails)

```bash
# Stop new service
docker compose -f microservices/docker-compose.yml stop intelligence-service

# Revert Git changes
git reset --hard HEAD~1

# Rebuild old image
docker compose -f microservices/docker-compose.yml build intelligence-service

# Start old service
docker compose -f microservices/docker-compose.yml up -d intelligence-service
```

Then investigate logs and fix issues before re-deploying.
