"""
PhonePe Payment Gateway Integration for Travel Bookings
Supports flights, buses, and hotel payments
"""
import hashlib
import base64
import json
import uuid
from typing import Any, Dict, Optional
from datetime import datetime

import httpx

from app.config import get_settings


class PhonePeConfigurationError(RuntimeError):
    """Raised when PhonePe credentials are not configured."""


class PhonePePaymentError(RuntimeError):
    """Raised when a PhonePe payment fails."""


def _settings():
    return get_settings()


def _get_phonepe_config() -> Dict[str, str]:
    """Get PhonePe configuration from environment."""
    settings = _settings()
    
    merchant_id = str(getattr(settings, 'PHONEPE_MERCHANT_ID', '')).strip()
    salt_key = str(getattr(settings, 'PHONEPE_SALT_KEY', '')).strip()
    salt_index = str(getattr(settings, 'PHONEPE_SALT_INDEX', '1')).strip()
    
    # Production or UAT endpoint
    base_url = str(getattr(settings, 'PHONEPE_BASE_URL', 
                          'https://api-preprod.phonepe.com/apis/pg-sandbox')).strip()
    
    if not merchant_id or not salt_key:
        raise PhonePeConfigurationError(
            "PhonePe credentials not configured. Set PHONEPE_MERCHANT_ID and PHONEPE_SALT_KEY"
        )
    
    return {
        'merchant_id': merchant_id,
        'salt_key': salt_key,
        'salt_index': salt_index,
        'base_url': base_url
    }


def _generate_checksum(payload: str, salt_key: str, salt_index: str) -> str:
    """Generate PhonePe X-VERIFY checksum."""
    string_to_hash = payload + "/pg/v1/pay" + salt_key
    sha256_hash = hashlib.sha256(string_to_hash.encode()).hexdigest()
    return sha256_hash + "###" + salt_index


async def initiate_payment(
    amount: float,
    booking_id: str,
    booking_type: str,  # "flight", "bus", "hotel"
    user_mobile: str,
    user_email: Optional[str] = None,
    redirect_url: Optional[str] = None,
    callback_url: Optional[str] = None,
    metadata: Optional[Dict[str, Any]] = None
) -> Dict[str, Any]:
    """
    Initiate a PhonePe payment for travel booking.
    
    Args:
        amount: Amount in INR
        booking_id: Unique booking task ID (e.g., BT-123)
        booking_type: Type of booking (flight/bus/hotel)
        user_mobile: User's mobile number (10 digits)
        user_email: User's email (optional)
        redirect_url: URL to redirect after payment
        callback_url: Server callback URL for payment status
        metadata: Additional booking metadata
    
    Returns:
        Dict with payment initiation details including payment URL
    """
    config = _get_phonepe_config()
    
    # Generate unique transaction ID
    merchant_transaction_id = f"TXN-{booking_id}-{uuid.uuid4().hex[:8].upper()}"
    
    # Prepare payment request
    amount_in_paise = int(amount * 100)  # Convert to paise
    
    payment_payload = {
        "merchantId": config['merchant_id'],
        "merchantTransactionId": merchant_transaction_id,
        "merchantUserId": f"USER-{user_mobile}",
        "amount": amount_in_paise,
        "redirectUrl": redirect_url or "https://meetclahan.shop/payment/redirect",
        "redirectMode": "REDIRECT",
        "callbackUrl": callback_url or "https://meetclahan.shop/api/v1/payment/callback",
        "mobileNumber": user_mobile,
        "paymentInstrument": {
            "type": "PAY_PAGE"  # Shows all payment options
        }
    }
    
    # Add metadata
    if metadata:
        payment_payload["metadata"] = metadata
    
    # Base64 encode the payload
    payload_json = json.dumps(payment_payload)
    base64_payload = base64.b64encode(payload_json.encode()).decode()
    
    # Generate checksum
    checksum = _generate_checksum(base64_payload, config['salt_key'], config['salt_index'])
    
    # Make API request
    headers = {
        "Content-Type": "application/json",
        "X-VERIFY": checksum
    }
    
    request_body = {
        "request": base64_payload
    }
    
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            response = await client.post(
                f"{config['base_url']}/pg/v1/pay",
                json=request_body,
                headers=headers
            )
        
        response.raise_for_status()
        result = response.json()
        
        if not result.get('success'):
            raise PhonePePaymentError(
                f"PhonePe payment initiation failed: {result.get('message', 'Unknown error')}"
            )
        
        # Extract payment URL
        payment_url = result.get('data', {}).get('instrumentResponse', {}).get('redirectInfo', {}).get('url')
        
        return {
            "success": True,
            "transaction_id": merchant_transaction_id,
            "payment_url": payment_url,
            "amount": amount,
            "currency": "INR",
            "booking_id": booking_id,
            "booking_type": booking_type,
            "status": "PAYMENT_INITIATED",
            "created_at": datetime.utcnow().isoformat(),
            "phonepe_response": result
        }
        
    except httpx.HTTPError as exc:
        raise PhonePePaymentError(f"PhonePe API request failed: {str(exc)}") from exc


async def check_payment_status(transaction_id: str) -> Dict[str, Any]:
    """
    Check the status of a PhonePe payment.
    
    Args:
        transaction_id: Merchant transaction ID
    
    Returns:
        Dict with payment status details
    """
    config = _get_phonepe_config()
    
    # Generate checksum for status check
    checksum_string = f"/pg/v1/status/{config['merchant_id']}/{transaction_id}{config['salt_key']}"
    checksum = hashlib.sha256(checksum_string.encode()).hexdigest() + "###" + config['salt_index']
    
    headers = {
        "Content-Type": "application/json",
        "X-VERIFY": checksum,
        "X-MERCHANT-ID": config['merchant_id']
    }
    
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            response = await client.get(
                f"{config['base_url']}/pg/v1/status/{config['merchant_id']}/{transaction_id}",
                headers=headers
            )
        
        response.raise_for_status()
        result = response.json()
        
        if not result.get('success'):
            return {
                "success": False,
                "transaction_id": transaction_id,
                "status": "FAILED",
                "message": result.get('message', 'Payment status check failed')
            }
        
        data = result.get('data', {})
        payment_state = data.get('state')
        
        # Map PhonePe states to our status
        status_map = {
            "COMPLETED": "PAYMENT_SUCCESS",
            "FAILED": "PAYMENT_FAILED",
            "PENDING": "PAYMENT_PENDING"
        }
        
        return {
            "success": True,
            "transaction_id": transaction_id,
            "status": status_map.get(payment_state, payment_state),
            "amount": data.get('amount', 0) / 100,  # Convert paise to rupees
            "payment_instrument": data.get('paymentInstrument'),
            "response_code": data.get('responseCode'),
            "message": data.get('responseCodeDescription', ''),
            "phonepe_response": result
        }
        
    except httpx.HTTPError as exc:
        raise PhonePePaymentError(f"Payment status check failed: {str(exc)}") from exc


async def initiate_refund(
    transaction_id: str,
    amount: float,
    reason: str = "Booking cancelled"
) -> Dict[str, Any]:
    """
    Initiate a refund for a completed payment.
    
    Args:
        transaction_id: Original merchant transaction ID
        amount: Amount to refund in INR
        reason: Refund reason
    
    Returns:
        Dict with refund initiation details
    """
    config = _get_phonepe_config()
    
    # Generate unique refund transaction ID
    refund_transaction_id = f"REFUND-{transaction_id}-{uuid.uuid4().hex[:8].upper()}"
    
    amount_in_paise = int(amount * 100)
    
    refund_payload = {
        "merchantId": config['merchant_id'],
        "merchantTransactionId": refund_transaction_id,
        "originalTransactionId": transaction_id,
        "amount": amount_in_paise,
        "callbackUrl": "https://meetclahan.shop/api/v1/payment/refund-callback"
    }
    
    # Base64 encode
    payload_json = json.dumps(refund_payload)
    base64_payload = base64.b64encode(payload_json.encode()).decode()
    
    # Generate checksum
    checksum = _generate_checksum(base64_payload, config['salt_key'], config['salt_index'])
    
    headers = {
        "Content-Type": "application/json",
        "X-VERIFY": checksum
    }
    
    request_body = {
        "request": base64_payload
    }
    
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            response = await client.post(
                f"{config['base_url']}/pg/v1/refund",
                json=request_body,
                headers=headers
            )
        
        response.raise_for_status()
        result = response.json()
        
        return {
            "success": result.get('success', False),
            "refund_transaction_id": refund_transaction_id,
            "original_transaction_id": transaction_id,
            "amount": amount,
            "reason": reason,
            "status": "REFUND_INITIATED" if result.get('success') else "REFUND_FAILED",
            "phonepe_response": result
        }
        
    except httpx.HTTPError as exc:
        raise PhonePePaymentError(f"Refund initiation failed: {str(exc)}") from exc


# Example usage for different booking types
async def book_flight_with_payment(
    flight_offer: Dict[str, Any],
    traveler: Dict[str, Any],
    user_mobile: str,
    booking_id: str
) -> Dict[str, Any]:
    """
    Complete flight booking with PhonePe payment.
    
    Args:
        flight_offer: Flight offer from Amadeus
        traveler: Traveler details
        user_mobile: User's mobile number
        booking_id: Booking task ID
    
    Returns:
        Dict with payment initiation details
    """
    # Extract price from flight offer
    price = flight_offer.get('price', {})
    amount = float(price.get('grandTotal') or price.get('total', 0))
    
    metadata = {
        "booking_type": "flight",
        "booking_id": booking_id,
        "traveler_name": f"{traveler.get('firstName', '')} {traveler.get('lastName', '')}",
        "flight_details": {
            "from": flight_offer.get('legs', [{}])[0].get('from'),
            "to": flight_offer.get('legs', [{}])[0].get('to'),
            "departure": flight_offer.get('legs', [{}])[0].get('departure')
        }
    }
    
    return await initiate_payment(
        amount=amount,
        booking_id=booking_id,
        booking_type="flight",
        user_mobile=user_mobile,
        user_email=traveler.get('email'),
        metadata=metadata
    )


async def book_bus_with_payment(
    bus_details: Dict[str, Any],
    passenger: Dict[str, Any],
    user_mobile: str,
    booking_id: str
) -> Dict[str, Any]:
    """
    Complete bus booking with PhonePe payment.
    
    Args:
        bus_details: Bus booking details
        passenger: Passenger information
        user_mobile: User's mobile number
        booking_id: Booking task ID
    
    Returns:
        Dict with payment initiation details
    """
    amount = float(bus_details.get('total_price', 0))
    
    metadata = {
        "booking_type": "bus",
        "booking_id": booking_id,
        "passenger_name": passenger.get('name'),
        "bus_details": {
            "from": bus_details.get('origin'),
            "to": bus_details.get('destination'),
            "departure_time": bus_details.get('departure_time'),
            "bus_operator": bus_details.get('operator')
        }
    }
    
    return await initiate_payment(
        amount=amount,
        booking_id=booking_id,
        booking_type="bus",
        user_mobile=user_mobile,
        user_email=passenger.get('email'),
        metadata=metadata
    )
