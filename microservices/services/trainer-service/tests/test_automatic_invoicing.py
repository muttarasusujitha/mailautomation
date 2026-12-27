import asyncio
import json
from types import SimpleNamespace

import httpx
import pytest
from fastapi import HTTPException

from app.routes import finance_approvals as finance


class Collection:
    """Small in-memory stand-in for the Motor calls these routes use."""

    def __init__(self, rows=None):
        self.rows = [dict(row) for row in rows or []]

    @staticmethod
    def _matches(row, query):
        for key, condition in query.items():
            value = row.get(key)
            if isinstance(condition, dict):
                if "$in" in condition and value not in condition["$in"]:
                    return False
                if "$ne" in condition and value == condition["$ne"]:
                    return False
            elif value != condition:
                return False
        return True

    async def find_one(self, query, projection=None):
        row = next((row for row in self.rows if self._matches(row, query)), None)
        return {key: value for key, value in row.items() if key != "_id"} if row else None

    async def update_one(self, query, update, upsert=False):
        row = next((row for row in self.rows if self._matches(row, query)), None)
        if row is None and upsert:
            row = {key: value for key, value in query.items() if not isinstance(value, dict)}
            self.rows.append(row)
        if row is None:
            return SimpleNamespace(modified_count=0, matched_count=0)
        row.update(update.get("$set") or {})
        return SimpleNamespace(modified_count=1, matched_count=1)

    async def insert_one(self, doc):
        doc["_id"] = "oid"  # Motor mutates the inserted document.
        self.rows.append(dict(doc))


class Database(dict):
    def __missing__(self, name):
        self[name] = Collection()
        return self[name]


def mail_transport(monkeypatch, fail_lab_send=False):
    sent = []

    def handle(request):
        if "/documents/" in request.url.path:
            return httpx.Response(200, content=b"%PDF-test")
        body = json.loads(request.content)
        if fail_lab_send and body["idempotency_key"].startswith("invoice:INV-LAB-"):
            return httpx.Response(500, json={"detail": "SMTP down"})
        sent.append(body)
        return httpx.Response(200, json={"success": True, "email_id": f"MAIL-{len(sent)}"})

    original = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: original(transport=httpx.MockTransport(handle), **kwargs))
    return sent


def client_po_db(status="pending_human_approval", lab_amount=30000.0):
    return Database(
        finance_approvals=Collection([{
            "finance_id": "FIN-1", "request_type": "po_to_invoice", "status": status,
            "requirement_id": "REQ-1", "trainer_id": "T-1", "client_email": "client@example.com",
            "commercial_breakdown": {"training_client_amount": 70000.0, "lab_client_amount": lab_amount},
        }]),
        requirements=Collection([{
            "requirement_id": "REQ-1", "client_email": "client@example.com",
            "client_name": "Acme", "technology_needed": "Kubernetes",
        }]),
    )


def po_payload(total_amount=70000):
    return finance.FinanceApproveRequest(
        client_name="Acme Ltd", client_email="client@example.com", po_number="PO-77", po_date="01-07-2026",
        total_amount=total_amount, gst_rate=18, billing_address="1 MG Road, Bengaluru", gstin="29ABCDE1234F1Z5",
        payment_terms="30 days", description="Training services",
    )


def invoices_of(db, kind=None):
    return [row for row in db["invoices"].rows if row.get("invoice_kind") == kind]


def test_combined_po_sends_training_and_lab_invoice_once(monkeypatch):
    sent = mail_transport(monkeypatch)
    db = client_po_db()

    result = asyncio.run(finance.approve_and_send_invoice("FIN-1", po_payload(), db))

    assert result["status"] == "invoice_sent"
    assert result["lab_invoice_status"] == "sent"
    [training] = invoices_of(db)
    [lab] = invoices_of(db, "lab")
    assert training["status"] == "sent" and training["total_amount"] == 70000
    assert lab["status"] == "sent" and lab["lab_requirement_id"] == "REQ-1"
    assert lab["total_amount"] == 30000 and lab["gst_rate"] == 18
    assert lab["client_po_number"] == "PO-77"
    assert lab["client_gstin"] == "29ABCDE1234F1Z5"
    assert lab["client_billing_address"] == "1 MG Road, Bengaluru"
    assert lab["source_finance_id"] == "FIN-1"
    assert [mail["mail_type"] for mail in sent] == ["finance_invoice", "invoice"]
    approval = db["finance_approvals"].rows[0]
    assert approval["status"] == "invoice_sent"
    assert approval["lab_invoice_id"] == lab["invoice_id"]
    assert db["requirements"].rows[0]["lab_invoice_status"] == "sent"

    # A repeated approve-send cannot re-claim the sent item...
    with pytest.raises(HTTPException) as exc:
        asyncio.run(finance.approve_and_send_invoice("FIN-1", po_payload(), db))
    assert exc.value.status_code == 404
    # ...and re-running the lab step reuses the existing, already sent lab invoice.
    again = asyncio.run(finance._send_lab_invoice_for_po(db, "FIN-1", approval, po_payload()))
    assert again["lab_invoice_id"] == lab["invoice_id"]
    assert len(invoices_of(db)) == 1 and len(invoices_of(db, "lab")) == 1
    assert len(sent) == 2


def test_lab_invoice_failure_keeps_training_invoice_sent(monkeypatch):
    sent = mail_transport(monkeypatch, fail_lab_send=True)
    db = client_po_db()

    result = asyncio.run(finance.approve_and_send_invoice("FIN-1", po_payload(), db))

    assert result["success"] is True and result["status"] == "invoice_sent"
    assert result["lab_invoice_status"] == "failed"
    assert invoices_of(db)[0]["status"] == "sent"
    assert invoices_of(db, "lab")[0]["status"] == "draft"
    approval = db["finance_approvals"].rows[0]
    assert approval["status"] == "invoice_sent"
    assert approval["lab_invoice_status"] == "failed"
    assert "Email service error" in approval["lab_invoice_error"]
    assert [mail["mail_type"] for mail in sent] == ["finance_invoice"]


def test_training_only_po_creates_no_lab_invoice(monkeypatch):
    sent = mail_transport(monkeypatch)
    db = client_po_db(lab_amount=0)

    result = asyncio.run(finance.approve_and_send_invoice("FIN-1", po_payload(), db))

    assert result["status"] == "invoice_sent"
    assert result["lab_invoice_status"] == "not_applicable"
    assert invoices_of(db, "lab") == []
    assert len(sent) == 1


def test_full_po_total_on_training_invoice_does_not_bill_lab_twice(monkeypatch):
    sent = mail_transport(monkeypatch)
    db = client_po_db()

    result = asyncio.run(finance.approve_and_send_invoice("FIN-1", po_payload(total_amount=100000), db))

    assert result["status"] == "invoice_sent"
    assert result["lab_invoice_status"] == "review_required"
    assert invoices_of(db, "lab") == []
    assert len(sent) == 1


@pytest.mark.parametrize("status", ["automation_blocked", "automation_failed"])
def test_approve_send_accepts_items_whose_automation_stopped(monkeypatch, status):
    mail_transport(monkeypatch)
    db = client_po_db(status=status, lab_amount=0)

    result = asyncio.run(finance.approve_and_send_invoice("FIN-1", po_payload(), db))

    assert result["status"] == "invoice_sent"
    assert db["finance_approvals"].rows[0]["status"] == "invoice_sent"


def test_trainer_po_retry_after_send_failure(monkeypatch):
    sent = mail_transport(monkeypatch)
    db = Database(
        finance_approvals=Collection([{
            "finance_id": "FIN-T", "request_type": "trainer_po", "status": "trainer_po_send_failed",
            "requirement_id": "REQ-1", "trainer_id": "T-1", "trainer_name": "Asha", "trainer_email": "trainer@example.com",
        }]),
        requirements=Collection([{"requirement_id": "REQ-1", "training_commercial_amount": 100000}]),
    )

    result = asyncio.run(finance.approve_and_send_trainer_po("FIN-T", db))

    assert result["status"] == "trainer_po_sent"
    assert db["finance_approvals"].rows[0]["status"] == "trainer_po_sent"
    assert db["purchase_orders"].rows[0]["total_amount"] == 70000
    assert sent[0]["idempotency_key"] == "trainer-po:FIN-T"


def test_retry_after_failed_send_reuses_the_invoice_and_never_sends_twice(monkeypatch):
    # The first attempt delivered the mail but timed out before recording it.
    delivered = {}

    def handle(request):
        if "/documents/" in request.url.path:
            return httpx.Response(200, content=b"%PDF-test")
        body = json.loads(request.content)
        key = body["idempotency_key"]
        if key in delivered:
            return httpx.Response(200, json={"success": True, "email_id": delivered[key], "already_sent": True})
        delivered[key] = f"MAIL-{len(delivered) + 1}"
        if body["mail_type"] == "finance_invoice" and len(delivered) == 1:
            raise httpx.ReadTimeout("email-service did not answer in time", request=request)
        return httpx.Response(200, json={"success": True, "email_id": delivered[key]})

    original = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: original(transport=httpx.MockTransport(handle), **kwargs))
    db = client_po_db()

    with pytest.raises(HTTPException):
        asyncio.run(finance.approve_and_send_invoice("FIN-1", po_payload(), db))
    first = db["finance_approvals"].rows[0]
    assert first["status"] == "approved_invoice_send_failed"

    result = asyncio.run(finance.approve_and_send_invoice("FIN-1", po_payload(), db))

    assert result["status"] == "invoice_sent"
    assert result["invoice_id"] == first["invoice_id"]
    training = invoices_of(db)
    assert len(training) == 1 and training[0]["status"] == "sent"
    assert len(db["purchase_orders"].rows) == 1
    # One training invoice key was used for both attempts, so the client got it once.
    assert [key for key in delivered if key.startswith("finance-invoice:")] == [
        f"finance-invoice:{first['invoice_id']}:client@example.com"]


def test_first_send_reuses_the_draft_invoice_saved_for_the_po(monkeypatch):
    mail_transport(monkeypatch)
    db = client_po_db()
    db["finance_approvals"].rows[0].update(po_id="PO-DRAFT", invoice_id="INV-DRAFT")
    db["invoices"].rows.append({"invoice_id": "INV-DRAFT", "po_id": "PO-DRAFT", "source_finance_id": "FIN-1", "status": "draft"})
    db["purchase_orders"].rows.append({"po_id": "PO-DRAFT", "source_finance_id": "FIN-1", "status": "draft"})

    result = asyncio.run(finance.approve_and_send_invoice("FIN-1", po_payload(), db))

    assert result["invoice_id"] == "INV-DRAFT" and result["po_id"] == "PO-DRAFT"
    [training] = invoices_of(db)
    assert training["invoice_id"] == "INV-DRAFT" and training["status"] == "sent"
    assert len(db["purchase_orders"].rows) == 1
    # The lab invoice is a separate document and is not overwritten.
    [lab] = invoices_of(db, "lab")
    assert lab["invoice_id"] != "INV-DRAFT"

def test_retry_with_a_changed_amount_sends_a_corrected_invoice(monkeypatch):
    sent = []

    def handle(request):
        if "/documents/" in request.url.path:
            return httpx.Response(200, content=b"%PDF-test")
        body = json.loads(request.content)
        sent.append(body)
        if body["mail_type"] == "finance_invoice" and len(sent) == 1:
            raise httpx.ReadTimeout("email-service did not answer in time", request=request)
        return httpx.Response(200, json={"success": True, "email_id": f"MAIL-{len(sent)}"})

    original = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: original(transport=httpx.MockTransport(handle), **kwargs))
    db = client_po_db(lab_amount=0)

    with pytest.raises(HTTPException):
        asyncio.run(finance.approve_and_send_invoice("FIN-1", po_payload(70000), db))
    first_id = db["finance_approvals"].rows[0]["invoice_id"]

    result = asyncio.run(finance.approve_and_send_invoice("FIN-1", po_payload(65000), db))

    assert result["invoice_id"] != first_id
    old = next(row for row in db["invoices"].rows if row["invoice_id"] == first_id)
    new = next(row for row in db["invoices"].rows if row["invoice_id"] == result["invoice_id"])
    assert old["status"] == "superseded" and old["superseded_by"] == new["invoice_id"]
    assert old["total_amount"] == 70000  # what the client may have received stays on record
    assert new["status"] == "sent" and new["total_amount"] == 65000
    keys = [mail["idempotency_key"] for mail in sent if mail["mail_type"] == "finance_invoice"]
    assert keys == [f"finance-invoice:{first_id}:client@example.com",
                    f"finance-invoice:{new['invoice_id']}:client@example.com"]


def test_unsent_draft_is_repriced_in_place():
    db = client_po_db(lab_amount=0)
    draft = {"invoice_id": "INV-DRAFT", "status": "draft", "total_amount": 70000, "gst_rate": 18}
    assert not finance._invoice_terms_changed(draft, po_payload(65000))
    attempted = {**draft, "send_attempted_at": "2026-12-10"}
    assert finance._invoice_terms_changed(attempted, po_payload(65000))
    assert not finance._invoice_terms_changed(attempted, po_payload(70000))
