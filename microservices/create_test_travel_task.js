// MongoDB script to create a test travel booking task
// Run with: docker exec ts-mongo mongosh trainersync /app/create_test_travel_task.js

// Create a test travel booking task
db.travel_booking_tasks.insertOne({
  booking_task_id: "BT-TEST-" + Date.now(),
  requirement_id: "REQ-TEST-001",
  trainer_id: "TR-TEST-001",
  
  // Required items
  ticket_required: true,
  hotel_required: true,
  
  // All details present
  training_dates: "2024-04-15 to 2024-04-17",
  trainer_origin: "Delhi, India",
  venue_address: "Mumbai, India",
  
  // Mock flight quotes
  live_flight_search: {
    quotes: [
      {
        total_price: 5500,
        currency: "INR",
        supplier_offer_id: "MOCK-001",
        legs: [{
          departure: new Date("2024-04-15T06:00:00Z").toISOString(),
          arrival: new Date("2024-04-15T08:30:00Z").toISOString(),
          from: "DEL",
          to: "BOM",
          stops: 0,
          carriers: ["AI"]
        }]
      },
      {
        total_price: 4800,
        currency: "INR",
        supplier_offer_id: "MOCK-002",
        legs: [{
          departure: new Date("2024-04-15T07:00:00Z").toISOString(),
          arrival: new Date("2024-04-15T09:30:00Z").toISOString(),
          from: "DEL",
          to: "BOM",
          stops: 0,
          carriers: ["6E"]
        }]
      }
    ],
    searched_at: new Date()
  },
  
  client_authorized: true,
  client_authorization_text: "Approved via email",
  
  status: "awaiting_logistics_coordination",
  created_at: new Date(),
  updated_at: new Date()
});

print("✅ Created test travel booking task!");
print("   Booking ID: BT-TEST-" + Date.now());
print("   Status: awaiting_logistics_coordination");
print("   Flight quotes: 2");
print("");
print("Now run the agent:");
print('  docker exec microservices-travel-logistics-agent-1 curl -s -X POST "http://localhost:8010/api/v1/agent-orchestrator/run?limit=5" -H "X-Internal-Service-Token: 5e4e201927b50d803f113e71b2f094d3535309fb3ac27207247db2a7743e5d5f"');
