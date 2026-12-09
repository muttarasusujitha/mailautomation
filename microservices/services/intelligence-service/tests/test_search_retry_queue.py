"""Blocked trainer searches are queued and retried safely: after cooldowns, at most 5 times."""
import asyncio
from datetime import datetime, timedelta
from unittest.mock import AsyncMock, patch

from app.routes.lead_bot import MAX_SEARCH_RETRY_ATTEMPTS, collect_pending_trainer_searches
from app.routes.linkedin_leads import LinkedInLeadSearchRequest, _queue_blocked_trainer_domains, search_linkedin_leads


def _outcome(domain, status, error=''):
    return {'domain': domain, 'target': 60, 'matched': 0, 'target_met': False, 'status': status,
            'primary_error': error, 'warnings': [{'source': 'linkedin_account', 'error': error}] if error else []}


def test_only_blocked_and_skipped_domains_are_queued():
    retries = AsyncMock()
    payload = LinkedInLeadSearchRequest(domains=['A'], queue_retry_on_blocked=True)
    queued = asyncio.run(_queue_blocked_trainer_domains({'lead_search_retries': retries}, payload, [
        _outcome('Python', 'blocked', 'LinkedIn limited this session.'),
        _outcome('Java', 'not_run'),
        _outcome('SAP', 'no_results'),
        _outcome('AWS', 'target_met'),
    ]))
    assert [item['domain'] for item in queued] == ['Python', 'Java']
    first = retries.update_one.await_args_list[0]
    assert first.args[0] == {'_id': 'trainer:python'}
    assert first.args[1]['$set']['attempt_count'] == 0
    # No cooldown reported: wait an hour, not 15 minutes.
    wait = first.args[1]['$set']['next_attempt_at'] - datetime.utcnow()
    assert timedelta(minutes=59) < wait <= timedelta(minutes=61)


def test_reported_linkedin_cooldown_sets_the_retry_time():
    retries = AsyncMock()
    payload = LinkedInLeadSearchRequest(domains=['A'], queue_retry_on_blocked=True)
    asyncio.run(_queue_blocked_trainer_domains({'lead_search_retries': retries}, payload, [
        _outcome('Python', 'blocked', 'LinkedIn search paused until 2099-01-01 10:00 UTC'),
    ]))
    assert retries.update_one.await_args.args[1]['$set']['next_attempt_at'] == datetime(2099, 1, 1, 10, 1)


def test_search_queues_blocked_domains_only_when_asked():
    async def blocked(domain, mode, target, location, db=None, **kwargs):
        return [], _outcome(domain, 'blocked', 'LinkedIn limited this session.')

    for opt_in, expected in ((True, ['Python']), (None, [])):
        retries = AsyncMock()
        db = {'trainer_profile_leads': AsyncMock(), 'client_leads': AsyncMock(),
              'lead_search_runs': AsyncMock(), 'lead_search_retries': retries}
        with patch('app.clients.lead_discovery.discover', side_effect=blocked), \
                patch('app.clients.trainer_finder.finder_enabled', return_value=False), \
                patch('app.clients.lead_discovery.discover_public_fallback',
                      AsyncMock(return_value=([], _outcome('Python', 'blocked')))):
            result = asyncio.run(search_linkedin_leads(LinkedInLeadSearchRequest(
                domains=['Python'], search_provider='auto', queue_retry_on_blocked=opt_in), db))
        assert [item['domain'] for item in result['queued_retries']] == expected
        assert retries.update_one.await_count == len(expected)


def _retry_db(task):
    retries = AsyncMock()
    retries.find_one_and_update.return_value = task
    return {'lead_search_retries': retries}, retries


def test_retry_waits_while_the_linkedin_account_is_paused():
    db, retries = _retry_db({'_id': 'trainer:python', 'domain': 'Python', 'attempt_count': 1})
    with patch('app.routes.lead_bot._cooldown_state', return_value={'status': 'paused'}), \
            patch('app.routes.lead_bot.search_linkedin_leads', AsyncMock()) as search:
        asyncio.run(collect_pending_trainer_searches(db))
    retries.find_one_and_update.assert_not_awaited()
    search.assert_not_awaited()


def test_retry_stops_after_the_attempt_limit():
    db, retries = _retry_db({'_id': 'trainer:python', 'domain': 'Python', 'attempt_count': MAX_SEARCH_RETRY_ATTEMPTS})
    still_blocked = {'found': 0, 'domain_outcomes': [_outcome('Python', 'blocked', 'LinkedIn limited this session.')]}
    with patch('app.routes.lead_bot._cooldown_state', return_value=None), \
            patch('app.routes.lead_bot.search_linkedin_leads', AsyncMock(return_value=still_blocked)) as search:
        asyncio.run(collect_pending_trainer_searches(db))
    assert search.await_args.args[0].queue_retry_on_blocked is False  # a retry never re-queues itself
    update = retries.update_one.await_args.args[1]['$set']
    assert update['status'] == 'failed'
    assert 'next_attempt_at' not in update


def test_retry_with_no_results_is_finished_not_requeued():
    db, retries = _retry_db({'_id': 'trainer:sap', 'domain': 'SAP', 'attempt_count': 1})
    nothing = {'found': 0, 'domain_outcomes': [_outcome('SAP', 'no_results')]}
    with patch('app.routes.lead_bot._cooldown_state', return_value=None), \
            patch('app.routes.lead_bot.search_linkedin_leads', AsyncMock(return_value=nothing)):
        asyncio.run(collect_pending_trainer_searches(db))
    assert retries.update_one.await_args.args[1]['$set']['status'] == 'completed'
