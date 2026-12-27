import pytest


@pytest.fixture(autouse=True)
def mock_cross_service_reads(request, monkeypatch):
    """Keep email-service unit tests independent of live internal APIs."""
    if request.module.__name__.endswith("test_recipient_guard") or request.module.__name__.endswith("test_workflow_aware_ai_reply"):
        return

    from app import recipient_guard
    from app.routes import inbox, inbox_actions

    async def empty(*_args, **_kwargs):
        return {}

    async def recipient_allowed(*_args, **_kwargs):
        return ""

    monkeypatch.setattr(recipient_guard, "recipient_error", recipient_allowed)
    monkeypatch.setattr(inbox, "get_requirement", empty)
    monkeypatch.setattr(inbox, "get_invoice_by_finance", empty)
    monkeypatch.setattr(inbox, "upsert_invoice", empty)
    monkeypatch.setattr(inbox, "upsert_purchase_order", empty)
    monkeypatch.setattr(inbox_actions, "get_requirement", empty)
    monkeypatch.setattr(inbox_actions, "get_shortlist", empty)
    monkeypatch.setattr(inbox_actions, "get_trainer", empty)
    monkeypatch.setattr(inbox_actions, "get_invoice_by_requirement", empty)
    monkeypatch.setattr(inbox_actions, "get_purchase_order_by_requirement", empty)
    monkeypatch.setattr(inbox_actions, "get_toc_by_requirement", empty)
