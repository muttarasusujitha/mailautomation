import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException

from app.routes import emails


class EmailLogCollection:
    def __init__(self, record):
        self.record = dict(record)
        self.update_calls = []

    async def find_one(self, query, projection=None):
        if query.get("email_id") != self.record.get("email_id"):
            return None
        if "status" in query and query["status"] != self.record.get("status"):
            return None
        if projection and projection.get("status"):
            return {"status": self.record.get("status")}
        return dict(self.record)

    async def find_one_and_update(self, query, update, return_document=None):
        if self.record.get("email_id") != query.get("email_id") or self.record.get("status") != "failed":
            return None
        direction = self.record.get("direction")
        if direction not in (None, "", "outbound"):
            return None
        self.record.update(update["$set"])
        for key, value in update.get("$inc", {}).items():
            self.record[key] = int(self.record.get(key) or 0) + value
        return dict(self.record)

    async def update_one(self, query, update):
        self.update_calls.append((query, update))
        if any(self.record.get(key) != value for key, value in query.items()):
            return SimpleNamespace(modified_count=0)
        self.record.update(update.get("$set", {}))
        for key in update.get("$unset", {}):
            self.record.pop(key, None)
        return SimpleNamespace(modified_count=1)


class FakeDb:
    def __init__(self, email_log):
        self.email_logs = email_log
        self.requirements = SimpleNamespace(update_one=AsyncMock())

    def __getitem__(self, name):
        return getattr(self, name)


def test_retry_requires_full_original_body(monkeypatch):
    db = FakeDb(EmailLogCollection({
        "email_id": "E-1", "direction": "outbound", "status": "failed",
        "recipient": "recipient@example.com", "subject": "Training details",
        "body_snippet": "A truncated preview",
    }))
    send = AsyncMock()
    monkeypatch.setattr(emails, "send_email_async", send)

    with pytest.raises(HTTPException) as exc:
        asyncio.run(emails.retry_email("E-1", db))

    assert exc.value.status_code == 422
    send.assert_not_awaited()


def test_retry_claims_failed_row_and_reuses_message_id(monkeypatch):
    db = FakeDb(EmailLogCollection({
        "email_id": "E-2", "direction": "outbound", "status": "failed",
        "recipient": "recipient@example.com", "subject": "Training details",
        "body": "The complete message body.", "message_id_header": "<stable@example.com>",
        "retry_count": 1,
    }))
    send = AsyncMock(return_value=(True, ""))
    recipient_guard = AsyncMock(return_value=None)
    monkeypatch.setattr(emails, "send_email_async", send)
    monkeypatch.setattr("app.recipient_guard.recipient_error", recipient_guard)

    result = asyncio.run(emails.retry_email("E-2", db))

    assert result["success"] is True
    send.assert_awaited_once_with(
        to="recipient@example.com", subject="Training details",
        body="The complete message body.", message_id_header="<stable@example.com>",
    )
    assert db.email_logs.record["status"] == "sent"
    assert db.email_logs.record["retry_count"] == 2
    assert "retry_attempt_id" not in db.email_logs.record


def test_retry_rejects_non_failed_rows_without_sending(monkeypatch):
    db = FakeDb(EmailLogCollection({
        "email_id": "E-3", "direction": "outbound", "status": "retrying",
        "recipient": "recipient@example.com", "subject": "Training details", "body": "Body",
    }))
    send = AsyncMock()
    monkeypatch.setattr(emails, "send_email_async", send)

    with pytest.raises(HTTPException) as exc:
        asyncio.run(emails.retry_email("E-3", db))

    assert exc.value.status_code == 409
    send.assert_not_awaited()
