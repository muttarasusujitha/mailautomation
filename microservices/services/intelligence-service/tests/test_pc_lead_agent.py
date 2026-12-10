"""PC lead agent (microservices/tools/lead_agent.py): mapping, batching, server errors and the offline queue."""
import json
import sys
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tools'))

import lead_agent  # noqa: E402
from app.clients import lead_discovery, trainer_finder  # noqa: E402
from app.clients.linkedin_session import RECONNECT_MESSAGE  # noqa: E402

TOKEN = 'tok-SECRET-5f2a9c'
SERVER = 'https://agent.test'


@pytest.fixture(autouse=True)
def sleeps(monkeypatch):
    calls = []

    async def no_sleep(seconds):
        calls.append(seconds)
    monkeypatch.setattr(lead_agent, '_sleep', no_sleep)
    return calls


@pytest.fixture
def profile(tmp_path, monkeypatch):
    monkeypatch.setenv('LINKEDIN_BOT_PROFILE_PATH', str(tmp_path))
    monkeypatch.setenv('LINKEDIN_BOT_ENABLED', 'true')
    monkeypatch.setenv('LEAD_AGENT_ID', 'pc-test')
    monkeypatch.delenv('LEAD_AGENT_TOKEN', raising=False)
    return tmp_path


def connect_account(profile):
    (profile / 'linkedin-session.json').write_text('[]', encoding='utf-8')


def web_rows(prefix, count, engines=('bing',)):
    return [{'url': f'https://www.linkedin.com/in/{prefix}-{i}', 'title': f'{prefix} trainer {i}',
             'snippet': 's', 'content': f'{prefix} corporate trainer', 'engines': list(engines),
             'discovery_provider': 'trainer_finder'} for i in range(count)]


class Finder:
    def __init__(self, rows=None, report=None):
        self.rows = rows
        self.report = report or {'sources': [], 'limit_reason': ''}
        self.calls = []

    async def __call__(self, domain, needed, location, mode='trainer', exclude=(), budget=None):
        self.calls.append({'domain': domain, 'needed': needed, 'location': location, 'mode': mode,
                           'exclude': set(exclude), 'budget': budget})
        rows = self.rows(domain) if callable(self.rows) else (self.rows or [])
        return list(rows)[:needed], self.report


class Discover:
    def __init__(self, rows=(), outcome=None):
        self.rows = list(rows)
        self.outcome = outcome or {'primary_error': None, 'sources': [{'source': 'linkedin_account', 'status': 'ok'}]}
        self.calls = []

    async def __call__(self, domain, mode, target, location='', db=None, account_timeout=260):
        self.calls.append((domain, mode, target, location, db))
        return list(self.rows), self.outcome


class Server:
    """httpx.MockTransport server. `ingest` may be a status code, an exception or a callable."""

    def __init__(self, ingest=200, jobs=200, jobs_body=None):
        self.ingest = ingest
        self.jobs = jobs
        self.jobs_body = jobs_body or {'success': True, 'trainer_domains': ['DevOps'], 'client_domains': [],
                                       'retries': [], 'default_location': 'India'}
        self.requests = []

    @property
    def bodies(self):
        return [json.loads(r.content) for r in self.requests if r.url.path.endswith('/agent/ingest')]

    def handler(self, request):
        self.requests.append(request)
        if request.url.path.endswith('/agent/jobs'):
            return httpx.Response(self.jobs, json=self.jobs_body if self.jobs == 200 else {'detail': 'no'})
        outcome = self.ingest(request) if callable(self.ingest) else self.ingest
        if isinstance(outcome, Exception):
            raise outcome
        if isinstance(outcome, httpx.Response):
            return outcome
        rows = json.loads(request.content)['rows']
        return httpx.Response(outcome, json={
            'success': True, 'received': len(rows), 'saved_count': max(len(rows) - 1, 0),
            'skipped_count': min(len(rows), 1), 'rejected': [{'url': 'x', 'reason': 'not a trainer'}],
            'run_id': 'run-1'})

    def transport(self):
        return httpx.MockTransport(self.handler)


def run(server, *args, token=TOKEN):
    argv = ['--server', SERVER, *args]
    if token:
        argv += ['--token', token]
    return lead_agent.main(argv, transport=server.transport())


def patch_search(monkeypatch, discover=None, finder=None):
    discover = discover or Discover()
    finder = finder or Finder()
    monkeypatch.setattr(lead_discovery, 'discover', discover)
    monkeypatch.setattr(trainer_finder, 'find_leads', finder)
    return discover, finder


def test_rows_are_mapped_truncated_and_sent_in_batches_of_at_most_200(profile, monkeypatch):
    long = [{'url': f'https://www.linkedin.com/in/p{i}-' + 'x' * 700, 'title': 'T' * 900,
             'content': 'C' * 9000, 'engines': ['bing', 'duckduckgo'], 'snippet': 'ignored'} for i in range(450)]
    _, finder = patch_search(monkeypatch, finder=Finder(long))
    server = Server()

    assert run(server, '--domains', 'DevOps', '--mode', 'trainer', '--target', '450') == 0

    bodies = server.bodies
    assert [len(body['rows']) for body in bodies] == [200, 200, 50]
    for body in bodies:
        assert set(body) == {'agent_id', 'mode', 'domain', 'location', 'rows', 'outcome'}
        assert body['agent_id'] == 'pc-test' and body['mode'] == 'trainer' and body['domain'] == 'DevOps'
        assert body['outcome']['found'] == 450 and body['outcome']['from_web'] == 450
        for row in body['rows']:
            assert set(row) == {'url', 'title', 'content', 'engines', 'provider'}
            assert len(row['url']) == 500 and len(row['title']) == 500 and len(row['content']) == 4000
            assert row['engines'] == ['bing', 'duckduckgo']
    assert len({row['url'] for body in bodies for row in body['rows']}) == 450
    assert all(r.headers[lead_agent.TOKEN_HEADER] == TOKEN for r in server.requests)
    assert finder.calls[0]['needed'] == 450
    assert not (profile / lead_agent.PENDING_FILE).exists()


def test_account_rows_and_web_rows_get_their_provider_labels(profile, monkeypatch, capsys):
    connect_account(profile)
    account = [{'url': 'https://www.linkedin.com/in/acc-1', 'title': 'DevOps trainer', 'content': 'DevOps trainer'},
               {'url': 'https://www.linkedin.com/in/acc-2', 'title': 'DevOps coach', 'content': 'DevOps coach'}]
    report = {'sources': [
        {'source': 'bing', 'label': 'Bing', 'status': 'ok', 'qualified': 2},
        {'source': 'duckduckgo', 'label': 'DuckDuckGo', 'status': 'paused',
         'cooling_until': '2026-12-10T05:41:00+00:00', 'reason': 'cooling'}], 'limit_reason': ''}
    # The web search returns one profile the account already found; it is sent once.
    web = web_rows('web', 2) + [{'url': 'https://www.linkedin.com/in/acc-1', 'title': 'dup', 'engines': ['bing']}]
    discover, finder = patch_search(monkeypatch, Discover(account), Finder(web, report))
    server = Server()

    assert run(server, '--mode', 'trainer') == 0

    assert discover.calls == [('DevOps', 'trainer', 60, 'India', None)]
    assert finder.calls[0]['needed'] == 58
    assert finder.calls[0]['exclude'] == {'https://www.linkedin.com/in/acc-1', 'https://www.linkedin.com/in/acc-2'}
    rows = server.bodies[0]['rows']
    assert [(row['url'].rsplit('/', 1)[1], row['provider']) for row in rows] == [
        ('acc-1', 'pc_agent_account'), ('acc-2', 'pc_agent_account'),
        ('web-0', 'pc_agent_web'), ('web-1', 'pc_agent_web')]
    out = capsys.readouterr().out
    assert 'found 4 (account 2, web 2) | sent 4 | saved 3 | skipped 1 | rejected 1 (not a trainer x1)' in out
    assert 'DuckDuckGo: paused until 05:41 UTC' in out and 'Bing: ok, 2 qualified' in out


def test_dry_run_searches_but_sends_nothing(profile, monkeypatch, capsys):
    _, finder = patch_search(monkeypatch, finder=Finder(web_rows('d', 5)))
    server = Server()

    assert run(server, '--dry-run', '--domains', 'DevOps,SAP', '--mode', 'both', token='') == 0

    assert server.requests == []
    assert len(finder.calls) == 4
    assert not (profile / lead_agent.PENDING_FILE).exists()
    assert 'dry run' in capsys.readouterr().out


@pytest.mark.parametrize('status, code', [(401, lead_agent.EXIT_AUTH), (503, lead_agent.EXIT_DISABLED)])
def test_jobs_auth_and_disabled_errors_give_exit_codes(profile, monkeypatch, status, code):
    _, finder = patch_search(monkeypatch)
    assert run(Server(jobs=status)) == code
    assert finder.calls == []


@pytest.mark.parametrize('status, code', [(401, lead_agent.EXIT_AUTH), (503, lead_agent.EXIT_DISABLED)])
def test_ingest_auth_and_disabled_errors_keep_the_rows(profile, monkeypatch, status, code):
    patch_search(monkeypatch, finder=Finder(web_rows('k', 3)))
    assert run(Server(ingest=status), '--domains', 'DevOps', '--mode', 'trainer') == code
    pending = json.loads((profile / lead_agent.PENDING_FILE).read_text())
    assert len(pending['batches'][0]['body']['rows']) == 3


def test_missing_token_is_an_auth_error(profile, monkeypatch):
    patch_search(monkeypatch)
    server = Server()
    assert run(server, token='') == lead_agent.EXIT_AUTH
    assert server.requests == []


def test_network_failure_saves_pending_and_the_next_run_sends_it_first(profile, monkeypatch):
    patch_search(monkeypatch, finder=Finder(lambda domain: web_rows(domain.lower(), 3)))
    down = Server(ingest=httpx.ConnectError('connection refused'))

    assert run(down, '--domains', 'Old', '--mode', 'trainer') == lead_agent.EXIT_OTHER

    assert len(down.requests) == 1 + lead_agent.INGEST_RETRIES
    pending = json.loads((profile / lead_agent.PENDING_FILE).read_text())
    assert [b['body']['domain'] for b in pending['batches']] == ['Old']
    assert len(pending['batches'][0]['body']['rows']) == 3

    up = Server()
    assert run(up, '--domains', 'New', '--mode', 'trainer') == 0
    assert [body['domain'] for body in up.bodies] == ['Old', 'New']
    assert [row['url'] for row in up.bodies[0]['rows']] == [r['url'] for r in web_rows('old', 3)]
    assert not (profile / lead_agent.PENDING_FILE).exists()


def test_server_errors_are_retried_with_backoff_before_succeeding(profile, monkeypatch, sleeps):
    patch_search(monkeypatch, finder=Finder(web_rows('r', 2)))
    replies = [httpx.ReadTimeout('slow'), httpx.Response(502), 200]
    server = Server(ingest=lambda request: replies.pop(0))

    assert run(server, '--domains', 'DevOps', '--mode', 'trainer') == 0
    assert len(server.bodies) == 3
    assert sleeps == list(lead_agent.RETRY_BACKOFF[:2])
    assert not (profile / lead_agent.PENDING_FILE).exists()


def test_verification_error_skips_the_account_search_for_the_rest_of_the_run(profile, monkeypatch, capsys, sleeps):
    connect_account(profile)
    blocked = {'status': 'blocked', 'primary_error': RECONNECT_MESSAGE,
               'warnings': [{'source': 'linkedin_account', 'error': RECONNECT_MESSAGE}],
               'sources': [{'source': 'linkedin_account', 'status': 'blocked', 'reason': RECONNECT_MESSAGE}]}
    discover, finder = patch_search(monkeypatch, Discover([], blocked), Finder(web_rows('w', 2)))

    assert run(Server(), '--domains', 'A,B,C', '--mode', 'trainer') == 0

    assert [call[0] for call in discover.calls] == ['A']
    assert [call['domain'] for call in finder.calls] == ['A', 'B', 'C']
    out = capsys.readouterr().out
    assert 'app.linkedin_authenticate' in out
    assert out.count('LinkedIn account: stopped for this run') == 2
    # Domains run one at a time with a 20-60 second pause between them.
    assert len(sleeps) == 2 and all(20 <= s <= 60 for s in sleeps)


def test_account_not_connected_uses_engines_only(profile, monkeypatch, capsys):
    discover, finder = patch_search(monkeypatch, finder=Finder(web_rows('n', 1)))
    assert run(Server(), '--domains', 'DevOps', '--mode', 'client') == 0
    assert discover.calls == [] and finder.calls[0]['needed'] == 30 and finder.calls[0]['mode'] == 'client'
    assert 'LinkedIn account: not connected' in capsys.readouterr().out


def test_the_token_is_never_printed_or_stored(profile, monkeypatch, capsys):
    patch_search(monkeypatch, finder=Finder(web_rows('t', 2)))
    # A server error that echoes the token, then a network failure, then a bad token.
    echo = Server(ingest=lambda request: httpx.Response(422, json={'detail': f'bad header {TOKEN}'}))
    assert run(echo, '--domains', 'DevOps', '--mode', 'trainer') == lead_agent.EXIT_OTHER
    monkeypatch.setenv('LEAD_AGENT_TOKEN', TOKEN)
    assert run(Server(ingest=httpx.ConnectError(f'refused {TOKEN}')), '--domains', 'X', token='') == 1
    pending = (profile / lead_agent.PENDING_FILE).read_text()
    assert len(json.loads(pending)['batches']) == 3 and TOKEN not in pending
    assert run(Server(jobs=401), token='') == lead_agent.EXIT_AUTH

    captured = capsys.readouterr()
    assert 'refused ***' in captured.out
    assert TOKEN not in captured.out and TOKEN not in captured.err
