import inspect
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

    def caller_db(collection_names):
        frame = inspect.currentframe().f_back
        while frame:
            db = frame.f_locals.get("db")
            if db is not None:
                for name in collection_names:
                    try:
                        db[name]
                        return db
                    except (KeyError, TypeError, AttributeError):
                        continue
            frame = frame.f_back
        return None

    async def find_local(collection_name, query):
        db = caller_db((collection_name,))
        if db is None:
            return {}
        try:
            return await db[collection_name].find_one(query) or {}
        except (AttributeError, TypeError):
            return {}

    async def get_requirement(requirement_id):
        return await find_local("requirements", {"requirement_id": requirement_id})

    async def get_requirement_by_source_email(email_id):
        return await find_local("requirements", {"source_email_id": email_id})

    async def find_requirement_reply_match(client_email, technology):
        return await find_local("requirements", {
            "client_email": client_email, "technology_needed": technology,
        })

    async def get_deleted_requirement_identity(**identity):
        return await find_local("deleted_requirement_identities", identity)

    async def get_requirement_by_client_email(email):
        return await find_local("requirements", {"client_email": email})

    async def get_shortlist(requirement_id):
        return await find_local("shortlists", {"requirement_id": requirement_id})

    async def get_trainer(trainer_id):
        return await find_local("trainers", {"trainer_id": trainer_id})

    async def get_active_slot_context_by_trainer_email(email):
        db = caller_db(("shortlists",))
        if db is None:
            return {}
        try:
            return await db["shortlists"].find_one({"trainer_email": email}) or {}
        except (AttributeError, TypeError):
            return {}

    async def get_open_logistics_query(client_email, *, requirement_id="", trainer_id=""):
        db = caller_db(("trainer_logistics_queries",))
        if db is None:
            return {}
        try:
            return await db["trainer_logistics_queries"].find_one({
                "client_email": client_email,
                **({"requirement_id": requirement_id} if requirement_id else {}),
                **({"trainer_id": trainer_id} if trainer_id else {}),
            }) or {}
        except (AttributeError, TypeError):
            return {}

    async def create_logistics_query(document):
        db = caller_db(("trainer_logistics_queries",))
        if db is None:
            return None
        try:
            collection = db["trainer_logistics_queries"]
            if hasattr(collection, "insert_one"):
                await collection.insert_one(document)
            elif hasattr(collection, "update_one"):
                await collection.update_one({"query_id": document.get("query_id")}, {"$set": document}, upsert=True)
        except (AttributeError, TypeError):
            return None
        return None

    async def patch_logistics_query(query_id, fields):
        db = caller_db(("trainer_logistics_queries",))
        if db is None:
            return None
        await db["trainer_logistics_queries"].update_one({"query_id": query_id}, {"$set": fields})
        return None

    async def patch_matching_logistics_query(filters, fields):
        db = caller_db(("trainer_logistics_queries",))
        if db is None:
            return None
        await db["trainer_logistics_queries"].update_one(filters, {"$set": fields})
        return None

    async def record_initial_logistics_query(fields):
        return await create_logistics_query(fields)

    async def empty(*_args, **_kwargs):
        return {}

    async def recipient_allowed(*_args, **_kwargs):
        return ""

    monkeypatch.setattr(recipient_guard, "recipient_error", recipient_allowed)
    monkeypatch.setattr(inbox, "get_admin_settings", empty)
    monkeypatch.setattr(inbox, "get_invoice_by_finance", empty)
    monkeypatch.setattr(inbox, "upsert_invoice", empty)
    monkeypatch.setattr(inbox, "upsert_purchase_order", empty)
    monkeypatch.setattr(inbox_actions, "get_invoice_by_requirement", empty)
    monkeypatch.setattr(inbox_actions, "get_purchase_order_by_requirement", empty)
    monkeypatch.setattr(inbox_actions, "get_toc_by_requirement", empty)
    monkeypatch.setattr(inbox, "get_open_client_logistics_query", get_open_logistics_query)
    monkeypatch.setattr(inbox, "create_logistics_query", create_logistics_query)
    monkeypatch.setattr(inbox, "patch_logistics_query", patch_logistics_query)
    monkeypatch.setattr(inbox, "patch_matching_logistics_query", patch_matching_logistics_query)
    monkeypatch.setattr(inbox, "record_initial_logistics_query", record_initial_logistics_query)

    async def empty_finance(*_args, **_kwargs):
        return {}

    async def successful_finance_update(*_args, **_kwargs):
        return None

    for name, fake in {
        "ensure_trainer_po_approval": empty_finance,
        "get_finance_approval_by_source_email": empty_finance,
        "upsert_email_finance_approval": empty_finance,
        "patch_finance_approval": successful_finance_update,
    }.items():
        monkeypatch.setattr(inbox, name, fake)

    async def generation_mode(*_args, **_kwargs):
        db = caller_db(("automation_settings",))
        if db is None:
            return "template"
        try:
            setting = await db["automation_settings"].find_one({}) or {}
            return str(setting.get("value") or setting.get("generation_mode") or "template").lower()
        except (AttributeError, TypeError):
            return "template"

    async def successful_update(*_args, **_kwargs):
        return True

    async def reservation(*_args, **_kwargs):
        return True, "reserved", []

    defaults = {
        "get_requirement": get_requirement,
        "get_requirement_by_source_email": get_requirement_by_source_email,
        "find_requirement_reply_match": find_requirement_reply_match,
        "get_deleted_requirement_identity": get_deleted_requirement_identity,
        "get_requirement_by_client_email": get_requirement_by_client_email,
        "get_shortlist": get_shortlist,
        "get_active_slot_context_by_trainer_email": get_active_slot_context_by_trainer_email,
        "get_trainer": get_trainer,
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
