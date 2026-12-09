# Client Leads Auto Storage & UI Fetch

## ✅ YES - Automatically Stored and Fetched

### When You Search for Clients Seeking Trainers:

#### 1. **Search API Call**
```
POST /api/v1/linkedin-leads/search
{
  "mode": "client",
  "domain": "Python",
  "location": "Bangalore",
  "save": true
}
```

#### 2. **Automatic Storage** ✅
- **Database:** MongoDB collection `client_leads`
- **Saves:** Every client requirement post found
- **Fields Stored:**
  - `lead_id` (e.g., "CL-ABC123")
  - `company_name`
  - `contact_name`
  - `email` (if found in post)
  - `phone` (if found in post)
  - `domain` (Python, AWS, etc.)
  - `source_url` (LinkedIn post URL)
  - `post_text` (full post content)
  - `status` (new, contacted, etc.)
  - `created_at` (timestamp)
  - `matched_domains` (technologies mentioned)

#### 3. **UI Fetch API** ✅
```
GET /api/v1/client-leads?page=1&page_size=20
```

**Returns:**
```json
{
  "success": true,
  "total": 150,
  "page": 1,
  "page_size": 20,
  "pages": 8,
  "leads": [
    {
      "lead_id": "CL-ABC123",
      "company_name": "Tech Corp",
      "contact_name": "John Doe",
      "email": "john@techcorp.com",
      "phone": "+919876543210",
      "domain": "Python",
      "source_url": "https://linkedin.com/posts/...",
      "post_text": "Looking for Python trainer...",
      "status": "new",
      "created_at": "2024-12-08T10:30:00Z"
    },
    // ... 19 more leads
  ]
}
```

---

## 📊 Available Filters for UI

### **Filter by Status**
```
GET /api/v1/client-leads?status=new
GET /api/v1/client-leads?status=contacted
GET /api/v1/client-leads?status=responded
```

### **Filter by Domain (Technology)**
```
GET /api/v1/client-leads?domain=Python
GET /api/v1/client-leads?domain=AWS
GET /api/v1/client-leads?domain_exact=Python
```

### **Search by Keyword**
```
GET /api/v1/client-leads?q=corporate training
GET /api/v1/client-leads?q=Bangalore
```

### **Filter by Multiple Statuses**
```
GET /api/v1/client-leads?statuses=new,contacted
```

### **Pagination**
```
GET /api/v1/client-leads?page=2&page_size=50
```

### **Get Counts**
```
GET /api/v1/client-leads?include_counts=true
```
Returns:
```json
{
  "counts": {
    "by_status": {
      "new": 45,
      "contacted": 30,
      "responded": 15
    },
    "by_domain": {
      "Python": 20,
      "AWS": 15,
      "DevOps": 10
    }
  }
}
```

---

## 🔄 Complete Flow

### **Step 1: User Searches in UI**
```
UI: User enters "Python trainer needed in Bangalore"
    Clicks "Search Clients"
```

### **Step 2: API Call to Intelligence Service**
```
Frontend → POST /api/v1/linkedin-leads/search
{
  "mode": "client",
  "domain": "Python",
  "location": "Bangalore",
  "max_results": 20,
  "save": true
}
```

### **Step 3: Search & Auto-Save** ✅
```
1. Playwright opens browser
2. Searches LinkedIn for client posts
3. Finds: "Need Python trainer for corporate training"
4. Extracts: email, phone, company name
5. Validates: Is this a genuine client requirement?
6. Saves to MongoDB: collection "client_leads"
```

### **Step 4: Return Results**
```
API Response:
{
  "success": true,
  "saved_count": 15,
  "found": 15,
  "results": [
    {
      "lead_id": "CL-ABC123",
      "company_name": "Tech Corp",
      "email": "trainer@techcorp.com",
      "domain": "Python",
      "source_url": "https://linkedin.com/posts/...",
      "status": "new"
    }
    // ... more leads
  ]
}
```

### **Step 5: UI Displays Results**
```
UI shows:
- Company name
- Contact info (email/phone)
- LinkedIn post link
- Technology (Python)
- Status (new)
- Action buttons (Email, Mark Contacted, Delete)
```

### **Step 6: Later - Fetch All Saved Leads**
```
UI: User clicks "View All Client Leads"

Frontend → GET /api/v1/client-leads?page=1&page_size=20

API Returns:
- All saved client leads from database
- Sorted by newest first
- Paginated results
```

---

## 🎯 Storage Details

### **MongoDB Collection: `client_leads`**

**Indexes:**
- `post_key` (unique - prevents duplicates)
- `created_at` (for sorting)
- `status` (for filtering)
- `domain` (for filtering)

**Document Structure:**
```javascript
{
  "_id": ObjectId("..."),
  "lead_id": "CL-ABC123",
  "post_key": "linkedin:activity:123456789",  // Unique identifier
  "company_name": "Tech Corp",
  "contact_name": "John Doe",
  "email": "john@techcorp.com",
  "phone": "+919876543210",
  "contact_email": "john@techcorp.com",
  "contact_phone": "+919876543210",
  "domain": "Python",
  "matched_domains": ["Python", "Django", "AWS"],
  "source": "linkedin",
  "source_url": "https://linkedin.com/posts/user-123_python-trainer",
  "linkedin_url": "https://linkedin.com/posts/user-123_python-trainer",
  "post_text": "Looking for experienced Python trainer for corporate training in Bangalore. Need someone with Django and AWS experience...",
  "notes": "Looking for experienced Python trainer...",
  "status": "new",
  "lead_type": "client_requirement_post",
  "verification_tier": "contact_in_post",
  "confidence": 0.88,
  "discovery_provider": "linkedin_account",
  "verification_status": "unverified_linkedin_account",
  "created_at": ISODate("2024-12-08T10:30:00Z"),
  "updated_at": ISODate("2024-12-08T10:30:00Z"),
  "discovered_at": ISODate("2024-12-08T10:30:00Z")
}
```

---

## 🔍 Duplicate Prevention ✅

### **Automatic Deduplication:**
```python
# Same LinkedIn post searched twice → Updates existing lead, doesn't create duplicate
post_key = "linkedin:activity:123456789"

First search:
- Creates new lead with post_key

Second search (same post):
- Finds existing lead by post_key
- Updates: matched_domains, updated_at
- Returns: "already_saved_updated"
- Skips creating duplicate
```

---

## 📈 Dashboard Integration

### **Dashboard Shows:**
```
GET /api/v1/dashboard

Returns:
{
  "linkedin_clients": {
    "total": 150,
    "today": 15,
    "this_week": 45,
    "recent": [
      {
        "lead_id": "CL-ABC123",
        "company_name": "Tech Corp",
        "domain": "Python",
        "created_at": "2024-12-08T10:30:00Z"
      }
      // ... more recent leads
    ]
  }
}
```

---

## ✅ Summary

| Feature | Status |
|---------|--------|
| **Auto-save to database** | ✅ Yes |
| **Deduplication** | ✅ Yes (by post_key) |
| **UI fetch API** | ✅ GET /api/v1/client-leads |
| **Pagination** | ✅ Yes |
| **Filtering** | ✅ By status, domain, keyword |
| **Sorting** | ✅ Newest first |
| **Search history** | ✅ Saved in lead_search_runs |
| **Dashboard stats** | ✅ Total, today, recent |

---

## 🚀 API Endpoints Available

### **Search & Save:**
```
POST /api/v1/linkedin-leads/search
```

### **Fetch All Leads:**
```
GET /api/v1/client-leads
GET /api/v1/client-leads?status=new
GET /api/v1/client-leads?domain=Python
GET /api/v1/client-leads?q=training
```

### **Get Single Lead:**
```
GET /api/v1/client-leads/{lead_id}
```

### **Update Lead:**
```
PATCH /api/v1/client-leads/{lead_id}
{
  "status": "contacted",
  "notes": "Sent email on 2024-12-08"
}
```

### **Delete Lead:**
```
DELETE /api/v1/client-leads/{lead_id}
```

### **Search History:**
```
GET /api/v1/linkedin-leads/search-runs
GET /api/v1/linkedin-leads/search-runs?kind=linkedin_search
```

---

## ✅ Answer: YES!

**Client leads are automatically:**
1. ✅ Stored in MongoDB (`client_leads` collection)
2. ✅ Deduplicated (no duplicates)
3. ✅ Fetchable via API (`GET /api/v1/client-leads`)
4. ✅ Filterable (status, domain, keyword)
5. ✅ Paginated (20 per page default)
6. ✅ Sortable (newest first)
7. ✅ Shown in dashboard

**Your UI can fetch and display all saved client leads anytime!**
