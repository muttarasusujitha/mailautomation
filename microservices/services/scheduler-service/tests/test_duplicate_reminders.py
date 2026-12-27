import asyncio
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest

from app.tasks import reminders, interview_reminders


@pytest.mark.parametrize('second', [False, True])
@pytest.mark.parametrize('success', [False, True])
def test_followup_requires_confirmed_delivery_and_has_stable_key(monkeypatch, second, success):
    candidate = {'email_id': 'E1', 'recipient': 'trainer@example.com', 'requirement_id': 'R1', 'trainer_id': 'T1'}
    monkeypatch.setattr(reminders, 'get_db', lambda: {})
    monkeypatch.setattr(reminders, 'due_trainer_followups', AsyncMock(return_value=[candidate]))
    monkeypatch.setattr(reminders, 'claim_trainer_followup', AsyncMock(return_value=True))
    monkeypatch.setattr(reminders, 'complete_trainer_followup', AsyncMock(return_value=None))
    monkeypatch.setattr(reminders, 'original_followup_reply_exists', AsyncMock(return_value=False))
    monkeypatch.setattr(reminders, 'original_followup_trainer', AsyncMock(return_value={'trainer_id': 'T1'}))
    monkeypatch.setattr(reminders, '_followup_automation_enabled', AsyncMock(return_value=True))
    monkeypatch.setattr(reminders, '_gmail_quota_cooldown_active', AsyncMock(return_value={}))
    def post(url, **kwargs):
        if '/templates/' in url:
            return httpx.Response(200, json={'body': 'Follow up'}, request=httpx.Request('POST', url))
        assert kwargs['json']['idempotency_key'] == f"followup-{2 if second else 1}:E1"
        return httpx.Response(200, json={'success': success})
    monkeypatch.setattr(reminders.httpx, 'post', post)
    result = asyncio.run((reminders._do_followup2_reminders if second else reminders._do_followup_reminders)())
    assert result['sent'] == int(success)
    assert result['failed'] == int(not success)


def test_concurrent_meeting_reminder_workers_send_once(monkeypatch):
    candidate = {'email_id': 'E1', 'trainer_phone': '123', 'interview_at': datetime.utcnow()}
    monkeypatch.setattr(interview_reminders, 'due_whatsapp_interview_reminders', AsyncMock(return_value=[candidate]))
    monkeypatch.setattr(interview_reminders, 'get_interview_trainer_phone', AsyncMock(return_value=''))
    claim_lock = asyncio.Lock()
    claimed = False
    async def claim(**_kwargs):
        nonlocal claimed
        await asyncio.sleep(0)
        async with claim_lock:
            if claimed:
                return None
            claimed = True
            return 'claim-1'
    monkeypatch.setattr(interview_reminders, 'claim_whatsapp_interview_reminder', claim)
    monkeypatch.setattr(interview_reminders, 'complete_whatsapp_interview_reminder', AsyncMock(return_value=True))
    calls = []
    def post(*args, **kwargs):
        calls.append(kwargs)
        return httpx.Response(200, json={'success': True})
    monkeypatch.setattr(interview_reminders.httpx, 'post', post)
    async def run():
        await asyncio.gather(*[interview_reminders._fetch_and_send_reminders() for _ in range(10)])
    asyncio.run(run())
    assert len(calls) == 1


def test_second_followup_stops_on_original_reply(monkeypatch):
    monkeypatch.setattr(reminders, 'get_db', lambda: {})
    monkeypatch.setattr(reminders, 'due_trainer_followups', AsyncMock(return_value=[
        {'email_id': 'F1', 'requirement_id': 'R1', 'recipient': 'trainer@example.com'},
    ]))
    monkeypatch.setattr(reminders, 'original_followup_reply_exists', AsyncMock(return_value=True))
    claim = AsyncMock(return_value=True)
    monkeypatch.setattr(reminders, 'claim_trainer_followup', claim)
    monkeypatch.setattr(reminders, '_followup_automation_enabled', AsyncMock(return_value=True))
    monkeypatch.setattr(reminders, '_gmail_quota_cooldown_active', AsyncMock(return_value={}))
    result = asyncio.run(reminders._do_followup2_reminders())
    assert result == {'sent': 0, 'failed': 0}
    claim.assert_not_awaited()
