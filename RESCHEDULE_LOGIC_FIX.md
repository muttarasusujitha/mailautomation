# 🔧 Reschedule Logic Fix - Ask Missing Person for Slots

## ✅ What You Want

**Rule**: The person who **didn't attend** or **cancelled** should provide their comfortable slots first!

### Scenario 1: **Client Didn't Join**
```
Client doesn't attend
↓
System asks CLIENT: "Please share 3 comfortable slots for reschedule"
↓
Client sends: "Monday 10 AM, Tuesday 2 PM, Wednesday 11 AM"
↓
System asks TRAINER: "Client wants to reschedule. Are any of these slots okay?"
↓
Trainer confirms: "Tuesday 2 PM works"
↓
Scheduled
```

### Scenario 2: **Trainer Didn't Join**
```
Trainer doesn't attend
↓
System asks TRAINER: "Please share 3 comfortable slots for reschedule"
↓
Trainer sends: "Friday 3 PM, Saturday 10 AM, Monday 4 PM"
↓
System asks CLIENT: "Trainer wants to reschedule. Which slot works for you?"
↓
Client selects: "Friday 3 PM"
↓
Scheduled
```

### Scenario 3: **Both Didn't Join**
```
Both don't attend
↓
System asks CLIENT: "Please share your comfortable slots"
↓
Client sends slots
↓
System asks TRAINER: "Which of these slots work?"
↓
Scheduled
```

---

## 📋 Implementation Plan

### 1. Update No-Show Notice Email

**Current**:
```
"Please join now if you are available. If you need to reschedule, 
reply with your preferred date and time zone."
```

**New (for missing person)**:
```
"Please join now if you are available. If you need to reschedule, 
reply with THREE comfortable slots (date, time, timezone).

Example:
- Slot 1: Monday, Dec 9, 10:00 AM IST
- Slot 2: Tuesday, Dec 10, 2:00 PM IST  
- Slot 3: Wednesday, Dec 11, 11:00 AM IST"
```

### 2. Track Who Didn't Attend

**Update database fields**:
```javascript
// email_logs collection
{
  "no_show_missing_role": "client",  // or "trainer" or "both"
  "reschedule_initiator": "client",   // Who should provide slots
  "reschedule_slots_requested_from": "client"
}
```

### 3. Update Reschedule Request Handling

**Current flow** (wrong):
```python
if client_asks_to_reschedule:
    ask_trainer_for_slots()  # Wrong!
```

**New flow** (correct):
```python
if client_asks_to_reschedule:
    if client_was_missing:
        # Client didn't attend, they should give slots
        ask_client_for_their_comfortable_slots()
        then_send_to_trainer_for_confirmation()
    else:
        # Trainer was missing, ask trainer
        ask_trainer_for_their_comfortable_slots()
        then_send_to_client_for_selection()
```

---

## 🔧 Code Changes Needed

### File 1: `no_show_notices.py`

**Add to database update**:
```python
await db["email_logs"].update_one(
    {"email_id": email_id},
    {
        "$set": {
            "no_show_check_completed": True,
            "no_show_missing_role": "client" if client_missing else "trainer",
            "reschedule_initiator": "client" if client_missing else "trainer",
            # ^^^ NEW FIELDS
        }
    }
)

# Also update shortlist
await db["shortlists"].update_one(
    {"requirement_id": req_id, "top_trainers.trainer_id": trainer_id},
    {
        "$set": {
            "top_trainers.$.no_show_missing_role": "client",  # or "trainer"
            "top_trainers.$.reschedule_slots_should_come_from": "client",
        }
    }
)
```

### File 2: `inbox.py` - Reschedule Handler

**Current**:
```python
async def handle_client_reschedule_request():
    # Always asks trainer for slots (WRONG)
    send_slot_request_to_trainer()
```

**New**:
```python
async def handle_client_reschedule_request(email_doc):
    # Check who was missing in original no-show
    missing_role = email_doc.get("no_show_missing_role")
    
    if missing_role == "client":
        # Client didn't attend, ask CLIENT for slots
        send_slot_request_to_client()
    elif missing_role == "trainer":
        # Trainer didn't attend, ask TRAINER for slots
        send_slot_request_to_trainer()
    else:
        # Default: ask trainer (backward compatible)
        send_slot_request_to_trainer()
```

### File 3: New Email Templates

#### Template A: Ask Missing Person for Slots
```python
def ask_missing_person_for_slots(name, technology, role):
    return f"""Dear {name},

Thank you for confirming you'd like to reschedule the {technology} interview.

Since you were unable to attend the original meeting, please share THREE 
comfortable time slots that work for you:

Format:
- Slot 1: [Day, Date, Time, Timezone]
- Slot 2: [Day, Date, Time, Timezone]
- Slot 3: [Day, Date, Time, Timezone]

Example:
- Slot 1: Monday, Dec 9, 10:00 AM IST
- Slot 2: Tuesday, Dec 10, 2:00 PM IST
- Slot 3: Wednesday, Dec 11, 11:00 AM IST

Once we receive your slots, we'll confirm with the {'trainer' if role == 'client' else 'client'} 
and send you the revised meeting invitation.

Regards,
Clahan Technologies"""
```

#### Template B: Confirm with Other Person
```python
def confirm_slots_with_other_party(name, technology, slots, missing_role):
    slots_text = "\n".join(f"- {slot}" for slot in slots)
    
    return f"""Dear {name},

The {'client' if missing_role == 'client' else 'trainer'} was unable to attend 
the original {technology} interview and has requested to reschedule.

They have shared the following comfortable slots:

{slots_text}

Please confirm which slot works best for you, or let us know if none of these 
slots are suitable.

Regards,
Clahan Technologies"""
```

---

## 📊 Database Schema Updates

### `email_logs` collection:
```javascript
{
  // Existing fields
  "no_show_check_completed": true,
  "no_show_check_result": "notice_sent",
  
  // NEW FIELDS
  "no_show_missing_role": "client",  // or "trainer" or "both"
  "reschedule_initiator": "client",   // Who should provide slots first
  "reschedule_slots_provider": "client",  // Who actually provided slots
  "reschedule_slots_received_at": ISODate(...),
  "reschedule_confirmed_by": "trainer",  // Who confirmed the slot
  "reschedule_confirmed_at": ISODate(...)
}
```

### `shortlists` collection:
```javascript
{
  "top_trainers": [{
    // Existing fields
    "slot_status": "interview_no_show_awaiting_reply",
    "no_show_notice_sent_at": ISODate(...),
    
    // NEW FIELDS
    "no_show_missing_role": "client",  // Track who was missing
    "reschedule_slots_requested_from": "client",  // Who should give slots
    "reschedule_slots": ["Mon 10AM", "Tue 2PM", "Wed 11AM"],
    "reschedule_slot_provider_role": "client"
  }]
}
```

---

## 🎯 Complete Flow Examples

### Example 1: Client Didn't Attend

```
Step 1: No-show detected (10:20 AM)
  → email_logs.no_show_missing_role = "client"
  → Email to client: "You didn't join. Join or reschedule?"
  → Email to trainer: "Client didn't join. We're following up."

Step 2: Client replies (11:00 AM)
  → "Sorry, need to reschedule"
  → System checks: no_show_missing_role == "client"
  → Decision: Ask CLIENT for slots (since client was missing)

Step 3: System asks CLIENT (11:01 AM)
  → "Please share 3 comfortable slots"
  → email_logs.reschedule_slots_requested_from = "client"

Step 4: Client provides slots (11:30 AM)
  → "Monday 10 AM, Tuesday 2 PM, Wednesday 11 AM"
  → email_logs.reschedule_slots_provider = "client"
  → shortlist.reschedule_slots = ["Mon 10AM", "Tue 2PM", "Wed 11AM"]

Step 5: System asks TRAINER (11:31 AM)
  → "Client has shared these slots, which one works?"
  
Step 6: Trainer confirms (12:00 PM)
  → "Tuesday 2 PM works"
  → email_logs.reschedule_confirmed_by = "trainer"
  
Step 7: Schedule interview (12:01 PM)
  → New meeting: Tuesday 2 PM
  → Send invites to both
  → Done!
```

### Example 2: Trainer Didn't Attend

```
Step 1: No-show detected
  → email_logs.no_show_missing_role = "trainer"
  → Email to trainer: "You didn't join. Join or reschedule?"

Step 2: Trainer replies
  → "Need to reschedule, sorry"
  → System checks: no_show_missing_role == "trainer"
  → Decision: Ask TRAINER for slots

Step 3: System asks TRAINER
  → "Please share 3 comfortable slots"

Step 4: Trainer provides slots
  → "Friday 3 PM, Saturday 10 AM, Monday 4 PM"

Step 5: System asks CLIENT
  → "Trainer has shared these slots, which works?"

Step 6: Client selects
  → "Friday 3 PM"

Step 7: Schedule
  → Done!
```

---

## ⚡ Implementation Script

Want me to implement this? I'll:

1. ✅ Update `no_show_notices.py` to track missing role
2. ✅ Update `inbox.py` reschedule handler to ask correct person
3. ✅ Create new email templates
4. ✅ Update database schema
5. ✅ Test with mock data

Confirm and I'll deploy in 30 minutes!
