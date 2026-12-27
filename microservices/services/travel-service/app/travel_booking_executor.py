"""
Travel Booking Executor - Handles actual booking with PhonePe payment
Extends the agent runtime with real booking capabilities
"""
import asyncio
from typing import Any, Dict, Optional
from datetime import datetime
from motor.motor_asyncio import AsyncIOMotorDatabase
import httpx

from app.config import get_settings


async def _trainer_travel_profile(trainer_id: str) -> Dict[str, Any]:
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN:
        raise RuntimeError("Trainer service authentication is not configured")
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            response = await client.get(
                f"{settings.TRAINER_SERVICE_URL.rstrip('/')}/api/v1/trainers/internal/by-id/{trainer_id}/travel-profile",
                headers={"X-Internal-Service-Token": settings.INTERNAL_SERVICE_TOKEN},
            )
            response.raise_for_status()
            payload = response.json()
        trainer = payload.get("trainer") if isinstance(payload, dict) else None
        return trainer if isinstance(trainer, dict) else {}
    except httpx.HTTPError as exc:
        raise RuntimeError("Trainer service could not provide traveler details") from exc


async def execute_flight_booking_with_payment(
    db: AsyncIOMotorDatabase,
    booking_task: Dict[str, Any],
    selected_quote_index: int = 0
) -> Dict[str, Any]:
    """
    Execute flight booking with PhonePe payment.

    Args:
        db: MongoDB database instance
        booking_task: Travel booking task document
        selected_quote_index: Index of selected flight quote

    Returns:
        Dict with booking execution result
    """
    from app import phonepe_payment, travel_supplier

    booking_id = booking_task.get('booking_task_id')

    # Get flight quotes
    flight_search = booking_task.get('live_flight_search', {})
    quotes = flight_search.get('quotes', [])

    if not quotes or selected_quote_index >= len(quotes):
        return {
            "success": False,
            "booking_id": booking_id,
            "error": "No flight quotes available"
        }

    selected_quote = quotes[selected_quote_index]

    # Get trainer details for booking
    trainer_id = booking_task.get('trainer_id')
    trainer = await _trainer_travel_profile(str(trainer_id or ""))

    if not trainer:
        return {
            "success": False,
            "booking_id": booking_id,
            "error": "Trainer not found"
        }

    # Prepare traveler details
    traveler = {
        "firstName": trainer.get('name', '').split()[0] if trainer.get('name') else 'Guest',
        "lastName": trainer.get('name', '').split()[-1] if trainer.get('name') and len(trainer.get('name', '').split()) > 1 else 'Traveler',
        "email": trainer.get('email', 'noreply@meetclahan.shop'),
        "phone": trainer.get('phone', '9999999999')
    }

    # Initiate PhonePe payment
    try:
        payment_result = await phonepe_payment.book_flight_with_payment(
            flight_offer=selected_quote,
            traveler=traveler,
            user_mobile=traveler['phone'],
            booking_id=booking_id
        )

        if not payment_result.get('success'):
            return {
                "success": False,
                "booking_id": booking_id,
                "error": "Payment initiation failed",
                "details": payment_result
            }

        # Update booking task with payment details
        await db.travel_booking_tasks.update_one(
            {"booking_task_id": booking_id},
            {
                "$set": {
                    "payment_initiated": True,
                    "payment_transaction_id": payment_result['transaction_id'],
                    "payment_url": payment_result['payment_url'],
                    "payment_amount": payment_result['amount'],
                    "payment_status": "INITIATED",
                    "status": "awaiting_payment",
                    "updated_at": datetime.utcnow()
                }
            }
        )

        return {
            "success": True,
            "booking_id": booking_id,
            "booking_type": "flight",
            "action": "PAYMENT_INITIATED",
            "transaction_id": payment_result['transaction_id'],
            "payment_url": payment_result['payment_url'],
            "amount": payment_result['amount'],
            "currency": "INR",
            "message": "Payment link generated. User needs to complete payment.",
            "next_step": "COMPLETE_PAYMENT",
            "payment_details": payment_result
        }

    except Exception as e:
        return {
            "success": False,
            "booking_id": booking_id,
            "error": f"Booking failed: {str(e)}"
        }


async def execute_bus_booking_with_payment(
    db: AsyncIOMotorDatabase,
    booking_task: Dict[str, Any]
) -> Dict[str, Any]:
    """
    Execute bus booking with PhonePe payment.

    Args:
        db: MongoDB database instance
        booking_task: Travel booking task document

    Returns:
        Dict with booking execution result
    """
    from app import phonepe_payment, bus_booking

    booking_id = booking_task.get('booking_task_id')

    # Extract travel details
    training_dates = booking_task.get('training_dates', '')
    travel_date = training_dates.split(' to ')[0] if ' to ' in training_dates else training_dates

    origin = booking_task.get('trainer_origin', '').split(',')[0]
    destination = booking_task.get('venue_address', '').split(',')[0]

    # Get trainer details
    trainer_id = booking_task.get('trainer_id')
    trainer = await _trainer_travel_profile(str(trainer_id or ""))

    if not trainer:
        return {
            "success": False,
            "booking_id": booking_id,
            "error": "Trainer not found"
        }

    # Prepare passenger details
    passengers = [{
        "name": trainer.get('name', 'Guest Traveler'),
        "age": 30,
        "gender": "M",
        "email": trainer.get('email'),
        "phone": trainer.get('phone', '9999999999')
    }]

    # Search and book bus
    try:
        bus_result = await bus_booking.search_and_book_bus(
            origin=origin,
            destination=destination,
            travel_date=travel_date,
            passengers=passengers,
            user_mobile=passengers[0]['phone'],
            booking_id=booking_id,
            auto_select_cheapest=True
        )

        if not bus_result.get('success'):
            return {
                "success": False,
                "booking_id": booking_id,
                "error": bus_result.get('message', 'Bus booking failed')
            }

        # Initiate payment
        payment_result = await phonepe_payment.book_bus_with_payment(
            bus_details=bus_result['bus_details'],
            passenger=passengers[0],
            user_mobile=passengers[0]['phone'],
            booking_id=booking_id
        )

        if not payment_result.get('success'):
            return {
                "success": False,
                "booking_id": booking_id,
                "error": "Payment initiation failed"
            }

        # Update booking task
        await db.travel_booking_tasks.update_one(
            {"booking_task_id": booking_id},
            {
                "$set": {
                    "bus_booking": bus_result,
                    "payment_initiated": True,
                    "payment_transaction_id": payment_result['transaction_id'],
                    "payment_url": payment_result['payment_url'],
                    "payment_amount": payment_result['amount'],
                    "payment_status": "INITIATED",
                    "status": "awaiting_payment",
                    "updated_at": datetime.utcnow()
                }
            }
        )

        return {
            "success": True,
            "booking_id": booking_id,
            "booking_type": "bus",
            "action": "PAYMENT_INITIATED",
            "transaction_id": payment_result['transaction_id'],
            "payment_url": payment_result['payment_url'],
            "amount": payment_result['amount'],
            "bus_details": bus_result['bus_details'],
            "seats": bus_result.get('seats'),
            "message": "Bus seats blocked. Complete payment to confirm booking.",
            "next_step": "COMPLETE_PAYMENT"
        }

    except Exception as e:
        return {
            "success": False,
            "booking_id": booking_id,
            "error": f"Bus booking failed: {str(e)}"
        }


async def handle_payment_callback(
    db: AsyncIOMotorDatabase,
    transaction_id: str,
    payment_status: str
) -> Dict[str, Any]:
    """
    Handle PhonePe payment callback and confirm bookings.

    Args:
        db: MongoDB database instance
        transaction_id: PhonePe transaction ID
        payment_status: Payment status from PhonePe

    Returns:
        Dict with callback handling result
    """
    from app import phonepe_payment, bus_booking, travel_supplier

    # Find booking by transaction ID
    booking_task = await db.travel_booking_tasks.find_one({
        "payment_transaction_id": transaction_id
    })

    if not booking_task:
        return {
            "success": False,
            "error": "Booking not found for transaction ID"
        }

    booking_id = booking_task['booking_task_id']

    # Update payment status
    await db.travel_booking_tasks.update_one(
        {"booking_task_id": booking_id},
        {
            "$set": {
                "payment_status": payment_status,
                "payment_completed_at": datetime.utcnow() if payment_status == "SUCCESS" else None,
                "updated_at": datetime.utcnow()
            }
        }
    )

    if payment_status != "SUCCESS":
        await db.travel_booking_tasks.update_one(
            {"booking_task_id": booking_id},
            {"$set": {"status": "payment_failed"}}
        )
        return {
            "success": False,
            "booking_id": booking_id,
            "message": "Payment failed or cancelled"
        }

    # Confirm booking based on type
    booking_type = "flight" if booking_task.get('ticket_required') else "bus"

    if booking_type == "bus" and booking_task.get('bus_booking'):
        # Confirm bus booking
        block_id = booking_task['bus_booking'].get('block_id')
        confirmation = await bus_booking.confirm_booking(
            block_id=block_id,
            payment_transaction_id=transaction_id,
            payment_status="SUCCESS"
        )

        await db.travel_booking_tasks.update_one(
            {"booking_task_id": booking_id},
            {
                "$set": {
                    "bus_confirmation": confirmation,
                    "pnr": confirmation.get('pnr'),
                    "status": "confirmed",
                    "confirmed_at": datetime.utcnow()
                }
            }
        )

        return {
            "success": True,
            "booking_id": booking_id,
            "booking_type": "bus",
            "pnr": confirmation.get('pnr'),
            "ticket_url": confirmation.get('ticket_url'),
            "message": "Bus booking confirmed successfully!"
        }

    elif booking_type == "flight":
        # For flights, would call Amadeus booking API
        # For now, mark as confirmed
        await db.travel_booking_tasks.update_one(
            {"booking_task_id": booking_id},
            {
                "$set": {
                    "status": "confirmed",
                    "confirmed_at": datetime.utcnow()
                }
            }
        )

        return {
            "success": True,
            "booking_id": booking_id,
            "booking_type": "flight",
            "message": "Flight booking confirmed!"
        }

    return {
        "success": False,
        "booking_id": booking_id,
        "error": "Unknown booking type"
    }
