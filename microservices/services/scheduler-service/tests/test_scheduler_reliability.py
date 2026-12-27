import asyncio
import copy
import re
from datetime import datetime, timedelta
from unittest.mock import AsyncMock

import httpx
import pytest

from app import database
from app.celery_app import celery_app
from app.tasks import interview_reminders, meet_start_notices, no_show_notices, reminders

_MISSING = object()


def _cond(value, cond):
    """Evaluate one field condition with the Mongo operators the tasks use."""
    plain = None if value is _MISSING else value
    if not (isinstance(cond, dict) and any(key.startswith("$") for key in cond)):
        return plain == cond
    for op, arg in cond.items():
        if op == "$ne" and plain == arg:
            return False
        if op == "$in" and plain not in arg:
            return False
        if op == "$nin" and plain in arg:
            return False
        if op == "$exists" and (value is not _MISSING) != arg:
            return False
        if op in {"$lt", "$lte", "$gt", "$gte"}:
            if plain is None:
                return False
            if not {"$lt": plain < arg, "$lte": plain <= arg, "$gt": plain > arg, "$gte": plain >= arg}[op]:
                return False
        if op == "$regex":
            flags = re.I if "i" in cond.get("$options", "") else 0
            if not isinstance(plain, str) or not re.search(arg, plain, flags):
                return False
        if op == "$not" and _cond(value, arg):
            return False
        if op == "$elemMatch" and not (isinstance(plain, list) and any(_cond(item, arg) for item in plain)):
            return False
    return True


def matches(doc, query):
    for key, cond in query.items():
        if key == "$or":
            if not any(matches(doc, item) for item in cond):
                return False
        elif key == "$and":
            if not all(matches(doc, item) for item in cond):
                return False
        elif not _cond(doc.get(key, _MISSING), cond):
            return False
    return True


class Cursor:
    def __init__(self, items):
        self.items = list(items)

    def sort(self, key, direction=1):
        self.items.sort(key=lambda doc: doc.get(key), reverse=direction < 0)
        return self

    def limit(self, count):
        self.items = self.items[:count]
        return self

    async def to_list(self, count):
        return self.items[:count]

    def __aiter__(self):
        self._iter = iter(self.items)
        return self

    async def __anext__(self):
        try:
            return next(self._iter)
        except StopIteration:
            raise StopAsyncIteration


class Collection:
    """In-memory collection that honours query filters and $set/$unset."""

    def __init__(self, docs):
        self.docs = docs

    def find(self, query, projection=None):
        return Cursor([doc for doc in self.docs if matches(doc, query)])

    async def find_one(self, query, projection=None, sort=None):
        return next((doc for doc in self.docs if matches(doc, query)), None)

    async def find_one_and_update(self, query, update, projection=None, **kwargs):
        doc = next((doc for doc in self.docs if matches(doc, query)), None)
        if doc is None:
            return None
        before = copy.deepcopy(doc)
        self._apply(doc, update)
        return before

    async def update_one(self, query, update, **kwargs):
        doc = next((doc for doc in self.docs if matches(doc, query)), None)
        if doc is not None:
            self._apply(doc, update)

    async def update_many(self, query, update, **kwargs):
        for doc in self.docs:
            if matches(doc, query):
                self._apply(doc, update)

    @staticmethod
    def _apply(doc, update):
        doc.update(update.get("$set", {}))
        for key in update.get("$unset", {}):
            doc.pop(key, None)


def _ok(url, payload=None):
    return httpx.Response(200, json=payload or {"success": True}, request=httpx.Request("POST", url))


def _patch_followup_switches(monkeypatch):
    monkeypatch.setattr(reminders, "_followup_automation_enabled", AsyncMock(return_value=True))
    monkeypatch.setattr(reminders, "_gmail_quota_cooldown_active", AsyncMock(return_value={}))


def _capture_sends(monkeypatch, module, sends, ok=True):
    def post(url, **kwargs):
        if "/templates/" in url:
            return _ok(url, {"body": "Follow up"})
        sends.append(kwargs["json"])
        return _ok(url, {"success": ok})
    monkeypatch.setattr(module.httpx, "post", post)


# ── Fix 1: stale claims are reclaimable ────────────────────────────────────────

@pytest.mark.parametrize("second", [False, True])
def test_followup_reclaims_only_stale_claims(monkeypatch, second):
    now = datetime.utcnow()
    flag = "followup2_claimed" if second else "reminder_claimed"
    base = {
        "mail_type": "mail1_reminder" if second else "mail1", "direction": "outbound", "status": "sent",
        "trainer_id": "TRN-1", "sent_at": now - timedelta(hours=30),
    }
    docs = [
        {**base, "email_id": "E-STALE", "recipient": "stale@example.com",
         flag: True, f"{flag}_at": now - timedelta(minutes=20)},
        {**base, "email_id": "E-LIVE", "recipient": "live@example.com",
         flag: True, f"{flag}_at": now - timedelta(minutes=5)},
    ]
    stale = docs[0]
    monkeypatch.setattr(reminders, "due_trainer_followups", AsyncMock(return_value=[stale]))
    monkeypatch.setattr(reminders, "claim_trainer_followup", AsyncMock(return_value=True))
    completed = AsyncMock(return_value=None)
    monkeypatch.setattr(reminders, "complete_trainer_followup", completed)
    monkeypatch.setattr(reminders, "original_followup_reply_exists", AsyncMock(return_value=False))
    monkeypatch.setattr(reminders, "original_followup_trainer", AsyncMock(return_value={"trainer_id": "TRN-1"}))
    monkeypatch.setattr(reminders, "get_db", lambda: {})
    _patch_followup_switches(monkeypatch)
    sends = []
    _capture_sends(monkeypatch, reminders, sends)

    run = reminders._do_followup2_reminders if second else reminders._do_followup_reminders
    result = asyncio.run(run())

    assert result == {"sent": 1, "failed": 0}
    assert [item["to"] for item in sends] == ["stale@example.com"]
    assert sends[0]["idempotency_key"] == f"followup-{2 if second else 1}:E-STALE"
    assert completed.await_args.kwargs["email_id"] == "E-STALE"
    assert docs[1][flag] is True


def test_start_notice_reclaims_stale_claim(monkeypatch):
    now = datetime.utcnow()
    base = {"interview_scheduled": True, "direction": "outbound", "mail_type": "mail4",
            "interview_link": "https://meet.google.com/a", "interview_at": now + timedelta(minutes=10),
            "meet_start_notice_claimed": True}
    docs = [
        {**base, "email_id": "E-STALE", "trainer_email": "stale@example.com",
         "meet_start_notice_claimed_at": now - timedelta(minutes=3)},
        {**base, "email_id": "E-LIVE", "trainer_email": "live@example.com",
         "meet_start_notice_claimed_at": now - timedelta(seconds=30)},
    ]
    monkeypatch.setattr(meet_start_notices, "due_meet_start_notices", AsyncMock(return_value=docs))
    async def claim(email_id, **_kwargs):
        return email_id == "E-STALE"
    monkeypatch.setattr(meet_start_notices, "claim_meet_start_notice", claim)
    completed = AsyncMock(return_value=True)
    monkeypatch.setattr(meet_start_notices, "complete_meet_start_notice", completed)
    sends = []
    _capture_sends(monkeypatch, meet_start_notices, sends)

    result = asyncio.run(meet_start_notices._send_start_notices())

    assert [item["to"] for item in sends] == ["stale@example.com"]
    assert result["sent"] == 1 and result["skipped"] == 1
    assert completed.await_count == 1
    assert completed.await_args.kwargs["success"] is True


def _whatsapp_log(email_id, **extra):
    return {"email_id": email_id, "interview_scheduled": True,
            "interview_at": datetime.utcnow() + timedelta(minutes=30), **extra}


def test_whatsapp_reminder_reclaims_stale_sending(monkeypatch):
    now = datetime.utcnow()
    logs = [
        _whatsapp_log("E-STALE", trainer_phone="111", whatsapp_reminder_status="sending",
                      whatsapp_reminder_claimed_at=now - timedelta(minutes=20)),
        _whatsapp_log("E-LIVE", trainer_phone="222", whatsapp_reminder_status="sending",
                      whatsapp_reminder_claimed_at=now - timedelta(minutes=5)),
    ]
    db = {"email_logs": Collection(logs), "interview_reminders": Collection([])}
    monkeypatch.setattr(interview_reminders, "due_whatsapp_interview_reminders", AsyncMock(return_value=[logs[0]]))
    monkeypatch.setattr(interview_reminders, "get_interview_trainer_phone", AsyncMock(return_value=""))
    monkeypatch.setattr(interview_reminders, "claim_whatsapp_interview_reminder", AsyncMock(return_value="CLAIM-1"))
    completed = AsyncMock(return_value=True)
    monkeypatch.setattr(interview_reminders, "complete_whatsapp_interview_reminder", completed)
    sends = []
    _capture_sends(monkeypatch, interview_reminders, sends)

    result = asyncio.run(interview_reminders._fetch_and_send_reminders())

    assert [item["trainer_phone"] for item in sends] == ["111"]
    assert result == {"sent": 1, "failed": 0}
    assert completed.await_args.kwargs["status"] == "sent"
    assert logs[1]["whatsapp_reminder_status"] == "sending"


# ── Fix 2: phone comes from the interview_reminders record ─────────────────────

def test_whatsapp_reminder_reads_phone_from_interview_reminders(monkeypatch):
    logs = [
        _whatsapp_log("E-1", reminder_id="REM-1", whatsapp_reminder_status="pending"),
        _whatsapp_log("E-2", trainer_phone="999", whatsapp_reminder_status="pending"),
        _whatsapp_log("E-3", whatsapp_reminder_status="pending"),
    ]
    records = [{"reminder_id": "REM-1", "email_id": "E-1", "trainer_phone": "+91 98765 43210"}]
    db = {"email_logs": Collection(logs), "interview_reminders": Collection(records)}
    monkeypatch.setattr(interview_reminders, "due_whatsapp_interview_reminders", AsyncMock(return_value=logs))
    async def trainer_phone(*, reminder_id="", email_id=""):
        return next((row["trainer_phone"] for row in records if row.get("reminder_id") == reminder_id or row.get("email_id") == email_id), "")
    monkeypatch.setattr(interview_reminders, "get_interview_trainer_phone", trainer_phone)
    monkeypatch.setattr(interview_reminders, "claim_whatsapp_interview_reminder", AsyncMock(return_value="CLAIM-1"))
    monkeypatch.setattr(interview_reminders, "complete_whatsapp_interview_reminder", AsyncMock(return_value=True))
    sends = []
    _capture_sends(monkeypatch, interview_reminders, sends)

    result = asyncio.run(interview_reminders._fetch_and_send_reminders())

    # E-1 from the collection, E-2 falls back to the log, E-3 has no phone.
    assert [(item["email_id"], item["trainer_phone"]) for item in sends] == [
        ("E-1", "+91 98765 43210"), ("E-2", "999"),
    ]
    assert result == {"sent": 2, "failed": 0}
    assert logs[2]["whatsapp_reminder_status"] == "pending"


# ── Fix 3: ToC correction skips terminal statuses ──────────────────────────────

def test_toc_correction_skips_terminal_statuses(monkeypatch):
    now = datetime.utcnow()
    base = {"direction": "outbound", "status": "sent", "mail_type": "mail1", "requirement_id": "REQ-1",
            "toc_correction_attempted_at": now - timedelta(hours=2)}
    docs = [
        {**base, "email_id": "E-SENT", "trainer_id": "T-SENT", "sent_at": now - timedelta(days=5),
         "toc_correction_status": "sent"},
        {**base, "email_id": "E-NOEMAIL", "trainer_id": "T-NOEMAIL", "sent_at": now - timedelta(days=4),
         "toc_correction_status": "needs_email"},
        {**base, "email_id": "E-FAILED", "trainer_id": "T-FAILED", "sent_at": now - timedelta(days=3),
         "toc_correction_status": "failed"},
        {**base, "email_id": "E-NEW", "trainer_id": "T-NEW", "sent_at": now - timedelta(days=1)},
    ]
    posted = []

    class Client:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, json):
            posted.append(json["trainer_id"])
            return _ok(url, {"success": True, "status": "sent", "email_id": "TOC"})

    monkeypatch.setattr(reminders, "due_toc_corrections", AsyncMock(return_value=[docs[2], docs[3]]))
    monkeypatch.setattr(reminders, "claim_toc_correction", AsyncMock(return_value=True))
    monkeypatch.setattr(reminders, "complete_toc_correction", AsyncMock(return_value=None))
    monkeypatch.setattr(reminders, "get_db", lambda: {})
    monkeypatch.setattr(reminders, "_mail1_automation_enabled", AsyncMock(return_value=True))
    monkeypatch.setattr(reminders.httpx, "AsyncClient", Client)

    result = asyncio.run(reminders._do_send_missing_toc_followups())

    assert posted == ["T-FAILED", "T-NEW"]
    assert result["sent"] == 2


# ── Fix 4: no-show window and retry cap ────────────────────────────────────────

def _no_show_log(email_id, minutes_ago):
    now = datetime.utcnow()
    return {
        "email_id": email_id, "direction": "outbound", "mail_type": "mail4", "status": "sent",
        "interview_scheduled": True, "interview_at": now - timedelta(minutes=minutes_ago),
        "meet_bot_status": "joined", "meet_attendance_source": "meet_bot_visible_participants",
        "meet_participant_view_available": True, "meet_attendance_observed_at": now,
        "trainer_email": f"{email_id.lower()}@example.com", "trainer_attendance_identity_available": True,
        "trainer_joined": False, "client_email": "client@example.com",
        "client_attendance_identity_available": True, "client_joined": True,
        "interview_link": "https://meet.google.com/a",
    }


def test_no_show_notice_only_within_an_hour_of_start(monkeypatch):
    docs = [_no_show_log("RECENT", 15), _no_show_log("LATE", 90)]
    monkeypatch.setattr(no_show_notices, "due_no_show_notices", AsyncMock(return_value=[docs[0]]))
    monkeypatch.setattr(no_show_notices, "claim_no_show_notice", AsyncMock(return_value={"no_show_notice_attempts": 0}))
    completed = AsyncMock(return_value=True)
    monkeypatch.setattr(no_show_notices, "complete_no_show_notice", completed)
    monkeypatch.setattr(no_show_notices, "get_requirement", AsyncMock(return_value={}))
    monkeypatch.setattr(no_show_notices, "suppress_no_show_followups", AsyncMock(return_value=None))
    monkeypatch.setattr(no_show_notices, "mark_interview_no_show", AsyncMock(return_value=None))
    sends = []
    _capture_sends(monkeypatch, no_show_notices, sends)

    result = asyncio.run(no_show_notices._send_due_no_show_notices())

    assert [item["to"] for item in sends] == ["recent@example.com"]
    assert result["sent"] == 1
    assert completed.await_args.kwargs["email_id"] == "RECENT"


def test_no_show_notice_failures_stop_after_max_attempts(monkeypatch):
    docs = [_no_show_log("FAILING", 15)]
    attempt = 0
    async def due(**_kwargs):
        return docs if attempt < no_show_notices.NO_SHOW_NOTICE_MAX_ATTEMPTS else []
    monkeypatch.setattr(no_show_notices, "due_no_show_notices", due)
    async def claim(**_kwargs):
        nonlocal attempt
        attempt += 1
        return {"no_show_notice_attempts": attempt - 1}
    monkeypatch.setattr(no_show_notices, "claim_no_show_notice", claim)
    async def complete(**kwargs):
        docs[0].update(kwargs["updates"])
        return True
    monkeypatch.setattr(no_show_notices, "complete_no_show_notice", complete)
    monkeypatch.setattr(no_show_notices, "get_requirement", AsyncMock(return_value={}))
    monkeypatch.setattr(no_show_notices, "suppress_no_show_followups", AsyncMock(return_value=None))
    monkeypatch.setattr(no_show_notices, "mark_interview_no_show", AsyncMock(return_value=None))
    sends = []
    _capture_sends(monkeypatch, no_show_notices, sends, ok=False)

    for _ in range(no_show_notices.NO_SHOW_NOTICE_MAX_ATTEMPTS + 2):
        asyncio.run(no_show_notices._send_due_no_show_notices())

    assert len(sends) == no_show_notices.NO_SHOW_NOTICE_MAX_ATTEMPTS == 3
    assert docs[0]["no_show_check_completed"] is True
    assert docs[0]["no_show_check_result"] == "notice_send_failed_max_attempts"
    assert docs[0]["no_show_notice_attempts"] == 3


# ── Fix 5: Celery time limits ──────────────────────────────────────────────────

def test_celery_time_limits_exceed_longest_http_timeout_and_keep_beat():
    conf = celery_app.conf
    assert conf.task_soft_time_limit > 300
    assert conf.task_time_limit > conf.task_soft_time_limit
    assert len(conf.beat_schedule) == 12
    assert conf.beat_schedule["poll-inbox-every-three-minutes"]["task"] == "app.tasks.inbox_poll.poll_inbox"


# ── Fix 6: run_async propagates job errors ─────────────────────────────────────

def test_run_async_propagates_job_runtime_error_without_rerun():
    calls = []

    async def job():
        calls.append(1)
        raise RuntimeError("job failed")

    with pytest.raises(RuntimeError, match="job failed"):
        database.run_async(job())
    assert calls == [1]


def test_run_async_works_with_and_without_a_running_loop():
    async def job():
        return 42

    assert database.run_async(job()) == 42

    async def caller():
        return database.run_async(job())

    assert asyncio.run(caller()) == 42
    # A later call after asyncio.run cleared the current loop still works.
    assert database.run_async(job()) == 42
