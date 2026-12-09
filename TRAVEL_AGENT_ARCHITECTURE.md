# Travel Logistics Agent - System Architecture

## High-Level Architecture

```
┌─────────────────────────────────────────────────────────────────────────┐
│                           TrainerSync Platform                          │
└─────────────────────────────────────────────────────────────────────────┘
                                    │
                    ┌───────────────┼───────────────┐
                    ↓               ↓               ↓
        ┌──────────────────┐ ┌──────────┐ ┌───────────────┐
        │   Core API       │ │  Email   │ │  Scheduler    │
        │   (Requirement   │ │  Service │ │  Service      │
        │    Creation)     │ │          │ │  (Triggers)   │
        └────────┬─────────┘ └──────────┘ └───────┬───────┘
                 │                                 │
                 │ Creates Travel Task             │ Every 15 min
                 ↓                                 ↓
        ┌────────────────────────────────────────────────────────┐
        │              MongoDB: trainersync Database             │
        │                                                         │
        │  Collections:                                          │
        │  • travel_booking_tasks  ← New tasks added here       │
        │  • agent_decisions       ← Agent decisions logged     │
        │  • requirements          ← Source data                │
        │  • trainers              ← Trainer info               │
        └────────────────────┬───────────────────────────────────┘
                             │
                             │ Monitors & Processes
                             ↓
        ┌────────────────────────────────────────────────────────┐
        │      🛫 Travel Logistics Agent (Port 8010)             │
        │                                                         │
        │  Service: travel-logistics-agent                       │
        │  Role: travel_logistics_agent                          │
        │                                                         │
        │  Runtime: shared/agent_runtime.py                      │
        │  Config: services/agent-worker-service/               │
        └───┬─────────────────────────────────────────────────┬──┘
            │                                                  │
            │ Fetches Tasks                                   │ Updates Status
            ↓                                                  ↓
   ┌────────────────────┐                          ┌──────────────────┐
   │ Query:             │                          │ Persist:         │
   │ • status NOT       │                          │ • agent_logistics│
   │   completed        │                          │ • decision       │
   │ • status NOT       │                          │ • status update  │
   │   cancelled        │                          └──────────────────┘
   └────────────────────┘
            │
            │ For each task
            ↓
   ┌──────────────────────────────────────────────────────────────────┐
   │              Decision Generation Phase                           │
   │                                                                  │
   │  Function: _travel_logistics_decision(task)                     │
   │                                                                  │
   │  Checks:                                                         │
   │  1. Required items (ticket_required, hotel_required)            │
   │  2. Essential details:                                           │
   │     • training_dates                                            │
   │     • trainer_origin                                            │
   │     • venue_address                                             │
   │  3. Existing quotes (live_flight_search.quotes)                 │
   └───────────────────────┬──────────────────────────────────────────┘
                           │
                   ┌───────┴────────┐
                   │                │
            Missing Details?   All Details Present?
                   │                │
                   ↓                ↓
       ┌──────────────────┐  ┌──────────────────────┐
       │ Action:          │  │ Action:               │
       │ request_travel   │  │ prepare_travel        │
       │ _details         │  │ _options              │
       │                  │  │                       │
       │ Status:          │  │ Status:               │
       │ details_needed   │  │ options_ready         │
       │                  │  │                       │
       │ Confidence: 0.7  │  │ Confidence: 0.9       │
       └──────────────────┘  └───────┬───────────────┘
                                     │
                                     │ Execute Action
                                     ↓
                        ┌────────────────────────────┐
                        │ _execute_travel_options()  │
                        │                            │
                        │ 1. Fetch task from DB      │
                        │ 2. Extract quotes          │
                        │ 3. Create audit record:    │
                        │    • required_items        │
                        │    • missing_details       │
                        │    • quote_count           │
                        │    • purchase_executed:    │
                        │      false (always!)       │
                        │ 4. Update DB:              │
                        │    agent_logistics field   │
                        └────────────┬───────────────┘
                                     │
                                     ↓
                        ┌────────────────────────────┐
                        │ Database Updated           │
                        │ Status: options_ready      │
                        └────────────┬───────────────┘
                                     │
                                     │ Handoff
                                     ↓
        ┌────────────────────────────────────────────────────────┐
        │      💰 Payment Control Agent                          │
        │                                                         │
        │  Function: _payment_control_decision(task)             │
        │                                                         │
        │  Checks:                                               │
        │  • status == "awaiting_finance_approval"              │
        │  • agent_logistics.quote_count > 0                    │
        │  • client_authorized                                   │
        │                                                         │
        │  Creates:                                              │
        │  • Action: "payment"                                   │
        │  • requires_human: True (ALWAYS)                       │
        │  • Status: pending_payment_approval                    │
        └────────────┬───────────────────────────────────────────┘
                     │
                     ↓
        ┌────────────────────────────┐
        │  Human Approval Required   │
        │                            │
        │  Finance team reviews:     │
        │  • Flight quotes           │
        │  • Hotel costs             │
        │  • Client authorization    │
        │  • Budget compliance       │
        │                            │
        │  Approves or Rejects       │
        └────────────┬───────────────┘
                     │
                     ↓
        ┌────────────────────────────┐
        │  Purchase Executed         │
        │  (Outside agent scope)     │
        │                            │
        │  Status: completed         │
        └────────────────────────────┘
```

## Component Details

### 1. Travel Logistics Agent Service

```
┌─────────────────────────────────────────────────────────────┐
│  Container: travel-logistics-agent                          │
│  Port: 8010                                                 │
│  Language: Python 3.11                                      │
│  Framework: FastAPI                                         │
│                                                             │
│  Environment Variables:                                     │
│  • AGENT_ROLE=travel_logistics_agent                       │
│  • MONGODB_URL=mongodb://mongo:27017                       │
│  • MONGODB_DB_NAME=trainersync                             │
│  • INTERNAL_SERVICE_TOKEN=<secret>                         │
│                                                             │
│  API Endpoints:                                            │
│  • GET  /health                                            │
│  • POST /api/v1/agent-orchestrator/run                     │
│  • GET  /api/v1/agent-orchestrator/decisions              │
│  • POST /api/v1/agent-orchestrator/decisions              │
└─────────────────────────────────────────────────────────────┘
```

### 2. Database Schema

#### travel_booking_tasks Collection

```javascript
{
  // Identity
  _id: ObjectId,
  booking_task_id: "BT-ABC123",
  requirement_id: "REQ-XYZ789",
  trainer_id: "TR-123456",
  
  // Requirements
  ticket_required: Boolean,
  hotel_required: Boolean,
  
  // Essential Details (validated by agent)
  training_dates: String,          // "2024-04-01 to 2024-04-03"
  trainer_origin: String,          // "Bangalore, India"
  venue_address: String,           // "Mumbai, India"
  
  // Flight Search Results (from Amadeus or manual)
  live_flight_search: {
    quotes: [
      {
        total_price: Number,
        currency: String,
        supplier_offer_id: String,
        legs: [
          {
            departure: ISODate,
            arrival: ISODate,
            from: String,         // IATA code
            to: String,           // IATA code
            stops: Number,
            carriers: [String]    // Airline codes
          }
        ]
      }
    ],
    searched_at: ISODate
  },
  
  // Agent Coordination Record (created by travel agent)
  agent_logistics: {
    required_items: [String],       // ["ticket", "hotel"]
    missing_details: [String],      // [] if complete
    quote_count: Number,            // Number of quotes
    currency: String,               // "INR"
    purchase_status: String,        // "options_ready"
    purchase_executed: Boolean,     // Always false (agent never purchases)
    updated_at: ISODate
  },
  
  // Authorization
  client_authorized: Boolean,
  client_authorization_text: String,
  
  // Status Tracking
  status: String,
  /*
    Possible statuses:
    • "awaiting_logistics_coordination" - New task
    • "details_needed" - Missing info
    • "options_ready" - Agent prepared options
    • "awaiting_finance_approval" - Ready for payment agent
    • "pending_payment_approval" - Payment agent gate created
    • "completed" - Purchase done
    • "cancelled" - Task cancelled
  */
  
  created_at: ISODate,
  updated_at: ISODate
}
```

#### agent_decisions Collection

```javascript
{
  // Identity (SHA-256 fingerprint for deduplication)
  _id: "agent:sha256_hash",
  decision_id: "AGD-A1B2C3D4E5",
  
  // Agent Info
  agent_role: "travel_logistics_agent",
  entity_type: "travel_booking",
  entity_id: "BT-ABC123",
  
  // Decision Details
  observation: String,              // What the agent observed
  decision: String,                 // What the agent decided
  action: String,                   // Action to take
  confidence: Number,               // 0.0 - 1.0
  reason: String,                   // Why this decision
  
  // Status
  status: String,
  /*
    • "planned" - Decision created
    • "completed" - Action executed successfully
    • "execution_failed" - Action failed (will retry)
    • "pending_payment_approval" - Waiting for human
  */
  
  decision_status: String,          // Original requested status
  requires_human: Boolean,          // True for payment actions
  
  // Metadata (varies by decision type)
  metadata: {
    requirement_id: String,
    trainer_id: String,
    required_items: [String],
    missing_details: [String],
    quote_count: Number,
    currency: String,
    purchase_status: String
  },
  
  // Execution Result
  action_execution: {
    success: Boolean,
    tool: String,                   // Tool used
    status: String,                 // Execution status
    quote_count: Number,
    purchase_executed: Boolean      // Always false
  },
  
  created_at: ISODate,
  updated_at: ISODate
}
```

### 3. Agent Tools & Actions

```
┌──────────────────────────────────────────────────────────────┐
│  Agent Tool Registry (from agent_runtime.py)                 │
│                                                              │
│  AGENT_TOOLS = {                                            │
│    "travel_logistics_agent": [                              │
│      "record_agent_decision",        ← Log decision to DB   │
│      "persist_travel_options"        ← Save options to task │
│    ]                                                         │
│  }                                                           │
│                                                              │
│  ACTION_TOOL = {                                            │
│    "prepare_travel_options": "persist_travel_options",      │
│    "request_travel_details": "record_agent_decision"        │
│  }                                                           │
└──────────────────────────────────────────────────────────────┘
```

### 4. Travel Supplier Integration

```
┌──────────────────────────────────────────────────────────────┐
│  Amadeus API Integration                                     │
│  (trainer-service/app/travel_supplier.py)                    │
│                                                              │
│  Functions:                                                  │
│  • search_amadeus_flights()      - Search flights           │
│  • search_amadeus_hotels()       - Search hotels            │
│  • list_amadeus_hotels_by_city() - Get hotel IDs            │
│  • book_amadeus_flight_sandbox() - Sandbox booking only     │
│  • book_amadeus_hotel_sandbox()  - Sandbox booking only     │
│                                                              │
│  Safety:                                                     │
│  • Sandbox-only by default                                  │
│  • Live booking disabled via _require_sandbox_for_booking() │
│  • Credentials never exposed to clients                     │
│  • Raw offers kept server-side                              │
└──────────────────────────────────────────────────────────────┘

Amadeus API Call Flow:
  1. Get OAuth token (_amadeus_token)
  2. Search flights/hotels with token
  3. Return summary (hide credentials)
  4. Keep raw offer server-side
  5. Use for pricing/ordering later
```

### 5. Safety & Control Mechanisms

```
┌──────────────────────────────────────────────────────────────┐
│  Payment Approval Gate                                       │
│                                                              │
│  PAYMENT_APPROVAL_ACTIONS = {                               │
│    "payment",                                               │
│    "make_payment",                                          │
│    "process_payment",                                       │
│    "pay_vendor",                                            │
│    "refund",                                                │
│    "payout",                                                │
│    ...                                                      │
│  }                                                           │
│                                                              │
│  def _requires_human(action, confidence):                   │
│    return action in PAYMENT_APPROVAL_ACTIONS                │
│    # Always returns True for payment actions                │
│                                                              │
│  Result:                                                     │
│  • No automatic purchases                                   │
│  • Human approval required                                  │
│  • Finance team has final say                               │
└──────────────────────────────────────────────────────────────┘

┌──────────────────────────────────────────────────────────────┐
│  Deduplication                                               │
│                                                              │
│  def _log_decision(db, payload, deduplicate=True):          │
│    if deduplicate:                                          │
│      fingerprint = json.dumps(doc, sort_keys=True)         │
│      doc["_id"] = "agent:" + sha256(fingerprint)           │
│    try:                                                     │
│      await db.agent_decisions.insert_one(doc)              │
│    except DuplicateKeyError:                               │
│      return None  # Already exists                         │
│                                                              │
│  Result:                                                     │
│  • Same decision never created twice                        │
│  • Prevents duplicate bookings                              │
│  • Safe for concurrent runs                                 │
└──────────────────────────────────────────────────────────────┘

┌──────────────────────────────────────────────────────────────┐
│  Automatic Retry (exception_review_agent)                    │
│                                                              │
│  If action execution fails:                                  │
│  1. Status set to "execution_failed"                        │
│  2. Exception review agent detects failure                   │
│  3. Creates retry decision                                   │
│  4. Scheduler retries automatically                          │
│  5. Bounded retry attempts prevent infinite loops            │
│                                                              │
│  Result:                                                     │
│  • Transient failures recovered automatically                │
│  • No manual intervention needed                             │
│  • Persistent failures escalated                             │
└──────────────────────────────────────────────────────────────┘
```

## Data Flow Sequence

```
1. Requirement Created (Core API)
   │
   ↓
2. Travel Task Created
   {
     booking_task_id: "BT-123",
     status: "awaiting_logistics_coordination",
     training_dates: "2024-04-01 to 2024-04-03",
     trainer_origin: "Bangalore",
     venue_address: "Mumbai"
   }
   │
   ↓
3. Scheduler Triggers Agent (every 15 min)
   POST /api/v1/agent-orchestrator/run
   │
   ↓
4. Agent Queries Database
   db.travel_booking_tasks.find({
     status: { $nin: ["completed", "cancelled"] }
   })
   │
   ↓
5. Agent Makes Decision
   _travel_logistics_decision(task)
   → All details present
   → Action: prepare_travel_options
   → Confidence: 0.9
   │
   ↓
6. Agent Logs Decision
   db.agent_decisions.insert_one({
     decision_id: "AGD-XYZ",
     action: "prepare_travel_options",
     status: "planned"
   })
   │
   ↓
7. Agent Executes Action
   _execute_travel_options(decision)
   → Creates agent_logistics record
   → Updates task status
   │
   ↓
8. Task Updated
   {
     agent_logistics: {
       quote_count: 3,
       missing_details: [],
       purchase_executed: false
     },
     status: "options_ready"
   }
   │
   ↓
9. Payment Agent Triggered
   _payment_control_decision(task)
   → Creates payment approval gate
   → requires_human: true
   │
   ↓
10. Human Approval
    Finance team reviews and approves
    │
    ↓
11. Purchase Executed (outside agent)
    Status: completed
```

## Monitoring & Observability

```
┌──────────────────────────────────────────────────────────────┐
│  Logs                                                        │
│  • docker-compose logs -f travel-logistics-agent             │
│  • Agent startup and configuration                           │
│  • Decision generation and execution                         │
│  • Errors and warnings                                       │
└──────────────────────────────────────────────────────────────┘

┌──────────────────────────────────────────────────────────────┐
│  Health Check                                                │
│  GET /health                                                 │
│  {                                                           │
│    "status": "ok",                                          │
│    "service": "travel-logistics-agent",                     │
│    "agent_role": "travel_logistics_agent"                   │
│  }                                                           │
└──────────────────────────────────────────────────────────────┘

┌──────────────────────────────────────────────────────────────┐
│  Metrics (from /run response)                                │
│  {                                                           │
│    "success": true,                                         │
│    "created": 5,          # Decisions created              │
│    "executed": 4,         # Actions executed               │
│    "execution_failed": 0, # Failed executions              │
│    "pending_payment_approval": 1  # Awaiting human         │
│  }                                                           │
└──────────────────────────────────────────────────────────────┘

┌──────────────────────────────────────────────────────────────┐
│  Database Queries                                            │
│  • Pending tasks:                                           │
│    db.travel_booking_tasks.count({                          │
│      status: { $nin: ["completed", "cancelled"] }           │
│    })                                                        │
│                                                              │
│  • Recent decisions:                                        │
│    db.agent_decisions.find({                                │
│      agent_role: "travel_logistics_agent"                   │
│    }).sort({ created_at: -1 })                             │
│                                                              │
│  • Failed executions:                                       │
│    db.agent_decisions.find({                                │
│      status: "execution_failed"                             │
│    })                                                        │
└──────────────────────────────────────────────────────────────┘
```

## Summary

The Travel Logistics Agent is a **coordination layer** that:

✅ **Validates** travel booking requirements  
✅ **Collects** flight and hotel quotes  
✅ **Prepares** options for approval  
✅ **Routes** to payment control  
✅ **Requires** human approval for purchases  
✅ **Never** executes transactions automatically  

It operates as one of 10 specialized agents in the TrainerSync platform, each with a specific role and limited scope, ensuring safety through separation of concerns and explicit approval gates.
