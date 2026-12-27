import hashlib
import hmac
import uuid
from datetime import datetime, timedelta
from typing import Any

import httpx
from fastapi import APIRouter, Depends, Header, HTTPException
from motor.motor_asyncio import AsyncIOMotorDatabase
from pydantic import BaseModel
from pymongo.errors import DuplicateKeyError

from app.config import get_settings
from shared.database.service import get_db

router = APIRouter()
AMOUNT_PAISE = 99900
CURRENCY = "INR"
SUBSCRIPTION_DAYS = 365


class OrderRequest(BaseModel):
    client_user_id: str
    name: str = ""
    email: str = ""


class VerifyRequest(BaseModel):
    client_user_id: str
    razorpay_order_id: str
    razorpay_payment_id: str
    razorpay_signature: str


def _require_token(token: str | None) -> None:
    expected = get_settings().INTERNAL_SERVICE_TOKEN
    if not expected or not token or not hmac.compare_digest(expected, token):
        raise HTTPException(401, "Valid internal service token required")


async def _activate(db: AsyncIOMotorDatabase, order: dict[str, Any], payment_id: str) -> dict[str, Any]:
    now = datetime.utcnow()
    await db["client_subscriptions"].update_one(
        {"razorpay_order_id": order["razorpay_order_id"], "status": {"$ne": "captured"}},
        {"$set": {
            "status": "captured", "razorpay_payment_id": payment_id,
            "paid_at": now, "expires_at": now + timedelta(days=SUBSCRIPTION_DAYS),
        }},
    )
    saved = await db["client_subscriptions"].find_one({"razorpay_order_id": order["razorpay_order_id"]}) or order
    expiry = saved.get("expires_at") or (now + timedelta(days=SUBSCRIPTION_DAYS))
    started = saved.get("paid_at") or now
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN:
        raise HTTPException(503, "Auth service access is not configured")
    try:
        async with httpx.AsyncClient(timeout=12) as client:
            response = await client.patch(
                f"{settings.AUTH_SERVICE_URL.rstrip('/')}/api/v1/internal/users/{saved['client_user_id']}",
                headers={"X-Internal-Service-Token": settings.INTERNAL_SERVICE_TOKEN},
                json={"set": {
                    "client_subscription_status": "active", "client_subscription_started_at": started,
                    "client_subscription_expires_at": expiry,
                    "client_subscription_payment_id": saved.get("razorpay_payment_id") or payment_id,
                    "client_subscription_amount": AMOUNT_PAISE, "updated_at": now,
                }},
            )
            response.raise_for_status()
    except httpx.HTTPError as exc:
        raise HTTPException(503, "Auth service could not activate the client subscription") from exc
    return {"success": True, "active": True, "expires_at": expiry.isoformat(), "requests_unlimited": True}


async def _verify_provider_payment(order_id: str, payment_id: str) -> dict[str, Any]:
    settings = get_settings()
    if not settings.RAZORPAY_KEY_ID or not settings.RAZORPAY_KEY_SECRET:
        raise HTTPException(503, "Client subscription payment verification is not configured")
    try:
        async with httpx.AsyncClient(timeout=12, auth=(settings.RAZORPAY_KEY_ID, settings.RAZORPAY_KEY_SECRET)) as client:
            response = await client.get(f"https://api.razorpay.com/v1/payments/{payment_id}")
        response.raise_for_status()
        payment = response.json()
    except httpx.HTTPError as exc:
        raise HTTPException(502, "Payment status could not be verified yet") from exc
    if (payment.get("order_id") != order_id or payment.get("amount") != AMOUNT_PAISE
            or payment.get("currency") != CURRENCY or payment.get("status") != "captured"):
        raise HTTPException(409, "Payment is not captured for the annual client plan")
    return payment


@router.post("/orders")
async def create_order(
    payload: OrderRequest,
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    _require_token(x_internal_service_token)
    settings = get_settings()
    if not settings.RAZORPAY_KEY_ID or not settings.RAZORPAY_KEY_SECRET:
        raise HTTPException(503, "Annual plan checkout is not configured yet")
    receipt = "sub-" + uuid.uuid4().hex[:24]
    try:
        async with httpx.AsyncClient(timeout=15, auth=(settings.RAZORPAY_KEY_ID, settings.RAZORPAY_KEY_SECRET)) as client:
            response = await client.post("https://api.razorpay.com/v1/orders", json={
                "amount": AMOUNT_PAISE, "currency": CURRENCY, "receipt": receipt,
                "notes": {"client_user_id": payload.client_user_id, "purpose": "TrainerSync client one-year unlimited requests"},
            })
        response.raise_for_status()
        order = response.json()
    except httpx.HTTPError as exc:
        raise HTTPException(502, "Could not start annual subscription checkout") from exc
    await db["client_subscriptions"].insert_one({
        "razorpay_order_id": order["id"], "client_user_id": payload.client_user_id,
        "amount": AMOUNT_PAISE, "currency": CURRENCY, "status": "created", "created_at": datetime.utcnow(),
    })
    return {"order_id": order["id"], "key_id": settings.RAZORPAY_KEY_ID,
            "amount": AMOUNT_PAISE, "currency": CURRENCY, "name": payload.name, "email": payload.email}


@router.post("/verify")
async def verify_payment(
    payload: VerifyRequest,
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    _require_token(x_internal_service_token)
    order = await db["client_subscriptions"].find_one({
        "razorpay_order_id": payload.razorpay_order_id, "client_user_id": payload.client_user_id,
        "amount": AMOUNT_PAISE, "currency": CURRENCY,
    })
    if not order:
        raise HTTPException(404, "Subscription payment order not found")
    settings = get_settings()
    message = f"{payload.razorpay_order_id}|{payload.razorpay_payment_id}".encode()
    expected = hmac.new(settings.RAZORPAY_KEY_SECRET.encode(), message, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, payload.razorpay_signature):
        raise HTTPException(400, "Payment signature could not be verified")
    await _verify_provider_payment(payload.razorpay_order_id, payload.razorpay_payment_id)
    return await _activate(db, order, payload.razorpay_payment_id)


@router.post("/internal/webhook/captured")
async def webhook_captured(
    payload: dict[str, Any],
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    _require_token(x_internal_service_token)
    order_id = str(payload.get("razorpay_order_id") or "")
    payment_id = str(payload.get("razorpay_payment_id") or "")
    event_id = str(payload.get("event_id") or "")
    order = await db["client_subscriptions"].find_one({"razorpay_order_id": order_id})
    if not order:
        return {"handled": False}
    await _verify_provider_payment(order_id, payment_id)
    result = await _activate(db, order, payment_id)
    if event_id:
        try:
            await db["client_portal_webhook_events"].insert_one({"event_id": event_id, "received_at": datetime.utcnow()})
        except DuplicateKeyError:
            return {"handled": True, "duplicate": True}
    return {"handled": True, **result}
