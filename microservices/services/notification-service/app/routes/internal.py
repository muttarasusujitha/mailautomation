"""Private service contract for notification delivery logs and metrics."""
from datetime import datetime
from typing import Any, Dict, Literal, Optional
import httpx

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from motor.motor_asyncio import AsyncIOMotorDatabase
from pydantic import BaseModel

from app.config import get_settings
from app.clients.admin_settings import get_admin_settings_section
from shared.database.service import get_db

router = APIRouter()
settings = get_settings()
Channel = Literal["whatsapp", "teams"]


class LogPage(BaseModel):
    items: list[Dict[str, Any]]
    total: int
    page: int
    page_size: int


class WhatsAppMetrics(BaseModel):
    total: int
    sent: int
    delivered: int
    failed: int
    skipped: int
    replies: int


class OfflineCoordinationPatch(BaseModel):
    fields: Dict[str, Any] = {}
    booking_requested_item: Optional[str] = None


class OfflineCoordinationUpsert(BaseModel):
    fields: Dict[str, Any]


def require_internal_token(x_internal_service_token: Optional[str] = Header(None)) -> None:
    expected = settings.INTERNAL_SERVICE_TOKEN
    if not expected or x_internal_service_token != expected:
        raise HTTPException(status_code=403, detail="Forbidden: invalid internal token")


@router.get("/notifications/logs/{channel}", response_model=LogPage)
async def list_delivery_logs(
    channel: Channel,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    status: Optional[str] = None,
    _: None = Depends(require_internal_token),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    collection = db[f"{channel}_logs"]
    query = {"status": status} if status else {}
    total = await collection.count_documents(query)
    cursor = collection.find(query, {"_id": 0}).skip((page - 1) * page_size).limit(page_size).sort("created_at", -1)
    return LogPage(items=[doc async for doc in cursor], total=total, page=page, page_size=page_size)


@router.get("/notifications/whatsapp/metrics", response_model=WhatsAppMetrics)
async def whatsapp_metrics(
    start_at: Optional[datetime] = None,
    end_at: Optional[datetime] = None,
    _: None = Depends(require_internal_token),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    date_filter = {}
    if start_at is not None and end_at is not None:
        date_filter = {"$or": [
            {"sent_at": {"$gte": start_at, "$lte": end_at}},
            {"sent_at": {"$exists": False}, "created_at": {"$gte": start_at, "$lte": end_at}},
            {"sent_at": None, "created_at": {"$gte": start_at, "$lte": end_at}},
        ]}
    collection = db["whatsapp_logs"]

    async def count(query: dict) -> int:
        return await collection.count_documents({"$and": [date_filter, query]} if date_filter else query)

    return WhatsAppMetrics(
        total=await count({}),
        sent=await count({"status": {"$in": ["queued", "sent", "delivered", "read"]}}),
        delivered=await count({"status": {"$in": ["delivered", "read"]}}),
        failed=await count({"status": {"$in": ["failed", "undelivered"]}}),
        skipped=await count({"status": "skipped"}),
        replies=await count({"$or": [{"direction": "inbound"}, {"status": "received"}]}),
    )


@router.delete("/notifications/logs/{channel}")
async def clear_delivery_logs(
    channel: Channel,
    _: None = Depends(require_internal_token),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    result = await db[f"{channel}_logs"].delete_many({})
    return {"deleted_count": result.deleted_count}


@router.get("/offline-coordination/tasks")
async def get_offline_coordination_task(
    requirement_id: str,
    trainer_id: str,
    _: None = Depends(require_internal_token),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    task = await db["offline_coordination_tasks"].find_one(
        {"requirement_id": requirement_id, "trainer_id": trainer_id}, {"_id": 0},
    )
    return {"task": task or {}}


@router.post("/offline-coordination/tasks")
async def upsert_offline_coordination_task(
    payload: OfflineCoordinationUpsert,
    _: None = Depends(require_internal_token),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    fields = payload.fields
    requirement_id = str(fields.get("requirement_id") or "").strip()
    trainer_id = str(fields.get("trainer_id") or "").strip()
    task_id = str(fields.get("task_id") or "").strip()
    allowed_fields = {
        "task_id", "requirement_id", "trainer_id", "trainer_name", "trainer_email", "client_email",
        "logistics_owners", "whatsapp_group_requested", "status", "whatsapp_group_status",
        "booking_requests", "created_at", "updated_at",
    }
    if not requirement_id or not trainer_id or not task_id or set(fields) - allowed_fields:
        raise HTTPException(status_code=422, detail="Invalid offline coordination task fields")
    set_fields = {key: value for key, value in fields.items() if key != "created_at"}
    await db["offline_coordination_tasks"].update_one(
        {"_id": task_id},
        {"$set": set_fields, "$setOnInsert": {
            "task_id": task_id,
            "status": "pending_trainer_po_approval",
            "whatsapp_group_status": "staff_action_required",
            "booking_requests": [],
            "created_at": fields.get("created_at") or datetime.utcnow(),
        }},
        upsert=True,
    )
    task = await db["offline_coordination_tasks"].find_one({"_id": task_id}, {"_id": 0}) or {}
    return {"task": task}


@router.patch("/offline-coordination/tasks")
async def patch_offline_coordination_task(
    payload: OfflineCoordinationPatch,
    requirement_id: str,
    trainer_id: str,
    _: None = Depends(require_internal_token),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    allowed_fields = {
        "status", "trainer_po_id", "trainer_po_sent_at", "updated_at",
        "whatsapp_group_creation_result", "whatsapp_group_status", "whatsapp_group_error",
        "logistics_owners", "blocked_live_booking_categories", "booking_request_status",
        "travel_agent_email", "booking_request_error", "booking_complete", "actual_expenses",
        "whatsapp_group_invite_link", "completed_at",
    }
    fields = {key: value for key, value in payload.fields.items() if key in allowed_fields}
    if len(fields) != len(payload.fields):
        raise HTTPException(status_code=422, detail="Unsupported offline coordination fields")
    if payload.booking_requested_item:
        if payload.booking_requested_item not in {"travel", "accommodation", "food"}:
            raise HTTPException(status_code=422, detail="Unsupported booking category")
        fields.setdefault("updated_at", datetime.utcnow())
        result = await db["offline_coordination_tasks"].update_one(
            {"requirement_id": requirement_id, "trainer_id": trainer_id},
            {"$set": fields, "$addToSet": {"booking_requested_items": payload.booking_requested_item}},
        )
    else:
        result = await db["offline_coordination_tasks"].update_one(
            {"requirement_id": requirement_id, "trainer_id": trainer_id}, {"$set": fields},
        )
    if not result.matched_count:
        raise HTTPException(status_code=404, detail="Offline coordination task not found")
    task = await db["offline_coordination_tasks"].find_one(
        {"requirement_id": requirement_id, "trainer_id": trainer_id}, {"_id": 0},
    )
    return {"task": task or {}}


@router.post("/notifications/whatsapp/groups/trainer-selection")
async def create_trainer_selection_group(
    payload: Dict[str, Any],
    _: None = Depends(require_internal_token),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    """Create an invite-only WhatsApp group after a client selects a trainer."""
    from app.config import get_settings
    from app.whatsapp import META_GRAPH_API_BASE

    settings = get_settings()
    requirement_id = str(payload.get("requirement_id") or "").strip()
    trainer_id = str(payload.get("trainer_id") or "").strip()
    if not requirement_id or not trainer_id:
        raise HTTPException(status_code=422, detail="requirement_id and trainer_id are required")

    task_id = f"trainer-selection:{requirement_id}:{trainer_id}"
    task = await db["trainer_whatsapp_groups"].find_one({"_id": task_id}, {"_id": 0})
    if task and task.get("whatsapp_group_status") not in {"pending", "staff_action_required"}:
        return task

    missing = [
        label for label, value in (
            ("client WhatsApp number", payload.get("client_phone")),
            ("trainer WhatsApp number", payload.get("trainer_phone")),
        ) if not str(value or "").strip()
    ]
    if missing:
        reason = f"Missing {' and '.join(missing)}"
        await db["trainer_whatsapp_groups"].update_one(
            {"_id": task_id},
            {"$set": {
                **payload,
                "_id": task_id,
                "whatsapp_group_status": "staff_action_required",
                "whatsapp_group_error": reason,
                "updated_at": datetime.utcnow(),
            }, "$setOnInsert": {"created_at": datetime.utcnow()}},
            upsert=True,
        )
        return {"success": False, "status": "staff_action_required", "reason": reason}

    cfg = await get_admin_settings_section("twilioCfg")
    provider = str(cfg.get("provider") or settings.WHATSAPP_PROVIDER).lower()
    token = cfg.get("metaAccessToken") or settings.META_WHATSAPP_ACCESS_TOKEN
    phone_id = cfg.get("metaPhoneNumberId") or settings.META_WHATSAPP_PHONE_NUMBER_ID
    if provider != "meta" or not token or not phone_id:
        update = {"whatsapp_group_status": "staff_action_required", "whatsapp_group_error": "Meta Cloud API credentials are not configured"}
        await db["trainer_whatsapp_groups"].update_one({"_id": task_id}, {"$set": {**payload, **update, "_id": task_id, "updated_at": datetime.utcnow()}}, upsert=True)
        return {"success": False, "status": update["whatsapp_group_status"], "reason": update["whatsapp_group_error"]}

    now = datetime.utcnow()
    subject = f"{payload.get('client_name') or 'Client'} - {payload.get('trainer_name') or 'Trainer'} - Clahan"[:128]
    await db["trainer_whatsapp_groups"].update_one(
        {"_id": task_id},
        {"$set": {**payload, "_id": task_id, "whatsapp_group_status": "creating", "whatsapp_group_subject": subject, "updated_at": now}, "$setOnInsert": {"created_at": now}},
        upsert=True,
    )
    version = cfg.get("metaApiVersion") or settings.META_GRAPH_API_VERSION or "v23.0"
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            response = await client.post(
                f"{META_GRAPH_API_BASE}/{version}/{phone_id}/groups",
                json={"messaging_product": "whatsapp", "subject": subject, "description": f"Training coordination for {requirement_id}.", "join_approval_mode": "auto_approve"},
                headers={"Authorization": f"Bearer {token}"},
            )
        result = response.json() if response.content else {}
        if response.status_code >= 400:
            error = (result.get("error") or {}).get("message") or response.text
            await db["trainer_whatsapp_groups"].update_one({"_id": task_id}, {"$set": {"whatsapp_group_status": "staff_action_required", "whatsapp_group_error": str(error)[:500], "updated_at": datetime.utcnow()}})
            return {"success": False, "status": "staff_action_required", "reason": str(error)[:500]}
        await db["trainer_whatsapp_groups"].update_one({"_id": task_id, "whatsapp_group_status": "creating"}, {"$set": {
            "whatsapp_group_request_id": str(result.get("request_id") or ""),
            "whatsapp_group_status": "awaiting_invite_webhook",
            "whatsapp_group_create_response": {key: value for key, value in result.items() if key != "access_token"},
            "updated_at": datetime.utcnow(),
        }})
        latest = await db["trainer_whatsapp_groups"].find_one({"_id": task_id}, {"_id": 0}) or {}
        return {"success": True, "status": latest.get("whatsapp_group_status", "awaiting_invite_webhook"), "request_id": str(result.get("request_id") or "")}
    except Exception as exc:
        await db["trainer_whatsapp_groups"].update_one({"_id": task_id}, {"$set": {"whatsapp_group_status": "staff_action_required", "whatsapp_group_error": str(exc)[:500], "updated_at": datetime.utcnow()}})
        return {"success": False, "status": "staff_action_required", "reason": str(exc)[:500]}
