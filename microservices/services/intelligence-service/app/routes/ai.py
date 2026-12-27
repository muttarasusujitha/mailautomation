"""AI analysis routes — analyze-reply, log-usage, assistant/chat."""
import logging
import re
import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional

import httpx
from fastapi import APIRouter, Depends, HTTPException
from motor.motor_asyncio import AsyncIOMotorDatabase
from pydantic import BaseModel

from shared.database.service import get_db
from app.config import get_settings

router = APIRouter()
logger = logging.getLogger(__name__)

NEGATIVE = ["not interested","not available","unable","cannot","busy","decline","withdraw"]
POSITIVE = ["available","interested","confirm","accept","happy to","yes","proceed"]


def reply_decision(body: str):
    # Quoted correspondence must not override the sender's current reply.
    text = re.split(r"(?im)^\s*(?:On .+wrote:|From:|-----Original Message-----|>)", body)[0].lower()
    clauses = re.split(r"[.!?;\n]+|\b(?:but|however|although)\b", text)
    negative = positive = False
    for clause in clauses:
        has_negative = any(re.search(r"\b" + re.escape(s) + r"\b", clause) for s in NEGATIVE)
        negative |= has_negative
        positive |= not has_negative and any(re.search(r"\b" + re.escape(s) + r"\b", clause) for s in POSITIVE)
    if negative and positive:
        return "mixed", "requires_review"
    if negative:
        return "negative", "mark_declined"
    if positive:
        return "positive", "mark_interested"
    return "neutral", "requires_review"


class AnalyzeReplyRequest(BaseModel):
    body: str
    subject: Optional[str] = ""
    from_email: Optional[str] = ""
    email_id: Optional[str] = ""
    trainer_id: Optional[str] = ""


class LogUsageRequest(BaseModel):
    model: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    operation: Optional[str] = ""
    trainer_id: Optional[str] = ""
    requirement_id: Optional[str] = ""
    cost_usd: Optional[float] = 0.0



@router.post("/analyze-reply")
async def analyze_reply(payload: AnalyzeReplyRequest):
    sentiment, action = reply_decision(payload.body)

    result = {"sentiment": sentiment, "action": action, "email_id": payload.email_id,
              "trainer_id": payload.trainer_id, "from_email": payload.from_email}

    if payload.email_id:
        settings = get_settings()
        if not settings.INTERNAL_SERVICE_TOKEN:
            raise HTTPException(status_code=503, detail="Email service access is not configured")
        try:
            async with httpx.AsyncClient(timeout=15) as client:
                response = await client.patch(
                    f"{settings.EMAIL_SERVICE_URL.rstrip('/')}/api/v1/emails/internal/logs/{payload.email_id}/reply-analysis",
                    headers={"X-Internal-Service-Token": settings.INTERNAL_SERVICE_TOKEN},
                    json={"sentiment": sentiment, "action": action},
                )
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 404:
                raise HTTPException(status_code=404, detail="Email log not found") from exc
            raise HTTPException(status_code=503, detail="Email service rejected the reply analysis") from exc
        except httpx.HTTPError as exc:
            raise HTTPException(status_code=503, detail="Email service is unavailable") from exc
    return {"success": True, **result}


@router.post("/log-usage")
async def log_ai_usage(payload: LogUsageRequest, db: AsyncIOMotorDatabase = Depends(get_db)):
    now = datetime.utcnow()
    doc = {**payload.model_dump(), "usage_id": f"AI-{uuid.uuid4().hex[:10].upper()}",
           "created_at": now}
    await db["ai_usage_logs"].insert_one(doc)
    doc.pop("_id", None)
    return {"success": True, "usage_id": doc["usage_id"]}
