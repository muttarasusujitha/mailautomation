"""
Test script for the travel logistics agent.
Tests the complete end-to-end flow without requiring Amadeus credentials.
"""
import asyncio
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from motor.motor_asyncio import AsyncIOMotorClient
from bson import ObjectId


# MongoDB connection
MONGODB_URL = "mongodb://localhost:27017"
MONGODB_DB_NAME = "trainersync"


async def setup_test_data():
    """Create test travel booking tasks in the database."""
    client = AsyncIOMotorClient(MONGODB_URL)
    db = client[MONGODB_DB_NAME]
    
    print("🔧 Setting up test data...")
    
    # Test Case 1: Complete travel task (all details present)
    complete_task = {
        "booking_task_id": "BT-TEST-001",
        "requirement_id": "REQ-TEST-001",
        "trainer_id": "TR-TEST-001",
        
        # Required items
        "ticket_required": True,
        "hotel_required": True,
        
        # Essential details (all present)
        "training_dates": f"{(datetime.now() + timedelta(days=30)).strftime('%Y-%m-%d')} to {(datetime.now() + timedelta(days=32)).strftime('%Y-%m-%d')}",
        "trainer_origin": "Delhi, India",
        "venue_address": "Mumbai, India",
        
        # Mock flight search results
        "live_flight_search": {
            "quotes": [
                {
                    "total_price": 5500,
                    "currency": "INR",
                    "supplier_offer_id": "MOCK-OFFER-001",
                    "legs": [
                        {
                            "departure": (datetime.now() + timedelta(days=30)).isoformat(),
                            "arrival": (datetime.now() + timedelta(days=30, hours=2)).isoformat(),
                            "from": "DEL",
                            "to": "BOM",
                            "stops": 0,
                            "carriers": ["AI"]
                        }
                    ]
                },
                {
                    "total_price": 6200,
                    "currency": "INR",
                    "supplier_offer_id": "MOCK-OFFER-002",
                    "legs": [
                        {
                            "departure": (datetime.now() + timedelta(days=30, hours=1)).isoformat(),
                            "arrival": (datetime.now() + timedelta(days=30, hours=3)).isoformat(),
                            "from": "DEL",
                            "to": "BOM",
                            "stops": 0,
                            "carriers": ["6E"]
                        }
                    ]
                },
                {
                    "total_price": 4800,
                    "currency": "INR",
                    "supplier_offer_id": "MOCK-OFFER-003",
                    "legs": [
                        {
                            "departure": (datetime.now() + timedelta(days=30, hours=3)).isoformat(),
                            "arrival": (datetime.now() + timedelta(days=30, hours=5, minutes=30)).isoformat(),
                            "from": "DEL",
                            "to": "BOM",
                            "stops": 1,
                            "carriers": ["SG"]
                        }
                    ]
                }
            ],
            "searched_at": datetime.utcnow()
        },
        
        # Authorization
        "client_authorized": True,
        "client_authorization_text": "Approved by client via email on " + datetime.now().strftime('%Y-%m-%d'),
        
        "status": "awaiting_logistics_coordination",
        "created_at": datetime.utcnow(),
        "updated_at": datetime.utcnow()
    }
    
    # Test Case 2: Incomplete travel task (missing details)
    incomplete_task = {
        "booking_task_id": "BT-TEST-002",
        "requirement_id": "REQ-TEST-002",
        "trainer_id": "TR-TEST-002",
        
        # Required items
        "ticket_required": True,
        "hotel_required": False,
        
        # Essential details (missing venue_address)
        "training_dates": f"{(datetime.now() + timedelta(days=15)).strftime('%Y-%m-%d')} to {(datetime.now() + timedelta(days=17)).strftime('%Y-%m-%d')}",
        "trainer_origin": "Bangalore, India",
        # "venue_address": "",  # MISSING
        
        "status": "details_needed",
        "created_at": datetime.utcnow(),
        "updated_at": datetime.utcnow()
    }
    
    # Test Case 3: Ready for payment approval
    payment_ready_task = {
        "booking_task_id": "BT-TEST-003",
        "requirement_id": "REQ-TEST-003",
        "trainer_id": "TR-TEST-003",
        
        # Required items
        "ticket_required": True,
        "hotel_required": True,
        
        # All details present
        "training_dates": f"{(datetime.now() + timedelta(days=45)).strftime('%Y-%m-%d')} to {(datetime.now() + timedelta(days=47)).strftime('%Y-%m-%d')}",
        "trainer_origin": "Pune, India",
        "venue_address": "Hyderabad, India",
        
        # Flight quotes
        "live_flight_search": {
            "quotes": [
                {
                    "total_price": 7200,
                    "currency": "INR",
                    "supplier_offer_id": "MOCK-OFFER-004",
                    "legs": [
                        {
                            "departure": (datetime.now() + timedelta(days=45)).isoformat(),
                            "arrival": (datetime.now() + timedelta(days=45, hours=1, minutes=30)).isoformat(),
                            "from": "PNQ",
                            "to": "HYD",
                            "stops": 0,
                            "carriers": ["6E"]
                        }
                    ]
                }
            ],
            "searched_at": datetime.utcnow()
        },
        
        # Logistics already coordinated
        "agent_logistics": {
            "required_items": ["ticket", "hotel"],
            "missing_details": [],
            "quote_count": 1,
            "currency": "INR",
            "purchase_status": "options_ready",
            "purchase_executed": False,
            "updated_at": datetime.utcnow()
        },
        
        "client_authorized": True,
        "client_authorization_text": "Client approved travel budget",
        
        "status": "awaiting_finance_approval",
        "created_at": datetime.utcnow(),
        "updated_at": datetime.utcnow()
    }
    
    # Insert test tasks
    tasks = [complete_task, incomplete_task, payment_ready_task]
    
    for task in tasks:
        # Update if exists, insert if not
        result = await db.travel_booking_tasks.update_one(
            {"booking_task_id": task["booking_task_id"]},
            {"$set": task},
            upsert=True
        )
        status = "✅ Updated" if result.matched_count > 0 else "✨ Created"
        print(f"  {status} task: {task['booking_task_id']} (status: {task['status']})")
    
    client.close()
    print("✅ Test data setup complete!\n")
    return tasks


async def test_agent_decision_logic():
    """Test the agent's decision-making logic directly."""
    print("🧪 Testing agent decision logic...\n")
    
    # Import agent functions
    sys.path.insert(0, str(Path(__file__).parent.parent / "shared"))
    from agent_runtime import _travel_logistics_decision, _payment_control_decision
    
    client = AsyncIOMotorClient(MONGODB_URL)
    db = client[MONGODB_DB_NAME]
    
    # Fetch test tasks
    tasks = await db.travel_booking_tasks.find(
        {"booking_task_id": {"$regex": "^BT-TEST-"}}
    ).to_list(10)
    
    print(f"Found {len(tasks)} test tasks\n")
    
    for task in tasks:
        print(f"📋 Task: {task['booking_task_id']}")
        print(f"   Status: {task.get('status')}")
        print(f"   Trainer: {task.get('trainer_id')}")
        print(f"   Origin: {task.get('trainer_origin', 'N/A')}")
        print(f"   Venue: {task.get('venue_address', 'N/A')}")
        
        # Test travel logistics decision
        travel_decision = _travel_logistics_decision(task)
        
        if travel_decision:
            print(f"\n   🤖 Travel Logistics Agent Decision:")
            print(f"      Action: {travel_decision.action}")
            print(f"      Decision: {travel_decision.decision}")
            print(f"      Confidence: {travel_decision.confidence}")
            print(f"      Status: {travel_decision.status}")
            
            missing = travel_decision.metadata.get("missing_details", [])
            if missing:
                print(f"      ⚠️  Missing: {', '.join(missing)}")
            else:
                print(f"      ✅ All details present")
                print(f"      📊 Quote count: {travel_decision.metadata.get('quote_count', 0)}")
        
        # Test payment control decision
        payment_decision = _payment_control_decision(task)
        
        if payment_decision:
            print(f"\n   💰 Payment Control Agent Decision:")
            print(f"      Action: {payment_decision.action}")
            print(f"      Decision: {payment_decision.decision}")
            print(f"      Requires Human: {payment_decision.requires_human}")
            print(f"      Status: {payment_decision.status}")
            
            lowest_quote = payment_decision.metadata.get("lowest_available_flight_quote")
            if lowest_quote:
                print(f"      💵 Lowest quote: ₹{lowest_quote}")
        
        print("\n" + "="*70 + "\n")
    
    client.close()


async def run_agent_orchestrator():
    """Simulate running the agent orchestrator."""
    print("🚀 Running agent orchestrator simulation...\n")
    
    client = AsyncIOMotorClient(MONGODB_URL)
    db = client[MONGODB_DB_NAME]
    
    # Import orchestrator
    sys.path.insert(0, str(Path(__file__).parent.parent / "shared"))
    from agent_runtime import (
        _travel_logistics_decision,
        _payment_control_decision,
        _execute_travel_options,
        _log_decision
    )
    
    # Fetch travel tasks
    tasks = await db.travel_booking_tasks.find(
        {
            "booking_task_id": {"$regex": "^BT-TEST-"},
            "status": {"$nin": ["completed", "cancelled"]}
        }
    ).to_list(10)
    
    decisions_created = 0
    decisions_executed = 0
    
    for task in tasks:
        print(f"📋 Processing task: {task['booking_task_id']}")
        
        # Generate travel logistics decision
        travel_decision = _travel_logistics_decision(task)
        
        if travel_decision:
            # Log decision to database
            logged_decision = await _log_decision(db, travel_decision, deduplicate=True)
            
            if logged_decision:
                decisions_created += 1
                print(f"   ✅ Created decision: {logged_decision.get('decision_id')}")
                print(f"      Action: {travel_decision.action}")
                
                # Execute action if it's prepare_travel_options
                if travel_decision.action == "prepare_travel_options":
                    execution_result = await _execute_travel_options(db, travel_decision)
                    
                    if execution_result.get("success"):
                        decisions_executed += 1
                        print(f"   ✅ Executed successfully")
                        print(f"      Tool: {execution_result.get('tool')}")
                        print(f"      Status: {execution_result.get('status')}")
                        print(f"      Quotes: {execution_result.get('quote_count', 0)}")
                        
                        # Update decision status
                        await db.agent_decisions.update_one(
                            {"decision_id": logged_decision["decision_id"]},
                            {
                                "$set": {
                                    "action_execution": execution_result,
                                    "status": "completed",
                                    "updated_at": datetime.utcnow()
                                }
                            }
                        )
                    else:
                        print(f"   ❌ Execution failed: {execution_result.get('status')}")
            else:
                print(f"   ⏭️  Decision already exists (deduplicated)")
        
        # Check if ready for payment approval
        payment_decision = _payment_control_decision(task)
        
        if payment_decision:
            logged_payment = await _log_decision(db, payment_decision, deduplicate=True)
            
            if logged_payment:
                print(f"   💰 Payment approval required")
                print(f"      Decision: {logged_payment.get('decision_id')}")
                print(f"      Status: {logged_payment.get('status')}")
        
        print()
    
    print("="*70)
    print(f"✅ Orchestrator run complete!")
    print(f"   Decisions created: {decisions_created}")
    print(f"   Actions executed: {decisions_executed}")
    print("="*70 + "\n")
    
    client.close()


async def view_agent_decisions():
    """View all agent decisions related to travel."""
    print("📊 Agent Decisions Report\n")
    
    client = AsyncIOMotorClient(MONGODB_URL)
    db = client[MONGODB_DB_NAME]
    
    # Fetch travel logistics decisions
    travel_decisions = await db.agent_decisions.find(
        {"agent_role": "travel_logistics_agent"}
    ).sort("created_at", -1).limit(10).to_list(10)
    
    print(f"🛫 Travel Logistics Agent Decisions ({len(travel_decisions)})")
    print("="*70)
    
    for decision in travel_decisions:
        print(f"\n📌 {decision.get('decision_id')}")
        print(f"   Entity: {decision.get('entity_type')} - {decision.get('entity_id')}")
        print(f"   Decision: {decision.get('decision')}")
        print(f"   Action: {decision.get('action')}")
        print(f"   Status: {decision.get('status')}")
        print(f"   Confidence: {decision.get('confidence')}")
        
        execution = decision.get("action_execution", {})
        if execution:
            print(f"   Execution: {execution.get('status', 'N/A')}")
            if execution.get("quote_count"):
                print(f"   Quotes: {execution.get('quote_count')}")
    
    # Fetch payment control decisions
    payment_decisions = await db.agent_decisions.find(
        {"agent_role": "payment_control_agent"}
    ).sort("created_at", -1).limit(10).to_list(10)
    
    print(f"\n\n💰 Payment Control Agent Decisions ({len(payment_decisions)})")
    print("="*70)
    
    for decision in payment_decisions:
        print(f"\n📌 {decision.get('decision_id')}")
        print(f"   Entity: {decision.get('entity_type')} - {decision.get('entity_id')}")
        print(f"   Decision: {decision.get('decision')}")
        print(f"   Requires Human: {decision.get('requires_human')}")
        print(f"   Status: {decision.get('status')}")
        
        metadata = decision.get("metadata", {})
        if metadata.get("lowest_available_flight_quote"):
            print(f"   Lowest Quote: ₹{metadata.get('lowest_available_flight_quote')}")
    
    print("\n" + "="*70 + "\n")
    
    client.close()


async def cleanup_test_data():
    """Remove test data."""
    print("🧹 Cleaning up test data...")
    
    client = AsyncIOMotorClient(MONGODB_URL)
    db = client[MONGODB_DB_NAME]
    
    # Remove test tasks
    result1 = await db.travel_booking_tasks.delete_many(
        {"booking_task_id": {"$regex": "^BT-TEST-"}}
    )
    print(f"   Removed {result1.deleted_count} test travel tasks")
    
    # Remove test decisions
    result2 = await db.agent_decisions.delete_many(
        {"entity_id": {"$regex": "^BT-TEST-"}}
    )
    print(f"   Removed {result2.deleted_count} test agent decisions")
    
    client.close()
    print("✅ Cleanup complete!\n")


async def main():
    """Main test flow."""
    print("\n" + "="*70)
    print("🧪 TRAVEL LOGISTICS AGENT TEST SUITE")
    print("="*70 + "\n")
    
    try:
        # 1. Setup test data
        await setup_test_data()
        
        # 2. Test decision logic
        await test_agent_decision_logic()
        
        # 3. Run orchestrator
        await run_agent_orchestrator()
        
        # 4. View results
        await view_agent_decisions()
        
        print("✅ All tests completed successfully!\n")
        
    except Exception as e:
        print(f"\n❌ Error during testing: {e}")
        import traceback
        traceback.print_exc()
    
    # Ask if user wants to cleanup
    print("\n" + "="*70)
    cleanup = input("Do you want to cleanup test data? (y/n): ").strip().lower()
    
    if cleanup == 'y':
        await cleanup_test_data()
    else:
        print("Test data preserved for manual inspection.\n")


if __name__ == "__main__":
    asyncio.run(main())
