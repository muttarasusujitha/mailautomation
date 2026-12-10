"""Lead find ranking, and the PC search agent's token, ingest and jobs endpoints."""
import hashlib
import hmac
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import lead_agent_token
from app.routes import client_leads, lead_agent, lead_find
from fake_mongo import FakeDB
from shared.database.service import get_db

SECRET = 'test-internal-secret'
TOKEN = hmac.new(SECRET.encode(), b'trainersync-lead-agent-v1', hashlib.sha256).hexdigest()
HEADERS = {'X-Lead-Agent-Token': TOKEN}


def days_ago(days):
    return datetime.utcnow() - timedelta(days=days)


def activity(days):
    """A LinkedIn activity ID for a post published `days` ago (milliseconds << 22)."""
    moment = datetime.now(timezone.utc) - timedelta(days=days)
    return str(int(moment.timestamp() * 1000) << 22)


@pytest.fixture
def db():
    return FakeDB()


@pytest.fixture
def client(db, monkeypatch):
    monkeypatch.setenv('INTERNAL_SERVICE_TOKEN', SECRET)
    monkeypatch.delenv('CLIENT_POST_MAX_AGE', raising=False)
    # A new client post queues an AI draft; tests must not start one.
    monkeypatch.setattr(client_leads, 'queue_auto_personalization', lambda *args: None)
    app = FastAPI()
    app.include_router(lead_find.router, prefix='/api/v1/linkedin-leads')
    app.include_router(lead_agent.router, prefix='/api/v1/linkedin-leads')
    app.dependency_overrides[get_db] = lambda: db
    with TestClient(app) as test_client:
        yield test_client


def seed(db, collection, rows):
    for index, row in enumerate(rows):
        db[collection].docs.append({'_id': f'{collection}-{index}', 'status': 'new', **row})


def find(client, **params):
    response = client.get('/api/v1/linkedin-leads/find', params=params)
    assert response.status_code == 200, response.text
    return response.json()


# ---------------------------------------------------------------- find

TRAINERS = [
    {'lead_id': 'TPL-A', 'name': 'Ravi Kumar - AWS Corporate Trainer', 'headline': 'Ravi Kumar - AWS Corporate Trainer',
     'profile_text': 'AWS trainer based in Pune. Mail ravi.k@gmail.com', 'email': 'ravi.k@gmail.com',
     'domain': 'AWS', 'source': 'linkedin', 'source_url': 'https://www.linkedin.com/in/ravi-kumar',
     'discovery_provider': 'linkedin_account', 'created_at': days_ago(5)},
    {'lead_id': 'TPL-B', 'name': 'Meera Iyer', 'headline': 'Cloud Trainer',
     'profile_text': 'Teaches Amazon Web Services and Azure to corporate teams.', 'domain': 'Cloud',
     'source_url': 'https://www.linkedin.com/in/meera-iyer', 'created_at': days_ago(4)},
    {'lead_id': 'TPL-C', 'name': 'Java Developer', 'headline': 'Java Developer', 'profile_text': 'Spring Boot',
     'domain': 'Java', 'source_url': 'https://www.linkedin.com/in/java-dev', 'created_at': days_ago(3)},
    {'lead_id': 'TPL-D', 'name': 'Old AWS Trainer', 'headline': 'AWS Trainer', 'status': 'rejected',
     'domain': 'AWS', 'source_url': 'https://www.linkedin.com/in/old-trainer', 'created_at': days_ago(2)},
    # "laws" must not count as AWS.
    {'lead_id': 'TPL-E', 'name': 'Labour laws trainer', 'headline': 'Trainer on labour laws',
     'domain': 'HR', 'source_url': 'https://www.linkedin.com/in/hr-person', 'created_at': days_ago(1)},
]


def test_trainer_results_are_ranked_with_reasons(client, db):
    seed(db, 'trainer_profile_leads', TRAINERS)
    body = find(client, mode='trainer', q='AWS', location='Pune')
    assert body['success'] and body['mode'] == 'trainer' and body['query'] == 'AWS' and body['location'] == 'Pune'
    assert [row['lead_id'] for row in body['results']] == ['TPL-A', 'TPL-B', 'TPL-D']
    assert body['total'] == 3
    best, alias, rejected = body['results']
    assert best['score'] == 93 and best['kind'] == 'trainer_profile'
    assert best['match_reasons'] == ['AWS in the headline', 'AWS in the profile text', 'Uses trainer wording',
                                     'Mentions Pune', 'Has email', 'Found 5 days ago']
    assert best['sources'] == ['LinkedIn account'] and best['email'] == 'ravi.k@gmail.com'
    assert best['created_at'].endswith('Z') and best['source_url'] == 'https://www.linkedin.com/in/ravi-kumar'
    assert 'Amazon Web Services (alias of AWS) in the profile text' in alias['match_reasons']
    assert 'Status is rejected' in rejected['match_reasons'] and rejected['score'] < alias['score']
    assert set(best) == {'lead_id', 'kind', 'name', 'headline', 'summary', 'domain', 'location', 'source_url',
                         'email', 'phone', 'status', 'created_at', 'score', 'match_reasons', 'sources'}


def test_ranking_is_deterministic_and_limit_keeps_the_total(client, db):
    seed(db, 'trainer_profile_leads', TRAINERS)
    first = find(client, mode='trainer', q='AWS', location='Pune')
    again = find(client, mode='trainer', q='aws', location='pune', limit=1)
    assert again['total'] == 3 and [row['lead_id'] for row in again['results']] == ['TPL-A']
    assert first['results'][0]['score'] == again['results'][0]['score']


def test_reverse_alias_matches_the_short_name(client, db):
    seed(db, 'trainer_profile_leads', [
        {'lead_id': 'TPL-K', 'headline': 'K8s and Docker Trainer', 'source_url': 'https://www.linkedin.com/in/k',
         'created_at': days_ago(1)}])
    body = find(client, mode='trainer', q='Kubernetes trainer')
    assert [row['lead_id'] for row in body['results']] == ['TPL-K']
    assert body['results'][0]['match_reasons'][0] == 'k8s (alias of Kubernetes) in the headline'


def test_client_posts_old_ones_rank_below_recent_ones(client, db):
    recent, middle, old = activity(10), activity(45), activity(90)
    seed(db, 'client_leads', [
        {'lead_id': 'CL-OLD', 'company_name': 'Acme on LinkedIn: AWS trainer required',
         'post_text': 'Looking for an AWS trainer in Pune. Mail hr.lead@acme.com, call 9876543210',
         'email': 'hr.lead@acme.com', 'phone': '+919876543210', 'domain': 'AWS',
         'source_url': f'https://www.linkedin.com/posts/acme_aws-activity-{old}-AbCd', 'post_key': f'linkedin:activity:{old}',
         'created_at': days_ago(2)},
        {'lead_id': 'CL-NEW', 'company_name': 'Beta on LinkedIn', 'contact_name': 'Asha Rao',
         'post_text': 'We need an AWS trainer for a 5 day corporate batch.', 'domain': 'AWS',
         'source_url': f'https://www.linkedin.com/posts/beta_aws-activity-{recent}-XyZ1', 'post_key': f'linkedin:activity:{recent}',
         'created_at': days_ago(2)},
        {'lead_id': 'CL-MID', 'company_name': 'Gamma', 'post_text': 'Trainer required for AWS.', 'domain': 'AWS',
         'source_url': f'https://www.linkedin.com/posts/g-activity-{middle}-a1', 'created_at': days_ago(2)},
        {'lead_id': 'CL-OTHER', 'company_name': 'Delta', 'post_text': 'Looking for a Python trainer', 'domain': 'Python',
         'source_url': f'https://www.linkedin.com/posts/d-activity-{recent[:-1]}1-b2', 'created_at': days_ago(2)},
    ])
    body = find(client, mode='client', q='AWS')
    ids = [row['lead_id'] for row in body['results']]
    assert ids == ['CL-NEW', 'CL-MID', 'CL-OLD'] and body['total'] == 3
    new, mid, old_row = body['results']
    assert new['kind'] == 'client_post' and new['name'] == 'Asha Rao' and new['headline'] == 'Beta on LinkedIn'
    assert new['match_reasons'] == ['AWS in the post text', 'Post asks for a trainer', 'Posted 10 days ago']
    assert 'Posted 45 days ago' in mid['match_reasons']
    assert 'Posted 90 days ago; likely closed' in old_row['match_reasons']
    # The old post has a contact and the skill in its title, yet ranks last.
    assert 'AWS in the post title' in old_row['match_reasons'] and 'Has email' in old_row['match_reasons']
    assert old_row['score'] < mid['score'] < new['score']


def test_copies_of_one_profile_are_merged_with_their_sources(client, db):
    seed(db, 'trainer_profile_leads', [
        {'lead_id': 'TPL-FIRST', 'headline': 'Python Trainer', 'source_url': 'https://www.linkedin.com/in/asha',
         'discovery_provider': 'linkedin_account', 'status': 'contacted', 'created_at': days_ago(20)},
        {'lead_id': 'TPL-COPY', 'headline': 'Python Trainer', 'source_url': 'http://in.linkedin.com/in/Asha/?trk=x',
         'discovery_provider': 'pc_agent_web', 'found_by': ['bing'], 'email': 'asha@gmail.com',
         'created_at': days_ago(1)},
    ])
    body = find(client, mode='trainer', q='Python')
    assert body['total'] == 1
    row = body['results'][0]
    assert row['lead_id'] == 'TPL-FIRST' and row['status'] == 'contacted' and row['email'] == 'asha@gmail.com'
    assert row['sources'] == ['LinkedIn account', 'PC agent', 'Bing']
    assert 'Found by 3 sources' in row['match_reasons']


def test_copies_of_one_post_are_merged(client, db):
    post = activity(3)
    seed(db, 'client_leads', [
        {'lead_id': 'CL-1', 'company_name': 'Acme', 'post_text': 'Need a Java trainer', 'domain': 'Java',
         'source_url': f'https://www.linkedin.com/posts/acme_java-activity-{post}-AbCd', 'created_at': days_ago(3)},
        {'lead_id': 'CL-2', 'company_name': 'Acme', 'post_text': 'Need a Java trainer', 'domain': 'Java',
         'source_url': f'https://www.linkedin.com/feed/update/urn:li:activity:{post}/', 'created_at': days_ago(1)},
    ])
    body = find(client, mode='client', q='Java')
    assert body['total'] == 1 and body['results'][0]['lead_id'] == 'CL-1'


def test_find_requires_a_query_and_bounds_the_limit(client):
    assert client.get('/api/v1/linkedin-leads/find', params={'mode': 'trainer', 'q': '  '}).status_code == 400
    assert client.get('/api/v1/linkedin-leads/find', params={'mode': 'trainer'}).status_code == 400
    assert client.get('/api/v1/linkedin-leads/find', params={'q': 'AWS', 'limit': 201}).status_code == 422
    assert client.get('/api/v1/linkedin-leads/find', params={'q': 'AWS', 'mode': 'other'}).status_code == 422


def test_prefilter_is_a_bounded_regex_over_the_skill_and_aliases():
    _, phrases, tokens = lead_find.skill_terms('AWS')
    query = lead_find.prefilter('trainer', phrases, tokens)
    pattern = query['$or'][0]['headline']['$regex']
    assert 'aws' in pattern and r'amazon[\W_]*web[\W_]*services' in pattern
    assert {next(iter(item)) for item in query['$or']} >= {'headline', 'profile_text', 'domain', 'source_url'}
    assert lead_find._CANDIDATE_LIMIT == 2000


# ---------------------------------------------------------------- token

def test_token_is_derived_from_the_internal_service_token(monkeypatch, capsys):
    monkeypatch.setenv('INTERNAL_SERVICE_TOKEN', SECRET)
    assert lead_agent_token.agent_token() == TOKEN
    assert lead_agent_token.token_matches(TOKEN) and not lead_agent_token.token_matches(TOKEN[:-1] + 'x')
    assert lead_agent_token.main() == 0 and capsys.readouterr().out.strip() == TOKEN
    monkeypatch.setenv('INTERNAL_SERVICE_TOKEN', '')
    assert lead_agent_token.agent_token() == '' and not lead_agent_token.token_matches('')
    assert lead_agent_token.main() == 1 and capsys.readouterr().out == ''


@pytest.mark.parametrize('path,method', [('/api/v1/linkedin-leads/agent/jobs', 'get'),
                                         ('/api/v1/linkedin-leads/agent/ingest', 'post')])
def test_agent_endpoints_need_the_token(client, monkeypatch, path, method):
    body = {'agent_id': 'pc', 'mode': 'trainer', 'domain': 'AWS', 'rows': []}
    call = getattr(client, method)
    kwargs = {'json': body} if method == 'post' else {}
    assert call(path, **kwargs).status_code == 401
    assert call(path, headers={'X-Lead-Agent-Token': 'wrong'}, **kwargs).status_code == 401
    assert call(path, headers=HEADERS, **kwargs).status_code == 200
    monkeypatch.setenv('INTERNAL_SERVICE_TOKEN', '')
    assert call(path, headers=HEADERS, **kwargs).status_code == 503


def test_token_is_checked_before_the_body(client):
    response = client.post('/api/v1/linkedin-leads/agent/ingest', json={'rows': 'not a list'},
                           headers={'X-Lead-Agent-Token': 'wrong'})
    assert response.status_code == 401


# ---------------------------------------------------------------- ingest

def ingest(client, rows, mode='trainer', domain='AWS', **extra):
    return client.post('/api/v1/linkedin-leads/agent/ingest', headers=HEADERS,
                       json={'agent_id': 'office-pc', 'mode': mode, 'domain': domain, 'rows': rows, **extra})


def row(url, title='', content='', provider='pc_agent_web', **extra):
    return {'url': url, 'title': title, 'content': content, 'provider': provider, **extra}


GOOD_TRAINER = row('https://in.linkedin.com/in/ravi-kumar/?trk=public', 'Ravi Kumar - AWS Corporate Trainer | LinkedIn',
                   'Corporate trainer for AWS and DevOps. Reach me at ravi.k@gmail.com', engines=['Bing', 'duckduckgo'])


def test_ingest_saves_valid_trainer_rows_and_rejects_the_rest(client, db):
    response = ingest(client, [
        GOOD_TRAINER,
        row('https://example.com/in/ravi', 'AWS Trainer', 'AWS trainer'),
        row('http://www.linkedin.com/in/plain-http', 'AWS Trainer', 'AWS trainer'),
        row('https://www.linkedin.com/jobs/view/123', 'AWS Trainer job', 'AWS trainer'),
        row('https://www.linkedin.com/in/dev-only', 'AWS Developer', 'Builds AWS pipelines'),
        row('https://www.linkedin.com/in/java-trainer', 'Java Trainer', 'Corporate Java trainer'),
        row('https://www.linkedin.com/in/ravi-kumar', 'Ravi Kumar - AWS Trainer', 'AWS trainer'),
    ])
    assert response.status_code == 200, response.text
    body = response.json()
    assert body['success'] and body['received'] == 7 and body['saved_count'] == 1 and body['skipped_count'] == 6
    assert body['rejected'] == [
        {'url': 'https://example.com/in/ravi', 'reason': 'not_linkedin_https_url'},
        {'url': 'http://www.linkedin.com/in/plain-http', 'reason': 'not_linkedin_https_url'},
        {'url': 'https://www.linkedin.com/jobs/view/123', 'reason': 'not_a_profile_url'},
        {'url': 'https://www.linkedin.com/in/dev-only', 'reason': 'failed_normalisation'},
        {'url': 'https://www.linkedin.com/in/java-trainer', 'reason': 'failed_accuracy_check'},
    ]
    saved = db['trainer_profile_leads'].docs
    assert len(saved) == 1
    lead = saved[0]
    assert lead['source_url'] == 'https://www.linkedin.com/in/ravi-kumar'
    assert lead['profile_key'] == 'https://www.linkedin.com/in/ravi-kumar'
    assert lead['discovery_provider'] == 'pc_agent_web' and lead['verification_status'] == 'unverified_public_search'
    assert lead['status'] == 'new' and lead['found_by'] == ['bing', 'duckduckgo']
    assert lead['email'] == 'ravi.k@gmail.com' and lead['domain'] == 'AWS'
    run = db['lead_search_runs'].docs[0]
    assert run['run_id'] == body['run_id'] and run['kind'] == 'pc_agent_ingest'
    assert run['saved_count'] == 1 and run['request']['agent_id'] == 'office-pc'


def test_ingest_never_takes_status_ids_or_contacts_from_the_agent(client, db):
    for extra in ({'status': 'contacted'}, {'lead_id': 'TPL-X'}, {'email': 'fake@example.com'}):
        assert ingest(client, [{**GOOD_TRAINER, **extra}]).status_code == 422
    assert ingest(client, [GOOD_TRAINER], status='contacted').status_code == 422
    assert db['trainer_profile_leads'].docs == []
    # A profile saved before keeps its status and ID.
    db['trainer_profile_leads'].docs.append({'_id': 1, 'lead_id': 'TPL-OLD', 'status': 'contacted',
                                             'source_url': 'https://www.linkedin.com/in/ravi-kumar',
                                             'profile_key': 'https://www.linkedin.com/in/ravi-kumar'})
    body = ingest(client, [GOOD_TRAINER]).json()
    assert body['saved_count'] == 0 and body['skipped_count'] == 1 and body['rejected'] == []
    saved = db['trainer_profile_leads'].docs
    assert len(saved) == 1 and saved[0]['lead_id'] == 'TPL-OLD' and saved[0]['status'] == 'contacted'


def test_ingest_client_posts_checks_wording_and_age(client, db):
    recent, old = activity(5), activity(80)
    body = ingest(client, [
        row(f'https://www.linkedin.com/posts/acme_aws-activity-{recent}-AbCd?utm_source=share',
            'Acme on LinkedIn', 'We are looking for an AWS trainer for a corporate batch in Pune.',
            provider='pc_agent_account'),
        row(f'https://www.linkedin.com/feed/update/urn:li:activity:{recent}/', 'Acme on LinkedIn',
            'We are looking for an AWS trainer for a corporate batch in Pune.', provider='pc_agent_account'),
        row(f'https://www.linkedin.com/posts/old_aws-activity-{old}-AbCd', 'Old', 'Looking for an AWS trainer'),
        row(f'https://www.linkedin.com/posts/x_aws-activity-{recent[:-1]}7-Q', 'Tips', 'Five AWS tips for your career'),
        row('https://www.linkedin.com/in/ravi-kumar', 'AWS trainer', 'Looking for an AWS trainer'),
    ], mode='client').json()
    assert body['received'] == 5 and body['saved_count'] == 1 and body['skipped_count'] == 4
    assert [item['reason'] for item in body['rejected']] == ['post_too_old', 'failed_normalisation', 'not_a_post_url']
    saved = db['client_leads'].docs
    assert len(saved) == 1
    post = saved[0]
    assert post['post_key'] == f'linkedin:activity:{recent}' and post['status'] == 'new'
    assert post['discovery_provider'] == 'pc_agent_account'
    assert post['verification_status'] == 'unverified_linkedin_account'
    assert post['source_url'] == f'https://www.linkedin.com/posts/acme_aws-activity-{recent}-AbCd'


def test_ingest_enforces_row_and_size_limits(client):
    assert ingest(client, [GOOD_TRAINER] * 201).status_code == 422
    assert ingest(client, [{**GOOD_TRAINER, 'content': 'x' * 4001}]).status_code == 422
    assert ingest(client, [{**GOOD_TRAINER, 'title': 'x' * 501}]).status_code == 422
    assert ingest(client, [{**GOOD_TRAINER, 'url': 'https://www.linkedin.com/in/' + 'a' * 480}]).status_code == 422
    assert ingest(client, [{**GOOD_TRAINER, 'provider': 'linkedin_account'}]).status_code == 422
    assert ingest(client, [], domain='x' * 121).status_code == 422
    assert ingest(client, [], domain='   ').status_code == 422
    assert ingest(client, [], location='x' * 121).status_code == 422
    assert ingest(client, [], outcome={'note': 'x' * 25000}).status_code == 422
    response = client.post('/api/v1/linkedin-leads/agent/ingest', headers=HEADERS,
                           json={'agent_id': 'a' * 65, 'mode': 'trainer', 'domain': 'AWS', 'rows': []})
    assert response.status_code == 422
    assert ingest(client, [GOOD_TRAINER] * 200).status_code == 200


def test_rejected_list_is_capped_and_outcome_is_compacted(client, db):
    bad = [row(f'https://example.com/{index}', 'AWS Trainer', 'AWS trainer') for index in range(60)]
    outcome = {'status': 'partial', 'matched': 3, 'secret_field': 'dropped', 'primary_error': 'e' * 900,
               'sources': [{'source': 'bing', 'status': 'ok', 'found': 4, 'cookies': 'dropped'}]}
    body = ingest(client, bad, outcome=outcome).json()
    assert len(body['rejected']) == 50 and body['skipped_count'] == 60 and body['saved_count'] == 0
    run = db['lead_search_runs'].docs[0]
    stored = run['domain_outcomes'][0]
    assert stored['status'] == 'partial' and stored['domain'] == 'AWS' and 'secret_field' not in stored
    assert len(stored['primary_error']) == 300
    assert stored['sources'] == [{'source': 'bing', 'status': 'ok', 'found': 4}]
    assert run['sources'][0]['source'] == 'pc_agent' and run['sources'][0]['status'] == 'filtered'


def test_pc_script_account_and_engine_reports_are_kept_as_sources():
    compact = lead_agent.compact_agent_outcome({
        'status': 'partial', 'from_account': 2, 'from_web': 3, 'agent_version': '1',
        'account': {'status': 'ok', 'qualified': 2, 'reason': ''},
        'engines': [{'source': 'bing', 'label': 'Bing', 'status': 'blocked', 'qualified': 0,
                     'cooling_until': '2026-12-10T10:00:00+00:00', 'extra': {'x': 1}}],
    }, 'AWS')
    assert compact['from_web_engines'] == 3 and 'agent_version' not in compact
    assert compact['sources'] == [
        {'source': 'pc_agent_account', 'label': 'PC LinkedIn account', 'status': 'ok', 'qualified': 2, 'reason': ''},
        {'source': 'bing', 'label': 'Bing', 'status': 'blocked', 'qualified': 0,
         'cooling_until': '2026-12-10T10:00:00+00:00'},
    ]


# ---------------------------------------------------------------- jobs

def test_jobs_returns_bot_domains_and_due_retries(client, db):
    db['lead_bots'].docs += [
        {'_id': 'trainer', 'domains': ['Python', 'SAP', 'python']},
        {'_id': 'client', 'domain_source': 'manual', 'domains': ['DevOps']},
    ]
    db['lead_search_retries'].docs += [
        {'_id': 'trainer:aws', 'mode': 'trainer', 'domain': 'AWS', 'location': 'Pune', 'status': 'queued',
         'next_attempt_at': days_ago(1)},
        {'_id': 'trainer:java', 'mode': 'trainer', 'domain': 'Java', 'location': '', 'status': 'queued',
         'next_attempt_at': datetime.utcnow() + timedelta(hours=1)},
        {'_id': 'trainer:sap', 'mode': 'trainer', 'domain': 'SAP', 'status': 'completed',
         'next_attempt_at': days_ago(1)},
    ]
    body = client.get('/api/v1/linkedin-leads/agent/jobs', headers=HEADERS).json()
    assert body == {'success': True, 'trainer_domains': ['Python', 'SAP'], 'client_domains': ['DevOps'],
                    'retries': [{'mode': 'trainer', 'domain': 'AWS', 'location': 'Pune'}],
                    'default_location': 'India'}


def test_jobs_uses_the_first_catalog_domains_for_an_all_domains_client_bot(client, db):
    db['lead_bots'].docs.append({'_id': 'client', 'domain_source': 'all', 'domains': ['Python']})
    catalog = tuple(f'Domain {index}' for index in range(15))
    with patch('app.clients.course_domains.it_course_domains', return_value=catalog) as loader:
        body = client.get('/api/v1/linkedin-leads/agent/jobs', headers=HEADERS).json()
    assert body['client_domains'] == list(catalog[:10])
    assert loader.call_args.args == (True,)
    # Without bot settings: the bot defaults, and the configured domains when the catalog fails.
    db['lead_bots'].docs.clear()
    db['lead_bots'].docs.append({'_id': 'client', 'domain_source': 'it_catalog', 'domains': ['Java']})
    with patch('app.clients.course_domains.it_course_domains', side_effect=ValueError('no dataset')):
        body = client.get('/api/v1/linkedin-leads/agent/jobs', headers=HEADERS).json()
    assert body['trainer_domains'] == ['Python', 'AWS'] and body['client_domains'] == ['Java']
