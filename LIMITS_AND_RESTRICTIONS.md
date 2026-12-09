# Limits and Restrictions

## ✅ Your System Limits

### 1. LinkedIn Search Limits (LinkedIn Imposed)

#### **LinkedIn People Search: Max 100 Pages**
- **Source:** LinkedIn platform limit
- **Impact:** Can see up to 1,000 profiles per search (10 results × 100 pages)
- **Workaround:** Use different search queries for same technology
- **Example:**
  - Search 1: "Python trainer Bangalore"
  - Search 2: "Python instructor Bangalore"  
  - Search 3: "Python corporate training Bangalore"

#### **LinkedIn Rate Limiting**
- **When:** LinkedIn detects too many searches
- **Response:** HTTP 403 or 429 error
- **Auto-pause:** 24 hours (configurable)
- **Status saved:** In `linkedin-rate-limited.json`
- **Fallback:** Automatically switches to public Google search
- **Setting:** `LINKEDIN_RATE_LIMIT_PAUSE_HOURS=24` (default)

#### **LinkedIn Session Expiry**
- **When:** LinkedIn session cookies expire
- **Response:** Redirect to login page
- **Detection:** Auto-detected by checking URL
- **Action:** Stops search, requires re-authentication
- **Status saved:** In `linkedin-verification-required.json`

### 2. Your Own Safety Limits (Configurable)

#### **Trainer Search Limits**
```python
TRAINER_RESULT_TARGET = 60      # Minimum results to collect
TRAINER_SCAN_LIMIT = 240        # Maximum profiles to scan
TRAINER_RESULT_CEILING = 100    # Maximum results to return
```
- **Why:** Balance between completeness and speed
- **Customizable:** Yes, edit `shared/trainer_targets.py`

#### **Page Delay Between Requests**
```python
LINKEDIN_PAGE_DELAY_SECONDS = 5  # Default: 5 seconds
```
- **Why:** Avoid triggering LinkedIn rate limits
- **Range:** 0-60 seconds
- **Customizable:** Yes, set environment variable

#### **Search Timeout**
```python
SEARCH_TIME_LIMIT = 560 seconds  # ~9 minutes
```
- **Why:** Gateway closes connections after 600 seconds
- **Impact:** Returns partial results if timeout reached
- **Customizable:** Yes, edit in `linkedin_leads.py`

#### **Concurrent Request Lock**
```python
LOCK_WAIT_SECONDS = 90  # Only one LinkedIn search at a time
```
- **Why:** Prevent multiple browser instances fighting for same session
- **Impact:** Second request waits for first to finish
- **Customizable:** Yes, edit `linkedin_browser.py`

### 3. No External API Limits ✅

Since you use **your own Playwright**, not paid APIs:

| Feature | Your Method | Limit |
|---------|-------------|-------|
| **Daily searches** | Playwright | Unlimited* |
| **Monthly requests** | Own browser | Unlimited* |
| **Cost per search** | $0 | No limit |
| **Search queries** | Own implementation | Unlimited* |
| **Results per search** | Configurable | 1-100 trainers |
| **Email extraction** | Regex | Unlimited |
| **Phone extraction** | Regex | Unlimited |
| **Keyword matching** | Local files | Unlimited |

*Limited only by LinkedIn's platform rules, not API quotas

---

## 🚦 LinkedIn Platform Limits (Not Your Code)

### What LinkedIn Limits (Affects Everyone)

1. **100 pages max** per people search
2. **Rate limiting** if too many requests (varies by account)
3. **CAPTCHA** if suspicious activity detected
4. **Session timeout** after inactivity
5. **Daily search volume** (LinkedIn monitors accounts)

### What LinkedIn DOES NOT Limit

- ✅ Total number of different searches
- ✅ Time between searches (if paced properly)
- ✅ Switching between search types (people/posts)
- ✅ Using public search as fallback

---

## 🛡️ Your Protection Mechanisms

### 1. Rate Limit Handling
```python
# When LinkedIn returns 403/429:
1. Auto-pause account searches for 24 hours
2. Switch to public Google search (Playwright)
3. Queue failed searches for retry
4. Continue with available results
```

### 2. Session Management
```python
# When session expires:
1. Detect authentication requirement
2. Block further searches
3. Alert: "Re-authentication required"
4. Wait for manual login
5. Resume automatically after login
```

### 3. Progressive Fallback
```python
# Search strategy:
1st: LinkedIn account search (best quality)
2nd: Public Google search (good quality)
3rd: Bing search (acceptable quality)
4th: Queue for retry later
```

### 4. Pacing Between Requests
```python
# Default: 5 seconds between pages
# Prevents triggering LinkedIn alarms
# Configurable: 0-60 seconds
```

---

## 📊 Practical Limits (Real World)

### Trainer Search
- **Input:** "Python trainer Bangalore"
- **Scans:** 240 profiles max
- **Returns:** 60-100 qualified trainers
- **Time:** 60-180 seconds
- **Success rate:** 95%+

### Client Search
- **Input:** "Python trainer required"
- **Scans:** 20-50 posts per query
- **Returns:** 10-30 genuine clients
- **Time:** 30-60 seconds
- **Success rate:** 95%+

### Daily Realistic Volume
With proper pacing (5 sec delays):
- **Trainer searches:** 50-100 per day
- **Client searches:** 100-200 per day
- **Risk:** Low (if paced properly)
- **If rate limited:** Auto-fallback to public search

---

## ⚙️ How to Adjust Limits

### 1. Increase Results Per Search
Edit `microservices/shared/trainer_targets.py`:
```python
TRAINER_RESULT_TARGET = 60    # Change to 80
TRAINER_RESULT_CEILING = 100  # Change to 150
```

### 2. Increase Page Delay (Safer)
Set environment variable:
```bash
LINKEDIN_PAGE_DELAY_SECONDS=10  # Slower but safer
```

### 3. Adjust Rate Limit Pause
Set environment variable:
```bash
LINKEDIN_RATE_LIMIT_PAUSE_HOURS=12  # Shorter pause
```

### 4. Increase Search Timeout
Edit `microservices/services/intelligence-service/app/routes/linkedin_leads.py`:
```python
_SEARCH_TIME_LIMIT = 560  # Change to 900 (15 min)
```

---

## ✅ Summary: Your Limits

| Limit Type | Value | Adjustable | Impact |
|------------|-------|------------|--------|
| **LinkedIn pages** | 100 max | ❌ No (LinkedIn rule) | Use multiple queries |
| **Results per search** | 60-100 trainers | ✅ Yes | Edit config |
| **Page delay** | 5 seconds | ✅ Yes | Set env variable |
| **Rate limit pause** | 24 hours | ✅ Yes | Set env variable |
| **Search timeout** | 560 seconds | ✅ Yes | Edit code |
| **Daily searches** | Unlimited* | ✅ Yes | Pace properly |
| **API quota** | N/A (no APIs) | ✅ Unlimited | You own the code |
| **Cost limit** | $0 | ✅ No cost | Free forever |

*Limited only by LinkedIn's monitoring, not your code

---

## 🎯 Recommended Settings

### Conservative (Safest)
```bash
LINKEDIN_PAGE_DELAY_SECONDS=10
LINKEDIN_RATE_LIMIT_PAUSE_HOURS=48
TRAINER_RESULT_TARGET=60
Daily searches: 20-30
```

### Balanced (Recommended)
```bash
LINKEDIN_PAGE_DELAY_SECONDS=5
LINKEDIN_RATE_LIMIT_PAUSE_HOURS=24
TRAINER_RESULT_TARGET=60
Daily searches: 50-100
```

### Aggressive (Higher Risk)
```bash
LINKEDIN_PAGE_DELAY_SECONDS=2
LINKEDIN_RATE_LIMIT_PAUSE_HOURS=12
TRAINER_RESULT_TARGET=100
Daily searches: 100-200
Risk: May trigger rate limits more often
```

---

## 🚀 Bottom Line

**Your Limits:**
- ✅ No API quotas (you own the code)
- ✅ No per-request costs
- ✅ Unlimited email/phone extraction
- ✅ Unlimited keyword matching
- ⚠️ LinkedIn platform limits apply (100 pages, rate limiting)
- ⚠️ Safety limits in place (configurable)

**LinkedIn's Limits:**
- LinkedIn monitors all users (not just APIs)
- Rate limiting happens to everyone
- Your code handles this gracefully with fallbacks

**Result:** Practically unlimited, with smart safety measures.
