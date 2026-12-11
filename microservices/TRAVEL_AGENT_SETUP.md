# Travel Logistics Agent - Setup & Testing Guide

## Quick Start

### 1. Prerequisites
- Docker and Docker Compose installed
- MongoDB running (via docker-compose)
- Python 3.11+ (for testing scripts)

### 2. Configuration

#### Add Amadeus Credentials (Optional for Real Travel Booking)
Edit `microservices/.env` and add:

```env
# Amadeus sandbox travel search and reservations
AMADEUS_CLIENT_ID=your_test_client_id
AMADEUS_CLIENT_SECRET=your_test_secret
AMADEUS_API_BASE_URL=https://test.api.amadeus.com
```

**Note**: The agent works without Amadeus credentials for testing. It will use mock/existing data.

#### Verify Agent Configuration
The travel logistics agent is already configured in `docker-compose.yml`:

```yaml
travel-logistics-agent:
  build:
    context: .
    dockerfile: services/agent-worker-service/Dockerfile
  environment:
    SERVICE_NAME: travel-logistics-agent
    AGENT_ROLE: travel_logistics_agent
    MONGODB_URL: ${MONGODB_ATLAS_URL:?Set MONGODB_ATLAS_URL in microservices/.env}
    MONGODB_DB_NAME: trainersync
    # ... other settings
```

### 3. Start the Services

#### Option A: Start All Services
```bash
cd microservices
docker-compose up -d
```

#### Option B: Start Just the Travel Agent
```bash
cd microservices
docker-compose up -d mongo redis travel-logistics-agent
```

#### Check Agent Status
```bash
# View logs
docker-compose logs -f travel-logistics-agent

# Check health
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

### 4. Test the Agent

#### Run the Test Suite
```bash
cd microservices
python scripts/test_travel_agent.py
```

This will:
1. ✅ Create 3 test travel booking tasks
2. 🧪 Test the agent's decision logic
3. 🚀 Run the orchestrator to process tasks
4. 📊 Display all decisions made

#### Manual API Testing

**Trigger Agent Run (via API):**
```bash
# Dry run (preview without executing)
curl -X POST "http://localhost:8010/api/v1/agent-orchestrator/run?dry_run=true&limit=10" \
  -H "X-Internal-Service-Token: 5e4e201927b50d803f113e71b2f094d3535309fb3ac27207247db2a7743e5d5f"

# Real run (execute actions)
curl -X POST "http://localhost:8010/api/v1/agent-orchestrator/run?limit=10" \
  -H "X-Internal-Service-Token: 5e4e201927b50d803f113e71b2f094d3535309fb3ac27207247db2a7743e5d5f"
```

**View Agent Decisions:**
```bash
# List travel logistics decisions
curl "http://localhost:8010/api/v1/agent-orchestrator/decisions?agent_role=travel_logistics_agent&limit=20"

# List all decisions for a specific booking
curl "http://localhost:8010/api/v1/agent-orchestrator/decisions?entity_id=BT-TEST-001"
```

### 5. Create Your Own Travel Booking Task

#### Using MongoDB directly:
```javascript
// Connect to MongoDB
use trainersync

// Insert a travel booking task
db.travel_booking_tasks.insertOne({
  booking_task_id: "BT-" + Date.now(),
  requirement_id: "REQ-YOUR-ID",
  trainer_id: "TR-YOUR-ID",
  
  // What needs to be booked
  ticket_required: true,
  hotel_required: true,
  
  // Travel details
  training_dates: "2024-04-01 to 2024-04-03",
  trainer_origin: "Bangalore, India",
  venue_address: "Delhi, India",
  
  // Optional: Mock flight quotes
  live_flight_search: {
    quotes: [
      {
        total_price: 8500,
        currency: "INR",
        supplier_offer_id: "MOCK-001",
        legs: [
          {
            departure: new Date("2024-04-01T06:00:00Z").toISOString(),
            arrival: new Date("2024-04-01T09:00:00Z").toISOString(),
            from: "BLR",
            to: "DEL",
            stops: 0,
            carriers: ["AI"]
          }
        ]
      }
    ],
    searched_at: new Date()
  },
  
  // Authorization
  client_authorized: true,
  client_authorization_text: "Client approved travel via email",
  
  status: "awaiting_logistics_coordination",
  created_at: new Date(),
  updated_at: new Date()
})
```

#### Using Python Script:
```python
from pymongo import MongoClient
from datetime import datetime

client = MongoClient("mongodb://localhost:27017")
db = client["trainersync"]

task = {
    "booking_task_id": "BT-CUSTOM-001",
    "requirement_id": "REQ-123",
    "trainer_id": "TR-456",
    "ticket_required": True,
    "hotel_required": True,
    "training_dates": "2024-04-01 to 2024-04-03",
    "trainer_origin": "Chennai, India",
    "venue_address": "Pune, India",
    "client_authorized": True,
    "status": "awaiting_logistics_coordination",
    "created_at": datetime.utcnow(),
    "updated_at": datetime.utcnow()
}

db.travel_booking_tasks.insert_one(task)
print(f"Created task: {task['booking_task_id']}")
```

### 6. How the Agent Works

#### Decision Flow:
```
Travel Booking Task Created
         ↓
Travel Logistics Agent Runs
         ↓
   [Check Details]
         ↓
    ┌─────┴─────┐
    ↓           ↓
Missing    All Present
Details    
    ↓           ↓
Action:    Action:
request    prepare_travel
_travel    _options
_details   
              ↓
         [Persist Options]
              ↓
         Status: options_ready
              ↓
         Payment Control Agent
              ↓
         Status: pending_payment_approval
              ↓
         [Human Approves]
              ↓
         Status: completed
```

#### Agent Actions:

1. **request_travel_details** (Missing Info)
   - Identifies missing: training dates, trainer origin, or venue
   - Status: `details_needed`
   - Confidence: 0.7

2. **prepare_travel_options** (All Details Present)
   - Collects flight/hotel quotes
   - Persists travel options to database
   - Status: `options_ready`
   - Confidence: 0.9

3. **Handoff to Payment Control Agent**
   - Creates payment approval gate
   - Status: `pending_payment_approval`
   - Requires human approval: Yes

### 7. Monitoring & Debugging

#### Check Agent Logs:
```bash
# Real-time logs
docker-compose logs -f travel-logistics-agent

# Last 100 lines
docker-compose logs --tail=100 travel-logistics-agent
```

#### Query Database:
```javascript
// Find all travel tasks
db.travel_booking_tasks.find().pretty()

// Find tasks needing attention
db.travel_booking_tasks.find({
  status: { $nin: ["completed", "cancelled"] }
})

// Find agent decisions
db.agent_decisions.find({
  agent_role: "travel_logistics_agent"
}).sort({ created_at: -1 }).limit(10)

// Find tasks ready for payment approval
db.travel_booking_tasks.find({
  "agent_logistics.missing_details": [],
  "agent_logistics.quote_count": { $gt: 0 },
  status: "awaiting_finance_approval"
})
```

#### Common Issues:

**Issue**: Agent not processing tasks
- **Check**: Is the agent service running? `docker-compose ps`
- **Check**: Are there tasks to process? Query `travel_booking_tasks`
- **Check**: View logs: `docker-compose logs travel-logistics-agent`

**Issue**: No decisions being created
- **Check**: Task status should not be "completed" or "cancelled"
- **Check**: Deduplication - decision may already exist
- **Check**: Agent role configuration in docker-compose.yml

**Issue**: Execution failed
- **Check**: MongoDB connection (agent needs DB access)
- **Check**: Task structure has required fields
- **Solution**: Exception review agent will auto-retry

### 8. Integration with Other Services

#### Scheduler Service
The scheduler periodically triggers agent runs:

```python
# In scheduler-service, add task:
@celery_app.task(name="run_travel_logistics_agent")
def run_travel_logistics_agent():
    response = requests.post(
        "http://travel-logistics-agent:8010/api/v1/agent-orchestrator/run",
        headers={"X-Internal-Service-Token": os.getenv("INTERNAL_SERVICE_TOKEN")},
        params={"limit": 25}
    )
    return response.json()
```

Schedule it:
```python
# Run every 15 minutes
celery_app.conf.beat_schedule["travel_logistics"] = {
    "task": "run_travel_logistics_agent",
    "schedule": crontab(minute="*/15")
}
```

#### Core API Integration
When a requirement needs travel booking:

```python
# In core-api, create travel task
travel_task = {
    "booking_task_id": f"BT-{uuid.uuid4().hex[:10].upper()}",
    "requirement_id": requirement_id,
    "trainer_id": trainer_id,
    "ticket_required": requirement.get("trainer_travel_required"),
    "hotel_required": requirement.get("accommodation_required"),
    "training_dates": requirement.get("training_dates"),
    "trainer_origin": trainer.get("location"),
    "venue_address": requirement.get("venue_address"),
    "client_authorized": False,
    "status": "details_needed",
    "created_at": datetime.utcnow(),
    "updated_at": datetime.utcnow()
}

await db.travel_booking_tasks.insert_one(travel_task)

# Agent will pick it up on next run
```

### 9. Production Checklist

Before deploying to production:

- [ ] Set strong `INTERNAL_SERVICE_TOKEN` in `.env`
- [ ] Configure real Amadeus credentials (if using live booking)
- [ ] Set up scheduler to run agent periodically
- [ ] Configure monitoring/alerting on agent failures
- [ ] Test payment approval workflow with finance team
- [ ] Document travel policy (booking limits, approval thresholds)
- [ ] Set up audit logs for all payment approvals
- [ ] Configure backup notification channels
- [ ] Test disaster recovery (agent downtime handling)

### 10. Useful Commands

```bash
# Restart agent only
docker-compose restart travel-logistics-agent

# View agent environment
docker-compose exec travel-logistics-agent env | grep AGENT

# Access MongoDB shell
docker-compose exec mongo mongosh trainersync

# Run agent manually
curl -X POST http://localhost:8010/api/v1/agent-orchestrator/run \
  -H "X-Internal-Service-Token: $(grep INTERNAL_SERVICE_TOKEN microservices/.env | cut -d= -f2)"

# Check how many tasks are pending
docker-compose exec mongo mongosh trainersync \
  --eval "db.travel_booking_tasks.countDocuments({status: {\$nin: ['completed', 'cancelled']}})"
```

## Support

For issues or questions:
1. Check agent logs: `docker-compose logs travel-logistics-agent`
2. Verify database connection: `docker-compose exec mongo mongosh trainersync --eval "db.runCommand({ping: 1})"`
3. Test with dry run first: `curl -X POST "http://localhost:8010/api/v1/agent-orchestrator/run?dry_run=true"`
4. Review `TRAVEL_AGENT_FLOW.md` for architecture details

## Next Steps

After getting the agent working:
1. Integrate with Amadeus API for real flight search
2. Add hotel booking support
3. Set up automated scheduling
4. Configure payment approval workflow
5. Add email notifications for approvals
6. Build admin UI for travel management
