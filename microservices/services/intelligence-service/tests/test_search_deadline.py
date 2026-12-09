"""The LinkedIn search must finish inside the gateway timeout, and the trainer bot must rotate domains."""
import asyncio
from unittest.mock import AsyncMock, patch

from app.clients.lead_discovery import discover
from app.routes.lead_bot import collect_due
from app.routes.linkedin_leads import LinkedInLeadSearchRequest, search_linkedin_leads


def _db():
    table = AsyncMock()
    table.find_one = AsyncMock(return_value=None)
    table.distinct = AsyncMock(return_value=[])
    return {'trainer_profile_leads': table, 'client_leads': AsyncMock(), 'lead_search_runs': AsyncMock()}


def _rows(domain, count):
    return [{'url': f'https://www.linkedin.com/in/{domain}-{i}', 'title': f'{domain} corporate trainer',
             'content': f'{domain} corporate trainer'} for i in range(count)]


def test_account_search_stops_at_the_given_timeout_and_keeps_collected_profiles():
    async def slow(domain, mode, target, location, collected=None, **kwargs):
        collected.extend(_rows(domain, 2))
        await asyncio.sleep(30)

    with patch('app.clients.linkedin_browser.search_linkedin_account', side_effect=slow):
        rows, outcome = asyncio.run(asyncio.wait_for(
            discover('Python', 'trainer', 20, account_timeout=0.2), timeout=5))
    assert len(rows) == 2
    assert outcome['status'] == 'partial'
    assert outcome['primary_error'].startswith('LinkedIn account search timed out.')


def test_account_search_timeout_is_capped_by_time_left():
    seen = {}

    async def fake(domain, mode, target, location, db=None, account_timeout=None):
        seen['timeout'] = account_timeout
        return _rows(domain, target), {'domain': domain, 'target': target, 'matched': target,
                                       'target_met': True, 'status': 'target_met', 'warnings': []}

    with patch('app.clients.lead_discovery.discover', side_effect=fake), \
            patch('app.clients.trainer_finder.finder_enabled', return_value=False), \
            patch('app.routes.linkedin_leads._time_left', return_value=100):
        asyncio.run(search_linkedin_leads(LinkedInLeadSearchRequest(domains=['Python'], search_provider='auto'), _db()))
    assert seen['timeout'] == 80  # 100s left minus 20s kept for saving and the response


def test_domains_left_when_time_runs_out_are_reported_not_searched():
    calls = []

    async def fake(domain, mode, target, location, db=None, account_timeout=None):
        calls.append(domain)
        return _rows(domain, 5), {'domain': domain, 'target': target, 'matched': 5,
                                  'target_met': False, 'status': 'partial', 'warnings': []}

    times = iter([400, 20, 20, 20])  # first domain starts with time; the rest start too late
    with patch('app.clients.lead_discovery.discover', side_effect=fake), \
            patch('app.clients.trainer_finder.finder_enabled', return_value=False), \
            patch('app.routes.linkedin_leads._time_left', side_effect=lambda started: next(times, 20)):
        result = asyncio.run(search_linkedin_leads(LinkedInLeadSearchRequest(
            domains=['Python', 'Java', 'SAP'], search_provider='auto'), _db()))
    assert calls == ['Python']
    assert result['found'] == 5
    assert result['success'] is True
    skipped = [item for item in result['domain_outcomes'] if item['status'] == 'not_run']
    assert [item['domain'] for item in skipped] == ['Java', 'SAP']
    assert 'time limit' in skipped[0]['limit_reason']


def test_trainer_bot_starts_each_run_after_the_last_searched_domain():
    table = AsyncMock()
    table.find_one_and_update.return_value = {'domains': ['A', 'B', 'C', 'D', 'E', 'F'], 'domain_cursor': 4}
    result = {'found': 60, 'saved_count': 60, 'domain_outcomes': [{'domain': 'E', 'status': 'target_met'}]}
    with patch('app.routes.lead_bot.search_linkedin_leads', AsyncMock(return_value=result)) as search, \
            patch('app.routes.lead_bot._cooldown_state', return_value=None):
        asyncio.run(collect_due({'lead_bots': table}, 'trainer'))
    assert search.await_args.args[0].domains == ['E', 'F', 'A', 'B', 'C', 'D']
    assert table.update_one.await_args.args[1]['$set']['domain_cursor'] == 5


def test_failed_trainer_bot_run_keeps_its_domain_cursor():
    table = AsyncMock()
    table.find_one_and_update.return_value = {'domains': ['A', 'B', 'C'], 'domain_cursor': 1}
    result = {'found': 0, 'search_error': 'LinkedIn sign-in or verification required',
              'domain_outcomes': [{'domain': 'B', 'status': 'blocked'}]}
    with patch('app.routes.lead_bot.search_linkedin_leads', AsyncMock(return_value=result)), \
            patch('app.routes.lead_bot._cooldown_state', return_value=None):
        asyncio.run(collect_due({'lead_bots': table}, 'trainer'))
    assert 'domain_cursor' not in table.update_one.await_args.args[1]['$set']
