# 📋 Reschedule Logic - Current Implementation & Your Question

## ❓ Your Question
**When someone doesn't attend (20+ mins after start):**
1. If **client** asks to reschedule → Do we ask **trainer** first for new slot?
2. If **trainer** didn't join → Do we ask trainer first for reschedule slot?
3. What is the proper flow?

---

## ✅ Current Implementation (What's Working Now)

### 1. **No-Show Detection** (20 mins after meeting start)
**File**: `celery-service/app/tasks/no_show_notices.py`

**What happens**:
```
Meeting starts at 10:00 AM
↓
10:20 AM (20 mins later)
↓
System checks Google Meet attendance via bot
↓
If someone didn't join:
  → Send "no-show notice" to BOTH parties
  → Ask missing person to join or reschedule
```

**Email sent to missing party**:
```
"The [technology] interview started 10 minutes ago and we could 
not confirm that you joined the Google Meet.

Meeting Time: [date/time]
Google Meet Link: [link]

Please join now if you are available. If you need to reschedule, 
reply with your preferred date and time zone."
```

**Email sent to other party**:
```
"The [technology] interview started 10 minutes ago, and we could 
not confirm that [client/trainer] joined the Google Meet."
```

### 2. **Reschedule Request Handling**
**File**: `email-service/app/routes/inbox.py`

**Current Flow**:

#### Scenario A: **Client requests reschedule**
```
Client replies: "Need to reschedule to next week"
↓
System detects: client_interview_reschedule_request
↓
System sends to TRAINER:
  Subject: "Revised Interview Slots - [Technology]"
  Body: 
    "The client has requested to reschedule the interview 
     for the [technology] requirement.
     
     Client message: [original message]
     
     Please share 3 available slots for the revised interview."
↓
Trainer replies with slots
↓
System sends slots to CLIENT
↓
Client selects slot
↓
New interview scheduled
```

**Mail Type**: `mail4_reschedule_request`

#### Scenario B: **Trainer responds with slots**
```
Trainer replies with 3 slots
↓
System extracts slots
↓
System sends to CLIENT:
  Subject: "Revised Interview Slots - [Technology]"
  Body: 
    "The trainer has shared three revised interview slots 
     for the [technology] requirement."
↓
Client selects
↓
Scheduled
```

---

## 🔍 Analysis: Current vs Your Question

### **Your Question**: "If client didn't join, do we ask trainer first for reschedule slot?"

**Current System**:
1. ❌ **NO** - System sends no-show notice to BOTH parties
2. ✅ Asks the **missing person** to join or reschedule
3. ⚠️ Waits for them to reply
4. ✅ **Then** asks the other party for slots

### **Flow Today**:
```
Client doesn't join (10:20 AM)
↓
System sends email to CLIENT:
  "You didn't join. Join now or reply if you need to reschedule."
↓
System sends email to TRAINER:
  "Client didn't join. We're following up with them."
↓
Client replies: "Sorry, need to reschedule"
↓
System sends to TRAINER:
  "Client wants to reschedule. Please share 3 slots."
↓
Trainer sends slots
↓
System sends slots to CLIENT
↓
Done
```

---

## 🤔 Is This The Logic You Want?

### Option 1: **Current Logic** (Reactive - Wait for Request)
```
No-show detected
↓
Ask missing person to join or reschedule
↓
IF they reply "reschedule"
  → THEN ask other party for slots
```

**Pros**:
- ✅ Polite (gives them chance to join late)
- ✅ Doesn't assume they want to reschedule
- ✅ Less emails (only if they request)

**Cons**:
- ❌ Slower (2 email rounds)
- ❌ Requires client to explicitly say "reschedule"

### Option 2: **Proactive Logic** (Auto-Start Reschedule)
```
No-show detected
↓
Immediately ask OTHER party for new slots
↓
Send slots to missing person
↓
They select
```

**Pros**:
- ✅ Faster (saves 1 email round)
- ✅ Proactive (slots ready when they reply)
- ✅ Assumes they can't join now

**Cons**:
- ❌ More aggressive
- ❌ Might send unnecessary emails if they just join late

### Option 3: **Smart Logic** (Hybrid)
```
No-show detected (10:20 AM)
↓
Wait 10 more minutes (until 10:30 AM)
↓
If STILL not joined:
  → Immediately ask other party for reschedule slots
  → Send slots to missing person
  → They select

If they DO join (between 10:20-10:30):
  → Cancel reschedule process
  → Mark as "joined late"
```

**Pros**:
- ✅ Gives 30-min grace period
- ✅ Then proactively gets slots
- ✅ Faster if they're definitely not coming

**Cons**:
- ⚠️ More complex logic

---

## 📊 Current Database Fields

**`email_logs` collection**:
```javascript
{
  "no_show_check_completed": true/false,
  "no_show_check_result": "notice_sent" / "both_joined" / "interview_completed",
  "no_show_notice_roles": ["client", "trainer"],
  "reschedule_requested": true/false,
  "followup_suppressed": true  // Stops reminders
}
```

**`shortlists` collection**:
```javascript
{
  "top_trainers": [
    {
      "slot_status": "interview_no_show_awaiting_reply",
      "no_show_notice_sent_at": ISODate(...),
      "reschedule_requested": true/false,
      "interview_at": ISODate(...),
      "meet_link": "https://meet.google.com/..."
    }
  ]
}
```

---

## ✅ What's Working Correctly

1. ✅ **No-show detection** (20 mins after start)
2. ✅ **Google Meet bot** verifies attendance
3. ✅ **Emails both parties** about no-show
4. ✅ **Asks missing person** to join or reschedule
5. ✅ **IF they say "reschedule"** → asks other party for slots
6. ✅ **Trainer sends slots** → system forwards to client
7. ✅ **Client selects** → new interview scheduled

---

## 🚨 What Might Be Missing (Based on Your Question)

### Your Scenario:
> "Client didn't join. Client asks for reschedule. 
> Do we first ask trainer for slot, then send to client?"

**Answer**: ✅ **YES, THIS IS ALREADY WORKING!**

**Current Flow**:
```
1. Client didn't join → No-show notice sent
2. Client replies: "Need to reschedule"
3. System sends to trainer: "Client wants reschedule, send 3 slots"
4. Trainer replies with slots
5. System sends slots to client
6. Client selects
7. Done
```

This is **exactly** what `mail4_reschedule_request` does!

---

## 🎯 Clarification Needed

**Please confirm which scenario you're asking about**:

### A. ❓ **Is current logic working correctly?**
- Current: No-show → Ask missing person → IF they say reschedule → Ask other party
- If this is working, nothing to change!

### B. ❓ **Want to make it faster/more proactive?**
- Change to: No-show → **Immediately** ask other party for slots → Send to missing person
- This skips waiting for explicit "reschedule" request

### C. ❓ **Want to handle specific edge case?**
- Example: "What if trainer didn't join but client asks to reschedule?"
- Example: "What if BOTH didn't join?"
- Example: "What if they ask to reschedule BEFORE the meeting?"

---

## 🔧 If You Want Changes

Tell me which scenario and I'll implement:

### Option A: **Make it more proactive** (auto-ask for slots after 30 mins)
```python
# After 30 mins of no-show, automatically ask for reschedule slots
if no_show_duration > 30 minutes:
    send_reschedule_slot_request_to_other_party()
```

### Option B: **Ask immediately** (don't wait for "reschedule" reply)
```python
# As soon as no-show detected, ask for slots
if no_show_detected:
    immediately_ask_other_party_for_slots()
```

### Option C: **Custom flow based on who didn't show**
```python
if client_no_show:
    ask_trainer_for_slots()
    send_slots_to_client()
elif trainer_no_show:
    ask_client_for_preferred_dates()
    send_dates_to_trainer()
```

---

## 📝 Summary

**Current System**: ✅ **WORKS AS EXPECTED**
- No-show detected → Notify both → Wait for reschedule request → Ask other party → Send slots → Select

**Your Question**: "Do we ask other party first for reschedule slots?"
- **Answer**: Yes, but ONLY after the missing person explicitly requests reschedule

**Question for you**: 
1. Is current logic working but too slow?
2. Want to make it automatic (don't wait for "reschedule" reply)?
3. Want different logic based on who didn't show (client vs trainer)?

Let me know and I'll update the code!
