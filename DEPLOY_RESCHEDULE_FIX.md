# 🚀 Deploy Reschedule Fix - Ask Missing Person for Slots (CLIENT = Main Priority)

## ✅ What We're Deploying

### Priority Rules:
1. **Client didn't attend** → Ask CLIENT for slots
2. **Trainer didn't attend** → Ask TRAINER for slots
3. **Both / Unclear** → Ask CLIENT (main priority)

---

## 📋 Files to Update

### 1. ✅ `reschedule_slot_priority_logic.py` (NEW)
**Status**: Created and tested
- `determine_slot_provider()` - Logic to decide who provides slots
- `get_reschedule_email_recipients()` - Get email flow
- `build_slot_request_email()` - Email template
- `build_slot_confirmation_email()` - Confirmation template

**Tests**: ✅ All 5 test cases passing

### 2. 🔧 `no_show_notices.py` (UPDATE NEEDED)
**Add tracking**:
```python
# After detecting who's missing, save to database
missing_role = "client" if client_missing else "trainer" if trainer_missing else "both"

await db["email_logs"].update_one(
    {"email_id": email_id},
    {
        "$set": {
            "no_show_missing_role": missing_role,
            "reschedule_slot_provider": missing_role if missing_role != "both" else "client"
        }
    }
)
```

### 3. 🔧 `inbox.py` (UPDATE NEEDED)
**Update reschedule handler**:
```python
from app.agents.reschedule_slot_priority_logic import determine_slot_provider

async def handle_client_reschedule_request(db, email_doc):
    # Get who was missing
    missing_role = email_doc.get("no_show_missing_role")
    
    # Determine who should provide slots (CLIENT IS MAIN PRIORITY)
    slot_provider = determine_slot_provider(missing_role)
    
    if slot_provider == "client":
        # Ask CLIENT for slots
        await send_slot_request_to_client(db, email_doc)
    else:
        # Ask TRAINER for slots
        await send_slot_request_to_trainer(db, email_doc)
```

---

## 🎯 Deployment Steps

### Step 1: Copy Priority Logic Module
```bash
docker cp reschedule_slot_priority_logic.py ts-celery-worker:/app/app/agents/
docker cp reschedule_slot_priority_logic.py ts-email-service:/app/app/agents/
```

### Step 2: Update no_show_notices.py
Add `no_show_missing_role` tracking after detecting who's missing.

### Step 3: Update inbox.py Reschedule Handler
Replace current logic with new priority-based logic.

### Step 4: Restart Services
```bash
docker restart ts-celery-worker
docker restart ts-email-service
```

### Step 5: Verify
Test with mock no-show scenarios.

---

## 📊 Database Schema Updates

### `email_logs` Collection:
```javascript
{
  // Existing
  "no_show_check_completed": true,
  "no_show_check_result": "notice_sent",
  "no_show_notice_roles": ["client"],
  
  // NEW FIELDS
  "no_show_missing_role": "client",  // "client" | "trainer" | "both"
  "reschedule_slot_provider": "client",  // Who should give slots
  "reschedule_slots_requested_from": "client",
  "reschedule_slots_requested_at": ISODate(...),
  "reschedule_slots_received_at": ISODate(...),
  "reschedule_confirmed_by": "trainer",
  "reschedule_confirmed_at": ISODate(...)
}
```

### `shortlists` Collection:
```javascript
{
  "top_trainers": [{
    "no_show_missing_role": "client",
    "reschedule_slot_provider": "client",
    "reschedule_slots": ["Mon 10AM IST", "Tue 2PM IST", "Wed 11AM IST"],
    "reschedule_slot_provider_role": "client"
  }]
}
```

---

## ✅ Expected Results

### Test Case 1: Client Didn't Join
```
Input: no_show_missing_role = "client"
↓
Result: Ask CLIENT for slots first
↓
Client provides: ["Mon 10AM", "Tue 2PM", "Wed 11AM"]
↓
Send to TRAINER for confirmation
↓
Trainer confirms: "Tuesday 2PM"
↓
✅ Scheduled
```

### Test Case 2: Trainer Didn't Join
```
Input: no_show_missing_role = "trainer"
↓
Result: Ask TRAINER for slots first
↓
Trainer provides: ["Fri 3PM", "Sat 10AM", "Mon 4PM"]
↓
Send to CLIENT for selection
↓
Client selects: "Friday 3PM"
↓
✅ Scheduled
```

### Test Case 3: Both Didn't Join (CLIENT = Main Priority)
```
Input: no_show_missing_role = "both"
↓
Result: Ask CLIENT for slots (main priority)
↓
Client provides slots
↓
Send to TRAINER
↓
✅ Scheduled
```

---

## 🎉 Summary

**What changes**:
- ✅ Track who didn't attend
- ✅ Ask missing person for slots (CLIENT main priority)
- ✅ Send slots to other party for confirmation
- ✅ Professional email templates

**Benefits**:
- ✅ Person who missed provides their availability
- ✅ CLIENT always has priority when unclear
- ✅ Faster scheduling (better slot match)
- ✅ Clear responsibility
- ✅ Follows business best practice

**Time**: 30 mins to deploy + 15 mins to test = 45 mins total

Ready to deploy? Say "deploy it" and I'll start!
