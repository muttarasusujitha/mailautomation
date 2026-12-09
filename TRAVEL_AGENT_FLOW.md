# Travel Logistics Agent - End-to-End Flow

## Overview
The **travel_logistics_agent** is one of 10 specialized AI agents in the TrainerSync system. It coordinates trainer travel and accommodation logistics before purchase approval, ensuring all necessary details are collected and options are prepared for finance approval.

## Architecture

### Location
- **Configuration**: `microservices/services/agent-worker-service/app/config.py`
- **Runtime**: `microservices/shared/agent_runtime.py`
- **Travel Supplier Integration**: `microservices/services/trainer-service/app/travel_supplier.py`

### Agent Role Definition
```python
"travel_logistics_agent": "Coordinates trainer travel and accommodation details before purchase."
```

## End-to-End Flow

### 1. **Data Collection Phase**

The agent monitors the `travel_booking_tasks` collection for tasks requiring coordination:

```python
# From agent_runtime.py - run_agent_orchestrator()
travel_tasks_query = db["travel_booking_tasks"].find(
    {"status": {"$nin": ["completed", "cancelled", "canceled"]}},
    {"_id": 0},
).sort("updated_at", -1).limit(limit).to_list(limit)
```

### 2. **Decision Generation** (`_travel_logistics_decision`)

For each active travel task, the agent evaluates:

#### **Required Items**
- Ticket booking (if `ticket_required` is true)
- Hotel booking (if `hotel_required` is true)

#### **Essential Details Validation**
The agent checks for:
- **Training dates**: When the training session occurs
- **Trainer origin**: Where the trainer will travel from
- **Venue address**: Training location/destination

#### **Decision Logic**
```python
def _travel_logistics_decision(task: Dict[str, Any]) -> Optional[AgentDecisionCreate]:
    # Extract task details
    task_id = task.get("booking_task_id")
    status = task.get("status").lower()
    
    # Identify required items
    required = []
    if task.get("ticket_required"): required.append("ticket")
    if task.get("hotel_required"): required.append("hotel")
    
    # Check for missing details
    missing = []
    if not task.get("training_dates"): missing.append("training dates")
    if not task.get("trainer_origin"): missing.append("trainer origin")
    if not task.get("venue_address"): missing.append("venue")
    
    # Retrieve existing quotes
    quotes = ((task.get("live_flight_search") or {}).get("quotes") or [])
    
    # Make decision
    if missing:
        return AgentDecisionCreate(
            action="request_travel_details",
            decision="Collect the missing itinerary details automatically.",
            confidence=0.7,
            status="details_needed"
        )
    else:
        return AgentDecisionCreate(
            action="prepare_travel_options",
            decision="Prepare travel options and route any purchase through payment approval.",
            confidence=0.9,
            status="options_ready"
        )
```

**Key Principle**: The agent **never reserves or pays** for travel - it only coordinates details.

### 3. **Action Execution** (`_execute_travel_options`)

When all details are available, the agent persists the travel options:

```python
async def _execute_travel_options(db: AsyncIOMotorDatabase, decision: AgentDecisionCreate):
    # Fetch the booking task
    task = await db["travel_booking_tasks"].find_one(
        {"booking_task_id": decision.entity_id}
    )
    
    # Extract flight quotes
    quotes = ((task.get("live_flight_search") or {}).get("quotes") or [])
    
    # Create audit record
    audit = {
        "required_items": decision.metadata.get("required_items", []),
        "missing_details": decision.metadata.get("missing_details", []),
        "quote_count": len(quotes),
        "currency": "INR",
        "purchase_status": task.get("status"),
        "purchase_executed": False,  # Always false - agent doesn't purchase
        "updated_at": datetime.utcnow(),
    }
    
    # Persist to database
    await db["travel_booking_tasks"].update_one(
        {"booking_task_id": decision.entity_id},
        {"$set": {"agent_logistics": audit, "updated_at": datetime.utcnow()}}
    )
    
    return {
        "success": True,
        "tool": "persist_travel_options",
        "status": "options_recorded",
        "quote_count": len(quotes),
        "purchase_executed": False
    }
```

### 4. **Travel Supplier Integration**

The system integrates with **Amadeus API** for real-time travel data:

#### **Flight Search**
```python
async def search_amadeus_flights(
    origin_iata: str,       # e.g., "DEL" (Delhi)
    destination_iata: str,  # e.g., "BOM" (Mumbai)
    departure_date: str,    # "2024-03-15"
    return_date: str = "",  # Optional for round-trip
    adults: int = 1,
    currency_code: str = "INR"
) -> List[Dict[str, Any]]
```

**Returns**:
```json
[
  {
    "supplier_offer_id": "1234",
    "total": "5500",
    "currency": "INR",
    "last_ticketing_date": "2024-03-10",
    "validating_airlines": ["AI"],
    "legs": [
      {
        "departure": "2024-03-15T06:00:00",
        "arrival": "2024-03-15T08:30:00",
        "from": "DEL",
        "to": "BOM",
        "stops": 0,
        "carriers": ["AI"]
      }
    ]
  }
]
```

#### **Hotel Search**
```python
async def search_amadeus_hotels_sandbox(
    hotel_ids: List[str],      # From list_amadeus_hotels_by_city_sandbox
    check_in_date: str,
    check_out_date: str,
    adults: int = 1,
    currency_code: str = "INR"
) -> List[Dict[str, Any]]
```

#### **Safety Mechanisms**
- **Sandbox-only by default**: Live bookings require explicit sandbox endpoint
- **No credential exposure**: Raw offers kept server-side
- **Quote-only operations**: Search and pricing, no auto-booking

### 5. **Handoff to Payment Control Agent**

Once travel options are prepared, the **payment_control_agent** takes over:

```python
def _payment_control_decision(task: Dict[str, Any]):
    # Only processes tasks awaiting finance approval
    if task.get("status").lower() not in {
        "awaiting_finance_approval",
        "payment_pending_approval"
    }:
        return None
    
    # Extract quote information
    quotes = task.get("live_flight_search", {}).get("quotes", [])
    quote_total = min([q.get("total_price") for q in quotes if q.get("total_price")])
    
    return AgentDecisionCreate(
        agent_role="payment_control_agent",
        action="payment",  # Triggers PAYMENT_APPROVAL_ACTIONS gate
        decision="Validate the travel request and send it to payment approval queue",
        confidence=0.95 if task.get("client_authorized") else 0.75,
        requires_human=True,  # Always requires human approval
        status="pending_payment_approval",
        metadata={
            "booking_task_id": task["booking_task_id"],
            "lowest_available_flight_quote": quote_total,
            "currency": "INR",
            "payment_gate": True
        }
    )
```

### 6. **Orchestration Loop**

The system runs periodically via the agent worker service:

```
┌─────────────────────────────────────────────────────────────┐
│  Scheduler (Cron/Interval)                                  │
└─────────────────────┬───────────────────────────────────────┘
                      │
                      ▼
┌─────────────────────────────────────────────────────────────┐
│  POST /agents/travel_logistics_agent/run                    │
│  (with internal service token)                              │
└─────────────────────┬───────────────────────────────────────┘
                      │
                      ▼
┌─────────────────────────────────────────────────────────────┐
│  Agent Orchestrator (agent_runtime.py)                      │
│                                                              │
│  1. Query travel_booking_tasks                              │
│  2. Generate decisions (_travel_logistics_decision)         │
│  3. Log decisions to agent_decisions collection             │
│  4. Execute actions (_execute_travel_options)               │
│  5. Update task status                                      │
└─────────────────────┬───────────────────────────────────────┘
                      │
                      ▼
┌─────────────────────────────────────────────────────────────┐
│  Decision Recorded in Database                              │
│                                                              │
│  {                                                           │
│    "agent_role": "travel_logistics_agent",                  │
│    "entity_type": "travel_booking",                         │
│    "entity_id": "BT-12345",                                 │
│    "decision": "Prepare travel options...",                 │
│    "action": "prepare_travel_options",                      │
│    "confidence": 0.9,                                       │
│    "status": "completed",                                   │
│    "metadata": {                                            │
│      "quote_count": 3,                                      │
│      "purchase_executed": false                             │
│    }                                                         │
│  }                                                           │
└─────────────────────────────────────────────────────────────┘
```

## Key Features

### 1. **Automated Detail Collection**
- Tracks missing information (dates, origin, venue)
- Generates specific follow-up actions
- Status: `details_needed`

### 2. **Multi-Source Quote Aggregation**
- Integrates with Amadeus API
- Compares multiple flight options
- Finds best rates automatically

### 3. **Safety-First Design**
```python
PAYMENT_APPROVAL_ACTIONS = {
    "payment",
    "make_payment",
    "process_payment",
    # ... etc
}

# Any action in this set requires human approval
def _requires_human(action: str, confidence: float, explicit: bool = False) -> bool:
    return action in PAYMENT_APPROVAL_ACTIONS
```

### 4. **Deduplication**
```python
# Prevents duplicate decisions for the same task
fingerprint = json.dumps(doc, sort_keys=True, default=str)
doc["_id"] = "agent:" + hashlib.sha256(fingerprint.encode()).hexdigest()
```

### 5. **Status Tracking**
- `details_needed` - Missing required information
- `options_ready` - Quotes prepared, ready for review
- `pending_payment_approval` - Handed off to payment agent
- `completed` - Purchase approved and executed (by payment agent)
- `execution_failed` - Automatic retry by exception_review_agent

## Configuration

### Environment Variables (agent-worker-service)
```env
AGENT_ROLE=travel_logistics_agent
MONGODB_URL=mongodb://127.0.0.1:27017
MONGODB_DB_NAME=trainersync
INTERNAL_SERVICE_TOKEN=<secret>
CORE_API_URL=http://core-api:8001
```

### Amadeus API (trainer-service)
```env
AMADEUS_API_BASE_URL=https://test.api.amadeus.com
AMADEUS_CLIENT_ID=<client_id>
AMADEUS_CLIENT_SECRET=<client_secret>
```

## Database Schema

### travel_booking_tasks
```javascript
{
  _id: ObjectId(),
  booking_task_id: "BT-ABC123",
  requirement_id: "REQ-XYZ789",
  trainer_id: "TR-123456",
  
  // Required items
  ticket_required: true,
  hotel_required: true,
  
  // Essential details
  training_dates: "2024-03-15 to 2024-03-17",
  trainer_origin: "Delhi, India",
  venue_address: "Mumbai, India",
  
  // Flight search results
  live_flight_search: {
    quotes: [
      {
        total_price: 5500,
        currency: "INR",
        legs: [...],
        // ... full Amadeus response
      }
    ],
    searched_at: ISODate("2024-01-15T10:30:00Z")
  },
  
  // Agent coordination record
  agent_logistics: {
    required_items: ["ticket", "hotel"],
    missing_details: [],
    quote_count: 3,
    currency: "INR",
    purchase_status: "awaiting_finance_approval",
    purchase_executed: false,
    updated_at: ISODate("2024-01-15T10:35:00Z")
  },
  
  // Authorization
  client_authorized: true,
  client_authorization_text: "Approved by client via email",
  
  status: "awaiting_finance_approval",
  created_at: ISODate("2024-01-15T09:00:00Z"),
  updated_at: ISODate("2024-01-15T10:35:00Z")
}
```

### agent_decisions
```javascript
{
  _id: "agent:sha256_fingerprint",
  decision_id: "AGD-A1B2C3D4E5",
  
  agent_role: "travel_logistics_agent",
  entity_type: "travel_booking",
  entity_id: "BT-ABC123",
  
  observation: "Travel task is awaiting_finance_approval; requested items: ticket, hotel.",
  decision: "Prepare travel options and route any purchase through payment approval.",
  action: "prepare_travel_options",
  confidence: 0.9,
  reason: "This role coordinates itinerary and accommodation; it never reserves or pays.",
  
  status: "completed",
  decision_status: "options_ready",
  requires_human: false,
  
  metadata: {
    requirement_id: "REQ-XYZ789",
    trainer_id: "TR-123456",
    required_items: ["ticket", "hotel"],
    missing_details: [],
    quote_count: 3,
    currency: "INR",
    purchase_status: "awaiting_finance_approval"
  },
  
  action_execution: {
    success: true,
    tool: "persist_travel_options",
    status: "options_recorded",
    quote_count: 3,
    purchase_executed: false
  },
  
  created_at: ISODate("2024-01-15T10:35:00Z"),
  updated_at: ISODate("2024-01-15T10:35:00Z")
}
```

## API Endpoints

### Run Agent
```http
POST /agents/travel_logistics_agent/run?limit=25&dry_run=false
X-Internal-Service-Token: <token>

Response:
{
  "success": true,
  "agent_role": "travel_logistics_agent",
  "created": 5,
  "executed": 4,
  "pending_payment_approval": 1,
  "decisions": [...]
}
```

### Create Decision (Manual)
```http
POST /decisions
Content-Type: application/json

{
  "agent_role": "travel_logistics_agent",
  "entity_type": "travel_booking",
  "entity_id": "BT-ABC123",
  "observation": "...",
  "decision": "...",
  "action": "prepare_travel_options",
  "confidence": 0.9,
  "metadata": {...}
}
```

### List Decisions
```http
GET /decisions?agent_role=travel_logistics_agent&limit=50

Response:
{
  "success": true,
  "decisions": [...],
  "count": 50
}
```

## Integration Points

### 1. **Email Service**
- Sends clarification requests when details are missing
- Notifies stakeholders of prepared travel options

### 2. **Core API**
- Retrieves requirement details
- Fetches trainer information

### 3. **Trainer Service**
- Accesses Amadeus travel supplier integration
- Retrieves real-time flight and hotel quotes

### 4. **Intelligence Service**
- May enhance location parsing (city names, airports)
- Venue geocoding for distance calculations

### 5. **Payment Control Agent**
- Receives prepared travel options
- Creates human approval gates for purchases

## Error Handling

### Automatic Retry (exception_review_agent)
```python
def _exception_decision(candidate: Any) -> Optional[AgentDecisionCreate]:
    if candidate.get("status") == "execution_failed":
        return AgentDecisionCreate(
            agent_role="exception_review_agent",
            action="record_retryable_failure",
            decision="Record the failure and allow scheduler to retry automatically",
            confidence=0.99
        )
```

### Common Failures
1. **Missing travel dates** → Status: `details_needed`, retry after update
2. **Amadeus API timeout** → Status: `execution_failed`, automatic retry
3. **Invalid IATA codes** → Logged, requires manual correction
4. **No quotes returned** → Logged with diagnostic metadata

## Monitoring & Observability

### Decision Metrics
```python
{
  "created": 10,          # Total decisions created
  "executed": 8,          # Successfully executed actions
  "execution_failed": 1,  # Failed executions (will retry)
  "pending_payment_approval": 1  # Waiting for finance
}
```

### Logs
```python
logger = logging.getLogger(__name__)
# Logs decision generation, execution, and failures
```

### Database Queries
```javascript
// Find all travel logistics decisions
db.agent_decisions.find({
  agent_role: "travel_logistics_agent"
}).sort({ created_at: -1 })

// Find tasks awaiting logistics
db.travel_booking_tasks.find({
  status: { $nin: ["completed", "cancelled"] },
  "agent_logistics": { $exists: false }
})

// Find tasks ready for payment approval
db.travel_booking_tasks.find({
  "agent_logistics.missing_details": [],
  "agent_logistics.quote_count": { $gt: 0 },
  status: "awaiting_finance_approval"
})
```

## Summary

The **travel_logistics_agent** operates as a coordination layer in the TrainerSync system:

✅ **What it does**:
- Monitors travel booking tasks
- Validates required details (dates, origin, venue)
- Retrieves real-time flight and hotel quotes via Amadeus API
- Prepares comprehensive travel options
- Routes to payment approval workflow

❌ **What it doesn't do**:
- Make purchases or reservations
- Handle payment processing
- Override finance approval requirements
- Expose API credentials to clients

🔐 **Safety**:
- All purchase actions require human approval
- Sandbox-only Amadeus integration by default
- Credentials never leave server-side
- Deduplication prevents double-booking
- Automatic retry for transient failures

This end-to-end flow ensures trainer travel logistics are handled efficiently while maintaining financial controls and approval workflows.
