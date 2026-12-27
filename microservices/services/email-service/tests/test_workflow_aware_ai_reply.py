import sys
from pathlib import Path
from unittest.mock import AsyncMock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from app.agents.email_classifier import SCENARIO_KEYWORDS, classify_email
from app.agents.reply_templates import build_auto_reply
from app.routes.inbox_actions import (
    _build_lab_reference_reply,
    _client_document_delivery_context,
    _clean_incoming_email,
    _lab_request_context,
    _normalise_item_status,
    _load_reply_workflow_context,
)
from app.routes import inbox_actions
from app.routes.inbox import _is_lab_cost_only_inquiry


class FakeCollection:
    def __init__(self, document=None):
        self.document = document

    async def find_one(self, *_args, **_kwargs):
        return self.document


class FakeDb(dict):
    pass


LAB_ONLY_EMAIL = """
Dear Clahan Technologies Team,

We have a requirement for DevOps & AWS Mumbai lab access only.
Duration: 10 days
Lab Access: 3 hours per day
Total Lab Usage: 30 hours

Please share the total lab cost.

Regards,\nSneha
"""


def test_lab_only_request_is_classified_as_lab_setup_not_training_requirement():
    classification = classify_email(
        subject="DevOps and AWS lab access",
        body=LAB_ONLY_EMAIL,
        sender_email="sneha@example.com",
        sender_name="Sneha",
    )

    assert classification["person_type"] == "corporate_client"
    assert classification["scenario"] == "client_asks_lab_setup"


def test_compact_labcost_wording_enters_the_standalone_lab_flow():
    assert _is_lab_cost_only_inquiry("AWS Labcost", "Need AWS labcost for a Kubernetes program.")


def test_multi_cloud_lab_request_requires_each_provider_region():
    context = _lab_request_context(
        "Need AWS and Azure labcost for Kubernetes: 20 participants, 3 hours per day, 5 days. AWS Mumbai.",
        {"technology_needed": "Kubernetes"},
    )
    assert context["known_inputs"]["cloud_provider"] == "aws and azure"
    assert context["known_inputs"]["cloud_regions"] == {"aws": "Mumbai"}
    assert context["missing_quote_inputs"] == ["azure_region"]


def test_lab_context_prices_one_participant_when_headcount_is_pending():
    context = _lab_request_context(LAB_ONLY_EMAIL, {"technology_needed": "DevOps & AWS"})

    assert context["request_type"] == "lab_access_only"
    assert context["known_inputs"]["cloud_provider"] == "aws"
    assert context["known_inputs"]["cloud_region"] == "Mumbai"
    assert context["known_inputs"]["duration_days"] == 10
    assert context["known_inputs"]["hours_per_day"] == 3
    assert context["known_inputs"]["total_hours"] == 30
    assert context["missing_quote_inputs"] == []
    assert context["known_inputs"]["participant_count"] == 1
    assert context["known_inputs"]["participant_count_source"] == "default"

    reply = _build_lab_reference_reply(
        context,
        {"client_name": "Sneha", "technology_needed": "DevOps & AWS"},
        "Sneha",
        "DevOps and AWS lab access",
    )
    assert "number of participants/users requiring access" not in reply["body"]
    assert "which lab tool" not in reply["body"].lower()
    assert "preferred training dates" not in reply["body"].lower()
    assert "shortlist" not in reply["body"].lower()
    assert "pipeline" not in reply["body"].lower()
    assert "trainer requirement" not in reply["body"].lower()
    assert reply["auto_send_safe"] is False


def test_missing_cloud_tool_asks_which_lab_tool_to_cost():
    context = _lab_request_context(
        "Please share the lab cost for a Docker and Kubernetes program. 12 participants, 4 hours per day, 5 days.",
        {"technology_needed": "Kubernetes"},
    )
    assert context["known_inputs"]["lab_tools"] == ["Kubernetes", "Docker"]
    assert "cloud_provider" in context["missing_quote_inputs"]

    reply = _build_lab_reference_reply(
        context,
        {"client_name": "Asha", "technology_needed": "Kubernetes"},
        "Asha",
        "Lab cost",
    )
    assert "Which cloud tool should that lab run on: AWS, Azure, or GCP?" in reply["body"]
    assert "Kubernetes" in reply["body"]
    assert reply["body"].endswith("Thanks,\nAnnapurna U.\nClahan Technologies")


def test_unnamed_lab_asks_which_tool_without_inventing_one():
    context = _lab_request_context(
        "Please share the lab cost for 8 participants, 3 hours per day, for 4 days.",
        {"technology_needed": "DevOps"},
    )
    reply = _build_lab_reference_reply(
        context,
        {"client_name": "Asha", "technology_needed": "DevOps"},
        "Asha",
        "Lab cost",
    )
    assert "Which lab tool should we cost: AWS, Azure, or GCP?" in reply["body"]


def test_lab_context_reads_labelled_client_values_and_region_only_follow_up():
    initial = _lab_request_context(
        "Lab cost required. Domain: Kubernetes. Cloud: AWS. No. of participants: 24. Lab access: 3 hrs/day. Duration: 5 days.",
        {"technology_needed": "Kubernetes"},
    )
    assert initial["known_inputs"]["participant_count"] == 24
    assert initial["known_inputs"]["hours_per_day"] == 3
    assert initial["known_inputs"]["duration_days"] == 5
    assert initial["missing_quote_inputs"] == ["cloud_region"]

    follow_up = _lab_request_context("For the lab cost, please use Mumbai region.", {
        "technology_needed": "Kubernetes", "cloud_provider": "aws",
        "participant_count": 24, "hours_per_day": 3, "duration_days": 5,
    })
    assert follow_up["known_inputs"]["cloud_region"] == "Mumbai"
    assert follow_up["missing_quote_inputs"] == []


def test_html_and_literal_escape_artifacts_are_removed_before_drafting():
    cleaned = _clean_incoming_email("Hello&lt;br&gt;Sneha\\n&amp; team&#x20;<div>Thanks</div>")

    assert "&lt;" not in cleaned
    assert "&#x20;" not in cleaned
    assert "\\n" not in cleaned
    assert "Sneha" in cleaned


def test_inbox_response_cleans_entities_from_original_and_generated_text():
    item = _normalise_item_status({
        "status": "pending_review",
        "raw_body": "Sneha&#x20;Kerel&lt;br&gt;Solutions",
        "generated_reply": {"body": "Hello&#x20;Sneha\\nThanks"},
    })

    assert "&#x20;" not in item["raw_body"]
    assert "&lt;" not in item["raw_body"]
    assert "&#x20;" not in item["generated_reply"]["body"]
    assert "\\n" not in item["generated_reply"]["body"]


def test_existing_deterministic_feature_reply_remains_available_as_grounding():
    classification = classify_email(
        subject="Invoice copy",
        body="Please share the invoice copy for this engagement.",
        sender_email="client@example.com",
        sender_name="Client",
    )
    reply = build_auto_reply(classification, {}, "Invoice copy", "Client")

    assert classification["scenario"] == "client_asks_invoice"
    assert reply["template_key"] == "client_invoice_request_ack"
    assert "invoice" in reply["body"].lower()


def test_client_reference_format_and_single_email_rules_are_grounded():
    context = _client_document_delivery_context(
        {"attachment_names": ["Client Course Agenda.xlsx"]},
        {"toc_requested": True, "toc_action": "generate_by_clahan", "requested_details": ["ToC", "Trainer Profile"]},
    )

    assert context["preferred_toc_output"] == "xlsx"
    assert context["toc_action"] == "generate_by_clahan"
    assert "actually includes it" in context["single_email_rule"]
    assert "unapproved rates" in context["lab_cost_rule"]


def test_word_toc_reference_selects_detailed_document_output():
    context = _client_document_delivery_context(
        {"attachments": [{"filename": "Five Day TOC.docx"}]},
        {"toc_requested": True},
    )
    assert context["preferred_toc_output"] == "detailed_pdf"


def test_every_declared_client_feature_has_a_deterministic_grounding_reply():
    scenarios = {name for name, _ in SCENARIO_KEYWORDS if name.startswith("client_")}
    scenarios.update({"new_training_requirement", "quote_request", "reschedule"})

    for scenario in sorted(scenarios):
        reply = build_auto_reply(
            {
                "person_type": "corporate_client",
                "scenario": scenario,
                "requires_human": False,
                "auto_reply_allowed": True,
            },
            {"client_name": "Client", "technology_needed": "Python"},
            "Client enquiry",
            "Client",
        )
        assert reply["body"].strip(), scenario
        assert reply["template_key"] != "human_review_ack", scenario
        assert "Clahan Technologies" in reply["body"], scenario


def test_workflow_context_loads_toc_profile_po_invoice_and_document_state(monkeypatch):
    import asyncio

    db = FakeDb({
        "requirements": FakeCollection({"requirement_id": "REQ-1", "status": "active"}),
        "shortlists": FakeCollection({
            "selected_trainer_id": "TR-1",
            "top_trainers": [{"trainer_id": "TR-1", "name": "Anita", "status": "shortlisted"}],
        }),
        "toc_generations": FakeCollection({"toc_id": "TOC-1", "status": "generated"}),
        "purchase_orders": FakeCollection({"po_id": "PO-1", "status": "sent"}),
        "invoices": FakeCollection({"invoice_id": "INV-1", "invoice_number": "INV-001", "status": "sent"}),
    })
    monkeypatch.setattr(inbox_actions, "get_requirement", AsyncMock(return_value=db["requirements"].document))
    monkeypatch.setattr(inbox_actions, "get_shortlist", AsyncMock(return_value=db["shortlists"].document))
    monkeypatch.setattr(inbox_actions, "get_toc_by_requirement", AsyncMock(return_value=db["toc_generations"].document))
    monkeypatch.setattr(inbox_actions, "get_purchase_order_by_requirement", AsyncMock(return_value=db["purchase_orders"].document))
    monkeypatch.setattr(inbox_actions, "get_invoice_by_requirement", AsyncMock(return_value=db["invoices"].document))

    context = asyncio.run(_load_reply_workflow_context(
        db,
        {"requirement_id": "REQ-1", "status": "pending_review"},
        {"person_type": "corporate_client", "scenario": "client_asks_invoice"},
        {"technology_needed": "Python"},
        "Please share the invoice and TOC PDF.",
    ))

    features = context["business_features"]
    assert features["training_requirement"]["exists"] is True
    assert features["trainer_profiles"]["available_count"] == 1
    assert features["toc"]["toc_id"] == "TOC-1"
    assert features["purchase_order"]["status"] == "sent"
    assert features["invoice"]["invoice_number"] == "INV-001"
    assert features["documents_and_pdfs"]["generation_available"] is True


def test_workflow_context_exposes_company_scope_and_goals_for_personalized_replies(monkeypatch):
    import asyncio

    db = FakeDb({
        "requirements": FakeCollection({
            "requirement_id": "REQ-1",
            "client_company": "Northstar Health",
            "client_industry": "Healthcare",
            "client_business_context": "Modernize secure cloud deployment for clinical analytics.",
            "client_goals": "Improve repeatable deployment workflows.",
            "required_skills": ["DevOps", "AWS"],
            "client_requirement_text": "Training for the clinical analytics team using DevOps and AWS.",
        }),
        "shortlists": FakeCollection({}),
        "toc_generations": FakeCollection({}),
        "purchase_orders": FakeCollection({}),
        "invoices": FakeCollection({}),
    })
    monkeypatch.setattr(inbox_actions, "get_requirement", AsyncMock(return_value=db["requirements"].document))
    monkeypatch.setattr(inbox_actions, "get_shortlist", AsyncMock(return_value=db["shortlists"].document))
    monkeypatch.setattr(inbox_actions, "get_toc_by_requirement", AsyncMock(return_value={}))
    monkeypatch.setattr(inbox_actions, "get_purchase_order_by_requirement", AsyncMock(return_value={}))
    monkeypatch.setattr(inbox_actions, "get_invoice_by_requirement", AsyncMock(return_value={}))
    context = asyncio.run(_load_reply_workflow_context(
        db,
        {"requirement_id": "REQ-1", "from_name": "Mira"},
        {"person_type": "corporate_client", "scenario": "new_training_requirement"},
        {"technology_needed": "DevOps"},
        "Please share the ToC and lab estimate.",
    ))
    assert context["client_personalization"]["company"] == "Northstar Health"
    assert context["client_personalization"]["industry"] == "Healthcare"
    assert "clinical analytics" in context["client_personalization"]["scope_evidence"]
    assert "AWS" in context["requirement"]["required_skills"]
