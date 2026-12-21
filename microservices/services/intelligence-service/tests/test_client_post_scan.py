import asyncio
from itertools import count
import re
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
import pytest

from app.clients.client_post_scan import scan_client_posts
from app.clients.lead_discovery import discover


_ACTIVITY_SEQUENCE = count()


@pytest.fixture(autouse=True)
def public_fallback_is_offline(monkeypatch):
    monkeypatch.setattr(
        'app.clients.client_post_scan.discover_public_fallback',
        AsyncMock(return_value=([], {'warnings': []})),
    )


def post(text, slug='request', activity_id=None):
    if activity_id is None:
        activity_id = (int(datetime.now(timezone.utc).timestamp() * 1000) << 22) + next(_ACTIVITY_SEQUENCE)
    if re.search(r'\b(?:looking for|seeking|need|require|required)\b', text, re.I):
        text += ' Urgent, starting this week.'
    return {'url': f'https://www.linkedin.com/posts/{slug}-activity-{activity_id}', 'content': text}


def test_broad_discovery_uses_the_linkedin_account_once():
    rows = [post('Looking for a Python and SAP trainer')]
    with patch('app.clients.public_search.search_public_many', AsyncMock()) as public, patch(
        'app.clients.linkedin_browser.search_linkedin_account', AsyncMock(return_value=rows)
    ) as account:
        result, outcome = asyncio.run(discover('', 'client', 50))
    public.assert_not_awaited()
    assert len(result) == 1
    assert outcome['warnings'] == []
    assert account.await_args.args[:3] == ('', 'client', 50)


def test_client_discovery_does_not_report_a_public_web_timeout():
    with patch('app.clients.public_search.search_public_many', AsyncMock(side_effect=TimeoutError())) as public, patch(
        'app.clients.linkedin_browser.search_linkedin_account', AsyncMock(return_value=[post('Looking for a Python trainer')])
    ) as account:
        result, outcome = asyncio.run(discover('', 'client', 50))
    public.assert_not_awaited()
    assert len(result) == 1
    assert outcome['status'] == 'partial'
    assert outcome['warnings'] == []
    account.assert_awaited()


def test_all_domains_multi_match_dedupe_and_repeat_status_preservation():
    table = AsyncMock()
    table.update_one.side_effect = [SimpleNamespace(upserted_id='new'), SimpleNamespace(upserted_id=None)]
    row = post('Looking for Python and SAP trainers')
    with patch('app.clients.client_post_scan.discover', AsyncMock(return_value=(
        [row, row], {'status': 'partial', 'warnings': []}
    ))) as discovery:
        first = asyncio.run(scan_client_posts(['Java', 'Cloud', 'React', 'DevOps', 'Python', 'SAP'], {'client_leads': table}))
        second = asyncio.run(scan_client_posts(['Python', 'SAP'], {'client_leads': table}))
    assert discovery.await_args.args == ('', 'client', 50)
    assert first['found'] == 1 and first['saved_count'] == 1
    assert len(first['domain_outcomes']) == 6
    assert second['saved_count'] == 0
    assert table.update_one.await_count == 2
    update = table.update_one.await_args.args[1]
    assert update['$addToSet']['matched_domains']['$each'] == ['Python', 'SAP']
    assert 'status' not in update['$set'] and 'domain' not in update['$set']
    assert update['$setOnInsert']['status'] == 'new'


def test_unrelated_posts_and_short_domain_names_do_not_match_everything():
    rows = [post('Looking for Python trainer'), post('I offer Python training', 'offer'),
            {'url': 'https://www.linkedin.com/in/person', 'content': 'Python trainer required'}]
    table = AsyncMock()
    with patch('app.clients.client_post_scan.discover', AsyncMock(return_value=(rows, {'status': 'partial'}))):
        result = asyncio.run(scan_client_posts(['C', 'R', 'Java'], {'client_leads': table}))
    assert result['found'] == 0
    table.update_one.assert_not_awaited()


def test_partial_results_keep_source_warnings_and_blocked_scan_reports_error():
    warning = {'source': 'linkedin_account', 'error': 'Verification required'}
    table = AsyncMock()
    table.update_one.return_value = SimpleNamespace(upserted_id='new')
    with patch('app.clients.client_post_scan.discover', AsyncMock(return_value=(
        [post('SAP trainer required')], {'status': 'partial', 'warnings': [warning]}
    ))):
        result = asyncio.run(scan_client_posts(['SAP'], {'client_leads': table}))
    assert result['found'] == 1 and not result['search_error']
    assert result['scan_warnings'] == [warning]
    with patch('app.clients.client_post_scan.discover', AsyncMock(return_value=(
        [], {'status': 'blocked', 'warnings': [warning]}
    ))):
        result = asyncio.run(scan_client_posts(['SAP'], {'client_leads': table}))
    assert result['search_error'] == 'Verification required'


def test_empty_account_search_uses_public_fallback_and_saves_matches():
    table = AsyncMock()
    table.update_one.return_value = SimpleNamespace(upserted_id='new')
    account_warning = {'source': 'linkedin_account', 'error': 'LinkedIn limited this session.'}
    public_row = {**post('Seeking a Python trainer', 'public-python'),
                  'discovery_provider': 'public_fallback'}
    with patch('app.clients.client_post_scan.discover', AsyncMock(return_value=(
        [], {'status': 'blocked', 'warnings': [account_warning],
             'primary_error': account_warning['error']}
    ))), patch('app.clients.client_post_scan.discover_public_fallback', AsyncMock(return_value=(
        [public_row], {'status': 'partial', 'warnings': []}
    ))) as fallback:
        result = asyncio.run(scan_client_posts(['Python'], {'client_leads': table}))

    fallback.assert_awaited_once_with('', 'client', 50)
    assert result['found'] == result['saved_count'] == 1
    assert result['scan_warnings'] == [account_warning]


def test_all_domains_saves_nontechnical_and_unknown_requests_but_not_ads():
    rows = [post('Looking for a leadership trainer', 'leadership'),
            post('Need a pottery instructor', 'pottery'),
            post('Seeking a Project Management trainer', 'pm'),
            post('We require communication skills training for our employees', 'communication'),
            post('I offer Python training', 'advert')]
    table = AsyncMock()
    table.update_one.return_value = SimpleNamespace(upserted_id='new')
    with patch('app.clients.client_post_scan.discover', AsyncMock(return_value=(rows, {'status': 'partial'}))):
        result = asyncio.run(scan_client_posts(['Python', 'Project Management'], {'client_leads': table}, include_unmatched=True))
    assert result['found'] == result['saved_count'] == 4
    inserted = [call.args[1]['$setOnInsert'] for call in table.update_one.await_args_list]
    assert [lead['domain'] for lead in inserted] == ['Unclassified', 'Unclassified', 'Project Management', 'Unclassified']


def test_url_variants_of_same_post_are_saved_once():
    activity_id = (int(datetime.now(timezone.utc).timestamp() * 1000) << 22) + next(_ACTIVITY_SEQUENCE)
    rows = [post('Need a Python trainer', 'author-python', activity_id),
            {'url': f'https://in.linkedin.com/feed/update/urn:li:activity:{activity_id}/?trk=search',
             'content': 'Need a Python trainer'}]
    table = AsyncMock()
    table.update_one.return_value = SimpleNamespace(upserted_id='new')
    with patch('app.clients.client_post_scan.discover', AsyncMock(return_value=(rows, {'status': 'partial'}))):
        result = asyncio.run(scan_client_posts([], {'client_leads': table}, include_unmatched=True))
    assert result['found'] == 1
    table.update_one.assert_awaited_once()
