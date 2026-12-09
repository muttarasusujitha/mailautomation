"""
Travel Booking API Routes
Handles flight and bus bookings with PhonePe payment
"""
from fastapi import APIRouter, Depends, HTTPException, Request, Query
from motor.motor_asyncio import AsyncIOMotorDatabase
from pydantic import BaseModel, Field
from typing import List, Optional, Dict, Any
from datetime import datetime

from shared.database.service import get_db
from app import phonepe_payment, bus_booking, travel_supplier
from shared import travel_booking_executor


router = APIRouter()


class PassengerDetails(BaseModel):
    name: str
    age: int
    gender: str  # M/F/O
    email: Optional[str] = None
    phone: Optional[str] = None


class FlightBookingRequest(BaseModel):
    booking_task_id: str
    selected_quote_index: int = 0
    initiate_payment: bool = True


class BusBookingRequest(BaseModel):
    booking_task_id: str
    auto_select_cheapest: bool = True
    initiate_payment: bool = True


class PaymentCallbackRequest(BaseModel):
    transaction_id: str
    status: str
    response_code: Optional[str] = None


@router.post("/bookings/flight/initiate")
async def initiate_flight_booking(
    request: FlightBookingRequest,
    db: AsyncIOMotorDatabase = Depends(get_db)
):
    """
    Initiate flight booking and payment.
    
    Flow:
    1. Get flight quotes from travel_booking_tasks
    2. Select quote
    3. Initiate PhonePe payment
    4. Return payment URL
    """
    try:
        # Get booking task
        booking_task = await db.travel_booking_tasks.find_one({
            "booking_task_id": request.booking_task_id
        })
        
        if not booking_task:
            raise HTTPException(404, "Booking task not found")
        
        # Execute booking
        result = await travel_booking_executor.execute_flight_booking_with_payment(
            db=db,
            booking_task=booking_task,
            selected_quote_index=request.selected_quote_index
        )
        
        return result
        
    except Exception as e:
        raise HTTPException(500, f"Flight booking initiation failed: {str(e)}")


@router.post("/bookings/bus/initiate")
async def initiate_bus_booking(
    request: BusBookingRequest,
    db: AsyncIOMotorDatabase = Depends(get_db)
):
    """
    Initiate bus booking and payment.
    
    Flow:
    1. Search buses for the route
    2. Auto-select best option
    3. Block seats
    4. Initiate PhonePe payment
    5. Return payment URL
    """
    try:
        # Get booking task
        booking_task = await db.travel_booking_tasks.find_one({
            "booking_task_id": request.booking_task_id
        })
        
        if not booking_task:
            raise HTTPException(404, "Booking task not found")
        
        # Execute booking
        result = await travel_booking_executor.execute_bus_booking_with_payment(
            db=db,
            booking_task=booking_task
        )
        
        return result
        
    except Exception as e:
        raise HTTPException(500, f"Bus booking initiation failed: {str(e)}")


@router.post("/payment/callback")
async def payment_callback(
    request: Request,
    db: AsyncIOMotorDatabase = Depends(get_db)
):
    """
    PhonePe payment callback endpoint.
    
    PhonePe will call this after payment is completed.
    """
    try:
        # Get callback data
        body = await request.json()
        
        # Decode PhonePe response
        import base64
        encoded_response = body.get('response')
        decoded_response = base64.b64decode(encoded_response).decode()
        
        import json
        response_data = json.loads(decoded_response)
        
        # Verify checksum (important for security)
        # TODO: Implement checksum verification
        
        # Extract transaction details
        transaction_id = response_data.get('data', {}).get('merchantTransactionId')
        payment_state = response_data.get('data', {}).get('state')
        
        # Map PhonePe state to our status
        status_map = {
            "COMPLETED": "SUCCESS",
            "FAILED": "FAILED",
            "PENDING": "PENDING"
        }
        payment_status = status_map.get(payment_state, "UNKNOWN")
        
        # Handle callback
        result = await travel_booking_executor.handle_payment_callback(
            db=db,
            transaction_id=transaction_id,
            payment_status=payment_status
        )
        
        return {
            "success": True,
            "message": "Payment callback processed",
            "booking_result": result
        }
        
    except Exception as e:
        # Log error but return success to PhonePe
        print(f"Payment callback error: {str(e)}")
        return {
            "success": True,
            "message": "Callback received"
        }


@router.get("/payment/status/{transaction_id}")
async def check_payment_status(
    transaction_id: str,
    db: AsyncIOMotorDatabase = Depends(get_db)
):
    """
    Check payment status manually.
    """
    try:
        # Check with PhonePe
        status = await phonepe_payment.check_payment_status(transaction_id)
        
        # Update database if needed
        if status.get('success'):
            await travel_booking_executor.handle_payment_callback(
                db=db,
                transaction_id=transaction_id,
                payment_status=status['status']
            )
        
        return status
        
    except Exception as e:
        raise HTTPException(500, f"Status check failed: {str(e)}")


@router.get("/bookings/{booking_id}")
async def get_booking_details(
    booking_id: str,
    db: AsyncIOMotorDatabase = Depends(get_db)
):
    """
    Get booking details including payment status.
    """
    booking = await db.travel_booking_tasks.find_one(
        {"booking_task_id": booking_id},
        {"_id": 0}
    )
    
    if not booking:
        raise HTTPException(404, "Booking not found")
    
    return {
        "success": True,
        "booking": booking
    }


@router.post("/bookings/{booking_id}/cancel")
async def cancel_booking(
    booking_id: str,
    reason: str = "User requested",
    db: AsyncIOMotorDatabase = Depends(get_db)
):
    """
    Cancel a confirmed booking and initiate refund.
    """
    try:
        booking = await db.travel_booking_tasks.find_one({
            "booking_task_id": booking_id
        })
        
        if not booking:
            raise HTTPException(404, "Booking not found")
        
        if booking.get('status') != 'confirmed':
            raise HTTPException(400, "Only confirmed bookings can be cancelled")
        
        # Initiate refund
        transaction_id = booking.get('payment_transaction_id')
        amount = booking.get('payment_amount', 0)
        
        refund_result = await phonepe_payment.initiate_refund(
            transaction_id=transaction_id,
            amount=amount,
            reason=reason
        )
        
        # Update booking status
        await db.travel_booking_tasks.update_one(
            {"booking_task_id": booking_id},
            {
                "$set": {
                    "status": "cancelled",
                    "cancellation_reason": reason,
                    "cancelled_at": datetime.utcnow(),
                    "refund_details": refund_result
                }
            }
        )
        
        return {
            "success": True,
            "booking_id": booking_id,
            "cancellation": refund_result,
            "message": "Booking cancelled and refund initiated"
        }
        
    except Exception as e:
        raise HTTPException(500, f"Cancellation failed: {str(e)}")


@router.get("/buses/search")
async def search_buses_route(
    origin: str,
    destination: str,
    travel_date: str,  # YYYY-MM-DD
    passengers: int = 1
):
    """
    Search available buses for a route.
    """
    try:
        buses = await bus_booking.search_buses(
            origin_city=origin,
            destination_city=destination,
            travel_date=travel_date,
            num_passengers=passengers
        )
        
        return {
            "success": True,
            "count": len(buses),
            "buses": buses
        }
        
    except Exception as e:
        raise HTTPException(500, f"Bus search failed: {str(e)}")


@router.get("/flights/search")
async def search_flights_route(
    origin: str,
    destination: str,
    departure_date: str,
    return_date: Optional[str] = None,
    adults: int = 1
):
    """
    Search available flights.
    """
    try:
        flights = await travel_supplier.search_amadeus_flights(
            origin_iata=origin,
            destination_iata=destination,
            departure_date=departure_date,
            return_date=return_date or "",
            adults=adults
        )
        
        return {
            "success": True,
            "count": len(flights),
            "flights": flights
        }
        
    except Exception as e:
        raise HTTPException(500, f"Flight search failed: {str(e)}")


@router.get("/flights/search/low-cost")
async def search_low_cost_flights(
    origin: str = Query(..., min_length=3, max_length=3, description="IATA code, e.g. DEL"),
    destination: str = Query(..., min_length=3, max_length=3, description="IATA code, e.g. BLR"),
    date: str = Query(..., pattern=r"^\d{4}-\d{2}-\d{2}$"),
    adults: int = Query(1, ge=1, le=9),
    flexibility: int = Query(3, ge=0, le=7, description="Search ±N days (0-7)"),
    db: AsyncIOMotorDatabase = Depends(get_db)
):
    """
    🔥 Find the CHEAPEST flight tickets across multiple dates.
    
    This searches ±N days around your preferred date and finds the absolute lowest price.
    
    Features:
    - Searches multiple dates automatically
    - Prioritizes early morning flights (5am-8am, usually 10-15% cheaper)
    - Analyzes price patterns
    - Shows savings vs average price
    - Gives booking recommendation
    
    Example:
        GET /flights/search/low-cost?origin=DEL&destination=BLR&date=2024-02-15&flexibility=3
        
        Returns:
        {
            "cheapest_option": {
                "total": "3,245",
                "departure": "2024-02-14T05:30:00",
                "is_early_morning": true,
                ...
            },
            "savings": {
                "amount": 1255,
                "percent": 27.9,
                "comparison": "₹1255 cheaper than average"
            },
            "recommendation": "🟢 BOOK NOW - This is an excellent price!",
            "early_morning_options": [...],
            "best_booking_tips": [...]
        }
    """
    try:
        from app.agents import low_cost_travel_agent
        
        result = await low_cost_travel_agent.find_cheapest_flight(
            db=db,
            origin=origin,
            destination=destination,
            date=date,
            adults=adults,
            flexibility_days=flexibility
        )
        
        return result
        
    except Exception as e:
        raise HTTPException(500, f"Low-cost flight search failed: {str(e)}")


@router.get("/buses/search/low-cost")
async def search_low_cost_buses(
    origin: str = Query(..., min_length=2, max_length=80),
    destination: str = Query(..., min_length=2, max_length=80),
    date: str = Query(..., pattern=r"^\d{4}-\d{2}-\d{2}$"),
    passengers: int = Query(1, ge=1, le=9),
    flexibility: int = Query(2, ge=0, le=5, description="Search ±N days (0-5)"),
    db: AsyncIOMotorDatabase = Depends(get_db)
):
    """
    🔥 Find the CHEAPEST bus tickets across multiple dates.
    
    Features:
    - Searches multiple dates automatically
    - Prioritizes overnight buses (10pm-3am, usually 15-20% cheaper)
    - Prioritizes weekday travel (Mon-Thu, cheaper than weekends)
    - Analyzes AC Sleeper vs Semi-Sleeper value
    - Shows savings vs average fare
    
    Example:
        GET /buses/search/low-cost?origin=Bangalore&destination=Chennai&date=2024-02-15
        
        Returns:
        {
            "cheapest_option": {
                "fare": "450",
                "departure_time": "22:30",
                "is_overnight": true,
                "is_weekday": true,
                ...
            },
            "savings": {
                "amount": 150,
                "percent": 25.0
            },
            "recommendation": "🟢 BOOK NOW - 20%+ below average price",
            "overnight_options": [...],
            "best_booking_tips": [...]
        }
    """
    try:
        from app.agents import low_cost_travel_agent
        
        result = await low_cost_travel_agent.find_cheapest_bus(
            db=db,
            origin=origin,
            destination=destination,
            date=date,
            passengers=passengers,
            flexibility_days=flexibility,
        )
        
        return result
        
    except Exception as e:
        raise HTTPException(500, f"Low-cost bus search failed: {str(e)}")


@router.get("/price-trend")
async def get_price_trend(
    route: str = Query(..., max_length=170, description="Route like 'DEL-BLR' or 'Bangalore-Chennai'"),
    type: str = Query("flight", pattern="^(flight|bus)$", description="'flight' or 'bus'"),
    days: int = Query(30, ge=7, le=90, description="Historical days to analyze"),
    db: AsyncIOMotorDatabase = Depends(get_db)
):
    """
    📊 Get historical price trends for a route.
    
    Analyzes past searches to show:
    - Current price vs historical average
    - Price trend (increasing/decreasing/stable)
    - Best time to book recommendation
    - Price volatility chart data
    
    Example:
        GET /travel/price-trend?route=DEL-BLR&type=flight&days=30
        
        Returns:
        {
            "statistics": {
                "current_price": 4500,
                "average_price": 5200,
                "lowest_price": 3800,
                "highest_price": 7200
            },
            "trend": "📉 DECREASING - Wait to book",
            "recommendation": "🟢 GOOD TIME TO BOOK - Below average price",
            "chart_data": {
                "dates": [...],
                "prices": [...]
            }
        }
    """
    try:
        from app.agents.low_cost_travel_agent import LowCostTravelAgent
        
        agent = LowCostTravelAgent(db)
        result = await agent.get_price_trend(
            route=route,
            travel_type=type,
            days=days
        )
        
        return result
        
    except Exception as e:
        raise HTTPException(500, f"Price trend analysis failed: {str(e)}")
