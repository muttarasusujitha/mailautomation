"""
Bus Booking Integration
Supports RedBus, AbhiBus, and other bus operators
"""
import httpx
from typing import Any, Dict, List, Optional
from datetime import datetime

from app.config import get_settings


class BusBookingError(RuntimeError):
    """Raised when bus booking fails."""


# search_buses returns fixed sample operators and fares; no bus supplier is connected.
# Set this to False once a real supplier API is integrated.
USES_SAMPLE_DATA = True


def _settings():
    return get_settings()


async def search_buses(
    origin_city: str,
    destination_city: str,
    travel_date: str,  # YYYY-MM-DD format
    num_passengers: int = 1
) -> List[Dict[str, Any]]:
    """
    Search available buses between cities.
    
    Args:
        origin_city: Origin city name
        destination_city: Destination city name
        travel_date: Travel date in YYYY-MM-DD format
        num_passengers: Number of passengers
    
    Returns:
        List of available bus options
    """
    settings = _settings()
    
    # For demo/testing, return mock data
    # In production, integrate with RedBus API or other bus booking platforms
    
    # Mock bus search results
    buses = [
        {
            "bus_id": "BUS-001",
            "operator": "VRL Travels",
            "bus_type": "AC Sleeper",
            "departure_time": f"{travel_date}T22:00:00",
            "arrival_time": f"{travel_date}T06:00:00",
            "duration_hours": 8,
            "total_seats": 40,
            "available_seats": 15,
            "price_per_seat": 800,
            "total_price": 800 * num_passengers,
            "amenities": ["AC", "Blanket", "Water Bottle", "Charging Point"],
            "rating": 4.5,
            "cancellation_policy": "Free cancellation up to 24 hours before departure",
            "boarding_points": [
                {"location": f"{origin_city} Bus Stand", "time": "22:00"},
                {"location": f"{origin_city} Railway Station", "time": "22:30"}
            ],
            "dropping_points": [
                {"location": f"{destination_city} Bus Stand", "time": "06:00"},
                {"location": f"{destination_city} Airport", "time": "06:30"}
            ]
        },
        {
            "bus_id": "BUS-002",
            "operator": "SRS Travels",
            "bus_type": "Non-AC Seater",
            "departure_time": f"{travel_date}T23:00:00",
            "arrival_time": f"{travel_date}T07:00:00",
            "duration_hours": 8,
            "total_seats": 50,
            "available_seats": 25,
            "price_per_seat": 500,
            "total_price": 500 * num_passengers,
            "amenities": ["Pushback Seats", "Water Bottle"],
            "rating": 4.2,
            "cancellation_policy": "50% refund if cancelled 12 hours before",
            "boarding_points": [
                {"location": f"{origin_city} Bus Stand", "time": "23:00"}
            ],
            "dropping_points": [
                {"location": f"{destination_city} Bus Stand", "time": "07:00"}
            ]
        },
        {
            "bus_id": "BUS-003",
            "operator": "Orange Travels",
            "bus_type": "Volvo Multi-Axle Sleeper",
            "departure_time": f"{travel_date}T21:30:00",
            "arrival_time": f"{travel_date}T05:30:00",
            "duration_hours": 8,
            "total_seats": 36,
            "available_seats": 8,
            "price_per_seat": 1200,
            "total_price": 1200 * num_passengers,
            "amenities": ["AC", "Blanket", "Pillow", "Water", "Charging", "WiFi"],
            "rating": 4.8,
            "cancellation_policy": "Full refund if cancelled 24 hours before",
            "boarding_points": [
                {"location": f"{origin_city} Silk Board", "time": "21:30"},
                {"location": f"{origin_city} Electronic City", "time": "22:00"}
            ],
            "dropping_points": [
                {"location": f"{destination_city} KPHB", "time": "05:00"},
                {"location": f"{destination_city} Kukatpally", "time": "05:30"}
            ]
        }
    ]
    
    return buses


async def get_seat_layout(bus_id: str) -> Dict[str, Any]:
    """
    Get seat layout for a specific bus.
    
    Args:
        bus_id: Bus ID
    
    Returns:
        Dict with seat layout information
    """
    # Mock seat layout
    # Lower deck: Rows 1-6 (seats 1-24)
    # Upper deck: Rows 7-12 (seats 25-40)
    
    seats = []
    seat_num = 1
    
    # Generate seat layout
    for row in range(1, 11):
        for col in ['A', 'B', 'C', 'D']:
            # Skip some seats for aisle
            if col == 'C' and row % 2 == 0:
                continue
                
            status = "available"
            # Mark some seats as booked
            if row in [1, 2, 5]:
                status = "booked"
            # Mark some as female reserved
            elif row == 3:
                status = "female_only"
            
            seats.append({
                "seat_number": f"{row}{col}",
                "seat_index": seat_num,
                "row": row,
                "column": col,
                "deck": "lower" if row <= 5 else "upper",
                "type": "sleeper" if row > 6 else "seater",
                "status": status,
                "price": 800 if status != "booked" else None
            })
            seat_num += 1
    
    return {
        "bus_id": bus_id,
        "total_seats": len(seats),
        "available_seats": len([s for s in seats if s['status'] == 'available']),
        "layout": seats
    }


async def block_seats(
    bus_id: str,
    seat_numbers: List[str],
    passenger_details: List[Dict[str, Any]]
) -> Dict[str, Any]:
    """
    Block selected seats temporarily (5-10 minutes).
    
    Args:
        bus_id: Bus ID
        seat_numbers: List of seat numbers to block
        passenger_details: Passenger information for each seat
    
    Returns:
        Dict with blocking confirmation and payment details
    """
    # In production, make API call to bus operator to block seats
    # For now, return mock response
    
    block_id = f"BLOCK-{bus_id}-{datetime.utcnow().timestamp()}"
    
    return {
        "success": True,
        "block_id": block_id,
        "bus_id": bus_id,
        "blocked_seats": seat_numbers,
        "passengers": passenger_details,
        "valid_until": datetime.utcnow().isoformat(),  # Usually 5-10 minutes
        "total_amount": len(seat_numbers) * 800,  # Mock price
        "message": "Seats blocked successfully. Complete payment within 10 minutes."
    }


async def confirm_booking(
    block_id: str,
    payment_transaction_id: str,
    payment_status: str = "SUCCESS"
) -> Dict[str, Any]:
    """
    Confirm bus booking after successful payment.
    
    Args:
        block_id: Seat blocking ID
        payment_transaction_id: PhonePe transaction ID
        payment_status: Payment status
    
    Returns:
        Dict with booking confirmation and ticket details
    """
    if payment_status != "SUCCESS":
        return {
            "success": False,
            "message": "Payment not successful. Booking cannot be confirmed.",
            "payment_transaction_id": payment_transaction_id
        }
    
    # Generate booking reference
    pnr = f"BUS{datetime.utcnow().strftime('%Y%m%d%H%M%S')}"
    
    return {
        "success": True,
        "pnr": pnr,
        "booking_id": block_id,
        "payment_transaction_id": payment_transaction_id,
        "status": "CONFIRMED",
        "ticket_url": f"https://meetclahan.shop/tickets/{pnr}",
        "message": "Booking confirmed successfully!",
        "ticket_details": {
            "pnr": pnr,
            "operator": "VRL Travels",
            "bus_type": "AC Sleeper",
            "departure": "2024-04-15T22:00:00",
            "arrival": "2024-04-16T06:00:00",
            "boarding_point": "Bangalore Bus Stand",
            "dropping_point": "Mumbai Bus Stand",
            "seats": ["1A", "1B"],
            "passengers": [
                {"name": "John Doe", "age": 30, "gender": "M"}
            ]
        }
    }


async def cancel_booking(
    pnr: str,
    cancellation_reason: str = "User requested"
) -> Dict[str, Any]:
    """
    Cancel a confirmed bus booking.
    
    Args:
        pnr: PNR/Booking reference number
        cancellation_reason: Reason for cancellation
    
    Returns:
        Dict with cancellation details and refund information
    """
    # In production, call bus operator API to cancel
    
    # Mock cancellation
    refund_amount = 700  # After deducting cancellation charges
    cancellation_charges = 100
    
    return {
        "success": True,
        "pnr": pnr,
        "status": "CANCELLED",
        "cancellation_id": f"CANCEL-{pnr}",
        "original_amount": 800,
        "cancellation_charges": cancellation_charges,
        "refund_amount": refund_amount,
        "refund_status": "INITIATED",
        "refund_days": "5-7 business days",
        "message": f"Booking cancelled. Refund of ₹{refund_amount} will be processed."
    }


# Integration with travel booking workflow
async def search_and_book_bus(
    origin: str,
    destination: str,
    travel_date: str,
    passengers: List[Dict[str, Any]],
    user_mobile: str,
    booking_id: str,
    auto_select_cheapest: bool = False
) -> Dict[str, Any]:
    """
    Complete bus search and booking workflow.
    
    Args:
        origin: Origin city
        destination: Destination city
        travel_date: Travel date
        passengers: List of passenger details
        user_mobile: User's mobile for payment
        booking_id: Booking task ID
        auto_select_cheapest: Auto-select cheapest bus
    
    Returns:
        Dict with booking details or payment initiation
    """
    # Search buses
    buses = await search_buses(origin, destination, travel_date, len(passengers))
    
    if not buses:
        return {
            "success": False,
            "message": "No buses available for selected route and date"
        }
    
    # Select bus (cheapest by default or first available)
    if auto_select_cheapest:
        selected_bus = min(buses, key=lambda x: x['price_per_seat'])
    else:
        selected_bus = buses[0]
    
    # Get seat layout
    seat_layout = await get_seat_layout(selected_bus['bus_id'])
    
    # Auto-select available seats
    available_seats = [
        s for s in seat_layout['layout'] 
        if s['status'] == 'available'
    ][:len(passengers)]
    
    if len(available_seats) < len(passengers):
        return {
            "success": False,
            "message": f"Only {len(available_seats)} seats available, need {len(passengers)}"
        }
    
    seat_numbers = [s['seat_number'] for s in available_seats]
    
    # Block seats
    block_result = await block_seats(
        selected_bus['bus_id'],
        seat_numbers,
        passengers
    )
    
    if not block_result['success']:
        return {
            "success": False,
            "message": "Failed to block seats"
        }
    
    # Return booking summary with payment initiation details
    return {
        "success": True,
        "booking_stage": "SEATS_BLOCKED",
        "block_id": block_result['block_id'],
        "bus_details": {
            "operator": selected_bus['operator'],
            "bus_type": selected_bus['bus_type'],
            "departure": selected_bus['departure_time'],
            "arrival": selected_bus['arrival_time'],
            "duration_hours": selected_bus['duration_hours']
        },
        "seats": seat_numbers,
        "passengers": passengers,
        "amount": selected_bus['total_price'],
        "currency": "INR",
        "booking_id": booking_id,
        "valid_until": block_result['valid_until'],
        "next_step": "INITIATE_PAYMENT",
        "payment_required": True
    }
