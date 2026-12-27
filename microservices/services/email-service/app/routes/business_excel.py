"""Business Excel sync — trainer register workbook."""
import logging
from datetime import datetime
from typing import Any, Dict

import httpx
from fastapi import APIRouter, Depends, HTTPException
from motor.motor_asyncio import AsyncIOMotorDatabase
from pydantic import BaseModel

from shared.database.service import get_db
from app.config import get_settings
from app.gmail_client import send_email_async

router = APIRouter()
logger = logging.getLogger(__name__)


class ExcelEmailRequest(BaseModel):
    to: str
    subject: str = "TrainerSync Business Register"
    body: str = "Please find the attached business register."


@router.get("/status")
async def business_excel_status(db: AsyncIOMotorDatabase = Depends(get_db)):
    doc = await db["business_excel_sync"].find_one({"type": "status"}, {"_id": 0}) or {}
    return {
        "success": True,
        "last_synced_at": doc.get("last_synced_at"),
        "row_count": doc.get("row_count", 0),
        "status": doc.get("status", "unknown"),
    }


@router.post("/sync")
async def sync_business_excel(db: AsyncIOMotorDatabase = Depends(get_db)):
    """Refresh the register count through the trainer-service owner API."""
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN:
        raise HTTPException(503, "Trainer service access is not configured")
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.get(
                f"{settings.TRAINER_SERVICE_URL.rstrip('/')}/api/v1/trainers/internal/count",
                headers={"X-Internal-Service-Token": settings.INTERNAL_SERVICE_TOKEN},
            )
        response.raise_for_status()
        count = int((response.json() or {}).get("count", 0))
    except httpx.HTTPError as exc:
        raise HTTPException(503, "Trainer service could not provide the business register count") from exc
    except (TypeError, ValueError) as exc:
        raise HTTPException(502, "Trainer service returned an invalid business register count") from exc
    now = datetime.utcnow()
    await db["business_excel_sync"].update_one(
        {"type": "status"},
        {"$set": {
            "type": "status",
            "last_synced_at": now,
            "row_count": count,
            "status": "synced",
        }},
        upsert=True,
    )
    return {"success": True, "rows_synced": count, "synced_at": now.isoformat()}


@router.post("/send-email")
async def send_excel_email(
    payload: ExcelEmailRequest,
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    """Email the business register (attachment placeholder — configure storage)."""
    success, error = await send_email_async(
        to=payload.to,
        subject=payload.subject,
        body=payload.body,
    )
    if not success:
        raise HTTPException(502, f"Email failed: {error}")
    return {"success": True, "sent_to": payload.to}


@router.post("/upload-drive")
async def upload_excel_to_drive(db: AsyncIOMotorDatabase = Depends(get_db)):
    """Upload the business register to Google Drive (requires Drive scope)."""
    return {
        "success": False,
        "message": "Google Drive upload requires GOOGLE_DRIVE_FOLDER_ID env var and Drive scope in OAuth token.",
    }
