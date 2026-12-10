import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.agents.email_classifier import classify_email
from app.routes import inbox, inbox_actions


ANGRY_REQUEST = "This is unacceptable, I am furious. We need a Python trainer for 5 days"
NORMAL_REQUEST = "We need a Python trainer for 5 days ASAP"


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
    """Empty Mongo collection that records writes."""

    def __init__(self):
        self.updates = []
        self.find_one = AsyncMock(return_value=None)
        self.insert_one = AsyncMock()
        self.delete_one = AsyncMock()
        self.delete_many = AsyncMock()
        self.update_many = AsyncMock()
        self.count_documents = AsyncMock(return_value=0)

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


def _process_inbound(monkeypatch, body):
    db = _Database()
    sender = AsyncMock(return_value={"success": True, "sent_at": inbox._now(), "to": "asha@client.example"})
    monkeypatch.setattr(inbox, "_auto_send_settings", AsyncMock(return_value={"enabled": True, "threshold": 0.85}))
    monkeypatch.setattr(inbox, "_send_client_auto_reply", sender)
    monkeypatch.setattr(inbox, "_create_requirement", AsyncMock(return_value={"requirement_id": "REQ-1"}))
    monkeypatch.setattr(inbox, "_send_initial_trainer_mail", AsyncMock(return_value={"success": False}))
    monkeypatch.setattr(inbox_actions, "_enrich_email_draft", AsyncMock(side_effect=lambda db, doc, reply, **kw: reply))
    email_doc = {
        "email_id": "IN-SAFETY-1",
        "from_email": "asha@client.example",
        "from_name": "Asha",
        "subject": "Python training",
        "body": body,
        "gmail_message_id": "<in-safety-1@client.example>",
        "received_at": inbox._now(),
    }
    result = asyncio.run(inbox._process_client_requirement_email(db, email_doc))
    stored = {}
    for _query, update in db["client_emails"].updates:
        stored.update(update.get("$set") or {})
    return result, stored, sender


def test_classifier_safety_hold_uses_scenario_and_angry_sentiment_only():
    assert inbox._classifier_safety_hold(classify_email(body=ANGRY_REQUEST)) == "angry"
    assert inbox._classifier_safety_hold({"scenario": "legal_notice", "sentiment": "neutral"}) == "legal_notice"
    # Everyday "ASAP"/"issue" wording must not hold a normal reply.
    assert inbox._classifier_safety_hold({"scenario": "new_training_requirement", "urgency": "critical", "sentiment": "frustrated"}) == ""
    assert inbox._classifier_safety_hold(classify_email(body=NORMAL_REQUEST)) == ""


def test_angry_training_request_gets_only_the_neutral_acknowledgment(monkeypatch):
    result, stored, sender = _process_inbound(monkeypatch, ANGRY_REQUEST)

    # The generated reply is held; only the fixed neutral acknowledgment goes out.
    sender.assert_awaited_once()
    assert sender.await_args.kwargs["fixed_reply_kind"] == "neutral_acknowledgment"
    automation = stored["mail_automation"]
    assert automation["auto_send_candidate"] is False
    assert automation["auto_send_eligible"] is False
    assert automation["auto_send_block_reason"] == "requires_human_review:angry"
    assert stored["auto_send_block_reason"] == "requires_human_review:angry"
    assert stored["status"] == "auto_acknowledged"
    assert stored["needs_attention"] is True
    assert stored["email_classification"]["classifier_safety_hold"] == "angry"
    assert stored.get("draft_reply")
    assert result.get("status") != "auto_sent"


def test_normal_training_request_is_still_auto_send_eligible(monkeypatch):
    _result, stored, sender = _process_inbound(monkeypatch, NORMAL_REQUEST)

    automation = stored["mail_automation"]
    assert automation["auto_send_candidate"] is True
    assert automation["auto_send_eligible"] is True
    assert automation["auto_send_block_reason"] == ""
    sender.assert_awaited_once()
    assert stored["status"] == "auto_sent"


def test_other_auto_send_gates_respect_stored_classifier_hold(monkeypatch):
    email_doc = {
        "email_id": "IN-2",
        "from_email": "asha@client.example",
        "subject": "Python training",
        "body": "We need a Python trainer",
        "email_classification": {
            "person_type": "corporate_client",
            "scenario": "new_training_requirement",
            "sentiment": "neutral",
            "classifier_safety_hold": "cancellation",
        },
    }
    reply = {"subject": "Re: Python training", "body": "Hello Asha"}
    assert inbox._should_attempt_auto_reply(email_doc, {"enabled": True, "threshold": 0}, True, reply, confidence=1) is False

    monkeypatch.setattr(inbox, "_auto_send_settings", AsyncMock(return_value={"enabled": True}))
    monkeypatch.setattr(inbox, "_auto_send_risk_reason", lambda doc: "")
    send = AsyncMock(return_value=(True, ""))
    monkeypatch.setattr(inbox, "send_email_async", send)
    result = asyncio.run(inbox._send_client_auto_reply(_Database(), email_doc, reply))
    assert result["success"] is False
    assert result["reason"] == "requires_human_review:cancellation"
    send.assert_not_awaited()


def test_regenerate_saves_a_draft_and_never_sends(monkeypatch):
    monkeypatch.setattr(inbox_actions, "approve_inbox_reply", AsyncMock(side_effect=AssertionError("must not send")))
    monkeypatch.setattr(inbox_actions, "send_email_async", AsyncMock(side_effect=AssertionError("must not send")))
    monkeypatch.setattr(inbox_actions, "_enrich_email_draft", AsyncMock(side_effect=lambda db, doc, reply, **kw: reply))
    monkeypatch.setattr(
        "app.agents.offline_replies.reply_for_stored_message",
        AsyncMock(return_value={"subject": "Re: Python", "body": "Hello Asha, thanks."}),
    )
    # Even with deployment auto-send on, a regenerated draft waits for approval.
    monkeypatch.setattr("app.config.get_settings", lambda: SimpleNamespace(AUTO_SEND_ENABLED=True))
    records = SimpleNamespace(
        find_one=AsyncMock(return_value={"email_id": "IN-3", "subject": "Python", "from_email": "asha@client.example"}),
        update_one=AsyncMock(),
    )
    db = {
        "automation_settings": SimpleNamespace(find_one=AsyncMock(return_value={"value": "template"})),
        "client_emails": records,
    }

    result = asyncio.run(inbox_actions.regenerate_reply("IN-3", inbox_actions.RegenerateRequest(), db))

    assert result["status"] == "pending_approval"
    assert result["reply_status"] == "pending_review"
    assert result["generated_reply"]["body"] == "Hello Asha, thanks."
    saved = records.update_one.await_args.args[1]["$set"]
    assert saved["draft_reply"] == "Hello Asha, thanks."
    assert saved["reply_status"] == "pending_review"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Please process the refunds today", "risky_keyword:refund"),
        ("Share the pending payments", "risky_keyword:payment"),
        ("Please share the quoted dates", ""),
        ("Our contractor will join the session", ""),
    ],
)
def test_risk_keywords_match_plurals_but_not_other_words(monkeypatch, text, expected):
    monkeypatch.setattr(
        inbox, "get_settings", lambda: SimpleNamespace(AUTO_SEND_RISK_KEYWORDS="refund,payment,quote,contract"),
    )
    assert inbox._auto_send_risk_reason({"subject": "", "body": text}) == expected


def test_cancellation_is_not_hidden_by_a_client_workflow_match():
    classification = classify_email(
        subject="Re: Python training",
        body="Please cancel the training, any update on the invoice is not needed now.",
        sender_email="asha@client.example",
    )
    assert classification["scenario"] == "cancellation"
    assert classification["requires_human"] is True


def test_combined_po_auto_invoice_bills_training_amount_only(monkeypatch):
    posted = {}

    class _Response:
        def raise_for_status(self):
            return None

        def json(self):
            return {"status": "invoice_sent", "invoice_id": "INV-1"}

    class _Client:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, json=None):
            posted["url"] = url
            posted["json"] = json
            return _Response()

    db = _Database()
    requirement = {"requirement_id": "REQ-PO", "status": "active", "client_email": "asha@client.example"}
    db["requirements"].find_one = AsyncMock(return_value=requirement)
    monkeypatch.setattr(inbox.httpx, "AsyncClient", _Client)
    monkeypatch.setattr(inbox, "_auto_send_settings", AsyncMock(return_value={"enabled": True, "threshold": 0.85}))
    monkeypatch.setattr(inbox, "extract_purchase_order_attachments", lambda attachments: {
        "status": "extracted",
        "documents": [{"filename": "po.pdf"}],
        "fields": {
            "po_number": "PO-77",
            "total_amount": 120000,
            "gst_rate": 18,
            "client_name": "Client Co",
            "description": "Python training and lab",
            "auto_processing_eligible": True,
        },
    })
    import shared.commercial_policy as commercial_policy
    monkeypatch.setattr(commercial_policy, "commercial_breakdown", lambda requirement: {
        "needs_lab_price": False,
        "invalid": False,
        "training_client_amount": 100000,
        "lab_client_amount": 20000,
    })
    email_doc = {
        "email_id": "IN-PO-1",
        "from_email": "asha@client.example",
        "from_name": "Asha",
        "subject": "Purchase order attached",
        "body": "Please find the purchase order attached.",
        "requirement_id": "REQ-PO",
        "gmail_message_id": "<in-po-1@client.example>",
        "received_at": inbox._now(),
        "attachments": [{"filename": "po.pdf", "content_base64": ""}],
    }

    result = asyncio.run(inbox._process_client_requirement_email(db, email_doc))

    assert result["status"] == "invoice_sent", result
    assert posted["json"]["total_amount"] == 100000
    assert posted["json"]["description"] == "Training services"


def test_approve_does_not_resend_after_an_automatic_reply(monkeypatch):
    client_doc = {
        "email_id": "IN-5",
        "from_email": "asha@client.example",
        "subject": "Python training",
        "draft_reply": "Hello Asha",
        "gmail_message_id": "<in-5@client.example>",
    }
    auto_reply_log = {
        "mail_type": "client_auto_reply",
        "status": "sent",
        "to_email": "asha@client.example",
        "source_email_id": "IN-5",
        "sent_at": inbox._now(),
    }

    async def find_log(query, *args, **kwargs):
        mail_types = query["mail_type"]["$in"] if isinstance(query.get("mail_type"), dict) else [query.get("mail_type")]
        return auto_reply_log if auto_reply_log["mail_type"] in mail_types else None

    email_logs = SimpleNamespace(find_one=AsyncMock(side_effect=find_log), insert_one=AsyncMock())
    client_emails = SimpleNamespace(find_one=AsyncMock(return_value=client_doc), update_one=AsyncMock())
    send = AsyncMock(return_value=(True, ""))
    monkeypatch.setattr(inbox_actions, "send_email_async", send)
    monkeypatch.setattr(inbox_actions, "_smtp_config", AsyncMock(return_value={}))
    monkeypatch.setattr("app.recipient_guard.recipient_error", AsyncMock(return_value=""))

    result = asyncio.run(inbox_actions.approve_inbox_reply(
        "IN-5",
        inbox_actions.ApproveRequest(send_now=True),
        {"client_emails": client_emails, "email_logs": email_logs},
    ))

    send.assert_not_awaited()
    email_logs.insert_one.assert_not_awaited()
    assert result["status"] == "sent"
