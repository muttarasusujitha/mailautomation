# 🛫 Travel Logistics Agent - Quick Start

## What is This?
The Travel Logistics Agent automatically coordinates trainer travel and accommodation logistics. It:
- ✅ Checks if travel details are complete (dates, origin, venue)
- ✅ Collects flight and hotel quotes
- ✅ Prepares options for finance approval
- ❌ **Never makes purchases** - requires human approval

## 🚀 Start the Agent (3 Simple Steps)

### Step 1: Start the Services
```powershell
# Windows
cd microservices
.\scripts\start_travel_agent.ps1

# Linux/Mac
cd microservices
bash scripts/start_travel_agent.sh
```

### Step 2: Run the Test
```powershell
cd microservices
python scripts/test_travel_agent.py
```

This creates 3 test travel tasks and runs the agent on them.

### Step 3: Trigger Manually
```powershell
# Windows
.\scripts\trigger_travel_agent.ps1

# Linux/Mac  
bash scripts/trigger_travel_agent.sh

# Dry run (preview only, don't execute)
.\scripts\trigger_travel_agent.ps1 -DryRun
```

## ✅ Verify It's Working

### Check Health
```powershell
curl http://localhost:8010/health
```

Expected response:
```json
{
  "status": "ok",
  "service": "travel-logistics-agent",
  "agent_role": "travel_logistics_agent"
}
```

### View Logs
```powershell
docker-compose logs -f travel-logistics-agent
```

### Check Database
```javascript
// Connect to MongoDB
docker-compose exec mongo mongosh trainersync

// View travel tasks
db.travel_booking_tasks.find().pretty()

// View agent decisions
db.agent_decisions.find({
  agent_role: "travel_logistics_agent"
}).sort({ created_at: -1 }).limit(5)
```

## 📊 Test Results You Should See

After running `test_travel_agent.py`:

```
✅ Created task: BT-TEST-001 (status: awaiting_logistics_coordination)
✅ Created task: BT-TEST-002 (status: details_needed)
✅ Created task: BT-TEST-003 (status: awaiting_finance_approval)

🤖 Travel Logistics Agent Decision:
   Action: prepare_travel_options
   Decision: Prepare travel options and route any purchase through payment approval
   Confidence: 0.9
   ✅ All details present
   📊 Quote count: 3

✅ Executed successfully
   Tool: persist_travel_options
   Status: options_recorded
   Quotes: 3
```

## 🧪 Create Your Own Travel Task

### Quick Python Script
```python
from pymongo import MongoClient
from datetime import datetime, timedelta

client = MongoClient("mongodb://localhost:27017")
db = client["trainersync"]

task = {
    "booking_task_id": "BT-MY-TEST",
    "requirement_id": "REQ-123",
    "trainer_id": "TR-456",
    
    # What to book
    "ticket_required": True,
    "hotel_required": True,
    
    # Travel details
    "training_dates": f"{(datetime.now() + timedelta(days=30)).strftime('%Y-%m-%d')} to {(datetime.now() + timedelta(days=32)).strftime('%Y-%m-%d')}",
    "trainer_origin": "Bangalore, India",
    "venue_address": "Mumbai, India",
    
    "client_authorized": True,
    "status": "awaiting_logistics_coordination",
    "created_at": datetime.utcnow(),
    "updated_at": datetime.utcnow()
}

db.travel_booking_tasks.insert_one(task)
print(f"✅ Created: {task['booking_task_id']}")

# Now trigger the agent
# .\scripts\trigger_travel_agent.ps1
```

### Via MongoDB Shell
```javascript
db.travel_booking_tasks.insertOne({
  booking_task_id: "BT-" + Date.now(),
  requirement_id: "REQ-123",
  trainer_id: "TR-456",
  ticket_required: true,
  hotel_required: true,
  training_dates: "2024-04-15 to 2024-04-17",
  trainer_origin: "Delhi, India",
  venue_address: "Pune, India",
  client_authorized: true,
  status: "awaiting_logistics_coordination",
  created_at: new Date(),
  updated_at: new Date()
})
```

Then run:
```powershell
.\scripts\trigger_travel_agent.ps1
```

## 🔍 How to Check Results

### View All Decisions
```powershell
# Using curl
curl "http://localhost:8010/api/v1/agent-orchestrator/decisions?agent_role=travel_logistics_agent&limit=20"

# Using PowerShell
Invoke-RestMethod "http://localhost:8010/api/v1/agent-orchestrator/decisions?agent_role=travel_logistics_agent" | ConvertTo-Json
```

### View Specific Task Decisions
```powershell
curl "http://localhost:8010/api/v1/agent-orchestrator/decisions?entity_id=BT-MY-TEST"
```

### Check Task Status in Database
```javascript
db.travel_booking_tasks.findOne({booking_task_id: "BT-MY-TEST"})

// Check if agent processed it
db.travel_booking_tasks.findOne(
  {booking_task_id: "BT-MY-TEST"},
  {agent_logistics: 1, status: 1}
)
```

## 📋 Agent Workflow

```
1. Travel Task Created
   ↓
2. Agent Checks Details
   ↓
   ├─ Missing Details? → Status: details_needed
   │                      Action: request_travel_details
   │
   └─ All Present? → Status: options_ready
                      Action: prepare_travel_options
                      ↓
3. Agent Persists Options to Database
   ↓
4. Payment Control Agent Takes Over
   ↓
5. Status: pending_payment_approval
   ↓
6. [Human Approves Purchase]
   ↓
7. Status: completed
```

## 🛠️ Troubleshooting

### Agent Not Running?
```powershell
# Check status
docker-compose ps travel-logistics-agent

# Restart it
docker-compose restart travel-logistics-agent

# View full logs
docker-compose logs travel-logistics-agent
```

### No Decisions Created?
- Check task status is not "completed" or "cancelled"
- Run with dry_run to see what would happen:
  ```powershell
  .\scripts\trigger_travel_agent.ps1 -DryRun
  ```
- Check if decision already exists (deduplication):
  ```javascript
  db.agent_decisions.find({entity_id: "BT-MY-TEST"})
  ```

### Agent Can't Connect to Database?
```powershell
# Check MongoDB is running
docker-compose ps mongo

# Test connection
docker-compose exec mongo mongosh trainersync --eval "db.runCommand({ping: 1})"
```

## 📚 Documentation

- **Full Setup Guide**: `microservices/TRAVEL_AGENT_SETUP.md`
- **Architecture Details**: `TRAVEL_AGENT_FLOW.md`
- **Test Script**: `microservices/scripts/test_travel_agent.py`

## 🎯 Next Steps

1. **Integrate with Amadeus** (optional for real flight search)
   - Sign up at https://developers.amadeus.com/
   - Get test credentials
   - Add to `microservices/.env`:
     ```env
     AMADEUS_CLIENT_ID=your_client_id
     AMADEUS_CLIENT_SECRET=your_secret
     AMADEUS_API_BASE_URL=https://test.api.amadeus.com
     ```

2. **Schedule Automatic Runs**
   - Configure scheduler service to run agent every 15 minutes
   - See `TRAVEL_AGENT_SETUP.md` for details

3. **Set Up Payment Approval Workflow**
   - Configure notification emails
   - Create approval UI
   - Test with finance team

4. **Monitor in Production**
   - Set up log aggregation
   - Configure alerts for failures
   - Track approval times

## 🆘 Need Help?

**Agent won't start?**
```powershell
docker-compose up travel-logistics-agent
# Watch the startup logs for errors
```

**Test suite fails?**
```powershell
# Check Python dependencies
pip install motor pymongo

# Check MongoDB connection
python -c "from pymongo import MongoClient; print(MongoClient('mongodb://localhost:27017').server_info())"
```

**Still stuck?**
1. Check logs: `docker-compose logs travel-logistics-agent`
2. Verify health: `curl http://localhost:8010/health`
3. Check database: `docker-compose exec mongo mongosh trainersync`
4. Review architecture: `cat TRAVEL_AGENT_FLOW.md`

## ✨ Quick Reference

| Command | Purpose |
|---------|---------|
| `.\scripts\start_travel_agent.ps1` | Start the agent |
| `python scripts\test_travel_agent.py` | Run test suite |
| `.\scripts\trigger_travel_agent.ps1` | Trigger agent run |
| `curl http://localhost:8010/health` | Check health |
| `docker-compose logs -f travel-logistics-agent` | View logs |
| `docker-compose restart travel-logistics-agent` | Restart agent |

---

**Agent Status**: ✅ Configured and ready to use
**Docker Compose**: ✅ Service defined in `microservices/docker-compose.yml`
**Database Schema**: ✅ Collections: `travel_booking_tasks`, `agent_decisions`
**Safety**: ✅ No auto-purchases, requires human approval for payments
