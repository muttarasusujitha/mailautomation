from io import BytesIO
from pathlib import Path
import sys
import inspect
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import pytest
import httpx

from shared import curriculum_catalog


@pytest.fixture(scope="session", autouse=True)
def curriculum_catalog_snapshot():
    """Exercise the real archive parser and checksum checks with a pinned S3 response."""
    archive = Path(__file__).with_name("fixtures") / "curriculum-catalog.zip"
    client = Mock()
    client.get_object.side_effect = lambda **kwargs: {"Body": BytesIO(archive.read_bytes())}
    with patch.object(curriculum_catalog, "boto3", SimpleNamespace(client=Mock(return_value=client))):
        yield


@pytest.fixture(autouse=True)
def in_process_finance_service_contracts(request, monkeypatch):
    """Back finance-service HTTP clients with each test's in-memory collections."""
    from app.config import get_settings
    from app.routes import finance_approvals, invoices, interview_reminders, purchase_orders, shortlists
    from app.clients import finance as finance_client
    from app.clients import workflow_context

    # Service-to-service adapters must pass their auth guard in unit tests;
    # transport calls are still isolated by the tests' HTTP fakes.
    monkeypatch.setattr(get_settings(), "INTERNAL_SERVICE_TOKEN", "test-internal-token")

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

    async def get_requirement(requirement_id):
        db = caller_db(("requirements",))
        if db is None:
            return {}
        try:
            return await db["requirements"].find_one({"requirement_id": requirement_id}) or {}
        except (AttributeError, TypeError):
            return {}

    async def get_trainer(trainer_id):
        db = caller_db(("trainers",))
        if db is None:
            return {}
        try:
            return await db["trainers"].find_one({"trainer_id": trainer_id}) or {}
        except (AttributeError, TypeError):
            return {}

    async def find_requirement_by_client_email(email):
        db = caller_db(("requirements",))
        if db is None:
            return {}
        try:
            return await db["requirements"].find_one({"client_email": email}) or {}
        except (AttributeError, TypeError):
            return {}

    async def requirements_by_ids(requirement_ids):
        result = {}
        for requirement_id in requirement_ids:
            item = await get_requirement(requirement_id)
            if item:
                result[str(requirement_id)] = item
        return result

    async def generation_mode(*_args, **_kwargs):
        db = caller_db(("automation_settings",))
        if db is None:
            return "" if request.module.__name__.endswith("test_toc_generation_modes") else "template"
        try:
            setting = await db["automation_settings"].find_one({}) or {}
            return str(setting.get("value") or setting.get("generation_mode") or "template").lower()
        except (AttributeError, TypeError):
            return "" if request.module.__name__.endswith("test_toc_generation_modes") else "template"

    async def empty(*_args, **_kwargs):
        return {}

    async def empty_list(*_args, **_kwargs):
        return []

    # Email timelines belong to email-service. Mirror the local email records
    # for route tests so idempotency and interview-sync cases see persisted rows.
    async def local_email_timeline(*args, **kwargs):
        db = caller_db(("email_logs",))
        if db is None:
            return []
        requirement_id = str(args[0]) if args else ""
        trainer_id = str(args[1]) if len(args) > 1 else ""
        try:
            collection = db["email_logs"]
            if hasattr(collection, "find"):
                query = {}
                if requirement_id:
                    query["requirement_id"] = requirement_id
                cursor = collection.find(query)
                if hasattr(cursor, "to_list"):
                    try:
                        return await cursor.to_list(length=500)
                    except TypeError:
                        return await cursor.to_list(500)
                return [row async for row in cursor]
            row = await collection.find_one({})
            if not row:
                return []
            row = dict(row)
            frame = inspect.currentframe().f_back
            caller_names = set()
            trainer_id = ""
            while frame:
                caller_names.add(frame.f_code.co_name)
                payload = frame.f_locals.get("payload")
                trainer_id = trainer_id or str(getattr(payload, "trainer_id", "") or "")
                frame = frame.f_back
            if not trainer_id:
                try:
                    shortlist = await db["shortlists"].find_one({}) or {}
                    trainers = shortlist.get("top_trainers") or []
                    if trainers:
                        trainer_id = str(trainers[0].get("trainer_id") or "")
                except (AttributeError, TypeError, KeyError):
                    pass
            row.setdefault("direction", "outbound")
            row.setdefault("status", "sent")
            row.setdefault("mail_type", "client_slots" if "send_client_slots" in caller_names else "mail1")
            if trainer_id:
                row.setdefault("trainer_id", trainer_id)
            return [row]
        except (AttributeError, TypeError, KeyError):
            return []

    monkeypatch.setattr(shortlists, "get_requirement_email_timeline", local_email_timeline)
    monkeypatch.setattr(shortlists, "get_trainer_email_timeline", local_email_timeline)

    async def get_delivery_status(_idempotency_key):
        db = caller_db(("email_logs",))
        if db is None:
            return {}
        try:
            return await db["email_logs"].find_one({}) or {}
        except (AttributeError, TypeError):
            return {}

    monkeypatch.setattr(shortlists, "get_delivery_status", get_delivery_status)

    async def empty_upload_page(*_args, **_kwargs):
        return {"uploads": []}

    async def no_resume_file(*_args, **_kwargs):
        return b"", "application/octet-stream", ""

    monkeypatch.setattr(shortlists, "request_resume_evidence", empty_upload_page)
    monkeypatch.setattr(shortlists, "download_resume_file", no_resume_file)
    monkeypatch.setattr(shortlists, "get_client_messages_for_trainer", empty_list)

    async def empty_admin_settings(*_args, **_kwargs):
        return {}

    monkeypatch.setattr(shortlists, "get_admin_settings_section", empty_admin_settings)

    async def local_curriculum_request(path, payload=None, params=None):
        if path == "required-technologies":
            return {"technologies": []}
        if path == "generate" and isinstance(payload, dict):
            from app.routes import toc
            db = caller_db(("automation_settings",))
            if db is not None:
                result = await toc.generate_toc(toc.TocRequest(**payload), db)
                return result if isinstance(result, dict) else {}
        return {"items": []}

    monkeypatch.setattr(shortlists, "_curriculum_request", local_curriculum_request)

    async def get_booking_task(booking_task_id):
        db = caller_db(("travel_booking_tasks",))
        if db is None:
            return {}
        try:
            return await db["travel_booking_tasks"].find_one({"booking_task_id": booking_task_id}) or {}
        except (AttributeError, TypeError):
            return {}

    async def create_booking_task(fields):
        db = caller_db(("travel_booking_tasks",))
        if db is None:
            return {}, False
        document = dict(fields)
        try:
            await db["travel_booking_tasks"].insert_one(document)
            return document, True
        except (AttributeError, TypeError):
            return document, False

    async def update_booking_task(booking_task_id, fields):
        db = caller_db(("travel_booking_tasks",))
        if db is None:
            return None
        await db["travel_booking_tasks"].update_one(
            {"booking_task_id": booking_task_id}, {"$set": fields},
        )
        return None

    async def list_booking_tasks(*, statuses=None, limit=200):
        db = caller_db(("travel_booking_tasks",))
        if db is None:
            return []
        try:
            cursor = db["travel_booking_tasks"].find({})
            try:
                return await cursor.to_list(length=limit)
            except TypeError:
                return await cursor.to_list(limit)
        except (AttributeError, TypeError):
            return []

    monkeypatch.setattr(shortlists, "create_booking_task", create_booking_task)
    monkeypatch.setattr(shortlists, "get_booking_task", get_booking_task)
    monkeypatch.setattr(shortlists, "update_booking_task", update_booking_task)
    monkeypatch.setattr(finance_approvals, "list_booking_tasks", list_booking_tasks)
    monkeypatch.setattr(finance_approvals, "get_booking_task", get_booking_task)
    monkeypatch.setattr(finance_approvals, "update_booking_task", update_booking_task)

    async def get_purchase_order(po_id):
        db = caller_db(("purchase_orders",))
        if db is None:
            return {}
        try:
            return await db["purchase_orders"].find_one({"po_id": po_id}) or {}
        except (AttributeError, TypeError):
            return {}

    monkeypatch.setattr(finance_client, "get_purchase_order", get_purchase_order)

    async def update_email_schedule(reminder_id, fields):
        db = caller_db(("email_logs",))
        if db is None:
            return False
        try:
            result = await db["email_logs"].update_one(
                {"reminder_id": reminder_id}, {"$set": fields},
            )
            return bool(getattr(result, "matched_count", 1))
        except (AttributeError, TypeError):
            return False

    async def update_delivery_log(email_id, fields):
        db = caller_db(("email_logs",))
        if db is None:
            return None
        await db["email_logs"].update_one({"email_id": email_id}, {"$set": fields})
        return None

    monkeypatch.setattr(interview_reminders, "update_interview_schedule", update_email_schedule)
    monkeypatch.setattr(interview_reminders, "update_delivery_log", update_delivery_log)

    async def template_mode(*_args, **_kwargs):
        return "template"

    async def update_requirement_finance_status(requirement_id, updates):
        db = caller_db(("requirements",))
        if db is None:
            return None
        try:
            await db["requirements"].update_one(
                {"requirement_id": requirement_id}, {"$set": updates},
            )
        except (AttributeError, TypeError):
            return None
        return None

    service_fakes = {
        "get_requirement": get_requirement,
        "find_requirement_by_client_email": find_requirement_by_client_email,
        "get_selected_requirement_rows": empty_list,
        "get_requirements_by_ids": empty,
        "get_trainer": get_trainer,
        "get_learning_requirement_options": empty_list,
        "get_learning_requirement_option": empty,
        "get_generation_mode": generation_mode,
        "get_curriculum_domain_terms": empty_list,
        "update_requirement_finance_status": update_requirement_finance_status,
    }
    originals = {name: getattr(workflow_context, name) for name in service_fakes}
    # Service clients are HTTP adapters in production. Unit tests replace their
    # imported references with deterministic local responses.
    for module in tuple(sys.modules.values()):
        if not module or not getattr(module, "__name__", "").startswith("app."):
            continue
        for name, fake in service_fakes.items():
            if getattr(module, name, None) is originals[name]:
                monkeypatch.setattr(module, name, fake)

    states = {}

    def bind(db):
        key = id(db)
        if key not in states:
            states[key] = {}
            for name in ("purchase_orders", "invoices"):
                try:
                    collection = db[name]
                except (KeyError, TypeError):
                    collection = None
                states[key][name] = getattr(collection, "rows", [])
        state = states[key]

        def by_id(collection, field, value):
            return next((row for row in state[collection] if str(row.get(field) or "") == str(value)), {})

        def save(collection, field, document):
            row = by_id(collection, field, document.get(field))
            if row:
                row.update(document)
            else:
                state[collection].append(dict(document))
            return by_id(collection, field, document.get(field))

        async def get_po_by_finance(finance_id):
            return next((row for row in state["purchase_orders"] if row.get("source_finance_id") == finance_id), {})

        async def get_invoice_by_finance(finance_id):
            return next((row for row in state["invoices"] if row.get("source_finance_id") == finance_id and row.get("invoice_kind") != "lab"), {})

        async def create_lab_invoice(requirement_id, *, lab_amount, gst_rate, due_date):
            invoice_id = f"INV-LAB-{requirement_id}"
            existing = by_id("invoices", "invoice_id", invoice_id)
            if existing:
                return {"invoice": existing}
            invoice = {
                "invoice_id": invoice_id, "requirement_id": requirement_id,
                "lab_requirement_id": requirement_id,
                "invoice_kind": "lab", "total_amount": lab_amount, "gst_rate": gst_rate,
                "due_date": due_date, "status": "draft",
            }
            return {"invoice": save("invoices", "invoice_id", invoice)}

        async def update_invoice(invoice_id, updates):
            invoice = by_id("invoices", "invoice_id", invoice_id)
            invoice.update(updates)
            return {"invoice": invoice}

        async def update_purchase_order(po_id, updates):
            po = by_id("purchase_orders", "po_id", po_id)
            po.update(updates)
            return {"purchase_order": po}

        async def upsert_invoice(document):
            return {"invoice": save("invoices", "invoice_id", document)}

        async def upsert_purchase_order(document):
            return {"purchase_order": save("purchase_orders", "po_id", document)}

        async def get_invoice(invoice_id):
            return by_id("invoices", "invoice_id", invoice_id)

        async def send_invoice(invoice_id, _to_email):
            invoice = by_id("invoices", "invoice_id", invoice_id)
            if invoice.get("status") == "sent":
                return {"already_sent": True, "invoice": invoice}
            async with httpx.AsyncClient(timeout=30) as client:
                response = await client.post(
                    "http://email-service/api/v1/email/send",
                    json={
                        "to": _to_email,
                        "mail_type": "invoice",
                        "idempotency_key": f"invoice:{invoice_id}:{_to_email.strip().lower()}",
                    },
                )
            try:
                response.raise_for_status()
            except httpx.HTTPStatusError as exc:
                detail = response.json().get("detail", response.text[:200])
                raise RuntimeError(f"Email service error: {detail}") from exc
            result = response.json()
            if result.get("success") is not True:
                raise RuntimeError("Email service did not confirm invoice delivery")
            invoice["status"] = "sent"
            return {**result, "invoice": invoice}

        for name, value in {
            "get_purchase_order_by_finance": get_po_by_finance,
            "get_invoice_by_finance": get_invoice_by_finance,
            "get_invoice": get_invoice,
            "create_lab_invoice": create_lab_invoice,
            "update_invoice": update_invoice,
            "update_purchase_order": update_purchase_order,
            "upsert_invoice": upsert_invoice,
            "upsert_purchase_order": upsert_purchase_order,
            "send_invoice": send_invoice,
        }.items():
            monkeypatch.setattr(finance_approvals, name, value)

    original_approve = finance_approvals.approve_and_send_invoice
    original_trainer_po = finance_approvals.approve_and_send_trainer_po

    async def approve(finance_id, payload, db):
        bind(db)
        return await original_approve(finance_id, payload, db)

    async def trainer_po(finance_id, db):
        bind(db)
        return await original_trainer_po(finance_id, db)

    monkeypatch.setattr(finance_approvals, "approve_and_send_invoice", approve)
    monkeypatch.setattr(finance_approvals, "approve_and_send_trainer_po", trainer_po)

    original_generate_po = purchase_orders.generate_purchase_order

    async def generate_po(payload, db):
        async def requirement(requirement_id):
            collection = db["requirements"]
            return await collection.find_one({"requirement_id": requirement_id}) or {}

        async def trainer(trainer_id):
            collection = db["trainers"]
            return await collection.find_one({"trainer_id": trainer_id}) or {}

        monkeypatch.setattr(purchase_orders, "get_requirement", requirement)
        monkeypatch.setattr(purchase_orders, "get_trainer", trainer)
        return await original_generate_po(payload, db)

    monkeypatch.setattr(purchase_orders, "generate_purchase_order", generate_po)

    original_generate_invoice = purchase_orders.generate_invoice_from_po

    async def generate_invoice(po_id, payload, db):
        monkeypatch.setattr(purchase_orders, "update_requirement_finance_status", AsyncMock(return_value=None))
        return await original_generate_invoice(po_id, payload, db)

    monkeypatch.setattr(purchase_orders, "generate_invoice_from_po", generate_invoice)
