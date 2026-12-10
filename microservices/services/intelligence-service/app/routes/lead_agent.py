"""Endpoints for the PC search agent (microservices/tools/lead_agent.py).

The gateway does not check a staff session on these two paths; every request must carry
X-Lead-Agent-Token (see app/lead_agent_token.py). Nothing the agent sends is trusted: each row
goes through the same URL, _normalize_result and accuracy checks as the server search, and only
what that normalisation extracts from the text is saved.

POST /api/v1/linkedin-leads/agent/ingest  rows the agent found; valid ones are saved as unverified leads
GET  /api/v1/linkedin-leads/agent/jobs    what to search: bot domains and due retries
"""
import asyncio
import json
import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Annotated, Any, Dict, List, Literal, Optional
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, Header, HTTPException
from motor.motor_asyncio import AsyncIOMotorDatabase
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

from app.lead_agent_token import agent_token, token_matches
from shared.database.service import get_db

router = APIRouter()
logger = logging.getLogger(__name__)

MAX_ROWS = 200
MAX_REJECTED = 50
MAX_OUTCOME_BYTES = 20000
CLIENT_DOMAIN_COUNT = 10
MAX_RETRIES = 20
DEFAULT_LOCATION = 'India'
_OUTCOME_TEXT = 300
_OUTCOME_SOURCES = 20


def require_lead_agent(x_lead_agent_token: Optional[str] = Header(None)) -> None:
    """503 when no server secret is configured, 401 for a missing or wrong token."""
    if not agent_token():
        raise HTTPException(503, 'The PC search agent is disabled on this server.')
    if not token_matches(x_lead_agent_token):
        raise HTTPException(401, 'A valid X-Lead-Agent-Token header is required.')


EngineName = Annotated[str, StringConstraints(max_length=40)]


class AgentRow(BaseModel):
    model_config = ConfigDict(extra='forbid')

    url: str = Field(min_length=1, max_length=500)
    title: str = Field('', max_length=500)
    content: str = Field('', max_length=4000)
    engines: List[EngineName] = Field(default_factory=list, max_length=20)
    provider: Literal['pc_agent_account', 'pc_agent_web']


class AgentIngestRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')

    agent_id: str = Field(min_length=1, max_length=64)
    mode: Literal['trainer', 'client']
    domain: str = Field(min_length=1, max_length=120)
    location: Optional[str] = Field('', max_length=120)
    rows: List[AgentRow] = Field(default_factory=list, max_length=MAX_ROWS)
    outcome: Optional[Dict[str, Any]] = None

    @field_validator('agent_id', 'domain')
    @classmethod
    def _not_blank(cls, value):
        value = ' '.join(value.split())
        if not value:
            raise ValueError('must not be blank')
        return value

    @field_validator('outcome')
    @classmethod
    def _small_outcome(cls, value):
        if value is not None and len(json.dumps(value, default=str)) > MAX_OUTCOME_BYTES:
            raise ValueError(f'outcome must be at most {MAX_OUTCOME_BYTES} bytes of JSON')
        return value


# ---------------------------------------------------------------- ingest

def canonical_row_url(raw: str, mode: str):
    """(canonical URL, '') for an https LinkedIn profile (trainer) or post (client) URL, else ('', reason)."""
    from app.clients.search_accuracy import canonical_public_url
    from app.clients.serp_engines import canonical_post_url, canonical_profile_url
    value = str(raw or '').strip()
    try:
        parts = urlsplit(value)
        host = (parts.hostname or '').lower()
    except ValueError:
        return '', 'invalid_url'
    if parts.scheme != 'https' or not (host == 'linkedin.com' or host.endswith('.linkedin.com')):
        return '', 'not_linkedin_https_url'
    try:
        base = canonical_public_url(value)
        if mode == 'trainer':
            url = canonical_profile_url(base) if base else ''
            return (url, '') if url else ('', 'not_a_profile_url')
        url = canonical_post_url(base) if base else ''
        return (url, '') if url else ('', 'not_a_post_url')
    except ValueError:
        return '', 'invalid_url'


def _post_cutoff(now: datetime) -> Optional[datetime]:
    """The trainer finder's client post age limit (CLIENT_POST_MAX_AGE), or None for 'any'."""
    from app.clients.trainer_finder import client_post_max_age
    age = client_post_max_age()
    if age not in ('week', 'month'):
        return None
    return now - timedelta(days=7 if age == 'week' else 30)


def _post_published(url: str) -> Optional[datetime]:
    from app.clients.serp_engines import _ACTIVITY
    match = _ACTIVITY.search(url)
    if not match:
        return None
    return datetime.fromtimestamp((int(match.group(1)) >> 22) / 1000, tz=timezone.utc).replace(tzinfo=None)


def _clean_engines(engines: List[str]) -> List[str]:
    names = []
    for engine in engines or ():
        name = re.sub(r'[^a-z0-9_ .-]+', '', str(engine).strip().lower())[:40].strip()
        if name and name not in names:
            names.append(name)
    return names


def _scalar(value):
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, (int, float)):
        return value
    return str(value)[:_OUTCOME_TEXT]


def _compact_source(item: Dict[str, Any]) -> Dict[str, Any]:
    from app.clients.search_runs import _SOURCE_FIELDS
    return {name: _scalar(item[name]) for name in _SOURCE_FIELDS if name in item
            and not isinstance(item[name], (dict, list))}


def compact_agent_outcome(outcome: Optional[Dict[str, Any]], domain: str) -> Dict[str, Any]:
    """Only the known outcome and source fields, as short scalars.

    Sources are read from `sources`, or from the PC script's `account` and `engines` entries.
    """
    from app.clients.search_runs import _OUTCOME_FIELDS
    outcome = outcome if isinstance(outcome, dict) else {}
    if 'from_web' in outcome and 'from_web_engines' not in outcome:
        outcome = {**outcome, 'from_web_engines': outcome['from_web']}
    compact = {name: _scalar(outcome[name]) for name in _OUTCOME_FIELDS if name in outcome
               and not isinstance(outcome[name], (dict, list))}
    compact['domain'] = domain
    items = []
    if isinstance(outcome.get('account'), dict):
        items.append({'source': 'pc_agent_account', 'label': 'PC LinkedIn account', **outcome['account']})
    for name in ('sources', 'engines'):
        if isinstance(outcome.get(name), list):
            items.extend(outcome[name])
    compact['sources'] = [_compact_source(item) for item in items if isinstance(item, dict)][:_OUTCOME_SOURCES]
    return compact


@router.post('/agent/ingest', dependencies=[Depends(require_lead_agent)])
async def agent_ingest(payload: AgentIngestRequest, db: AsyncIOMotorDatabase = Depends(get_db)):
    from app.clients.client_post_identity import post_identity, save_client_post
    from app.clients.lead_identity import save_trainer_lead, trainer_lead_key
    from app.clients.search_runs import record_search_run
    from app.clients.trainer_finder import _default_qualifier
    from app.routes.linkedin_leads import _normalize_result

    now = datetime.utcnow()
    mode, domain = payload.mode, payload.domain
    location = ' '.join((payload.location or '').split())
    qualifies = _default_qualifier(domain, mode)
    cutoff = _post_cutoff(now) if mode == 'client' else None
    rejected: List[Dict[str, str]] = []
    rejected_count = accepted = saved_count = 0
    seen: set = set()

    def reject(url, reason):
        nonlocal rejected_count
        rejected_count += 1
        if len(rejected) < MAX_REJECTED:
            rejected.append({'url': str(url or '')[:500], 'reason': reason})

    for row in payload.rows:
        url, reason = canonical_row_url(row.url, mode)
        if not url:
            reject(row.url, reason)
            continue
        if cutoff is not None:
            # As in the trainer finder: a post must show its date (activity ID) and be recent.
            published = _post_published(url)
            if published is None or published < cutoff:
                reject(row.url, 'post_too_old')
                continue
        # Only these fields reach the checks and the saved lead; nothing else the agent sent.
        title, content = row.title.strip(), row.content.strip()
        candidate = {'url': url, 'title': title, 'content': content}
        # Trainer rows are checked as the finder checks web results: _normalize_result with the skill
        # check left to the finder's qualifier, which also accepts the skill's aliases.
        lead = _normalize_result({**candidate, 'keyword_qualified': True} if mode == 'trainer' else candidate,
                                 domain, mode)
        if not lead:
            reject(row.url, 'failed_normalisation')
            continue
        if not qualifies(candidate):
            reject(row.url, 'failed_accuracy_check')
            continue
        # The same fields search_linkedin_leads sets before saving.
        lead['discovery_provider'] = row.provider
        lead['verification_status'] = ('unverified_linkedin_account' if row.provider == 'pc_agent_account'
                                       else 'unverified_public_search')
        engines = _clean_engines(row.engines)
        if engines:
            lead['found_by'] = engines
        lead['discovered_at'] = now
        lead['pc_agent_id'] = payload.agent_id
        identity = post_identity(url) if mode == 'client' else (trainer_lead_key(url) or url)
        if identity in seen:
            continue
        seen.add(identity)
        accepted += 1
        if mode == 'client':
            created = await save_client_post(lead, db, now)
        else:
            created = (await save_trainer_lead(db, lead, now))['created']
        if created:
            saved_count += 1

    received = len(payload.rows)
    outcome = compact_agent_outcome(payload.outcome, domain)
    agent_source = {'source': 'pc_agent', 'label': 'PC agent',
                    'status': 'ok' if accepted else 'filtered' if received else 'no_results',
                    'found': received, 'qualified': accepted,
                    'reason': f'{rejected_count} rows rejected' if rejected_count else ''}
    run_id = await record_search_run(db, 'pc_agent_ingest', {
        'mode': mode, 'provider': 'pc_agent', 'agent_id': payload.agent_id, 'domains': [domain],
        'location': location, 'rows': received,
    }, {'success': True, 'found': accepted, 'saved_count': saved_count,
        'sources': [agent_source, *outcome['sources']], 'domain_outcomes': [outcome]}, now)
    logger.info('PC agent %s sent %d %s rows for %s: %d saved, %d rejected',
                payload.agent_id, received, mode, domain, saved_count, rejected_count)
    return {'success': True, 'received': received, 'saved_count': saved_count,
            'skipped_count': received - saved_count, 'rejected': rejected, 'run_id': run_id}


# ---------------------------------------------------------------- jobs

def _clean_domains(values) -> List[str]:
    domains = []
    for value in values or ():
        text = ' '.join(str(value or '').split())[:120]
        if text and text.lower() not in (item.lower() for item in domains):
            domains.append(text)
    return domains


async def _client_domains(config: Optional[Dict[str, Any]]) -> List[str]:
    from app.clients.course_domains import it_course_domains
    from app.routes.lead_bot import BotSettings
    config = config or {}
    configured = _clean_domains(config.get('domains'))
    # The client bot defaults to all domains (lead_bot.status).
    source = config.get('domain_source') or 'all'
    if source in ('all', 'it_catalog'):
        try:
            catalog = await asyncio.to_thread(it_course_domains, source == 'all')
            domains = _clean_domains(catalog)[:CLIENT_DOMAIN_COUNT]
            if domains:
                return domains
        except Exception as exc:
            logger.warning('Course catalog unavailable for the PC agent jobs: %s', type(exc).__name__)
    return configured or _clean_domains(BotSettings().domains)


@router.get('/agent/jobs', dependencies=[Depends(require_lead_agent)])
async def agent_jobs(db: AsyncIOMotorDatabase = Depends(get_db)):
    from app.routes.lead_bot import BotSettings
    bots = db['lead_bots']
    trainer = await bots.find_one({'_id': 'trainer'}, {'_id': 0, 'domains': 1})
    trainer_domains = _clean_domains((trainer or {}).get('domains') if trainer and 'domains' in trainer
                                     else BotSettings().domains)
    client = await bots.find_one({'_id': 'client'}, {'_id': 0, 'domains': 1, 'domain_source': 1})
    now = datetime.utcnow()
    cursor = db['lead_search_retries'].find(
        {'status': 'queued', 'next_attempt_at': {'$lte': now}, 'mode': {'$in': ['trainer', 'client']}},
        {'_id': 0, 'mode': 1, 'domain': 1, 'location': 1},
    ).sort([('next_attempt_at', 1)]).limit(MAX_RETRIES)
    retries = []
    async for task in cursor:
        domain = ' '.join(str(task.get('domain') or '').split())[:120]
        if domain:
            retries.append({'mode': task['mode'], 'domain': domain,
                            'location': ' '.join(str(task.get('location') or '').split())[:120]})
    return {'success': True, 'trainer_domains': trainer_domains, 'client_domains': await _client_domains(client),
            'retries': retries, 'default_location': DEFAULT_LOCATION}
