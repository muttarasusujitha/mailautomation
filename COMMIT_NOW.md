# Commit & Deploy - Using GitHub Desktop

You have **GitHub Desktop** installed! Follow these simple steps:

## Step 1: Open GitHub Desktop

1. Open **GitHub Desktop** application
2. It should automatically detect your repository: `mail`
3. If not, click `File` → `Add Local Repository` → Select `C:\Users\sujit\Desktop\mail`

## Step 2: Review Changes

You should see these modified files:

```
✓ microservices/services/intelligence-service/Dockerfile.linkedin
✓ microservices/services/intelligence-service/app/routes/linkedin_leads.py
✓ microservices/gateway/nginx.conf
✓ microservices/.env
✓ deploy-linkedin-fix.sh
✓ DEPLOY-NOW.ps1
✓ Documentation files (*.md)
```

## Step 3: Commit Changes

1. In GitHub Desktop, check the **Changes** tab
2. You'll see all modified files listed
3. At the bottom left:
   - **Summary:** `Fix: Enable LinkedIn search for trainers and clients`
   - **Description:** (optional, or copy this:)
     ```
     - Add local curriculum datasets to Docker image (157 files)
     - Fix API validation for LinkedIn search requests
     - Add all missing Python modules
     - Configure production HTTPS
     - LinkedIn session active with 24 cookies
     - 134 training domains available
     
     Fixes trainer profile search and client post search
     ```

4. Click **"Commit to main"** (or your branch name)

## Step 4: Push to GitHub

1. After committing, click **"Push origin"** button at the top
2. Wait for push to complete (should take a few seconds)
3. Done! ✅

## Step 5: Deploy to Production

Now you need to SSH to your production server:

### Option A: If you have SSH access

```powershell
# Using PowerShell or Windows Terminal
ssh your-username@your-production-server-ip

# Once connected:
cd /path/to/mail
git pull origin main
./deploy-linkedin-fix.sh
```

### Option B: If you use a cloud provider dashboard

1. Login to your cloud provider (AWS, Azure, GCP, etc.)
2. Find your server instance
3. Use web-based SSH terminal
4. Run the commands above

### Option C: If you have a deployment pipeline

1. The push to GitHub will trigger automatic deployment
2. Wait for the pipeline to complete
3. Check deployment status in your CI/CD dashboard

## Step 6: Verify Production

After deployment:

1. Open: **https://meetclahan.shop**
2. Login
3. Navigate to **LinkedIn Search**
4. Test searching for "Python"
5. Results should appear! ✅

## Alternative: Using VS Code

If you prefer VS Code:

1. Open folder: `C:\Users\sujit\Desktop\mail` in VS Code
2. Click **Source Control** icon (left sidebar)
3. You'll see all changes
4. Enter commit message: `Fix: Enable LinkedIn search`
5. Click **✓ Commit**
6. Click **...** (more) → **Push**
7. Done!

## What Gets Deployed:

✅ Intelligence service with 157 local datasets (13.57 MB)
✅ Fixed API validation (no more 422 errors)
✅ LinkedIn session ready (24 cookies)
✅ 134 training domains available
✅ Production HTTPS configuration
✅ Trainer profile search
✅ Client post search

## After Production Deployment:

**Test these:**
- [ ] https://meetclahan.shop loads
- [ ] Can login
- [ ] LinkedIn Search page works
- [ ] Trainer search returns results
- [ ] Client search returns results
- [ ] No errors in browser console

## Troubleshooting:

**Can't see changes in GitHub Desktop?**
- Make sure you're in the right repository
- Click "Fetch origin" to refresh

**Push failed?**
- Check your GitHub credentials
- Make sure you have push access to the repo

**Don't have SSH access to production?**
- Ask your DevOps team to deploy
- Or share these files with them:
  - `PRODUCTION_DEPLOYMENT_SUMMARY.md`
  - `deploy-linkedin-fix.sh`

---

## Quick Checklist:

- [ ] Open GitHub Desktop
- [ ] See 15+ modified files
- [ ] Commit with message: "Fix: Enable LinkedIn search"
- [ ] Push to origin
- [ ] SSH to production server
- [ ] Run: `git pull && ./deploy-linkedin-fix.sh`
- [ ] Test: https://meetclahan.shop

**That's it!** 🚀

---

**Need help?** The changes are ready - just commit and push!
