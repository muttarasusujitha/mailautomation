from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.routes import dashboard
from shared.database.service import get_db


def _collection(count=0):
    cursor = Mock()
    cursor.sort.return_value = cursor
    cursor.limit.return_value = cursor
    cursor.to_list = AsyncMock(return_value=[])
    return SimpleNamespace(
        count_documents=AsyncMock(return_value=count),
        find=Mock(return_value=cursor),
        aggregate=Mock(return_value=SimpleNamespace(to_list=AsyncMock(return_value=[{"total": count}]))),
    )


def test_client_pending_counts_unresolved_needs_attention_emails(monkeypatch):
    from app.clients import dashboard_summaries
    async def count_client_emails(query):
        extra = query["$and"][-1]
        if extra == dashboard.NEEDS_ATTENTION_QUERY:
            return 2
        if dashboard.NEEDS_ATTENTION_QUERY in extra.get("$or", []):
            return 5
        return 1

    client_emails = _collection()
    client_emails.count_documents = AsyncMock(side_effect=count_client_emails)
    db = {name: _collection() for name in (
        "requirements", "trainers", "resume_uploads", "trainer_profile_leads", "email_logs",
        "client_leads", "shortlists", "whatsapp_logs",
    )}
    db["client_emails"] = client_emails
    app = FastAPI()
    app.include_router(dashboard.router, prefix="/dashboard")
    app.dependency_overrides[get_db] = lambda: db
    monkeypatch.setattr(dashboard_summaries, "requirements_summary", AsyncMock(return_value={}))
    monkeypatch.setattr(dashboard_summaries, "trainer_summary", AsyncMock(return_value={}))
    monkeypatch.setattr(dashboard_summaries, "resume_summary", AsyncMock(return_value={}))
    monkeypatch.setattr(dashboard_summaries, "client_lead_summary", AsyncMock(return_value={}))
    monkeypatch.setattr(dashboard_summaries, "trainer_lead_summary", AsyncMock(return_value={}))
    monkeypatch.setattr(dashboard_summaries, "email_summary", AsyncMock(return_value={"client_needs_attention": 2, "client_pending": 5}))
    monkeypatch.setattr(dashboard_summaries, "whatsapp_summary", AsyncMock(return_value={}))

    body = TestClient(app).get("/dashboard/stats").json()

    assert body["client_requests"]["needs_attention"] == 2
    assert body["client_requests"]["pending_approval"] == 5
    assert dashboard.NEEDS_ATTENTION_QUERY == {"needs_attention": True, "attention_resolved": {"$ne": True}}
