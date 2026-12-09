"""
Test PhonePe Booking Integration
Demonstrates end-to-end flow from travel task to PhonePe payment
"""
import asyncio
from datetime import datetime, timedelta
from pymongo import MongoClient

# MongoDB connection
MONGODB_URL = "mongodb://localhost:27017"
MONGODB_DB_NAME = "trainersync"


async def create_booking_task_with_approval():
    """Create a travel task with payment approval status."""
    client = MongoClient(MONGODB_URL)
    db = client[MONGODB_DB_NAME]
    
    print("=" * 70)
    print("🎯 Creating Travel Booking Task with Payment Approval")
    print("=" * 70)
    print()
    
    # Create trainer first
    trainer = {
        "trainer_id": "TR-PHONEPE-TEST",
        "name": "John Doe",
        "email": "trainer@example.com",
        "phone": "9876543210",
        "location": "Bangalore",
        "status": "active"
    }
    
    db.trainers.update_one(
        {"trainer_id": trainer["trainer_id"]},
        {"$set": trainer},
        upsert=True
    )
    print(f"✅ Created trainer: {trainer['trainer_id']}")
    print(f"   Name: {trainer['name']}")
    print(f"   Phone: {trainer['phone']}")
    print()
    
    # Create travel booking task
    task_id = f"BT-PHONEPE-{int(datetime.now().timestamp())}"
    travel_date = (datetime.now() + timedelta(days=15)).strftime('%Y-%m-%d')
    
    task = {
        "booking_task_id": task_id,
        "requirement_id": "REQ-PHONEPE-TEST",
        "trainer_id": trainer["trainer_id"],
        
        # Booking requirements
        "ticket_required": True,
        "hotel_required": False,
        
        # Travel details - ALL PRESENT
        "training_dates": f"{travel_date} to {(datetime.now() + timedelta(days=17)).strftime('%Y-%m-%d')}",
        "trainer_origin": "Bangalore, India",
        "venue_address": "Mumbai, India",
        
        # Trainer contact for payment
        "trainer_mobile": trainer["phone"],
        "trainer_email": trainer["email"],
        
        # Authorization
        "client_authorized": True,
        "client_authorization_text": "Client approved via email",
        
        # Status: payment_approved to trigger booking
        "status": "payment_approved",
        
        "created_at": datetime.utcnow(),
        "updated_at": datetime.utcnow()
    }
    
    db.travel_booking_tasks.insert_one(task)
    
    print(f"✅ Created travel booking task: {task_id}")
    print(f"   Origin: {task['trainer_origin']}")
    print(f"   Destination: {task['venue_address']}")
    print(f"   Travel Date: {travel_date}")
    print(f"   Status: {task['status']} ⚡")
    print()
    
    print("=" * 70)
    print("🚀 Task created with 'payment_approved' status")
    print("=" * 70)
    print()
    print("Next step: Trigger the agent to execute booking")
    print()
    print("Run:")
    print(f"  docker exec microservices-travel-logistics-agent-1 curl -s -X POST \\")
    print(f'    "http://localhost:8010/api/v1/agent-orchestrator/run?limit=5" \\')
    print(f'    -H "X-Internal-Service-Token: 5e4e201927b50d803f113e71b2f094d3535309fb3ac27207247db2a7743e5d5f"')
    print()
    print("Expected:")
    print("  1. Agent detects task with status='payment_approved'")
    print("  2. Agent decides: execute_booking_with_phonepe")
    print("  3. Agent searches buses")
    print("  4. Agent blocks seats")
    print("  5. Agent initiates PhonePe payment")
    print("  6. PhonePe payment URL generated")
    print("  7. Task updated with payment_url")
    print()
    print(f"Check task status:")
    print(f'  db.travel_booking_tasks.findOne({{booking_task_id: "{task_id}"}})')
    print()
    
    client.close()
    return task_id


async def check_booking_status(task_id):
    """Check the booking status after agent runs."""
    client = MongoClient(MONGODB_URL)
    db = client[MONGODB_DB_NAME]
    
    task = db.travel_booking_tasks.find_one({"booking_task_id": task_id})
    
    if not task:
        print(f"❌ Task {task_id} not found")
        return
    
    print("=" * 70)
    print(f"📊 Booking Status: {task_id}")
    print("=" * 70)
    print()
    
    print(f"Status: {task.get('status')}")
    print(f"Payment Initiated: {task.get('payment_initiated', False)}")
    
    if task.get('payment_transaction_id'):
        print(f"Transaction ID: {task.get('payment_transaction_id')}")
    
    if task.get('payment_url'):
        print()
        print("💳 Payment URL:")
        print(task.get('payment_url'))
        print()
        print("👆 Trainer should click this link to complete payment")
    
    if task.get('payment_amount'):
        print(f"Amount: ₹{task.get('payment_amount')}")
    
    if task.get('bus_booking'):
        bus = task.get('bus_booking')
        print()
        print("🚌 Bus Details:")
        print(f"   Operator: {bus.get('bus_details', {}).get('operator')}")
        print(f"   Type: {bus.get('bus_details', {}).get('bus_type')}")
        print(f"   Seats: {', '.join(bus.get('seats', []))}")
    
    # Check agent decision
    decision = db.agent_decisions.find_one(
        {"entity_id": task_id, "action": "execute_booking_with_phonepe"},
        sort=[("created_at", -1)]
    )
    
    if decision:
        print()
        print("🤖 Agent Decision:")
        print(f"   Action: {decision.get('action')}")
        print(f"   Confidence: {decision.get('confidence')}")
        print(f"   Status: {decision.get('status')}")
        
        execution = decision.get('action_execution', {})
        if execution:
            print()
            print("⚙️ Execution Result:")
            print(f"   Success: {execution.get('success')}")
            print(f"   Tool: {execution.get('tool')}")
            print(f"   Status: {execution.get('status')}")
            if execution.get('transaction_id'):
                print(f"   Transaction: {execution.get('transaction_id')}")
    
    print()
    print("=" * 70)
    
    client.close()


async def main():
    print()
    print("=" * 70)
    print("🎉 PhonePe Booking Integration Test")
    print("=" * 70)
    print()
    
    # Step 1: Create task
    task_id = await create_booking_task_with_approval()
    
    print("⏸️  Waiting for you to run the agent...")
    print()
    input("Press Enter after running the agent command above...")
    
    # Step 2: Check status
    await check_booking_status(task_id)
    
    print()
    print("=" * 70)
    print("✅ Test Complete!")
    print("=" * 70)
    print()
    print("If payment_url is generated, the integration is working!")
    print("Next: Configure real PhonePe credentials to process actual payments")
    print()


if __name__ == "__main__":
    asyncio.run(main())
