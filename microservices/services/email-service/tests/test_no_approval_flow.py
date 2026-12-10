"""Client email flow runs without owner approval: held replies get a neutral acknowledgment."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from pymongo.errors import DuplicateKeyError

from app.routes import inbox, inbox_actions


DETAILED_REQUEST = (
    "We need a Python trainer for 5 days, online, for 20 participants, "
    "from 10 March 2027 to 14 March 2027, 9 AM to 5 PM IST."
)
ANGRY_REQUEST = "This is unacceptable, I am furious about the delay. " + DETAILED_REQUEST
REFUND_REQUEST = DETAILED_REQUEST + " Please also explain your refund policy."


class _Cursor:
    def sort(self, *args, **kwargs):
        return self

    def limit(self, *args, **kwargs):
        return self

    def skip(self, *args, **kwargs):
        return self

    async def to_list(self, *args, **kwargs):
        return []

    def __aiter__(self):
        return self

    async def __anext__(self):
        raise StopAsyncIteration


class _Collection:
    """Empty Mongo collection that records writes and enforces unique _id."""

    def __init__(self):
        self.updates = []
        self.inserted = []
        self.find_one = AsyncMock(return_value=None)
        self.delete_one = AsyncMock()
        self.delete_many = AsyncMock()
        self.update_many = AsyncMock()
        self.count_documents = AsyncMock(return_value=0)

    async def insert_one(self, document):
        if "_id" in document and any(item.get("_id") == document["_id"] for item in self.inserted):
            raise DuplicateKeyError("duplicate _id")
        self.inserted.append(document)
        return SimpleNamespace(inserted_id=document.get("_id"))

    async def update_one(self, query, update, *args, **kwargs):
        self.updates.append((query, update))
        return SimpleNamespace(matched_count=1, modified_count=1, upserted_id=None)

    def find(self, *args, **kwargs):
        return _Cursor()

    def aggregate(self, *args, **kwargs):
        return _Cursor()


class _Database(dict):
    def __missing__(self, name):
        self[name] = _Collection()
        return self[name]


def _email(body, **extra):
    return {
        "email_id": "IN-NOAPPROVAL-1",
        "from_email": "asha@client.example",
        "from_name": "Asha Rao",
        "subject": "Python training",
        "body": body,
        "gmail_message_id": "<in-noapproval-1@client.example>",
        "received_at": inbox._now(),
        **extra,
    }


def _stored(db):
    stored = {}
    for _query, update in db["client_emails"].updates:
        stored.update(update.get("$set") or {})
    return stored


@pytest.fixture
def flow(monkeypatch):
    """Run the real send path with only the SMTP call and external services mocked."""
    db = _Database()
    send = AsyncMock(return_value=(True, ""))
    create_requirement = AsyncMock(return_value={"requirement_id": "REQ-1"})
    settings = {"enabled": True, "threshold": 0.85}
    monkeypatch.setattr(inbox, "_auto_send_settings", AsyncMock(side_effect=lambda db: dict(settings)))
    monkeypatch.setattr(inbox, "send_email_async", send)
    monkeypatch.setattr(inbox, "_create_requirement", create_requirement)
    monkeypatch.setattr(inbox, "_send_initial_trainer_mail", AsyncMock(return_value={"sent": 0, "total": 0}))
    monkeypatch.setattr(inbox, "_relay_client_question_answer", AsyncMock(return_value={}))
    monkeypatch.setattr(inbox_actions, "_enrich_email_draft", AsyncMock(side_effect=lambda db, doc, reply, **kw: reply))

    def run(email_doc):
        return asyncio.run(inbox._process_client_requirement_email(db, email_doc))

    return SimpleNamespace(db=db, send=send, create_requirement=create_requirement, settings=settings, run=run)


def _assert_neutral_ack(sent_kwargs):
    body = sent_kwargs["body"]
    assert inbox.NEUTRAL_ACKNOWLEDGMENT_TEXT in body
    assert body.startswith("Hi Asha,\n\n")
    assert body.endswith(inbox._reply_signature())
    assert not sent_kwargs.get("attachments")
    lowered = body.lower()
    for forbidden in ("inr", "rs.", "\u20b9", "price", "trainer", "toc", "agenda", "lab", "profile"):
        assert forbidden not in lowered


def test_angry_training_request_creates_requirement_and_sends_one_acknowledgment(flow):
    email_doc = _email(ANGRY_REQUEST)

    first = flow.run(email_doc)
    second = flow.run(email_doc)

    flow.create_requirement.assert_awaited()
    assert first["requirement_id"] == "REQ-1"
    flow.send.assert_awaited_once()
    _assert_neutral_ack(flow.send.await_args.kwargs)
    assert flow.send.await_args.kwargs["subject"] == "Re: Python training"
    stored = _stored(flow.db)
    assert stored["status"] == "auto_acknowledged" and second["status"] == "auto_acknowledged"
    assert stored["processed"] is True
    assert stored["needs_attention"] is True
    assert stored["attention_reason"] == "requires_human_review:angry"
    # The full generated reply stays a draft the owner can still send.
    assert stored["draft_reply"] and inbox.NEUTRAL_ACKNOWLEDGMENT_TEXT not in stored["draft_reply"]
    logs = flow.db["email_logs"].inserted
    assert len(logs) == 1
    assert logs[0]["mail_type"] in inbox_actions.INBOUND_REPLY_MAIL_TYPES
    assert logs[0]["neutral_acknowledgment"] is True
    assert logs[0]["source_email_id"] == "IN-NOAPPROVAL-1"
    assert len(flow.db["email_send_locks"].inserted) == 1


def test_refund_keyword_still_creates_the_requirement_and_sends_the_acknowledgment(flow):
    result = flow.run(_email(REFUND_REQUEST))

    flow.create_requirement.assert_awaited_once()
    assert result["requirement_id"] == "REQ-1"
    flow.send.assert_awaited_once()
    _assert_neutral_ack(flow.send.await_args.kwargs)
    stored = _stored(flow.db)
    assert stored["status"] == "auto_acknowledged"
    assert stored["attention_reason"] == "payment_keyword:refund"
    assert stored["needs_attention"] is True


def test_payment_email_that_is_not_a_training_request_gets_the_acknowledgment(flow):
    result = flow.run(_email("Hello, please confirm when the refund for last month will be processed.", subject="Refund"))

    flow.create_requirement.assert_not_awaited()
    flow.send.assert_awaited_once()
    _assert_neutral_ack(flow.send.await_args.kwargs)
    assert result["status"] == "auto_acknowledged"
    assert _stored(flow.db)["attention_reason"] == "payment_keyword:refund"


@pytest.mark.parametrize(
    ("email_doc"),
    [
        _email("I am out of office until Monday with limited access to email.", subject="Out of Office: Python training"),
        _email(
            "Delivery to the following recipient failed permanently.",
            from_email="mailer-daemon@googlemail.com",
            from_name="Mail Delivery Subsystem",
            subject="Delivery Status Notification (Failure)",
        ),
    ],
)
def test_out_of_office_and_bounce_emails_get_no_reply(flow, email_doc):
    flow.run(email_doc)

    flow.send.assert_not_awaited()
    assert _stored(flow.db).get("status") != "auto_acknowledged"


@pytest.mark.parametrize("hold", sorted(inbox.NO_ACKNOWLEDGMENT_HOLDS))
def test_automated_holds_never_qualify_for_the_acknowledgment(hold):
    allowed = inbox._neutral_acknowledgment_allowed(
        _email("Auto reply"), {"person_type": "corporate_client"}, {"enabled": True}, {"body": "x"}, "", hold,
    )
    assert allowed is False


def test_auto_send_switch_off_sends_nothing(flow):
    flow.settings["enabled"] = False

    flow.run(_email(ANGRY_REQUEST))

    flow.send.assert_not_awaited()
    stored = _stored(flow.db)
    assert stored["status"] == "pending_approval"
    assert not stored.get("needs_attention")


def test_hold_bypass_only_accepts_the_fixed_acknowledgment(monkeypatch):
    monkeypatch.setattr(inbox, "_auto_send_settings", AsyncMock(return_value={"enabled": True}))
    send = AsyncMock(return_value=(True, ""))
    monkeypatch.setattr(inbox, "send_email_async", send)
    email_doc = {**_email(ANGRY_REQUEST), "email_classification": {"sentiment": "angry"}}

    result = asyncio.run(inbox._send_client_auto_reply(
        _Database(), email_doc, {"body": "Our price is INR 9000."}, fixed_reply_kind="neutral_acknowledgment",
    ))

    assert result["success"] is False and result["reason"] == "fixed_reply_mismatch"
    send.assert_not_awaited()


def _regenerate_db(doc, auto_send_enabled):
    records = SimpleNamespace(find_one=AsyncMock(return_value=doc), update_one=AsyncMock())
    admin = SimpleNamespace(find_one=AsyncMock(return_value={"clientInboxCfg": {"autoSendEnabled": auto_send_enabled}}))
    return {
        "automation_settings": SimpleNamespace(find_one=AsyncMock(return_value={"value": "template"})),
        "admin_settings": admin,
        "client_emails": records,
    }


@pytest.fixture
def regenerate(monkeypatch):
    approve = AsyncMock(return_value={"status": "sent", "reply_status": "sent", "error": ""})
    monkeypatch.setattr(inbox_actions, "approve_inbox_reply", approve)
    monkeypatch.setattr(inbox_actions, "_enrich_email_draft", AsyncMock(side_effect=lambda db, doc, reply, **kw: reply))
    monkeypatch.setattr(
        "app.agents.offline_replies.reply_for_stored_message",
        AsyncMock(return_value={"subject": "Re: Python", "body": "Hi Asha,\n\nThanks for the details."}),
    )
    return approve


def test_regenerate_sends_when_auto_send_is_on_and_nothing_holds_it(regenerate):
    doc = {"email_id": "IN-R1", "subject": "Python", "body": "We need a Python trainer.", "from_email": "asha@client.example"}

    result = asyncio.run(inbox_actions.regenerate_reply("IN-R1", inbox_actions.RegenerateRequest(), _regenerate_db(doc, True)))

    regenerate.assert_awaited_once()
    email_id, payload, _db = regenerate.await_args.args
    assert email_id == "IN-R1"
    assert payload.send_now is True
    assert payload.body == "Hi Asha,\n\nThanks for the details."
    assert result["status"] == "sent"
    assert result["generated_reply"]["body"] == "Hi Asha,\n\nThanks for the details."


@pytest.mark.parametrize(
    ("doc", "auto_send_enabled"),
    [
        ({"email_id": "IN-R2", "subject": "Python", "body": "Please share the refund status.", "from_email": "asha@client.example"}, True),
        ({"email_id": "IN-R3", "subject": "Python", "body": "We need a trainer.", "from_email": "asha@client.example",
          "email_classification": {"sentiment": "angry"}}, True),
        ({"email_id": "IN-R4", "subject": "Python", "body": "We need a trainer.", "from_email": "asha@client.example"}, False),
    ],
)
def test_regenerate_keeps_a_draft_when_held_or_switch_is_off(regenerate, doc, auto_send_enabled):
    result = asyncio.run(inbox_actions.regenerate_reply(
        doc["email_id"], inbox_actions.RegenerateRequest(), _regenerate_db(doc, auto_send_enabled),
    ))

    regenerate.assert_not_awaited()
    assert result["status"] == "pending_approval"
    assert result["reply_status"] == "pending_review"


def test_approve_can_send_the_full_reply_after_a_neutral_acknowledgment(monkeypatch):
    queries = []

    async def find_log(query, *args, **kwargs):
        queries.append(query)
        # Only the neutral acknowledgment exists, so a query that excludes it finds nothing.
        return None if query.get("neutral_acknowledgment") == {"$ne": True} else {"mail_type": "client_auto_reply"}

    doc = {"email_id": "IN-A1", "from_email": "asha@client.example", "subject": "Python", "draft_reply": "Full reply",
           "needs_attention": True, "gmail_message_id": "<in-a1@client.example>"}
    email_logs = SimpleNamespace(find_one=AsyncMock(side_effect=find_log), insert_one=AsyncMock())
    client_emails = SimpleNamespace(find_one=AsyncMock(return_value=doc), update_one=AsyncMock())
    send = AsyncMock(return_value=(True, ""))
    monkeypatch.setattr(inbox_actions, "send_email_async", send)
    monkeypatch.setattr(inbox_actions, "_smtp_config", AsyncMock(return_value={}))
    monkeypatch.setattr("app.recipient_guard.recipient_error", AsyncMock(return_value=""))

    result = asyncio.run(inbox_actions.approve_inbox_reply(
        "IN-A1", inbox_actions.ApproveRequest(send_now=True), {"client_emails": client_emails, "email_logs": email_logs},
    ))

    send.assert_awaited_once()
    assert result["status"] == "sent"
    saved = client_emails.update_one.await_args.args[1]["$set"]
    assert saved["attention_resolved"] is True


def _po_flow(monkeypatch, flow, fields):
    requirement = {"requirement_id": "REQ-PO", "status": "active", "client_email": "asha@client.example"}
    flow.db["requirements"].find_one = AsyncMock(return_value=requirement)
    monkeypatch.setattr(inbox, "extract_purchase_order_attachments", lambda attachments: {
        "status": "partial" if fields else "no_po_pdf",
        "documents": [{"filename": "po.pdf", "fields": fields}] if fields else [],
        "fields": fields,
    })
    return _email(
        "Please find the purchase order attached.",
        email_id="IN-PO-BLOCKED",
        subject="Purchase order attached",
        requirement_id="REQ-PO",
        gmail_message_id="<in-po-blocked@client.example>",
        attachments=[{"filename": "po.pdf", "content_base64": ""}],
    )


def test_blocked_po_sends_one_correction_request_listing_the_problems(monkeypatch, flow):
    email_doc = _po_flow(monkeypatch, flow, {
        "po_number": "",
        "total_amount": 120000,
        "auto_processing_eligible": False,
        "auto_processing_blockers": [
            "PO does not state a GST rate or tax exemption",
            "PO subtotal, GST rate, and grand total do not reconcile",
            "Missing required PO field: po number",
        ],
    })

    first = flow.run(email_doc)
    flow.run(email_doc)

    assert first["status"] == "automation_blocked"
    flow.send.assert_awaited_once()
    sent = flow.send.await_args.kwargs
    assert sent["to"] == "asha@client.example"
    assert sent["subject"] == "Re: Purchase order attached"
    assert "- GST rate missing\n- Totals do not add up\n- PO number missing" in sent["body"]
    assert "Please share a corrected PO" in sent["body"]
    assert not sent.get("attachments")
    stored = _stored(flow.db)
    assert stored["needs_attention"] is True
    assert stored["attention_reason"] == "po_validation_blocked"
    assert stored["po_correction_request"]["problems"] == ["GST rate missing", "Totals do not add up", "PO number missing"]
    assert [log["mail_type"] for log in flow.db["email_logs"].inserted] == ["client_po_correction_request"]


def test_po_email_without_a_readable_po_does_not_crash_or_send(monkeypatch, flow):
    result = flow.run(_po_flow(monkeypatch, flow, {}))

    assert result["status"] == "automation_blocked"
    flow.send.assert_not_awaited()
    assert _stored(flow.db)["needs_attention"] is True


def test_blocked_po_correction_respects_the_auto_send_switch(monkeypatch, flow):
    flow.settings["enabled"] = False
    email_doc = _po_flow(monkeypatch, flow, {
        "po_number": "", "auto_processing_eligible": False,
        "auto_processing_blockers": ["Missing required PO field: po number"],
    })

    result = flow.run(email_doc)

    assert result["status"] == "automation_blocked"
    flow.send.assert_not_awaited()


def test_fraud_or_phishing_email_gets_no_acknowledgment():
    from app.routes.inbox import _neutral_acknowledgment_allowed
    email_doc = {"from_email": "someone@example.com", "subject": "Security alert", "body": "verify your account"}
    reply = {"body": "draft"}
    settings = {"enabled": True}
    assert not _neutral_acknowledgment_allowed(
        email_doc, {"scenario": "fraud_security", "person_type": "unknown"}, settings, reply, "", "fraud_security")
    # A normal held email from a person still gets one.
    assert _neutral_acknowledgment_allowed(
        {"from_email": "priya@acme.in", "subject": "Training", "body": "We need a refund"},
        {"scenario": "client_payment_terms", "person_type": "corporate_client"}, settings, reply, "risky_keyword:refund", "")