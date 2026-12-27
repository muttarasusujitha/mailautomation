import asyncio
from datetime import datetime, timedelta
from unittest.mock import AsyncMock

import httpx

from app.tasks import meet_start_notices, reminders


class Cursor:
    def __init__(self, items):
        self.items = list(items)

    def limit(self, count):
        return self

    def __aiter__(self):
        self._iter = iter(self.items)
        return self

    async def __anext__(self):
        try:
            return next(self._iter)
        except StopIteration:
            raise StopAsyncIteration


def _matches(doc, query):
    """Top-level equality / $ne matcher; operators the tests do not need are ignored."""
    for key, cond in query.items():
        if key.startswith("$"):
            continue
        if isinstance(cond, dict):
            if "$ne" in cond and doc.get(key) == cond["$ne"]:
                return False
        elif doc.get(key) != cond:
            return False
    return True


def _patch_followup_switches(monkeypatch):
    monkeypatch.setattr(reminders, "_followup_automation_enabled", AsyncMock(return_value=True))
    monkeypatch.setattr(reminders, "_gmail_quota_cooldown_active", AsyncMock(return_value={}))


def test_mail1_retry_targets_only_the_claimed_trainer(monkeypatch):
    class Shortlists:
        def find(self, query, projection):
            return Cursor([{"requirement_id": "REQ-1", "top_trainers": [{"trainer_id": "TRN-1"}]}])

        async def find_one_and_update(self, query, update, projection=None):
            return {"requirement_id": "REQ-1"}

        update_one = AsyncMock()

    class Requirements:
        find_one = AsyncMock(return_value={"client_email": "client@example.com"})

    posted = []

    class Client:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, json):
            posted.append(json)
            return httpx.Response(
                200,
                json={"results": [{"trainer_id": "TRN-1", "status": "sent"}]},
                request=httpx.Request("POST", url),
            )

    monkeypatch.setattr(reminders, "get_db", lambda: {"shortlists": Shortlists(), "requirements": Requirements()})
    monkeypatch.setattr(reminders, "_mail1_automation_enabled", AsyncMock(return_value=True))
    monkeypatch.setattr(reminders, "_gmail_quota_cooldown_active", AsyncMock(return_value={}))
    monkeypatch.setattr(reminders, "mail1_retry_candidates", AsyncMock(return_value=[
        {"requirement_id": "REQ-1", "top_trainers": [{"trainer_id": "TRN-1"}]},
    ]))
    monkeypatch.setattr(reminders, "get_requirement", AsyncMock(return_value={"client_email": "client@example.com"}))
    monkeypatch.setattr(reminders, "claim_mail1_retry", AsyncMock(return_value="CLAIM-1"))
    monkeypatch.setattr(reminders, "release_mail1_retry", AsyncMock(return_value=None))
    monkeypatch.setattr(reminders.httpx, "AsyncClient", Client)

    result = asyncio.run(reminders._do_retry_failed_mail1())

    assert result["sent"] == 1
    assert posted == [{
        "requirement_id": "REQ-1",
        "trainer_id": "TRN-1",
        "trainer_ids": ["TRN-1"],
        "mail_type": "mail1",
    }]


def test_first_followup_skips_reply_received_and_posts_trainer_id(monkeypatch):
    old = datetime.utcnow() - timedelta(hours=7)
    logs = [
        {"email_id": "E-REPLIED", "mail_type": "mail1", "direction": "outbound", "status": "sent",
         "recipient": "replied@example.com", "trainer_id": "TRN-R", "reply_received": True, "sent_at": old},
        {"email_id": "E-OPEN", "mail_type": "mail1", "direction": "outbound", "status": "sent",
         "recipient": "open@example.com", "trainer_id": "TRN-O", "trainer_name": "Asha",
         "requirement_id": "REQ-1", "sent_at": old},
    ]

    class EmailLogs:
        def find(self, query):
            return Cursor([doc for doc in logs if _matches(doc, query)])

        async def find_one_and_update(self, query, update):
            return next((doc for doc in logs if _matches(doc, query)), None)

        update_one = AsyncMock()

    sends = []

    def post(url, **kwargs):
        if "/templates/" in url:
            return httpx.Response(200, json={"body": "Follow up"}, request=httpx.Request("POST", url))
        sends.append(kwargs["json"])
        return httpx.Response(200, json={"success": True})

    monkeypatch.setattr(reminders, "get_db", lambda: {"email_logs": EmailLogs()})
    _patch_followup_switches(monkeypatch)
    monkeypatch.setattr(reminders, "due_trainer_followups", AsyncMock(return_value=[logs[1]]))
    monkeypatch.setattr(reminders, "claim_trainer_followup", AsyncMock(return_value=True))
    monkeypatch.setattr(reminders, "complete_trainer_followup", AsyncMock(return_value=None))
    monkeypatch.setattr(reminders.httpx, "post", post)

    result = asyncio.run(reminders._do_followup_reminders())

    assert result == {"sent": 1, "failed": 0}
    assert [item["to"] for item in sends] == ["open@example.com"]
    assert sends[0]["trainer_id"] == "TRN-O"
    assert sends[0]["trainer_name"] == "Asha"


def _followup2_db(original):
    reminder = {"email_id": "F1", "mail_type": "mail1_reminder", "direction": "outbound", "status": "sent",
                "requirement_id": "REQ-1", "recipient": "trainer@example.com",
                "sent_at": datetime.utcnow() - timedelta(hours=25)}

    class EmailLogs:
        def find(self, query):
            assert query["reply_received"] == {"$ne": True}
            return Cursor([reminder])

        async def find_one(self, query, projection=None):
            if "$and" in query:
                flags = query["$and"][0]["$or"]
                replied = any(original.get(key) is True for flag in flags for key in flag)
                return {"_id": "original"} if replied else None
            return {"trainer_id": original["trainer_id"], "trainer_name": original["trainer_name"]}

        find_one_and_update = AsyncMock(return_value={"email_id": "F1"})
        update_one = AsyncMock()

    return EmailLogs()


def test_second_followup_stops_when_original_has_reply_received(monkeypatch):
    collection = _followup2_db({"trainer_id": "TRN-1", "trainer_name": "Asha", "reply_received": True})
    monkeypatch.setattr(reminders, "get_db", lambda: {"email_logs": collection})
    _patch_followup_switches(monkeypatch)
    monkeypatch.setattr(reminders, "due_trainer_followups", AsyncMock(return_value=[{
        "email_id": "F1", "requirement_id": "REQ-1", "recipient": "trainer@example.com",
    }]))
    monkeypatch.setattr(reminders, "original_followup_reply_exists", AsyncMock(return_value=True))
    claim = AsyncMock(return_value=True)
    monkeypatch.setattr(reminders, "claim_trainer_followup", claim)
    monkeypatch.setattr(reminders.httpx, "post", lambda *a, **k: (_ for _ in ()).throw(AssertionError("sent")))

    result = asyncio.run(reminders._do_followup2_reminders())

    assert result == {"sent": 0, "failed": 0}
    claim.assert_not_awaited()


def test_second_followup_posts_trainer_id_from_original_mail1(monkeypatch):
    collection = _followup2_db({"trainer_id": "TRN-1", "trainer_name": "Asha"})
    sends = []

    def post(url, **kwargs):
        if "/templates/" in url:
            return httpx.Response(200, json={"body": "Follow up"}, request=httpx.Request("POST", url))
        sends.append(kwargs["json"])
        return httpx.Response(200, json={"success": True})

    monkeypatch.setattr(reminders, "get_db", lambda: {"email_logs": collection})
    _patch_followup_switches(monkeypatch)
    monkeypatch.setattr(reminders, "due_trainer_followups", AsyncMock(return_value=[{
        "email_id": "F1", "requirement_id": "REQ-1", "recipient": "trainer@example.com",
    }]))
    monkeypatch.setattr(reminders, "original_followup_reply_exists", AsyncMock(return_value=False))
    monkeypatch.setattr(reminders, "original_followup_trainer", AsyncMock(return_value={"trainer_id": "TRN-1", "trainer_name": "Asha"}))
    monkeypatch.setattr(reminders, "claim_trainer_followup", AsyncMock(return_value=True))
    monkeypatch.setattr(reminders, "complete_trainer_followup", AsyncMock(return_value=None))
    monkeypatch.setattr(reminders.httpx, "post", post)

    result = asyncio.run(reminders._do_followup2_reminders())

    assert result == {"sent": 1, "failed": 0}
    assert sends[0]["trainer_id"] == "TRN-1"
    assert sends[0]["trainer_name"] == "Asha"
    assert sends[0]["mail_type"] == "mail2_reminder"


def test_second_followup_uses_its_own_final_template(monkeypatch):
    collection = _followup2_db({"trainer_id": "TRN-1", "trainer_name": "Asha"})
    template_urls = []
    sends = []

    def post(url, **kwargs):
        if "/templates/" in url:
            template_urls.append(url)
            return httpx.Response(200, json={"subject": "Final Follow-Up: DevOps", "body": "Last follow-up"},
                                  request=httpx.Request("POST", url))
        sends.append(kwargs["json"])
        return httpx.Response(200, json={"success": True})

    monkeypatch.setattr(reminders, "get_db", lambda: {"email_logs": collection})
    _patch_followup_switches(monkeypatch)
    monkeypatch.setattr(reminders, "due_trainer_followups", AsyncMock(return_value=[{
        "email_id": "F1", "requirement_id": "REQ-1", "recipient": "trainer@example.com",
    }]))
    monkeypatch.setattr(reminders, "original_followup_reply_exists", AsyncMock(return_value=False))
    monkeypatch.setattr(reminders, "original_followup_trainer", AsyncMock(return_value={"trainer_id": "TRN-1", "trainer_name": "Asha"}))
    monkeypatch.setattr(reminders, "claim_trainer_followup", AsyncMock(return_value=True))
    monkeypatch.setattr(reminders, "complete_trainer_followup", AsyncMock(return_value=None))
    monkeypatch.setattr(reminders.httpx, "post", post)

    asyncio.run(reminders._do_followup2_reminders())

    assert len(template_urls) == 1
    assert template_urls[0].endswith("/api/v1/email/templates/followup2")
    assert not template_urls[0].endswith("/templates/retry")
    assert sends[0]["idempotency_key"] == "followup-2:F1"
    assert sends[0]["subject"] == "Final Follow-Up: DevOps"


def test_start_notice_skips_interview_being_rescheduled(monkeypatch):
    interview_at = datetime.utcnow() + timedelta(minutes=10)
    logs = [
        {"email_id": "EML-RESCHEDULE", "mail_type": "mail4", "requirement_id": "REQ-1", "trainer_id": "TRN-1",
         "trainer_email": "moving@example.com", "interview_link": "https://meet.google.com/a", "interview_at": interview_at},
        {"email_id": "EML-NORMAL", "mail_type": "mail4", "requirement_id": "REQ-1", "trainer_id": "TRN-2",
         "trainer_email": "normal@example.com", "interview_link": "https://meet.google.com/b", "interview_at": interview_at},
    ]
    trainers = {
        "TRN-1": {"trainer_id": "TRN-1", "pipeline_status": "interview_reschedule_requested", "reschedule_requested": True},
        "TRN-2": {"trainer_id": "TRN-2", "pipeline_status": "interview_scheduled", "reschedule_requested": False},
    }
    claimed = []

    class EmailLogs:
        def find(self, query):
            assert query["reschedule_requested"] == {"$ne": True}
            return Cursor(logs)

        async def find_one_and_update(self, query, update):
            claimed.append(query["email_id"])
            return {"email_id": query["email_id"]}

        update_one = AsyncMock()

    class Shortlists:
        async def find_one(self, query, projection=None):
            return {"top_trainers": [trainers[query["top_trainers.trainer_id"]]]}

    db = {"email_logs": EmailLogs(), "shortlists": Shortlists()}
    sends = []

    def post(url, **kwargs):
        sends.append(kwargs["json"]["to"])
        return httpx.Response(200, json={"success": True})

    monkeypatch.setattr(meet_start_notices, "due_meet_start_notices", AsyncMock(return_value=logs))
    monkeypatch.setattr(meet_start_notices, "get_shortlist", AsyncMock(side_effect=lambda req_id: {
        "top_trainers": [trainers["TRN-1" if req_id == "REQ-1" else "TRN-2"]],
    }))
    claims = AsyncMock(return_value=True)
    monkeypatch.setattr(meet_start_notices, "claim_meet_start_notice", claims)
    monkeypatch.setattr(meet_start_notices, "complete_meet_start_notice", AsyncMock(return_value=True))
    monkeypatch.setattr(meet_start_notices.httpx, "post", post)

    result = asyncio.run(meet_start_notices._send_start_notices())

    assert sends == ["normal@example.com"]
    claims.assert_awaited_once()
    assert result["sent"] == 1
    assert result["skipped"] == 1


def test_start_notice_skips_log_flagged_for_reschedule_without_shortlist_lookup():
    class NoShortlists:
        def __getitem__(self, name):
            raise AssertionError("shortlist lookup not needed")

    assert asyncio.run(meet_start_notices._reschedule_in_progress(
        NoShortlists(), {"reschedule_requested": True, "requirement_id": "REQ-1", "trainer_id": "TRN-1"}
    )) is True


def test_followups_only_consider_recent_outreach(monkeypatch):
    # Follow-ups were never delivered before, so an unbounded query would mail
    # every unanswered Mail 1 ever sent as soon as the fix deploys.
    queries = []

    monkeypatch.setattr(reminders, "get_db", lambda: {})
    _patch_followup_switches(monkeypatch)
    due = AsyncMock(return_value=[])
    monkeypatch.setattr(reminders, "due_trainer_followups", due)
    asyncio.run(reminders._do_followup_reminders())
    asyncio.run(reminders._do_followup2_reminders())

    now = datetime.utcnow()
    assert [call.kwargs["stage"] for call in due.await_args_list] == ["first", "second"]
    for call in due.await_args_list:
        oldest = call.kwargs["oldest_after"]
        assert timedelta(days=reminders.FOLLOWUP_MAX_AGE_DAYS) - timedelta(minutes=1) < now - oldest
        assert now - oldest < timedelta(days=reminders.FOLLOWUP_MAX_AGE_DAYS) + timedelta(minutes=1)
