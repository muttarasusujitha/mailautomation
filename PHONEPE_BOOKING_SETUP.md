# 🎯 PhonePe Travel Booking - Complete Setup Guide

## Overview

Your travel agent now supports **REAL BOOKINGS** with **PhonePe payments** for:
- ✈️ **Flights** (via Amadeus API)
- 🚌 **Buses** (RedBus/AbhiBus integration)
- 🏨 **Hotels** (future)

## 🚀 What's New

### Files Created:
1. **`phonepe_payment.py`** - PhonePe payment gateway integration
2. **`bus_booking.py`** - Bus booking system (RedBus API)
3. **`travel_booking_executor.py`** - Booking execution with payment
4. **`routes/travel_booking.py`** - API endpoints for bookings

### Complete Booking Flow:
```
Travel Task Created
       ↓
Agent Searches Options (Flight/Bus)
       ↓
Agent Blocks Seats/Flight
       ↓
Agent Initiates PhonePe Payment
       ↓
User Completes Payment on PhonePe
       ↓
PhonePe Sends Callback
       ↓
Agent Confirms Booking
       ↓
Ticket Generated (PNR/Booking Reference)
```

---

## 📋 Step 1: Get PhonePe Credentials

### Register with PhonePe for Business

1. **Visit**: https://www.phonepe.com/business-solutions/payment-gateway/
2. **Sign Up** for a merchant account
3. **Get Your Credentials**:
   - Merchant ID
   - Salt Key
   - Salt Index

### For Testing (Sandbox):
- PhonePe provides a **UAT (sandbox) environment**
- Test credentials are provided during onboarding
- Sandbox URL: `https://api-preprod.phonepe.com/apis/pg-sandbox`

---

## 🔧 Step 2: Configure Environment Variables

Add these to `microservices/.env`:

```env
# PhonePe Payment Gateway
PHONEPE_MERCHANT_ID=M12345678901234
PHONEPE_SALT_KEY=your_salt_key_here
PHONEPE_SALT_INDEX=1
PHONEPE_BASE_URL=https://api-preprod.phonepe.com/apis/pg-sandbox

# For Production (after testing):
# PHONEPE_BASE_URL=https://api.phonepe.com/apis/hermes

# Amadeus Travel API (for flights)
AMADEUS_CLIENT_ID=your_amadeus_client_id
AMADEUS_CLIENT_SECRET=your_amadeus_secret
AMADEUS_API_BASE_URL=https://test.api.amadeus.com

# RedBus API (for bus bookings) - Optional
REDBUS_API_KEY=your_redbus_api_key
REDBUS_API_URL=https://api.redbus.in
```

---

## 🛠️ Step 3: Update Trainer Service Configuration

Add to `microservices/services/trainer-service/app/config.py`:

```python
class Settings(BaseSettings):
    # Existing settings...
    
    # PhonePe Payment
    PHONEPE_MERCHANT_ID: str = ""
    PHONEPE_SALT_KEY: str = ""
    PHONEPE_SALT_INDEX: str = "1"
    PHONEPE_BASE_URL: str = "https://api-preprod.phonepe.com/apis/pg-sandbox"
    
    # Travel APIs
    AMADEUS_CLIENT_ID: str = ""
    AMADEUS_CLIENT_SECRET: str = ""
    AMADEUS_API_BASE_URL: str = "https://test.api.amadeus.com"
    
    REDBUS_API_KEY: str = ""
    REDBUS_API_URL: str = "https://api.redbus.in"
```

---

## 🚀 Step 4: Add Routes to Main App

Update `microservices/services/trainer-service/app/main.py`:

```python
from fastapi import FastAPI
from app.routes import travel_booking

app = FastAPI()

# Add travel booking routes
app.include_router(
    travel_booking.router,
    prefix="/api/v1/travel",
    tags=["travel-booking"]
)
```

---

## 🧪 Step 5: Test the Integration

### Test 1: Search Buses
```powershell
curl "http://localhost:8004/api/v1/travel/buses/search?origin=Bangalore&destination=Mumbai&travel_date=2024-04-15&passengers=1"
```

Expected response:
```json
{
  "success": true,
  "count": 3,
  "buses": [
    {
      "bus_id": "BUS-001",
      "operator": "VRL Travels",
      "bus_type": "AC Sleeper",
      "departure_time": "2024-04-15T22:00:00",
      "price_per_seat": 800,
      "available_seats": 15
    }
  ]
}
```

### Test 2: Initiate Bus Booking
```powershell
$body = @{
    booking_task_id = "BT-TEST-001"
    auto_select_cheapest = $true
    initiate_payment = $true
} | ConvertTo-Json

curl -X POST "http://localhost:8004/api/v1/travel/bookings/bus/initiate" `
  -H "Content-Type: application/json" `
  -d $body
```

Expected response:
```json
{
  "success": true,
  "booking_id": "BT-TEST-001",
  "booking_type": "bus",
  "transaction_id": "TXN-BT-TEST-001-ABC123",
  "payment_url": "https://mercury-t2.phonepe.com/transact/pg?token=...",
  "amount": 800,
  "message": "Bus seats blocked. Complete payment to confirm.",
  "next_step": "COMPLETE_PAYMENT"
}
```

### Test 3: Complete Payment Flow

1. **User clicks payment URL** → Opens PhonePe payment page
2. **User completes payment** → PhonePe processes
3. **PhonePe sends callback** → Your API receives it
4. **Booking confirmed** → Ticket generated

---

## 📊 Database Schema Updates

### travel_booking_tasks (Updated)

```javascript
{
  // Existing fields...
  booking_task_id: "BT-TEST-001",
  
  // New payment fields
  payment_initiated: true,
  payment_transaction_id: "TXN-BT-TEST-001-ABC123",
  payment_url: "https://mercury-t2.phonepe.com/transact/pg?token=...",
  payment_amount: 800,
  payment_status: "INITIATED",  // INITIATED, SUCCESS, FAILED
  payment_completed_at: ISODate("2024-01-15T10:35:00Z"),
  
  // Bus booking details
  bus_booking: {
    block_id: "BLOCK-BUS-001-12345",
    bus_details: {
      operator: "VRL Travels",
      bus_type: "AC Sleeper",
      departure: "2024-04-15T22:00:00",
      arrival: "2024-04-16T06:00:00"
    },
    seats: ["1A", "1B"],
    passengers: [{...}]
  },
  
  // Booking confirmation
  pnr: "BUS20240115123456",
  status: "confirmed",  // awaiting_payment, confirmed, cancelled
  confirmed_at: ISODate("2024-01-15T10:40:00Z"),
  
  // Ticket details
  ticket_url: "https://meetclahan.shop/tickets/BUS20240115123456"
}
```

---

## 🔄 Complete End-to-End Flow

### Automated Booking Flow:

```python
# 1. Travel agent detects task
task = {
    "booking_task_id": "BT-REAL-001",
    "trainer_origin": "Bangalore",
    "venue_address": "Mumbai",
    "training_dates": "2024-04-15 to 2024-04-17",
    "ticket_required": true
}

# 2. Agent searches buses
buses = search_buses("Bangalore", "Mumbai", "2024-04-15")

# 3. Agent selects cheapest option
selected_bus = min(buses, key=lambda x: x['price_per_seat'])

# 4. Agent blocks seats
block_result = block_seats(selected_bus['bus_id'], ["1A"])

# 5. Agent initiates PhonePe payment
payment = initiate_phonepe_payment(
    amount=800,
    booking_id="BT-REAL-001",
    user_mobile="9876543210"
)

# 6. Send payment link to trainer
send_email(
    to=trainer.email,
    subject="Complete Payment for Travel Booking",
    body=f"Click here to pay: {payment['payment_url']}"
)

# 7. Wait for PhonePe callback
# (PhonePe calls /api/v1/travel/payment/callback)

# 8. On payment success, confirm booking
confirmation = confirm_bus_booking(
    block_id=block_result['block_id'],
    payment_transaction_id=payment['transaction_id']
)

# 9. Send ticket to trainer
send_email(
    to=trainer.email,
    subject="Travel Ticket Confirmed",
    body=f"PNR: {confirmation['pnr']}\nDownload: {confirmation['ticket_url']}"
)
```

---

## 🎯 API Endpoints

### 1. Search Buses
```http
GET /api/v1/travel/buses/search
?origin=Bangalore&destination=Mumbai&travel_date=2024-04-15&passengers=1
```

### 2. Search Flights
```http
GET /api/v1/travel/flights/search
?origin=BLR&destination=BOM&departure_date=2024-04-15&adults=1
```

### 3. Initiate Bus Booking
```http
POST /api/v1/travel/bookings/bus/initiate
{
  "booking_task_id": "BT-TEST-001",
  "auto_select_cheapest": true,
  "initiate_payment": true
}
```

### 4. Initiate Flight Booking
```http
POST /api/v1/travel/bookings/flight/initiate
{
  "booking_task_id": "BT-TEST-001",
  "selected_quote_index": 0,
  "initiate_payment": true
}
```

### 5. PhonePe Payment Callback
```http
POST /api/v1/travel/payment/callback
(Called automatically by PhonePe)
```

### 6. Check Payment Status
```http
GET /api/v1/travel/payment/status/{transaction_id}
```

### 7. Get Booking Details
```http
GET /api/v1/travel/bookings/{booking_id}
```

### 8. Cancel Booking
```http
POST /api/v1/travel/bookings/{booking_id}/cancel
?reason=User requested
```

---

## 🔐 Security Considerations

### 1. Checksum Verification
PhonePe uses SHA256 checksums to verify requests:

```python
def _generate_checksum(payload: str, salt_key: str, salt_index: str) -> str:
    string_to_hash = payload + "/pg/v1/pay" + salt_key
    sha256_hash = hashlib.sha256(string_to_hash.encode()).hexdigest()
    return sha256_hash + "###" + salt_index
```

### 2. Callback Security
- Always verify PhonePe callbacks using checksum
- Never trust payment status from frontend
- Always query PhonePe API to confirm status

### 3. Credentials
- **Never** commit salt keys to git
- Use environment variables only
- Rotate keys periodically

---

## 💡 Testing PhonePe Sandbox

### Test Card Details (Sandbox):
- **Card Number**: 4111 1111 1111 1111
- **CVV**: 123
- **Expiry**: Any future date
- **OTP**: 123456

### Test UPI:
- **UPI ID**: success@ybl
- **PIN**: Any 4 digits

### Test Phone Number:
- **Mobile**: 9999999999

---

## 🚦 Agent Integration

Update `agent_runtime.py` to trigger actual bookings:

```python
def _travel_logistics_decision(task: Dict[str, Any]) -> Optional[AgentDecisionCreate]:
    # Existing validation...
    
    # If all details present and payment approved
    if not missing_details and task.get('client_authorized'):
        return AgentDecisionCreate(
            action="execute_booking_with_payment",  # NEW ACTION
            decision="Initiate booking and payment",
            confidence=0.95
        )
```

Add execution handler:

```python
async def _execute_booking_with_payment(
    db: AsyncIOMotorDatabase,
    decision: AgentDecisionCreate
) -> Dict[str, Any]:
    task = await db.travel_booking_tasks.find_one({
        "booking_task_id": decision.entity_id
    })
    
    # Determine booking type
    if task.get('ticket_required'):
        # Try flight first, fallback to bus
        result = await execute_flight_booking_with_payment(db, task)
        if not result['success']:
            result = await execute_bus_booking_with_payment(db, task)
    else:
        result = await execute_bus_booking_with_payment(db, task)
    
    return result
```

---

## 📧 Email Notifications

Send payment links to trainers:

```python
async def send_payment_link_email(
    trainer_email: str,
    payment_url: str,
    amount: float,
    booking_details: Dict[str, Any]
):
    subject = "Complete Payment for Your Travel Booking"
    
    body = f"""
    Dear Trainer,
    
    Your travel booking is ready. Please complete the payment to confirm.
    
    Booking Details:
    - From: {booking_details['origin']}
    - To: {booking_details['destination']}
    - Date: {booking_details['date']}
    - Amount: ₹{amount}
    
    Click here to pay: {payment_url}
    
    Valid for 15 minutes.
    
    Best regards,
    Clahan Technologies
    """
    
    # Send using your email service
    await send_email(to=trainer_email, subject=subject, body=body)
```

---

## 🎉 You're Ready!

Your travel agent can now:
1. ✅ Search flights and buses
2. ✅ Block seats automatically
3. ✅ Initiate PhonePe payments
4. ✅ Handle payment callbacks
5. ✅ Confirm bookings
6. ✅ Generate tickets/PNRs
7. ✅ Send confirmation emails
8. ✅ Handle cancellations and refunds

---

## 🔄 Next Steps

1. **Get PhonePe credentials** (sandbox first)
2. **Add to environment variables**
3. **Rebuild trainer-service**
4. **Test with sandbox**
5. **Go live with production credentials**

---

## 📞 Support

**PhonePe Support**: https://business.phonepe.com/support
**Amadeus API**: https://developers.amadeus.com/
**RedBus API**: Contact RedBus for API access

---

## ⚠️ Important Notes

1. **Sandbox First**: Always test in sandbox before production
2. **Checksum Verification**: Critical for security
3. **Callback Reliability**: PhonePe may retry callbacks
4. **Payment Timeout**: Blocked seats expire in 10-15 minutes
5. **Refund Timeline**: 5-7 business days for refunds

---

**Status**: ✅ Ready for PhonePe integration
**Next**: Add credentials and rebuild services
