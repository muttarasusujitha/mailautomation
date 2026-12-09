# Git Commands to Deploy LinkedIn Search Fix

## Step 1: Commit Your Changes

```bash
# Check what files changed
git status

# Add the modified files
git add microservices/services/intelligence-service/Dockerfile.linkedin
git add microservices/services/intelligence-service/app/routes/linkedin_leads.py
git add microservices/gateway/nginx.conf
git add microservices/.env
git add deploy-linkedin-fix.sh

# Add documentation
git add PRODUCTION_DEPLOYMENT_SUMMARY.md
git add DEPLOY_TO_PRODUCTION.md
git add LINKEDIN_SEARCH_FIX_COMPLETE.md
git add QUICK_START.md
git add GIT_DEPLOY_COMMANDS.md

# Commit with descriptive message
git commit -m "Fix: LinkedIn Search - Enable trainer and client search

- Add local curriculum datasets fallback to Docker image
- Fix API validation for LinkedIn search requests
- Add all missing Python modules (lead_queries, trainer_targets, etc.)
- Restore production HTTPS configuration
- Add deployment scripts and documentation

Fixes #XX (if you have an issue number)
"

# Push to your repository
git push origin main
```

## Step 2: Deploy to Production Server

### Option A: SSH and Deploy

```bash
# SSH into your production server
ssh user@your-production-server-ip

# Navigate to project directory
cd /path/to/mail

# Pull latest changes
git pull origin main

# Run deployment script
chmod +x deploy-linkedin-fix.sh
./deploy-linkedin-fix.sh
```

### Option B: Manual Deploy on Production

```bash
# SSH into production
ssh user@your-production-server-ip

# Pull changes
cd /path/to/mail
git pull origin main

# Rebuild intelligence service
docker build -f microservices/services/intelligence-service/Dockerfile.linkedin \
  -t trainersync-intelligence-linkedin:local .

# Update the service
cd microservices
docker compose up -d --no-deps intelligence-service

# Verify deployment
docker ps | grep intelligence
docker logs ts-intelligence-service --tail 50
```

### Option C: Using GitHub Actions (If Configured)

If you have CI/CD set up:

```bash
# Just push - GitHub Actions will deploy automatically
git push origin main

# Then monitor your GitHub Actions
# Go to: https://github.com/YOUR_USERNAME/YOUR_REPO/actions
```

## Step 3: Verify Deployment

After pushing and deploying:

```bash
# Test production API
curl https://meetclahan.shop/health

# Check if LinkedIn search works
curl https://meetclahan.shop/api/v1/trainer-profile-leads?limit=1
```

Then open browser:
1. Go to https://meetclahan.shop
2. Login
3. Navigate to "LinkedIn Search"
4. Try searching for "Python"
5. Verify results appear

## Important Notes

### Before Pushing:

1. ✅ Test locally that all services start
2. ✅ Verify no syntax errors
3. ✅ Check Docker image builds successfully
4. ✅ Ensure .env has production URLs

### After Pushing:

1. ✅ Pull changes on production server
2. ✅ Rebuild Docker images
3. ✅ Restart affected services
4. ✅ Monitor logs for errors
5. ✅ Test on https://meetclahan.shop

### Git Best Practices:

```bash
# Create a feature branch (optional but recommended)
git checkout -b fix/linkedin-search
git add .
git commit -m "Fix: LinkedIn search functionality"
git push origin fix/linkedin-search

# Then create a Pull Request on GitHub
# Review changes, then merge to main

# Or merge locally:
git checkout main
git merge fix/linkedin-search
git push origin main
```

## If You Need to Revert

```bash
# If something goes wrong, revert the commit
git revert HEAD
git push origin main

# Then redeploy the reverted version on production
ssh user@production-server
cd /path/to/mail
git pull origin main
docker compose up -d --no-deps intelligence-service
```

## Production Server Access

If you don't have SSH access to your production server, you might be:

1. **Using a cloud provider dashboard** (AWS, Azure, GCP)
   - Deploy through web console
   - Upload files manually
   - Use cloud build services

2. **Using a deployment platform** (Heroku, Railway, Vercel)
   - Just git push - they deploy automatically

3. **Using Docker Hub/Container Registry**
   - Build and push image to registry
   - Pull and restart on production

Let me know which deployment method you use, and I can provide specific instructions!

## Quick Reference

```bash
# Full workflow
git add .
git commit -m "Fix: LinkedIn search"
git push origin main

# Then on production:
ssh production
cd /path/to/mail
git pull
./deploy-linkedin-fix.sh
```

That's it! 🚀
