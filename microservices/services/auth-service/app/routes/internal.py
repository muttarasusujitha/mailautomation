"""Private account-data API for other TrainerSync services."""
import secrets
from typing import Any, Optional

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field

from app.config import get_settings
from app.database import get_auth_db

router = APIRouter()

ACCOUNT_FIELDS = {
    "name", "email", "role", "status", "company", "phone", "registration_domain",
    "client_email_verified", "client_email_verified_at", "client_email_code_hash",
    "client_email_code_expires_at", "client_email_code_sent_at", "client_email_code_attempts",
    "client_subscription_status", "client_subscription_started_at", "client_subscription_expires_at",
    "client_subscription_payment_id", "client_subscription_amount",
    "trainer_membership_status", "trainer_membership_paid_at", "trainer_membership_payment_id",
    "trainer_membership_amount", "trainer_priority", "updated_at",
}
PRIVATE_FIELDS = {"password_hash", "reset_hash", "reset_expires_at"}
INCREMENT_FIELDS = {"client_email_code_attempts"}


def require_internal_token(x_internal_service_token: Optional[str] = Header(None)) -> None:
    expected = get_settings().INTERNAL_SERVICE_TOKEN
    if not expected or not x_internal_service_token or not secrets.compare_digest(expected, x_internal_service_token):
        raise HTTPException(status_code=403, detail="Forbidden: invalid internal token")


class AccountPatch(BaseModel):
    set: dict[str, Any] = Field(default_factory=dict)
    inc: dict[str, int] = Field(default_factory=dict)
    unset: list[str] = Field(default_factory=list)
    expected: dict[str, Any] = Field(default_factory=dict)


def _public_account(user: dict) -> dict:
    return {key: value for key, value in user.items() if key not in PRIVATE_FIELDS and key != "_id"}


@router.get("/users/{user_id}", dependencies=[Depends(require_internal_token)])
async def get_account(user_id: str, db=Depends(get_auth_db)):
    user = await db["auth_users"].find_one({"user_id": user_id})
    if not user:
        raise HTTPException(404, "Account not found")
    return _public_account(user)


@router.patch("/users/{user_id}", dependencies=[Depends(require_internal_token)])
async def patch_account(user_id: str, payload: AccountPatch, db=Depends(get_auth_db)):
    if set(payload.set) - ACCOUNT_FIELDS or set(payload.inc) - INCREMENT_FIELDS or set(payload.unset) - ACCOUNT_FIELDS:
        raise HTTPException(400, "Unsupported account fields")
    if set(payload.expected) - ACCOUNT_FIELDS:
        raise HTTPException(400, "Unsupported account conditions")
    update: dict[str, Any] = {}
    if payload.set:
        update["$set"] = payload.set
    if payload.inc:
        update["$inc"] = payload.inc
    if payload.unset:
        update["$unset"] = {field: "" for field in payload.unset}
    if not update:
        raise HTTPException(400, "Account update is empty")
    query = {"user_id": user_id, **payload.expected}
    result = await db["auth_users"].update_one(query, update)
    if not result.matched_count:
        raise HTTPException(409, "Account update precondition failed")
    user = await db["auth_users"].find_one({"user_id": user_id})
    return _public_account(user)
