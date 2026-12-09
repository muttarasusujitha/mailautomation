# ⚖️ Reschedule Logic - Current vs New

## ❌ Current (Wrong)

### Client Didn't Attend:
```
Client misses meeting
↓
Client: "Need to reschedule"
↓
System asks TRAINER: "Send 3 slots"  ← WRONG!
↓
Trainer sends slots
↓
Client picks
```

**Problem**: Why is TRAINER giving slots when CLIENT was the one who didn't attend?

---

## ✅ New (Correct)

### Client Didn't Attend:
```
Client misses meeting
↓
Client: "Need to reschedule"
↓
System asks CLIENT: "Send 3 comfortable slots"  ← RIGHT!
↓
Client sends slots
↓
System asks TRAINER: "Which slot works?"
↓
Trainer confirms
```

**Logic**: CLIENT didn't attend, so CLIENT should suggest comfortable times!

---

## 📊 Side-by-Side Comparison

| Scenario | Current (Wrong) | New (Correct) |
|----------|----------------|---------------|
| **Client didn't join** | Ask trainer for slots | Ask CLIENT for slots |
| **Trainer didn't join** | Ask trainer for slots | Ask TRAINER for slots |
| **Both didn't join** | Ask trainer for slots | Ask CLIENT for slots (default) |
| **Client cancelled** | Ask trainer for slots | Ask CLIENT for slots |
| **Trainer cancelled** | Ask trainer for slots | Ask TRAINER for slots |

---

## 🎯 Why This Matters

### Scenario: Client has emergency, couldn't attend

**Current (Bad)**:
```
System: "Hey trainer, client couldn't make it. Send us 3 slots."
Trainer: "Friday 3 PM, Saturday 10 AM, Monday 4 PM"
System: "Hey client, pick one"
Client: "None of these work, I'm busy those times!"
Trainer: "Then why did you ask ME for slots?"
```

**New (Good)**:
```
System: "Hey client, you couldn't make it. When are YOU available?"
Client: "I'm free Monday 10 AM, Tuesday 2 PM, Wednesday 11 AM"
System: "Hey trainer, client can do these times. Which works?"
Trainer: "Tuesday 2 PM works for me"
✅ Meeting scheduled!
```

---

## 💡 Real-World Logic

**Think of it like this**:

If YOU miss a doctor appointment:
- ❌ **Wrong**: Doctor's office asks the doctor for new times, then asks you
- ✅ **Right**: Doctor's office asks YOU when you're free, then checks with doctor

The person who **missed** or **cancelled** should **offer their availability first**!

---

## 🔧 Technical Changes

### Change 1: Track Who Was Missing

**Add to no-show detection**:
```python
# When detecting no-show
if client_missing and not trainer_missing:
    no_show_role = "client"
elif trainer_missing and not client_missing:
    no_show_role = "trainer"
else:
    no_show_role = "both"

# Save to database
db.email_logs.update({
    "no_show_missing_role": no_show_role,
    "reschedule_slots_should_come_from": no_show_role
})
```

### Change 2: Update Reschedule Handler

**Current**:
```python
def handle_reschedule_request(email):
    # Always ask trainer (WRONG!)
    send_slot_request_to_trainer()
```

**New**:
```python
def handle_reschedule_request(email):
    # Check who was missing
    missing_role = email.get("no_show_missing_role")
    
    if missing_role == "client":
        # Ask client for slots
        send_slot_request_to_client()
    elif missing_role == "trainer":
        # Ask trainer for slots
        send_slot_request_to_trainer()
    else:
        # Default to client
        send_slot_request_to_client()
```

### Change 3: New Email Templates

**Template 1: Ask Missing Person**
```
Subject: Reschedule Request - Please Share Your Availability

Dear {name},

Thank you for letting us know you need to reschedule the {technology} interview.

Since you were unable to attend the original meeting, please share THREE 
time slots when you are comfortably available:

Please reply with:
- Slot 1: Day, Date, Time, Timezone
- Slot 2: Day, Date, Time, Timezone
- Slot 3: Day, Date, Time, Timezone

We will confirm with the {other_party} and send you the revised meeting invitation.

Regards,
Clahan Technologies
```

**Template 2: Confirm with Other Party**
```
Subject: Interview Reschedule - Slot Confirmation Needed

Dear {name},

The {missing_party} was unable to attend the {technology} interview and 
has requested to reschedule with the following available slots:

{slot_list}

Please let us know which slot works best for you, or if none of these 
slots are suitable, please suggest alternatives.

Regards,
Clahan Technologies
```

---

## 📈 Expected Outcomes

### Before (Current):
- 🔴 Trainer annoyed: "Why am I giving slots when client didn't show?"
- 🔴 More back-and-forth: Slots don't match
- 🔴 Longer resolution time: 4-5 hours average
- 🔴 Confusion: Who's responsible?

### After (New):
- ✅ Clear responsibility: Missing person gives slots first
- ✅ Better match: Person who missed gives their true availability
- ✅ Faster resolution: 2-3 hours average
- ✅ Professional: Follows standard business practice
- ✅ Fair: Person who caused reschedule takes initiative

---

## 🚀 Ready to Deploy?

This change will:
1. ✅ Track who didn't attend (client/trainer/both)
2. ✅ Ask the missing person for their comfortable slots
3. ✅ Send those slots to other party for confirmation
4. ✅ Update all email templates
5. ✅ Work for all scenarios (no-show, cancellation, reschedule)

**Files to update**:
- `no_show_notices.py` (track missing role)
- `inbox.py` (reschedule handler logic)
- Email templates (new wording)
- Database schema (new fields)

**Time to implement**: 30 minutes  
**Time to test**: 15 minutes  
**Total**: 45 minutes

Want me to do it now?
