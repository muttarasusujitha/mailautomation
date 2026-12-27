from datetime import datetime
import hmac
from typing import Any, Dict

from fastapi import APIRouter, Depends, Header, HTTPException
from motor.motor_asyncio import AsyncIOMotorDatabase

from app.config import get_settings
from shared.database.service import get_db

router = APIRouter(prefix="/internal")
PRIORITY_SCORES = {"critical": 100, "urgent": 75, "high": 50, "normal": 25, "low": 10}


def _authorize(token: str | None) -> None:
    expected = get_settings().INTERNAL_SERVICE_TOKEN
    if not expected or not token or not hmac.compare_digest(expected, token):
        raise HTTPException(401, "Valid internal service token required")


@router.post("/items", status_code=201)
async def create_review_item(
    payload: Dict[str, Any],
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    _authorize(x_internal_service_token)
    task_type = str(payload.get("task_type") or "").strip()
    task_data = payload.get("task_data")
    result = payload.get("result")
    if not task_type or not isinstance(task_data, dict) or not isinstance(result, dict):
        raise HTTPException(422, "task_type, task_data and result are required")
    priority = str(payload.get("priority") or "normal").lower()
    if priority not in PRIORITY_SCORES:
        priority = "normal"
    now = datetime.utcnow()
    item = {
        "task_type": task_type[:100], "task_data": task_data, "result": result,
        "priority": priority, "priority_score": PRIORITY_SCORES[priority],
        "status": "pending", "confidence": float(result.get("confidence") or 0),
        "method": str(result.get("method") or "unknown"),
        "reasoning": str(result.get("reasoning") or ""),
        "proposed_action": str(payload.get("proposed_action") or ""),
        "created_at": now, "updated_at": now, "reviewed_at": None,
        "reviewed_by": None, "decision": None, "notes": None,
        "executed_at": None, "execution_result": None,
    }
    inserted = await db["human_review_queue"].insert_one(item)
    return {"review_id": str(inserted.inserted_id), "priority": priority, "confidence": item["confidence"]}
