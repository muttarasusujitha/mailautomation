import sys

import pytest


@pytest.fixture(autouse=True)
def mock_cross_service_reads(request, monkeypatch):
    """Keep email-service unit tests independent of live internal APIs."""
    from app.config import get_settings

    # Allow authenticated service adapters to reach the test's mocked HTTP
    # transport instead of failing their configuration guard first.
    monkeypatch.setattr(get_settings(), "INTERNAL_SERVICE_TOKEN", "test-internal-token")
    if request.module.__name__.endswith("test_recipient_guard") or request.module.__name__.endswith("test_workflow_aware_ai_reply"):
        return

    from app import recipient_guard
    from app.routes import inbox, inbox_actions
    from app.clients import workflow_context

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

    async def generation_mode(*_args, **_kwargs):
        return "template"

    async def successful_update(*_args, **_kwargs):
        return True

    async def reservation(*_args, **_kwargs):
        return True, "reserved", []

    defaults = {
        "get_requirement": empty,
        "get_requirement_by_source_email": empty,
        "find_requirement_reply_match": empty,
        "get_deleted_requirement_identity": empty,
        "get_requirement_by_client_email": empty,
        "get_shortlist": empty,
        "get_active_slot_context_by_trainer_email": empty,
        "get_trainer": empty,
        "get_generation_mode": generation_mode,
        "update_requirement_finance_status": successful_update,
        "update_requirement_email_workflow_state": successful_update,
        "update_shortlist_trainer_state": successful_update,
        "restore_deleted_source_identity": successful_update,
        "claim_client_schedule_delivery": successful_update,
        "sync_availability_reservations": reservation,
    }
    originals = {name: getattr(workflow_context, name) for name in defaults}
    # Routes import these clients directly. Replace each imported reference so
    # unit tests use service-boundary fakes rather than attempting live HTTP.
    for module in tuple(sys.modules.values()):
        if not module or not getattr(module, "__name__", "").startswith("app."):
            continue
        for name, fake in defaults.items():
            if getattr(module, name, None) is originals[name]:
                monkeypatch.setattr(module, name, fake)
