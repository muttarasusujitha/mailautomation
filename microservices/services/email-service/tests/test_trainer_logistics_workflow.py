import asyncio
import base64
from unittest.mock import AsyncMock
from types import SimpleNamespace

from app.routes import inbox
from app.routes.inbox import (
    _is_trainer_logistics_question,
    _logistics_ai_output_is_grounded,
    _verified_logistics_details,
)


class _Collection:
    def __init__(self, document):
        self.document = document
        self.updated = None

    async def find_one(self, *args, **kwargs):
        return self.document

    async def update_one(self, *args, **kwargs):
        self.updated = (args, kwargs)
        return SimpleNamespace(matched_count=1)


class _Database:
    def __init__(self):
        self.collections = {
            "trainer_logistics_queries": _Collection({
                "query_id": "LQ-001",
                "requirement_id": "REQ-001",
                "trainer_id": "TR-001",
                "trainer_name": "Asha",
                "trainer_email": "asha@example.com",
                "client_email": "client@example.com",
                "clarification_subject": "Travel / Stay Clarification Required - DevOps",
                "logistics_snapshot": {
                    "venue_address": "42 Main Road, Bengaluru",
                    "venue_maps_url": "https://www.google.com/maps/search/?api=1&query=42%20Main%20Road",
                },
                "status": "client_asked",
            }),
            "requirements": _Collection({"requirement_id": "REQ-001", "batch_flow": "proposal", "client_email": "client@example.com"}),
            "shortlists": _Collection({"top_trainers": [{"trainer_id": "TR-001", "email": "asha@example.com"}]}),
        }

    def __getitem__(self, name):
        return self.collections[name]


def test_travel_terms_are_detected_for_both_batch_types():
    # Detection is intentionally workflow-neutral; requirement linkage makes
    # it available to both confirmed and proposal batches.
    assert _is_trainer_logistics_question("Will local transport be reimbursed?")
    assert _is_trainer_logistics_question("Do you arrange hotel stay for onsite delivery?")


def test_food_and_meal_questions_are_detected():
    for question in ('Who provides food?', 'Are meals covered?', 'Lunch charges?', 'Per diem allowance?'):
        assert _is_trainer_logistics_question(question)


def test_partial_offline_reply_preserves_meals_and_only_requests_missing_stay(monkeypatch):
    db = _Database()
    queries = db["trainer_logistics_queries"]
    queries.document["required_fields"] = ["food", "accommodation"]
    email = {"from_email": "client@example.com", "subject": queries.document["clarification_subject"]}
    send = AsyncMock(return_value=(True, ""))
    monkeypatch.setattr(inbox, "_send_verified_workflow_email", send)
    monkeypatch.setattr(inbox, "_load_admin_settings", AsyncMock(return_value={}))
    async def reference(*args, **kwargs):
        return kwargs["reference_body"], "template"
    monkeypatch.setattr(inbox, "_client_pipeline_email_body", reference)
    first = asyncio.run(inbox._relay_client_logistics_answer(db, {**email, "body": "Food: client provides lunch"}))
    assert first["waiting_for_client_confirmation"]
    assert "Food:" not in send.call_args.kwargs["body"]
    queries.document.update(queries.updated[0][1]["$set"])
    second = asyncio.run(inbox._relay_client_logistics_answer(db, {**email, "body": "Accommodation: client books hotel"}))
    assert second["success"]
    assert send.call_args.kwargs["to"] == "asha@example.com"
    assert "client provides lunch" in send.call_args.kwargs["body"]
    assert "client books hotel" in send.call_args.kwargs["body"]


def test_selected_trainer_receives_later_client_details(monkeypatch):
    from app.routes import send
    db = _Database()
    db["requirements"].document["selected_trainer_id"] = "TR-001"
    deliver = AsyncMock(return_value={"success": True})
    monkeypatch.setattr(send, "send_single_email", deliver)
    message = {"requirement_id": "REQ-001", "gmail_message_id": "message-123",
               "body": "Venue: Bengaluru\nDuration: 5 days\nTraining dates: 1 to 5 February\nBudget: INR 100000"}
    asyncio.run(inbox._relay_selected_training_details(db, {**message, "from_email": "other@example.com"}))
    deliver.assert_not_awaited()
    asyncio.run(inbox._relay_selected_training_details(db, {**message, "from_email": "client@example.com"}))
    mail = deliver.call_args.args[0]
    assert str(mail.to) == "asha@example.com"
    assert "Bengaluru" in mail.body and "5 days" in mail.body and "1 to 5 February" in mail.body
    assert "100000" not in mail.body
    assert mail.idempotency_key.endswith(":message-123")


def test_location_does_not_answer_expense_question():
    assert inbox._logistics_missing_topics({'location': 'Bengaluru'}, 'Who covers travel and food?') == [
        'travel arrangements and reimbursement terms', 'food provision and meal reimbursement terms']


def test_partial_answer_still_requests_missing_topic():
    req = {'travel_policy': 'Client arranges flights', 'food_policy': 'To be confirmed'}
    assert inbox._logistics_missing_topics(req, 'Travel and meals?') == ['food provision and meal reimbursement terms']
    req['food_policy'] = 'Trainer pays for meals; no reimbursement'
    assert inbox._logistics_missing_topics(req, 'Travel and meals?') == []


def test_only_stored_logistics_are_used_for_confirmed_and_proposal_batches():
    confirmed = {
        "batch_flow": "confirmed",
        "travel_policy": "Air travel is reimbursed against receipts.",
        "location": "Bengaluru",
    }
    proposal = {
        "batch_flow": "proposal",
        "accommodation_policy": "Hotel stay is arranged by the client.",
    }

    assert _verified_logistics_details(confirmed) == [
        "Air travel is reimbursed against receipts.", "Bengaluru",
    ]
    assert _verified_logistics_details(proposal) == [
        "Hotel stay is arranged by the client.",
    ]


def test_ai_logistics_wording_cannot_add_expense_approval_or_amount():
    clarification = "Please confirm the travel policy and reimbursement terms."
    assert not _logistics_ai_output_is_grounded(
        "All travel expenses will be covered up to INR 10,000.", clarification
    )


def test_ai_logistics_wording_can_restate_verified_commitment():
    reference = "Travel expenses will be reimbursed against submitted receipts."
    assert _logistics_ai_output_is_grounded(
        "Your travel expenses will be reimbursed against submitted receipts.", reference
    )


def test_incomplete_client_reply_is_held_for_confirmation(monkeypatch):
    database = _Database()
    delivered = {}

    async def body(*args, **kwargs):
        return kwargs["reference_body"], "template"

    async def settings(*args, **kwargs):
        return {}

    async def send(**kwargs):
        delivered.update(kwargs)
        return True, ""

    monkeypatch.setattr(inbox, "_client_pipeline_email_body", body)
    monkeypatch.setattr(inbox, "_load_admin_settings", settings)
    monkeypatch.setattr(inbox, "send_email_async", send)

    result = asyncio.run(inbox._relay_client_logistics_answer(database, {
        "from_email": "client@example.com",
        "subject": "Re: Travel / Stay Clarification Required - DevOps",
        "body": "Yes, that is included.",
    }))

    assert result["success"] is True
    assert result["waiting_for_client_confirmation"] is True
    assert "the exact training address" in result["missing_confirmations"]
    assert "the client-confirmed Google Maps pin" in result["missing_confirmations"]
    assert delivered["to"] == "client@example.com"
    assert "final travel package is on hold" in delivered["body"]


def test_client_logistics_reply_forwards_booking_pdf_and_confirmed_maps_link(monkeypatch):
    database = _Database()
    database["shortlists"].document["top_trainers"][0]["phone"] = "+919876543210"
    delivered = {}
    whatsapp = AsyncMock(return_value={"success": True, "status": "sent", "whatsapp_id": "WA-001"})

    async def body(*args, **kwargs):
        return kwargs["reference_body"], "template"

    async def settings(*args, **kwargs):
        return {}

    async def send(**kwargs):
        delivered.update(kwargs)
        return True, ""

    monkeypatch.setattr(inbox, "_client_pipeline_email_body", body)
    monkeypatch.setattr(inbox, "_load_admin_settings", settings)
    monkeypatch.setattr(inbox, "send_email_async", send)
    monkeypatch.setattr(inbox, "_send_offline_logistics_whatsapp", whatsapp)
    ticket = b"%PDF-ticket"
    client_map = "https://www.google.com/maps/search/?api=1&query=42%20Main%20Road"
    result = asyncio.run(inbox._relay_client_logistics_answer(database, {
        "from_email": "client@example.com",
        "subject": "Re: Travel / Stay Clarification Required - DevOps",
        "body": f"Confirmed training address: 42 Main Road, Bengaluru\nExact Google Maps pin: {client_map}\nTravel / stay budget and terms: INR 12,000 round trip, client books; stay limit INR 3,000 per night.\nThe train ticket is attached.",
        "attachments": [{
            "filename": "train-ticket.pdf",
            "content_base64": base64.b64encode(ticket).decode("ascii"),
            "safe_client_scope": True,
        }],
    }))

    assert result["success"] is True
    assert result["forwarded_attachment_names"] == ["train-ticket.pdf"]
    assert delivered["attachments"][0]["content"] == ticket
    assert client_map in delivered["body"]
    assert result["venue_address"] == "42 Main Road, Bengaluru"
    assert result["venue_maps_url"] == client_map
    assert result["map_pin_confirmed"] is True
    assert result["whatsapp"] == {"success": True, "status": "sent", "whatsapp_id": "WA-001"}
    assert whatsapp.await_args.kwargs["phone"] == "+919876543210"
    assert client_map in whatsapp.await_args.kwargs["body"]
    assert "train-ticket.pdf" in whatsapp.await_args.kwargs["body"]
    saved = database["shortlists"].updated[0][1]["$set"]
    assert saved["top_trainers.$.post_interview_logistics.trainer_whatsapp_status"] == "sent"


def test_unrelated_client_email_is_not_relayed_as_logistics_answer(monkeypatch):
    database = _Database()

    async def should_not_send(**kwargs):
        raise AssertionError("Unrelated client email must not be relayed")

    monkeypatch.setattr(inbox, "send_email_async", should_not_send)
    result = asyncio.run(inbox._relay_client_logistics_answer(database, {
        "from_email": "client@example.com",
        "subject": "Re: Invoice request",
        "body": "Please share the invoice.",
    }))

    assert result == {"attempted": False}


def test_selected_trainer_logistics_reply_is_recorded_without_auto_answering():
    database = _Database()

    result = asyncio.run(inbox._record_post_selection_trainer_logistics_reply(database, {
        "source_outbound_mail_type": "trainer_post_selection_logistics",
        "requirement_id": "REQ-001",
        "trainer_id": "TR-001",
        "classification_body": "I can travel from Chennai by train. Round trip INR 8,000; hotel required.",
    }))

    assert result["success"] is True
    saved = database["shortlists"].updated[0][1]["$set"]
    assert "from Chennai by train" in saved["top_trainers.$.post_interview_logistics.trainer_reply"]
    assert saved["top_trainers.$.post_interview_logistics.status"] == "trainer_details_received"
