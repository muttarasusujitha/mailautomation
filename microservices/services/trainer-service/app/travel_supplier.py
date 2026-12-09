"""Live travel supplier integration, kept server-side and quote-only by default."""
from __future__ import annotations

import time
from typing import Any, Dict, List
from urllib.parse import urlparse

import httpx

from app.config import get_settings


class TravelSupplierConfigurationError(RuntimeError):
    """Raised when a deployment has not supplied travel-provider credentials."""


class TravelSupplierError(RuntimeError):
    """Raised for a supplier error without leaking credentials to callers."""


class TravelLiveBookingDisabled(TravelSupplierError):
    """Raised when a booking request targets a non-sandbox supplier endpoint."""


_token: Dict[str, Any] = {"value": "", "expires_at": 0.0}


def _settings():
    return get_settings()


def _base_url() -> str:
    return str(_settings().AMADEUS_API_BASE_URL or "https://test.api.amadeus.com").rstrip("/")


def _require_sandbox_for_booking() -> str:
    base_url = _base_url()
    parsed = urlparse(base_url)
    if (
        parsed.scheme != "https"
        or parsed.netloc.lower() not in {"test.api.amadeus.com", "test.api.amadeus.com:443"}
        or parsed.path not in {"", "/"}
        or parsed.query
        or parsed.fragment
    ):
        raise TravelLiveBookingDisabled(
            "Live travel purchases are disabled. Configure Amadeus test.api.amadeus.com to use sandbox booking."
        )
    return base_url


async def _amadeus_token() -> str:
    settings = _settings()
    client_id = str(settings.AMADEUS_CLIENT_ID or "").strip()
    client_secret = str(settings.AMADEUS_CLIENT_SECRET or "").strip()
    if not client_id or not client_secret:
        raise TravelSupplierConfigurationError(
            "Amadeus travel API credentials are required in the trainer-service environment."
        )
    if _token["value"] and float(_token["expires_at"]) > time.monotonic() + 30:
        return str(_token["value"])
    try:
        async with httpx.AsyncClient(timeout=25) as client:
            response = await client.post(
                f"{_base_url()}/v1/security/oauth2/token",
                data={"grant_type": "client_credentials", "client_id": client_id, "client_secret": client_secret},
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
        response.raise_for_status()
        payload = response.json() or {}
    except httpx.HTTPError as exc:
        raise TravelSupplierError("Amadeus authentication failed. Check the travel supplier configuration.") from exc
    token = str(payload.get("access_token") or "").strip()
    if not token:
        raise TravelSupplierError("Amadeus did not return an access token.")
    _token.update(value=token, expires_at=time.monotonic() + max(60, int(payload.get("expires_in") or 1800)))
    return token


def _flight_summary(offer: Dict[str, Any]) -> Dict[str, Any]:
    itineraries = list(offer.get("itineraries") or [])
    legs: List[Dict[str, Any]] = []
    for itinerary in itineraries:
        segments = list(itinerary.get("segments") or [])
        if not segments:
            continue
        first, last = segments[0], segments[-1]
        legs.append({
            "departure": (first.get("departure") or {}).get("at", ""),
            "arrival": (last.get("arrival") or {}).get("at", ""),
            "from": (first.get("departure") or {}).get("iataCode", ""),
            "to": (last.get("arrival") or {}).get("iataCode", ""),
            "stops": max(0, len(segments) - 1),
            "carriers": [str(segment.get("carrierCode") or "") for segment in segments if segment.get("carrierCode")],
        })
    price = offer.get("price") or {}
    validating = list(offer.get("validatingAirlineCodes") or [])
    return {
        "supplier_offer_id": str(offer.get("id") or ""),
        "total": str(price.get("grandTotal") or price.get("total") or ""),
        "currency": str(price.get("currency") or ""),
        "last_ticketing_date": str(offer.get("lastTicketingDate") or ""),
        "validating_airlines": validating,
        "legs": legs,
        # Keep the supplier offer server-side so pricing/ordering can use the
        # exact offer after finance selects it; do not expose credentials.
        "raw_offer": offer,
    }


async def search_amadeus_flights(
    *, origin_iata: str, destination_iata: str, departure_date: str,
    return_date: str = "", adults: int = 1, currency_code: str = "INR",
) -> List[Dict[str, Any]]:
    token = await _amadeus_token()
    params = {
        "originLocationCode": origin_iata.strip().upper(),
        "destinationLocationCode": destination_iata.strip().upper(),
        "departureDate": departure_date,
        "adults": max(1, min(int(adults), 9)),
        "currencyCode": currency_code.strip().upper() or "INR",
        "max": 8,
    }
    if return_date:
        params["returnDate"] = return_date
    try:
        async with httpx.AsyncClient(timeout=35) as client:
            response = await client.get(
                f"{_base_url()}/v2/shopping/flight-offers",
                params=params,
                headers={"Authorization": f"Bearer {token}"},
            )
        response.raise_for_status()
        payload = response.json() or {}
    except httpx.HTTPError as exc:
        raise TravelSupplierError("Flight search failed. Check route, travel dates, and supplier access.") from exc
    return [_flight_summary(offer) for offer in list(payload.get("data") or [])]


async def search_amadeus_flights_sandbox(
    *, origin_iata: str, destination_iata: str, departure_date: str, return_date: str = "",
) -> List[Dict[str, Any]]:
    """Search flights only in the Amadeus test environment."""
    _require_sandbox_for_booking()
    return await search_amadeus_flights(
        origin_iata=origin_iata,
        destination_iata=destination_iata,
        departure_date=departure_date,
        return_date=return_date,
    )


async def book_amadeus_flight_sandbox(*, offer: Dict[str, Any], traveler: Dict[str, Any]) -> Dict[str, Any]:
    """Price and reserve a flight only in the Amadeus test environment."""
    base_url = _require_sandbox_for_booking()
    token = await _amadeus_token()
    headers = {"Authorization": f"Bearer {token}"}
    try:
        async with httpx.AsyncClient(timeout=35) as client:
            priced_response = await client.post(
                f"{base_url}/v1/shopping/flight-offers/pricing",
                json={"data": {"type": "flight-offers-pricing", "flightOffers": [offer]}},
                headers=headers,
            )
            priced_response.raise_for_status()
            priced = (priced_response.json() or {}).get("data") or {}
            priced_offers = priced.get("flightOffers") or []
            if not priced_offers:
                raise TravelSupplierError("Amadeus could not confirm the selected sandbox flight offer.")
            order_response = await client.post(
                f"{base_url}/v1/booking/flight-orders",
                json={"data": {"type": "flight-order", "flightOffers": priced_offers, "travelers": [traveler]}},
                headers=headers,
            )
            order_response.raise_for_status()
            payload = order_response.json() or {}
    except httpx.HTTPError as exc:
        raise TravelSupplierError("Amadeus sandbox flight booking failed.") from exc
    data = payload.get("data") or {}
    return {
        "supplier": "amadeus_sandbox",
        "supplier_order_id": str(data.get("id") or ""),
        "status": str(data.get("type") or "flight-order"),
        "associated_records": [
            {"reference": str(row.get("reference") or ""), "creation_date": str(row.get("creationDate") or "")}
            for row in data.get("associatedRecords") or []
        ],
        "price": (priced_offers[0].get("price") or {}),
        "sandbox": True,
    }


async def search_amadeus_hotels_sandbox(
    *, hotel_ids: List[str], check_in_date: str, check_out_date: str,
    adults: int = 1, currency_code: str = "INR",
) -> List[Dict[str, Any]]:
    """Search hotel availability through Amadeus test APIs only."""
    base_url = _require_sandbox_for_booking()
    token = await _amadeus_token()
    params = {
        "hotelIds": ",".join(hotel_ids[:20]),
        "checkInDate": check_in_date,
        "checkOutDate": check_out_date,
        "adults": max(1, min(int(adults), 9)),
        "roomQuantity": 1,
        "currency": currency_code.strip().upper() or "INR",
    }
    try:
        async with httpx.AsyncClient(timeout=35) as client:
            response = await client.get(
                f"{base_url}/v3/shopping/hotel-offers",
                params=params,
                headers={"Authorization": f"Bearer {token}"},
            )
        response.raise_for_status()
        payload = response.json() or {}
    except httpx.HTTPError as exc:
        raise TravelSupplierError("Amadeus sandbox hotel search failed.") from exc
    results = []
    for hotel in payload.get("data") or []:
        hotel_info = hotel.get("hotel") or {}
        for offer in hotel.get("offers") or []:
            results.append({
                "offer_id": str(offer.get("id") or ""),
                "hotel_id": str(hotel_info.get("hotelId") or ""),
                "hotel_name": str(hotel_info.get("name") or ""),
                "check_in": str(offer.get("checkInDate") or check_in_date),
                "check_out": str(offer.get("checkOutDate") or check_out_date),
                "room": (offer.get("room") or {}).get("description", {}),
                "price": offer.get("price") or {},
                "cancellation": offer.get("policies") or {},
                "raw_offer": offer,
            })
    return results


async def list_amadeus_hotels_by_city_sandbox(*, city_code: str) -> List[Dict[str, Any]]:
    """Return hotel IDs needed by Hotel Search V3, sandbox only."""
    base_url = _require_sandbox_for_booking()
    token = await _amadeus_token()
    try:
        async with httpx.AsyncClient(timeout=35) as client:
            response = await client.get(
                f"{base_url}/v1/reference-data/locations/hotels/by-city",
                params={"cityCode": city_code.strip().upper(), "hotelSource": "ALL"},
                headers={"Authorization": f"Bearer {token}"},
            )
        response.raise_for_status()
        payload = response.json() or {}
    except httpx.HTTPError as exc:
        raise TravelSupplierError("Amadeus sandbox hotel lookup failed.") from exc
    return [
        {
            "hotel_id": str(row.get("hotelId") or ""),
            "name": str(row.get("name") or ""),
            "city_code": str(row.get("iataCode") or city_code.upper()),
            "address": row.get("address") or {},
        }
        for row in payload.get("data") or [] if row.get("hotelId")
    ][:20]


async def book_amadeus_hotel_sandbox(*, offer_id: str, guests: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Create a sandbox hotel reservation using synthetic payment data only."""
    base_url = _require_sandbox_for_booking()
    token = await _amadeus_token()
    # Amadeus sandbox examples require a card-shaped test payload. Never accept
    # or persist a real card number; the supplier's sandbox will reject live hosts.
    data = {
        "offerId": offer_id,
        "guests": [{
            "id": index,
            "name": {"title": guest["title"], "firstName": guest["first_name"], "lastName": guest["last_name"]},
            "contact": {"phone": guest["phone"], "email": guest["email"]},
        } for index, guest in enumerate(guests, start=1)],
        "payments": [{
            "id": 1,
            "method": "creditCard",
            "card": {"vendorCode": "VI", "cardNumber": "4151289722471370", "expiryDate": "2030-08"},
        }],
        "rooms": [{"guestIds": list(range(1, len(guests) + 1)), "paymentId": 1}],
    }
    try:
        async with httpx.AsyncClient(timeout=35) as client:
            response = await client.post(
                f"{base_url}/v1/booking/hotel-bookings",
                json={"data": data},
                headers={"Authorization": f"Bearer {token}"},
            )
        response.raise_for_status()
        payload = response.json() or {}
    except httpx.HTTPError as exc:
        raise TravelSupplierError("Amadeus sandbox hotel booking failed.") from exc
    response_data = payload.get("data") or {}
    booking = response_data[0] if isinstance(response_data, list) and response_data else response_data
    if not isinstance(booking, dict):
        booking = {}
    return {
        "supplier": "amadeus_sandbox",
        "supplier_order_id": str(booking.get("id") or booking.get("providerConfirmationId") or ""),
        "confirmation_number": str(booking.get("providerConfirmationId") or booking.get("id") or ""),
        "hotel_id": str((booking.get("hotel") or {}).get("hotelId") or ""),
        "sandbox": True,
    }
