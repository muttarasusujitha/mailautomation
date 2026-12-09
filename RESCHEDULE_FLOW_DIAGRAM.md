# 🔄 Reschedule Flow - Visual Diagram

## Current Implementation

```
                    INTERVIEW SCHEDULED
                    Meeting: 10:00 AM
                            ↓
                    ⏰ 10:20 AM (20 mins later)
                            ↓
              ┌─────────────────────────┐
              │  Google Meet Bot        │
              │  Checks Attendance      │
              └─────────────────────────┘
                            ↓
                ┌───────────┴───────────┐
                │                       │
        ✅ Both Joined          ❌ Someone Missing
                │                       │
                │                       ↓
                │           ┌───────────┴───────────┐
                │           │   Who's Missing?      │
                │           └───────────┬───────────┘
                │                       │
                │           ┌───────────┴───────────┐
                │           │                       │
                │   CLIENT MISSING         TRAINER MISSING
                │           │                       │
                │           ↓                       ↓
                │   ┌───────────────┐      ┌───────────────┐
                │   │ Email CLIENT: │      │ Email TRAINER:│
                │   │ "You didn't   │      │ "You didn't   │
                │   │  join. Join   │      │  join. Join   │
                │   │  now or reply │      │  now or reply │
                │   │  to reschedule│      │  to reschedule│
                │   └───────┬───────┘      └───────┬───────┘
                │           │                       │
                │           │                       │
                │   ┌───────────────┐      ┌───────────────┐
                │   │ Email TRAINER:│      │ Email CLIENT: │
                │   │ "Client didn't│      │ "Trainer didn't│
                │   │  join. We're  │      │  join. We're  │
                │   │  following up"│      │  following up"│
                │   └───────┬───────┘      └───────┬───────┘
                │           │                       │
                │           ↓                       ↓
                │   ┌───────────────────────────────┐
                │   │   WAIT FOR REPLY              │
                │   └───────────┬───────────────────┘
                │               │
                │   ┌───────────┴───────────┐
                │   │                       │
                │   CLIENT REPLIES      TRAINER REPLIES
                │   "Need to reschedule"   "Need to reschedule"
                │   │                       │
                │   ↓                       ↓
                │   ┌───────────────┐      ┌───────────────┐
                │   │ Email TRAINER:│      │ Email CLIENT: │
                │   │ "Client wants │      │ "Trainer wants│
                │   │  to reschedule│      │  to reschedule│
                │   │  Please share │      │  Please share │
                │   │  3 slots"     │      │  preferred    │
                │   └───────┬───────┘      │  dates"       │
                │           │              └───────┬───────┘
                │           ↓                      │
                │   ┌───────────────┐             │
                │   │ TRAINER       │             │
                │   │ Replies with  │             │
                │   │ 3 slots       │             │
                │   └───────┬───────┘             │
                │           │                      │
                │           ↓                      ↓
                │   ┌───────────────────────────────┐
                │   │ System sends slots to CLIENT  │
                │   │ "Please select one slot"      │
                │   └───────────┬───────────────────┘
                │               │
                │               ↓
                │       ┌───────────────┐
                │       │ CLIENT        │
                │       │ Selects slot  │
                │       └───────┬───────┘
                │               │
                └───────────────┴────────────────────┐
                                                     ↓
                            ┌────────────────────────┐
                            │ NEW INTERVIEW SCHEDULED│
                            │ - New date/time        │
                            │ - New Google Meet link │
                            │ - Calendar invites sent│
                            └────────────────────────┘
```

---

## Flow Summary

### Step-by-Step:

1. **10:00 AM**: Interview scheduled
2. **10:20 AM**: No-show detection (20 mins late)
3. **10:20 AM**: Google Meet bot checks attendance
4. **10:21 AM**: Email sent to missing party: "Join now or reschedule"
5. **10:21 AM**: Email sent to other party: "They didn't join, we're following up"
6. **Wait**: System waits for reply...
7. **Client replies**: "Need to reschedule"
8. **System asks trainer**: "Client wants reschedule, send 3 slots"
9. **Trainer replies**: "Here are 3 slots: [slot1, slot2, slot3]"
10. **System sends to client**: "Please select one slot"
11. **Client selects**: "I choose slot 2"
12. **System schedules**: New interview + Google Meet + calendar invites

---

## Email Types Involved

| Step | Email Type | Sent To | Purpose |
|------|-----------|---------|---------|
| 1 | `meet_no_show_notice` | Missing party | Join now or reschedule |
| 1 | `meet_no_show_notice` | Other party | Awareness |
| 2 | `mail4_reschedule_request` | Trainer | Ask for slots |
| 3 | `mail4_reschedule_slot_response` | Client | Here are slots |
| 4 | `mail4` | Both | New interview scheduled |

---

## Database Updates

### After No-Show Detected:
```javascript
// email_logs collection
{
  "no_show_check_completed": true,
  "no_show_check_result": "notice_sent",
  "no_show_notice_roles": ["client"],  // or ["trainer"] or ["client","trainer"]
  "followup_suppressed": true,  // Stop all reminders
  "followup_suppressed_at": ISODate(...)
}

// shortlists collection
{
  "top_trainers.$.slot_status": "interview_no_show_awaiting_reply",
  "top_trainers.$.no_show_notice_sent_at": ISODate(...)
}
```

### After Reschedule Request:
```javascript
// shortlists collection
{
  "top_trainers.$.reschedule_requested": true,
  "top_trainers.$.slot_status": "awaiting_reschedule_slots"
}
```

### After New Slots Received:
```javascript
// shortlists collection
{
  "top_trainers.$.slot_status": "awaiting_client_slot_selection",
  "top_trainers.$.available_slots": [slot1, slot2, slot3]
}
```

### After Client Selects:
```javascript
// shortlists collection
{
  "top_trainers.$.slot_status": "interview_rescheduled",
  "top_trainers.$.interview_at": ISODate(...),  // New date
  "top_trainers.$.meet_link": "https://meet.google.com/...",  // New link
  "top_trainers.$.client_email_sent": true,
  "top_trainers.$.trainer_email_sent": true
}
```

---

## ⏱️ Timing Breakdown

| Event | Time | Duration |
|-------|------|----------|
| Interview scheduled | 10:00 AM | - |
| No-show check runs | 10:20 AM | 20 mins |
| Emails sent | 10:21 AM | 1 min |
| **Wait for reply** | 10:21 AM - ? | ? |
| Client replies | 11:00 AM | 39 mins |
| Ask trainer for slots | 11:01 AM | 1 min |
| **Wait for trainer** | 11:01 AM - ? | ? |
| Trainer sends slots | 2:00 PM | 3 hours |
| Send slots to client | 2:01 PM | 1 min |
| **Wait for selection** | 2:01 PM - ? | ? |
| Client selects | 2:30 PM | 29 mins |
| Schedule new interview | 2:31 PM | 1 min |
| **Total time** | 10:00 AM - 2:31 PM | **4.5 hours** |

---

## 🚀 Potential Improvements

### Option 1: **Proactive Slot Request** (Save 39 mins)
```
10:20 AM: No-show detected
         ↓
10:21 AM: IMMEDIATELY ask trainer for slots
         ↓
10:30 AM: Trainer sends slots
         ↓
11:00 AM: Client replies "need reschedule"
         ↓
11:01 AM: Send pre-collected slots to client
         ↓
11:30 AM: Client selects
         ↓
Total: 1 hour 10 mins (instead of 4.5 hours)
```

### Option 2: **Wait 30 mins, then auto-request** (Balance)
```
10:20 AM: No-show detected, email sent
         ↓
10:50 AM: If still no join, ask trainer for slots
         ↓
11:00 AM: Trainer sends slots
         ↓
11:00 AM: Client replies "need reschedule"
         ↓
11:01 AM: Send slots immediately (already have them)
         ↓
Total: 1 hour 1 min
```

### Option 3: **Smart Waiting** (Most conservative)
```
10:20 AM: No-show, email sent
         ↓
10:50 AM: Still no join? Mark as "likely reschedule"
         ↓
         Pre-draft email to trainer (don't send yet)
         ↓
11:00 AM: Client replies "need reschedule"
         ↓
11:00 AM: Send pre-drafted email to trainer
         ↓
Total: Saves email drafting time
```

---

## 🎯 Your Question Answer

**Q**: "If client didn't attend and asks for reschedule, do we first ask trainer for slot then send to client?"

**A**: ✅ **YES, THIS IS EXACTLY WHAT HAPPENS**

**Current Flow**:
```
Client doesn't join
↓
System asks client: "Join or reschedule?"
↓
Client replies: "Reschedule"
↓
System asks trainer: "Send 3 slots"  ← TRAINER FIRST
↓
Trainer sends slots
↓
System sends to client: "Pick a slot"  ← CLIENT SECOND
↓
Done
```

This is **working correctly** in production right now!

**Mail type**: `mail4_reschedule_request`

---

## 🔧 Want to Change It?

If you want **faster** reschedule (don't wait for client to explicitly say "reschedule"), let me know and I'll implement:

### Fast Reschedule (30 mins after no-show):
```python
# In no_show_notices.py
async def handle_no_show():
    # Send initial notice
    send_no_show_notice()
    
    # Schedule follow-up task for 30 mins later
    schedule_task(
        "auto_request_reschedule_slots",
        countdown=30 * 60  # 30 minutes
    )

# New task
async def auto_request_reschedule_slots():
    # Check if they joined in last 30 mins
    if still_no_show():
        # Ask trainer for slots proactively
        send_reschedule_slot_request_to_trainer()
```

Want me to implement this?
