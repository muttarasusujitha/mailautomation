"""TrainerSync PC lead agent.

Runs the same lead discovery code as intelligence-service on the owner's PC
(LinkedIn account search, then the public web engines) and sends the raw rows
to the server, which validates and saves them. It never sends emails, messages
or connection requests.

Run it through run-lead-agent.ps1, which sets PYTHONPATH and the profile path.
See README-lead-agent.md.
"""
import argparse
import asyncio
import json
import os
import random
import re
import socket
import sys
import time
import uuid
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

import httpx

TOOLS_DIR = Path(__file__).resolve().parent
MICROSERVICES_DIR = TOOLS_DIR.parent
SERVICE_DIR = MICROSERVICES_DIR / 'services' / 'intelligence-service'
# Same import roots as connect-linkedin.ps1: the service ("app") and the shared root ("shared").
for _root in (SERVICE_DIR, MICROSERVICES_DIR):
    if str(_root) not in sys.path:
        sys.path.append(str(_root))

VERSION = '1.0'
DEFAULT_SERVER = 'https://meetclahan.shop'
JOBS_PATH = '/api/v1/linkedin-leads/agent/jobs'
INGEST_PATH = '/api/v1/linkedin-leads/agent/ingest'
TOKEN_HEADER = 'X-Lead-Agent-Token'
PENDING_FILE = 'pending-ingest.json'
SESSION_FILE = 'linkedin-session.json'

MAX_BATCH_ROWS = 200
URL_MAX, TITLE_MAX, CONTENT_MAX = 500, 500, 4000
DOMAIN_MAX, AGENT_ID_MAX = 120, 64
DEFAULT_TARGET = {'trainer': 60, 'client': 30}
JOBS_TIMEOUT = httpx.Timeout(30.0)
INGEST_TIMEOUT = httpx.Timeout(60.0)
INGEST_RETRIES = 3          # retries after the first attempt
JOBS_RETRIES = 2
RETRY_BACKOFF = (3, 10, 30)
DOMAIN_PAUSE_SECONDS = (20, 60)
MIN_INTERVAL_MINUTES = 30

EXIT_OK, EXIT_OTHER, EXIT_AUTH, EXIT_DISABLED = 0, 1, 2, 3

SIGN_IN_FIX = ('Fix: close the agent, then from microservices/services/intelligence-service run '
               '"python -m app.linkedin_authenticate --domain SAP --mode trainer" '
               '(with LINKEDIN_BOT_PROFILE_PATH set to the same profile) and complete the sign-in.')


class AuthError(Exception):
    """The server rejected the agent token (HTTP 401/403)."""


class ServerDisabled(Exception):
    """The server has the PC agent switched off (HTTP 503)."""


class ServerUnavailable(Exception):
    """Network error, timeout or server error after all retries."""


class BatchRefused(Exception):
    """The server answered but refused this request (other 4xx or success=false)."""


# Patched by tests.
async def _sleep(seconds):
    await asyncio.sleep(seconds)


_wait = time.sleep


def profile_dir():
    configured = os.environ.get('LINKEDIN_BOT_PROFILE_PATH', '').strip()
    return Path(configured or SERVICE_DIR / 'linkedin-bot-profile').resolve()


def configure_environment():
    """Env the discovery code reads for a local run (see linkedin_browser / serp_engines / trainer_finder)."""
    # Browser profile, LinkedIn session files and serp-engine-health.json all live here.
    os.environ['LINKEDIN_BOT_PROFILE_PATH'] = str(profile_dir())
    os.environ.setdefault('TRAINER_FINDER_ENABLED', 'true')


def clip(value, limit):
    return str(value or '').strip()[:limit]


def map_row(row, provider):
    """Turn one discovery row into the ingest row shape, truncated to the server limits."""
    url = clip(row.get('url') or row.get('source_url') or row.get('linkedin_url'), URL_MAX)
    if not url:
        return None
    title = clip(row.get('title') or row.get('name'), TITLE_MAX)
    content = clip(row.get('content') or row.get('snippet') or title, CONTENT_MAX)
    engines = [clip(name, 40) for name in (row.get('engines') or []) if str(name or '').strip()][:10]
    return {'url': url, 'title': title, 'content': content, 'engines': engines, 'provider': provider}


def batches(rows, size=MAX_BATCH_ROWS):
    return [rows[start:start + size] for start in range(0, len(rows), size)] or [[]]


def _clock(value):
    try:
        moment = datetime.fromisoformat(str(value))
    except ValueError:
        return str(value)
    if moment.tzinfo is not None:
        moment = moment.astimezone(timezone.utc)
    return moment.strftime('%H:%M UTC')


def engine_lines(report):
    lines = []
    for source in (report or {}).get('sources') or []:
        label = source.get('label') or source.get('source') or 'engine'
        status = source.get('status') or 'unknown'
        if source.get('cooling_until') and status in ('paused', 'blocked'):
            prefix = 'blocked now, ' if status == 'blocked' else ''
            lines.append(f'{label}: {prefix}paused until {_clock(source["cooling_until"])}')
        elif status == 'ok':
            lines.append(f'{label}: ok, {int(source.get("qualified") or 0)} qualified')
        elif status == 'not_needed':
            lines.append(f'{label}: not needed')
        else:
            reason = clip(source.get('reason'), 120)
            lines.append(f'{label}: {status}' + (f' ({reason})' if reason else ''))
    return lines


def account_line(outcome, skipped_note, found):
    if skipped_note:
        return f'LinkedIn account: {skipped_note}'
    source = next(iter((outcome or {}).get('sources') or []), {}) or {}
    status = source.get('status') or (outcome or {}).get('status') or 'unknown'
    reason = clip(source.get('reason') or (outcome or {}).get('primary_error'), 160)
    return f'LinkedIn account: {status}, {found} found' + (f' ({reason})' if reason else '')


def compact_outcome(target, from_account, from_web, account_outcome, account_note, report):
    found = from_account + from_web
    source = next(iter((account_outcome or {}).get('sources') or []), {}) or {}
    if account_note:
        account = {'status': 'skipped', 'qualified': 0, 'reason': clip(account_note, 300)}
    else:
        account = {'status': source.get('status') or (account_outcome or {}).get('status') or 'unknown',
                   'qualified': from_account,
                   'reason': clip(source.get('reason') or (account_outcome or {}).get('primary_error'), 300)}
    engines = [{'source': clip(item.get('source'), 40), 'label': clip(item.get('label'), 60),
                'status': clip(item.get('status'), 20), 'qualified': int(item.get('qualified') or 0),
                'cooling_until': clip(item.get('cooling_until'), 40), 'reason': clip(item.get('reason'), 200)}
               for item in ((report or {}).get('sources') or [])[:10]]
    return {
        'agent_version': VERSION,
        'status': 'target_met' if found >= target else 'partial' if found else 'no_results',
        'target': target,
        'found': found,
        'from_account': from_account,
        'from_web': from_web,
        'account': account,
        'engines': engines,
        'limit_reason': clip((report or {}).get('limit_reason'), 500),
        'elapsed_seconds': (report or {}).get('elapsed_seconds'),
        'finished_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
    }


class PendingStore:
    """Unsent ingest bodies in <profile>/pending-ingest.json. A batch leaves the file only after the server accepts it."""

    def __init__(self, path):
        self.path = Path(path)
        self.batches = self._load()

    def _load(self):
        if not self.path.exists():
            return []
        try:
            data = json.loads(self.path.read_text(encoding='utf-8'))
            items = data.get('batches') if isinstance(data, dict) else None
            if not isinstance(items, list):
                raise ValueError('unexpected format')
            return [item for item in items if isinstance(item, dict) and isinstance(item.get('body'), dict)]
        except (OSError, ValueError):
            # Keep the unreadable file for inspection; never delete found rows.
            stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')
            try:
                self.path.replace(self.path.with_name(f'pending-ingest.unreadable-{stamp}.json'))
            except OSError:
                pass
            return []

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix('.tmp')
        temporary.write_text(json.dumps({'version': 1, 'batches': self.batches}), encoding='utf-8')
        temporary.replace(self.path)

    def add(self, body):
        entry = {'id': uuid.uuid4().hex, 'saved_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
                 'body': body}
        self.batches.append(entry)
        self.save()
        return entry['id']

    def remove(self, entry_id):
        self.batches = [item for item in self.batches if item.get('id') != entry_id]
        if self.batches:
            self.save()
        else:
            try:
                self.path.unlink()
            except FileNotFoundError:
                pass

    def row_count(self):
        return sum(len(item['body'].get('rows') or []) for item in self.batches)


def default_agent_id():
    raw = os.environ.get('LEAD_AGENT_ID') or f'pc-{socket.gethostname()}'
    return re.sub(r'[^A-Za-z0-9._-]', '-', raw)[:AGENT_ID_MAX] or 'pc-agent'


class LeadAgent:
    def __init__(self, args, token, transport=None, out=None):
        self.args = args
        self.token = token or ''
        self.server = args.server.rstrip('/')
        self.transport = transport
        self._out = out or (lambda text: print(text, flush=True))
        self.agent_id = default_agent_id()

    # Output -----------------------------------------------------------
    def say(self, text):
        text = str(text)
        if self.token:
            text = text.replace(self.token, '***')
        self._out(text)

    # HTTP -------------------------------------------------------------
    def _client(self):
        options = {'headers': {'User-Agent': f'TrainerSync-LeadAgent/{VERSION}'}, 'follow_redirects': False}
        if self.transport is not None:
            options['transport'] = self.transport
        return httpx.AsyncClient(**options)

    async def _request(self, client, method, path, timeout, retries, **kwargs):
        error = 'no answer'
        for attempt in range(retries + 1):
            try:
                response = await client.request(method, self.server + path, timeout=timeout,
                                                headers={TOKEN_HEADER: self.token}, **kwargs)
            except httpx.HTTPError as exc:
                error = f'{type(exc).__name__}: {clip(exc, 160)}' if str(exc) else type(exc).__name__
            else:
                code = response.status_code
                if code in (401, 403):
                    raise AuthError(f'HTTP {code}')
                if code == 503:
                    raise ServerDisabled('HTTP 503')
                if code == 429 or code >= 500:
                    error = f'HTTP {code}'
                elif code >= 300:
                    raise BatchRefused(f'HTTP {code}: {_detail(response)}')
                else:
                    try:
                        data = response.json()
                    except ValueError:
                        data = None
                    if isinstance(data, dict):
                        if data.get('success') is False:
                            raise BatchRefused(clip(data.get('error') or data.get('detail') or data.get('message')
                                                    or 'success=false', 200))
                        return data
                    error = f'HTTP {code} with a reply that is not JSON'
            if attempt < retries:
                await _sleep(RETRY_BACKOFF[min(attempt, len(RETRY_BACKOFF) - 1)])
        raise ServerUnavailable(error)

    async def fetch_jobs(self, client):
        return await self._request(client, 'GET', JOBS_PATH, JOBS_TIMEOUT, JOBS_RETRIES)

    async def send(self, client, body):
        return await self._request(client, 'POST', INGEST_PATH, INGEST_TIMEOUT, INGEST_RETRIES, json=body)

    async def flush(self, client, store, state):
        """Send pending batches oldest first. Return {batch id: server reply or {'error': ...}}."""
        results = {}
        if state['offline']:
            return results
        for entry in list(store.batches):
            if entry['id'] in state['refused']:
                continue
            try:
                results[entry['id']] = await self.send(client, entry['body'])
            except BatchRefused as exc:
                state['refused'].add(entry['id'])
                results[entry['id']] = {'error': str(exc)}
                body = entry['body']
                self.say(f'Server refused a batch for {body.get("mode")} "{body.get("domain")}" ({exc}). '
                         f'It stays in {PENDING_FILE} and is tried again next run.')
                continue
            except ServerUnavailable as exc:
                state['offline'] = True
                self.say(f'Server not reachable ({exc}). Unsent rows are kept in {store.path} '
                         f'and sent first on the next run.')
                break
            store.remove(entry['id'])
        return results

    # Jobs -------------------------------------------------------------
    def target_for(self, mode):
        return self.args.target or DEFAULT_TARGET[mode]

    def modes(self):
        return ('trainer', 'client') if self.args.mode == 'both' else (self.args.mode,)

    def build_jobs(self, jobs_reply=None):
        modes = self.modes()
        override = self.args.location
        jobs, seen = [], set()

        def add(mode, domain, location):
            domain = clip(domain, DOMAIN_MAX)
            location = clip(override if override is not None else location, 120)
            key = (mode, domain.lower(), location.lower())
            if mode in modes and domain and key not in seen:
                seen.add(key)
                jobs.append({'mode': mode, 'domain': domain, 'location': location})

        if self.args.domains:
            names = [name for name in self.args.domains.split(',') if name.strip()]
            for mode in modes:
                for name in names:
                    add(mode, name, '')
        else:
            reply = jobs_reply or {}
            default_location = reply.get('default_location') or ''
            for item in reply.get('retries') or []:
                if isinstance(item, dict) and item.get('mode') in ('trainer', 'client'):
                    add(item['mode'], item.get('domain'), item.get('location') or default_location)
            for mode, field in (('trainer', 'trainer_domains'), ('client', 'client_domains')):
                for name in reply.get(field) or []:
                    add(mode, name, default_location)
        return jobs[:self.args.max_domains_per_run]

    # Search -----------------------------------------------------------
    def initial_account_state(self):
        if self.args.no_account:
            return 'skipped (--no-account)'
        flag = os.environ.get('LINKEDIN_BOT_ENABLED')
        if flag is not None and flag.strip().lower() != 'true':
            return 'off (LINKEDIN_BOT_ENABLED is not "true")'
        if not (profile_dir() / SESSION_FILE).exists():
            return f'not connected (no saved sign-in in {profile_dir()}). {SIGN_IN_FIX}'
        # linkedin_browser.search_linkedin_account refuses to run unless this is "true".
        os.environ['LINKEDIN_BOT_ENABLED'] = 'true'
        return ''

    def account_stop_reason(self, outcome):
        error = str((outcome or {}).get('primary_error') or '')
        low = error.lower()
        if 'sign-in or verification required' in low:
            return f'stopped for this run: LinkedIn asked for sign-in or verification. {SIGN_IN_FIX}'
        if 'linkedin limited this session' in low:
            return f'stopped for this run: {clip(error, 200)}'
        if 'not enabled' in low or 'not configured' in low:
            return f'off: {clip(error, 200)}'
        return ''

    async def search(self, job, state):
        from app.clients import lead_discovery, trainer_finder

        mode, domain, location = job['mode'], job['domain'], job['location']
        target = self.target_for(mode)
        account_rows, account_outcome, account_note = [], None, state['account_off']
        if not account_note:
            try:
                rows, account_outcome = await lead_discovery.discover(
                    domain, mode, target, location, db=None, account_timeout=self.args.account_timeout)
                account_rows = list(rows or [])
            except Exception as exc:  # discover keeps search errors as warnings; this is a setup failure.
                message = f'Account search failed: {clip(exc, 200) or type(exc).__name__}'
                account_outcome = {'status': 'blocked', 'primary_error': message,
                                   'sources': [{'source': 'linkedin_account', 'status': 'error', 'reason': message}]}
            stop = self.account_stop_reason(account_outcome)
            if stop:
                state['account_off'] = stop
                self.say(f'LinkedIn account search {stop}')

        web_rows, report = [], {'sources': [], 'limit_reason': ''}
        needed = target - len(account_rows)
        if needed > 0:
            try:
                web_rows, report = await trainer_finder.find_leads(
                    domain, needed, location, mode=mode,
                    exclude={row['url'] for row in account_rows if row.get('url')},
                    budget=trainer_finder.budget_seconds())
                web_rows = list(web_rows or [])
            except Exception as exc:
                report = {'sources': [], 'limit_reason': f'The web engine search failed: {clip(exc, 200) or type(exc).__name__}'}

        mapped, seen = [], set()
        for rows, provider in ((account_rows, 'pc_agent_account'), (web_rows, 'pc_agent_web')):
            for row in rows:
                item = map_row(row, provider)
                if item and item['url'].lower() not in seen:
                    seen.add(item['url'].lower())
                    mapped.append(item)
        from_account = sum(1 for item in mapped if item['provider'] == 'pc_agent_account')
        outcome = compact_outcome(target, from_account, len(mapped) - from_account,
                                  account_outcome, account_note, report)
        lines = [account_line(account_outcome, account_note, from_account), *engine_lines(report)]
        return mapped, outcome, lines

    # One run ----------------------------------------------------------
    async def run_once(self):
        state = {'offline': False, 'refused': set(), 'account_off': self.initial_account_state()}
        store = None if self.args.dry_run else PendingStore(profile_dir() / PENDING_FILE)
        try:
            async with self._client() as client:
                return await self._run(client, store, state)
        except AuthError:
            self.say('The server rejected the agent token (HTTP 401). Get a new token on EC2 with '
                     '"docker exec ts-intelligence-service python -m app.lead_agent_token" and save it to the token file.')
            return EXIT_AUTH
        except ServerDisabled:
            self.say('The PC lead agent is switched off on the server (HTTP 503). Nothing more was sent.')
            return EXIT_DISABLED
        finally:
            if store is not None and store.batches:
                self.say(f'{store.row_count()} row(s) in {len(store.batches)} batch(es) wait in {store.path}.')

    async def _run(self, client, store, state):
        if not self.token and not (self.args.dry_run and self.args.domains):
            self.say('No agent token. Pass --token, set LEAD_AGENT_TOKEN, or save it to the token file '
                     '(see README-lead-agent.md).')
            return EXIT_AUTH
        if store is not None and store.batches:
            self.say(f'Sending {store.row_count()} row(s) left over from an earlier run first.')
            await self.flush(client, store, state)

        if self.args.domains:
            jobs = self.build_jobs()
        else:
            try:
                jobs = self.build_jobs(await self.fetch_jobs(client))
            except (ServerUnavailable, BatchRefused) as exc:
                self.say(f'Could not read the job list from the server ({exc}). Try again later or pass --domains.')
                return EXIT_OTHER
        if not jobs:
            self.say('No domains to search.')
            return EXIT_OTHER if state['offline'] or (store and store.batches) else EXIT_OK
        if state['account_off']:
            self.say(f'LinkedIn account search {state["account_off"]}')

        for index, job in enumerate(jobs):
            if index:
                await _sleep(random.uniform(*DOMAIN_PAUSE_SECONDS))
            self.say(f'Searching {job["mode"]} "{job["domain"]}"' + (f' in {job["location"]}' if job['location'] else '') + ' ...')
            rows, outcome, lines = await self.search(job, state)
            parts = batches(rows)
            header = (f'[{job["mode"]}] {job["domain"]}: found {len(rows)} '
                      f'(account {outcome["from_account"]}, web {outcome["from_web"]})')
            if store is None:
                self.say(f'{header} | dry run: {len(parts)} batch(es) not sent')
            else:
                self.say(f'{header} | {await self._deliver(client, store, state, job, rows, parts, outcome)}')
            for line in lines:
                self.say(f'  {line}')
        return EXIT_OTHER if state['offline'] or (store is not None and store.batches) else EXIT_OK

    async def _deliver(self, client, store, state, job, rows, parts, outcome):
        queued, replies, sent = [], [], 0
        for number, part in enumerate(parts, 1):
            body = {'agent_id': self.agent_id, 'mode': job['mode'], 'domain': job['domain'],
                    'location': job['location'], 'rows': part,
                    'outcome': {**outcome, 'batch': number, 'batches': len(parts)}}
            if part:
                # Written before sending, so a crash or Ctrl+C keeps the rows.
                queued.append((store.add(body), len(part)))
            elif not state['offline']:
                # No rows: report the outcome once. There is nothing to keep if it fails.
                try:
                    replies.append(await self.send(client, body))
                except (BatchRefused, ServerUnavailable):
                    pass
        results = await self.flush(client, store, state)
        for entry_id, count in queued:
            reply = results.get(entry_id)
            if reply is not None and 'error' not in reply:
                replies.append(reply)
                sent += count
        waiting = {item['id'] for item in store.batches}
        kept = sum(count for entry_id, count in queued if entry_id in waiting)
        saved = sum(int(reply.get('saved_count') or 0) for reply in replies)
        skipped = sum(int(reply.get('skipped_count') or 0) for reply in replies)
        rejected = [item for reply in replies for item in (reply.get('rejected') or []) if isinstance(item, dict)]
        text = f'sent {sent} | saved {saved} | skipped {skipped} | rejected {len(rejected)}'
        if rejected:
            top = Counter(clip(item.get('reason'), 80) or 'no reason given' for item in rejected).most_common(3)
            text += ' (' + '; '.join(f'{reason} x{count}' for reason, count in top) + ')'
        if kept:
            text += f' | {kept} kept in {PENDING_FILE}'
        return text


def _detail(response):
    try:
        data = response.json()
    except ValueError:
        return clip(response.text, 200)
    if isinstance(data, dict):
        return clip(data.get('detail') or data.get('error') or data.get('message') or data, 200)
    return clip(data, 200)


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description='Search for TrainerSync leads on this PC and send the raw results to the server.')
    parser.add_argument('--server', default=DEFAULT_SERVER, help=f'Server URL (default {DEFAULT_SERVER}).')
    parser.add_argument('--token', default=None,
                        help='Agent token. Prefer the LEAD_AGENT_TOKEN environment variable or the token file.')
    parser.add_argument('--mode', choices=('trainer', 'client', 'both'), default='both')
    parser.add_argument('--domains', default='', help='Comma-separated domains, e.g. "DevOps,SAP FICO". '
                                                      'Without it the server job list is used.')
    parser.add_argument('--location', default=None, help='Location for every search (default: the server default).')
    parser.add_argument('--target', type=int, default=0,
                        help='Leads wanted per domain (default 60 trainer, 30 client).')
    parser.add_argument('--loop', action='store_true', help='Keep running, one run every --interval-minutes.')
    parser.add_argument('--interval-minutes', type=int, default=60, help='Minutes between runs (minimum 30).')
    parser.add_argument('--dry-run', action='store_true', help='Search and print counts; send nothing.')
    parser.add_argument('--no-account', action='store_true', help='Use the web engines only.')
    parser.add_argument('--max-domains-per-run', type=int, default=4)
    parser.add_argument('--account-timeout', type=int, default=260, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.target and not 1 <= args.target <= 500:
        parser.error('--target must be between 1 and 500')
    if args.max_domains_per_run < 1:
        parser.error('--max-domains-per-run must be at least 1')
    parts = urlsplit(args.server)
    local = parts.hostname in ('localhost', '127.0.0.1')
    if not parts.hostname or not (parts.scheme == 'https' or (parts.scheme == 'http' and local)):
        parser.error('--server must be an https:// URL (plain http only for localhost)')
    return args


def main(argv=None, transport=None, out=None):
    args = parse_args(argv)
    if args.interval_minutes < MIN_INTERVAL_MINUTES:
        print(f'--interval-minutes raised to the minimum of {MIN_INTERVAL_MINUTES}.', flush=True)
        args.interval_minutes = MIN_INTERVAL_MINUTES
    configure_environment()
    token = (args.token or os.environ.get('LEAD_AGENT_TOKEN') or '').strip()
    agent = LeadAgent(args, token, transport=transport, out=out)
    try:
        while True:
            started = datetime.now(timezone.utc)
            agent.say(f'Lead agent run started {started:%Y-%m-%d %H:%M} UTC'
                      + (' (dry run, nothing is sent)' if args.dry_run else ''))
            code = asyncio.run(agent.run_once())
            agent.say(f'Run finished with exit code {code}.')
            if not args.loop or code in (EXIT_AUTH, EXIT_DISABLED):
                return code
            agent.say(f'Next run in {args.interval_minutes} minutes. Press Ctrl+C to stop.')
            _wait(args.interval_minutes * 60)
    except KeyboardInterrupt:
        agent.say(f'Stopped by Ctrl+C. Unsent rows stay in {profile_dir() / PENDING_FILE}.')
        return EXIT_OK


if __name__ == '__main__':
    import logging
    logging.basicConfig(level=logging.WARNING, format='%(levelname)s %(name)s: %(message)s')
    sys.exit(main())
