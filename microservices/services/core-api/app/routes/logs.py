from typing import Optional

from fastapi import APIRouter, Query
from shared.models.schemas import EmailLog, PaginatedResponse

from app.clients.communication_logs import delivery_logs, email_log, email_logs

router = APIRouter()


@router.get("/email", response_model=PaginatedResponse)
async def list_email_logs(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    customer_id: Optional[str] = None,
    direction: Optional[str] = None,
    status: Optional[str] = None,
):
    result = await email_logs(
        page=page,
        page_size=page_size,
        customer_id=customer_id,
        direction=direction,
        status=status,
    )
    items = [EmailLog(**item) for item in result.get("items", [])]
    total = int(result.get("total", 0))
    return PaginatedResponse(
        items=items,
        total=total,
        page=int(result.get("page", page)),
        page_size=int(result.get("page_size", page_size)),
        pages=max(1, (total + page_size - 1) // page_size),
    )


@router.get("/email/{log_id}", response_model=EmailLog)
async def get_email_log(log_id: str):
    return EmailLog(**(await email_log(log_id)))


@router.get("/whatsapp")
async def list_whatsapp_logs(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    status: Optional[str] = None,
):
    return await delivery_logs("whatsapp", page=page, page_size=page_size, status=status)


@router.get("/teams")
async def list_teams_logs(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    status: Optional[str] = None,
):
    return await delivery_logs("teams", page=page, page_size=page_size, status=status)
