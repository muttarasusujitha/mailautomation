"""Safety checks for the Trainers page automation endpoints (trainer_automation.py)."""
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.routes import trainer_automation as ta
from shared.database.service import get_db

TRAINER = {"trainer_id": "TRN-1", "name": "Asha", "email": "asha@example.com", "primary_category": "DevOps"}


class Collection:
    def __init__(self, doc=None, fail_update=False):
        self.doc = doc
        self.fail_update = fail_update
        self.queries = []
        self.updates = []

    async def find_one(self, query, *args, **kwargs):
        self.queries.append(query)
        return dict(self.doc) if self.doc else None

    async def update_one(self, query, update):
        if self.fail_update:
            raise RuntimeError("mongo down")
        self.updates.append((query, update))
        return SimpleNamespace(modified_count=1)


class FakeEmailService:
    """Stands in for httpx.AsyncClient; records every POST to email-service."""

    def __init__(self, response=None):
        self.response = response or httpx.Response(200, json={"success": True, "email_id": "EML-1"})
        self.posts = []
        self.email_logs = []
        self.gets = []

    def __call__(self, *args, **kwargs):
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def post(self, url, json=None, **kwargs):
        self.posts.append({"url": url, "json": json})
        return self.response

    async def request(self, method, url, json=None, **kwargs):
        return await self.post(url, json=json, **kwargs)

    async def get(self, url, **kwargs):
        self.gets.append({"url": url, **kwargs})
        response = httpx.Response(200, json={"items": self.email_logs})
        response.request = httpx.Request("GET", url)
        return response


def _client(monkeypatch, *, email_logs=None, shortlists=None, response=None, trainer=TRAINER):
    db = {
        "trainers": Collection(trainer),
        "requirements": Collection({}),
        "email_logs": email_logs or Collection(),
        "shortlists": shortlists or Collection(),
    }
    service = FakeEmailService(response)
    if isinstance(db["email_logs"].doc, dict):
        service.email_logs = [db["email_logs"].doc]
    elif isinstance(db["email_logs"].doc, list):
        service.email_logs = db["email_logs"].doc
    monkeypatch.setattr(ta.httpx, "AsyncClient", service)
    app = FastAPI()
    app.include_router(ta.router, prefix="/api/v1/trainers")

    async def fake_db():
        return db

    app.dependency_overrides[get_db] = fake_db
    return TestClient(app), service, db


def _send(client, **overrides):
    payload = {"mail_type": "mail2", "body": "Hi Asha,\n\nPlease share details.\n\nRegards,\nClahan", "domain": "DevOps"}
    payload.update(overrides)
    return client.post("/api/v1/trainers/TRN-1/send-automation-mail", json=payload)


# --- send-automation-mail ---------------------------------------------------

def test_every_mail_type_gets_a_stable_idempotency_key(monkeypatch):
    client, service, _ = _client(monkeypatch)
    for mail_type in ("mail2", "mail2", "mail3", "first", "mail1"):
        assert _send(client, mail_type=mail_type, requirement_id="REQ-9").status_code == 200
    keys = [post["json"]["idempotency_key"] for post in service.posts]
    assert keys[0] == keys[1] == "trainer-mail2:REQ-9:TRN-1"
    assert keys[2] == "trainer-mail3:REQ-9:TRN-1"
    # Same format as the Shortlist send-mail Mail 1 key, so the pages dedupe each other.
    assert keys[3] == keys[4] == "trainer-mail1:REQ-9:TRN-1"
    assert _send(client, requirement_id="REQ-10").status_code == 200
    assert service.posts[-1]["json"]["idempotency_key"] == "trainer-mail2:REQ-10:TRN-1"


def test_key_without_requirement_is_scoped_by_domain(monkeypatch):
    client, service, _ = _client(monkeypatch)
    _send(client, domain="Dev Ops")
    _send(client, domain="AWS")
    keys = [post["json"]["idempotency_key"] for post in service.posts]
    assert keys == ["trainer-mail2:no-requirement:dev-ops:TRN-1", "trainer-mail2:no-requirement:aws:TRN-1"]


@pytest.mark.parametrize("response", [
    httpx.Response(200, content=b""),
    httpx.Response(200, text="OK"),
    httpx.Response(202, text="<html>accepted</html>"),
])
def test_successful_send_with_non_json_reply_is_not_an_error(monkeypatch, response):
    client, service, _ = _client(monkeypatch, response=response)
    res = _send(client)
    assert res.status_code == 200
    assert res.json()["success"] is True
    assert len(service.posts) == 1


def test_already_sent_is_reported_as_success(monkeypatch):
    response = httpx.Response(200, json={"success": True, "already_sent": True, "email_id": "EML-1"})
    client, _, _ = _client(monkeypatch, response=response)
    res = _send(client)
    assert res.status_code == 200
    assert res.json()["already_sent"] is True


def test_in_progress_and_failed_sends_are_not_reported_as_sent(monkeypatch):
    in_progress = httpx.Response(200, json={"success": False, "already_in_progress": True})
    client, _, db = _client(monkeypatch, response=in_progress)
    assert _send(client, requirement_id="REQ-9").status_code == 409
    failed = httpx.Response(502, json={"detail": {"message": "Email delivery failed", "error": "smtp"}})
    client, _, db = _client(monkeypatch, response=failed)
    assert _send(client, requirement_id="REQ-9").status_code == 502
    assert db["shortlists"].updates == []


def test_shortlist_update_failure_after_send_still_reports_success(monkeypatch):
    client, service, _ = _client(monkeypatch, shortlists=Collection(fail_update=True))
    res = _send(client, requirement_id="REQ-9")
    assert res.status_code == 200
    assert len(service.posts) == 1


def test_unknown_mail_type_is_rejected_before_sending(monkeypatch):
    client, service, _ = _client(monkeypatch)
    res = _send(client, mail_type="mail99")
    assert res.status_code == 422
    assert service.posts == []


def test_client_smtp_config_is_never_forwarded(monkeypatch):
    client, service, _ = _client(monkeypatch)
    res = _send(client, smtp_config={"smtpUser": "evil@example.com", "smtpPass": "x", "smtpHost": "10.0.0.5"})
    assert res.status_code == 200
    assert "smtp_config" not in service.posts[0]["json"]


def test_missing_body_is_still_refused(monkeypatch):
    client, service, _ = _client(monkeypatch)
    assert _send(client, body="").status_code == 409
    assert service.posts == []


# --- automation-pipeline/tick -----------------------------------------------

def _tick(client, **payload):
    return client.post("/api/v1/trainers/TRN-1/automation-pipeline/tick", json=payload)


@pytest.mark.parametrize("latest, expected_next, done", [
    (None, "mail1", False),
    ("first", "mail2", False),
    ("mail2_followup", "mail3", False),
    ("mail4", "mail5_ok", False),
    ("mail5_ok", "mail6_toc", False),
    ("mail5_no", None, True),
    ("mail7_confirm", None, True),
])
def test_tick_suggests_next_stage_and_sends_nothing(monkeypatch, latest, expected_next, done):
    logs = Collection({"mail_type": latest, "requirement_id": "REQ-9"} if latest else None)
    client, service, _ = _client(monkeypatch, email_logs=logs)
    res = _tick(client)
    assert res.status_code == 200
    data = res.json()
    assert data["next_stage"] == expected_next
    assert data["done"] is done
    assert data["sent_next"] is False
    assert service.posts == []


def test_tick_ignores_non_pipeline_and_failed_mails(monkeypatch):
    logs = Collection()
    client, service, _ = _client(monkeypatch, email_logs=logs)
    _tick(client, requirement_id="REQ-9")
    assert service.gets[0]["params"] == {"limit": 300}


def test_tick_offers_both_mail5_outcomes(monkeypatch):
    client, _, _ = _client(monkeypatch, email_logs=Collection({"mail_type": "mail4", "requirement_id": "REQ-9"}))
    assert _tick(client).json()["next_options"] == ["mail5_ok", "mail5_no"]


def test_tick_rejects_unknown_force_stage(monkeypatch):
    client, _, _ = _client(monkeypatch)
    assert _tick(client, force_stage="bogus").status_code == 422
    assert _tick(client, force_stage="mail3").json()["next_stage"] == "mail3"


# --- request-resume ---------------------------------------------------------

def test_request_resume_uses_domain_configured_sender_and_a_key(monkeypatch):
    monkeypatch.setattr(ta, "settings", SimpleNamespace(FROM_NAME="Clahan Technologies", FROM_EMAIL="team@clahan.example"))
    client, service, _ = _client(monkeypatch)
    res = client.post("/api/v1/trainers/TRN-1/request-resume", json={"domain": "Kubernetes"})
    assert res.status_code == 200
    sent = service.posts[0]["json"]
    assert "Kubernetes" in sent["subject"] and "Kubernetes" in sent["body"]
    assert sent["body"].endswith("Regards,\nClahan Technologies\nteam@clahan.example")
    assert "gmail.com" not in sent["body"]
    assert "smtp_config" not in sent
    assert sent["idempotency_key"] == "trainer-resume_request:no-requirement:kubernetes:TRN-1"


def test_request_resume_without_from_email_signs_with_name_only(monkeypatch):
    monkeypatch.setattr(ta, "settings", SimpleNamespace())
    monkeypatch.delenv("FROM_EMAIL", raising=False)
    monkeypatch.delenv("FROM_NAME", raising=False)
    client, service, _ = _client(monkeypatch)
    res = client.post("/api/v1/trainers/TRN-1/request-resume")
    assert res.status_code == 200
    body = service.posts[0]["json"]["body"]
    assert body.endswith("Regards,\nClahan Technologies")
    assert "DevOps" in body  # falls back to the trainer's own category


def test_request_resume_reports_failed_send(monkeypatch):
    client, _, _ = _client(monkeypatch, response=httpx.Response(502, json={"detail": "smtp down"}))
    res = client.post("/api/v1/trainers/TRN-1/request-resume", json={"domain": "AWS"})
    assert res.status_code == 502


def test_request_resume_empty_success_reply_is_success(monkeypatch):
    client, _, _ = _client(monkeypatch, response=httpx.Response(200, content=b""))
    res = client.post("/api/v1/trainers/TRN-1/request-resume?requirement_id=REQ-9", json={"domain": "AWS"})
    assert res.status_code == 200
