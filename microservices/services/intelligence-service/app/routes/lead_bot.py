"""Persistent public and connected-account collection with an execution lease."""
import asyncio
import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from shared.database.service import get_db
from app.routes.linkedin_leads import LinkedInLeadSearchRequest, search_linkedin_leads
from app.clients.course_domains import it_course_domains
from app.clients.client_post_scan import scan_client_posts

router = APIRouter()
logger = logging.getLogger(__name__)


def connection_status():
    """Report saved-session state without exposing account cookies."""
    from app.clients.linkedin_browser import profile_path
    from app.clients.linkedin_session import (
        load_session, ensure_session_not_blocked, rate_limit_paused_until,
        LinkedInAuthenticationRequired,
    )
    try:
        profile = profile_path()
        ensure_session_not_blocked(profile)
        until = rate_limit_paused_until(profile)
        if until:
            return {'state': 'paused', 'message': 'LinkedIn has limited this session. Wait before retrying.', 'retry_after': until.isoformat()}
        if not any(c.get('name') == 'li_at' and c.get('value') for c in load_session(profile)):
            return {'state': 'disconnected', 'message': 'Sign in to LinkedIn in the server bot browser.'}
        return {'state': 'saved', 'message': 'A saved LinkedIn session exists. Verify it before collecting.'}
    except LinkedInAuthenticationRequired:
        return {'state': 'verification_required', 'message': 'LinkedIn requires sign-in or verification in the server bot browser.'}
    except (OSError, ValueError, TypeError):
        return {'state': 'unavailable', 'message': 'The server could not read the saved LinkedIn session.'}


@router.get('/connection/status')
async def linkedin_connection_status():
    return connection_status()


@router.post('/connection/verify')
async def verify_linkedin_connection():
    from app.clients.linkedin_browser import _lock
    import sys
    state = connection_status()
    if state['state'] != 'saved':
        return state
    if _lock.locked():
        return {'state': 'busy', 'message': 'A LinkedIn search is running. Verify after it finishes.'}
    async with _lock:
        process = await asyncio.create_subprocess_exec(
            sys.executable, '-m', 'app.linkedin_authenticate', '--verify-only',
            stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
        )
        try:
            code = await asyncio.wait_for(process.wait(), timeout=60)
        except (TimeoutError, asyncio.CancelledError):
            process.kill()
            await process.wait()
            return {'state': 'unavailable', 'message': 'Verification timed out. Try again later.'}
        if code == 0:
            return {'state': 'connected', 'message': 'LinkedIn search access was verified on the server.'}
        state = connection_status()
        return state if state['state'] != 'saved' else {'state': 'unavailable', 'message': 'Search verification failed. Check the server login browser.'}


class BotSettings(BaseModel):
    enabled: bool = False
    domain_source: Literal['manual', 'it_catalog', 'all'] = 'manual'
    domains: list[str] = Field(default_factory=lambda: ['Python', 'AWS'], max_length=4)
    interval_minutes: int = Field(default=60, ge=10, le=1440)


class NaukriBotSettings(BaseModel):
    enabled: bool = False
    domains: list[str] = Field(default_factory=lambda: ['Python'], max_length=4)
    location: str = Field(default='India', max_length=120)
    interval_minutes: int = Field(default=360, ge=60, le=1440)


@router.get('/naukri')
async def naukri_status(db=Depends(get_db)):
    config = await db['lead_bots'].find_one({'_id': 'naukri'}, {'_id': 0}) or NaukriBotSettings().model_dump()
    config['scan_strategy'] = 'public_naukri_index'
    return config


@router.put('/naukri')
async def configure_naukri(payload: NaukriBotSettings, db=Depends(get_db)):
    from fastapi import HTTPException
    domains = list(dict.fromkeys(d.strip()[:120] for d in payload.domains if d.strip()))
    if payload.enabled and not domains:
        raise HTTPException(422, 'Enter at least one skill or domain')
    now = datetime.utcnow()
    existing = await db['lead_bots'].find_one({'_id': 'naukri'}, {'enabled': 1, 'next_run': 1})
    was_enabled = bool(existing and existing.get('enabled'))
    if payload.enabled and not was_enabled:
        next_run = now
    elif payload.enabled:
        next_run = now + timedelta(minutes=payload.interval_minutes)
    else:
        next_run = (existing or {}).get('next_run') or now + timedelta(minutes=payload.interval_minutes)
    await db['lead_bots'].update_one({'_id': 'naukri'}, {'$set': {
        **payload.model_dump(),
        'domains': domains,
        'location': payload.location.strip()[:120] or 'India',
        'next_run': next_run,
    }}, upsert=True)
    return await naukri_status(db)


@router.get('/{mode}')
async def status(mode: Literal['trainer', 'client'], db=Depends(get_db)):
    config = await db['lead_bots'].find_one({'_id': mode}, {'_id': 0}) or BotSettings(
        interval_minutes=60 if mode == 'trainer' else 10,
        domain_source='manual' if mode == 'trainer' else 'all').model_dump()
    if mode == 'client':
        config.update(interval_minutes=10, scan_strategy='posts_all_domains')
    if config.get('domain_source') in ('it_catalog', 'all'):
        try:
            catalog = it_course_domains(include_nontechnical=True) if config['domain_source'] == 'all' else it_course_domains()
            config['catalog_count'] = len(catalog)
            config['next_domains'] = list(catalog)
        except ValueError as exc:
            config['catalog_error'] = str(exc)
    pause = _cooldown_state()
    if config.get('enabled') and pause:
        config.update(pause)
    return config


@router.put('/{mode}')
async def configure(mode: Literal['trainer', 'client'], payload: BotSettings, db=Depends(get_db)):
    from fastapi import HTTPException
    domains = list(dict.fromkeys(d.strip()[:120] for d in payload.domains if d.strip()))
    if payload.domain_source in ('it_catalog', 'all'):
        if mode != 'client':
            raise HTTPException(422, 'Catalog collection is available for client requirements.')
        if payload.enabled and payload.domain_source == 'it_catalog':
            try:
                it_course_domains()
            except ValueError as exc:
                raise HTTPException(503, str(exc)) from exc
    elif not domains:
        raise HTTPException(422, 'Enter at least one domain')
    await db['lead_bots'].update_one({'_id': mode}, {'$set': {
        **payload.model_dump(), 'domains': domains, 'next_run': datetime.utcnow(),
        'interval_minutes': 10 if mode == 'client' else payload.interval_minutes,
    }}, upsert=True)
    return await status(mode, db)


async def collect_due(db, mode):
    now, token = datetime.utcnow(), uuid.uuid4().hex
    config = await db['lead_bots'].find_one_and_update({
        '_id': mode, 'enabled': True,
        '$and': [
            {'$or': [{'next_run': {'$lte': now}}, {'next_run': {'$exists': False}}]},
            {'$or': [{'lease_until': {'$lte': now}}, {'lease_until': {'$exists': False}}]},
        ],
    }, {'$set': {'lease_until': now + timedelta(minutes=25 if mode == 'trainer' else 20),
                 'lease_token': token, 'status': 'running', 'last_started': now}})
    if not config:
        return
    pause = _cooldown_state()
    if pause:
        await db['lead_bots'].update_one({'_id': mode, 'lease_token': token}, {
            '$set': pause,
            '$unset': {'lease_until': '', 'lease_token': ''},
        })
        return
    coverage = {}
    try:
        domains = config['domains']
        if config.get('domain_source') in ('it_catalog', 'all'):
            try:
                catalog = it_course_domains(include_nontechnical=True) if config['domain_source'] == 'all' else it_course_domains()
            except ValueError:
                if config['domain_source'] != 'all':
                    raise
                catalog = ()  # Classification must never gate all-domain collection.
            domains = list(catalog)
            coverage = {'catalog_count': len(catalog)}
        await db['lead_bots'].update_one({'_id': mode, 'lease_token': token}, {
            '$set': {'active_domains': domains},
        })
        if mode == 'client':
            if config.get('domain_source') == 'all':
                scan = scan_client_posts(domains, db, include_unmatched=True)
            else:
                scan = scan_client_posts(domains, db)
            result = await asyncio.wait_for(scan, timeout=240)
        else:
            # One run searches at most 4 domains and stops when the first fills the
            # target, so start each run where the last one stopped. Otherwise only
            # the first configured domain is ever searched.
            start = int(config.get('domain_cursor') or 0) % len(domains) if domains else 0
            ordered = domains[start:] + domains[:start]
            result = await asyncio.wait_for(search_linkedin_leads(LinkedInLeadSearchRequest(
                mode=mode, domains=ordered, search_provider='auto',
                save=True, max_results=60, max_queries=2), db), timeout=1180)
            # A failed run keeps its place, so the same domains are retried next time.
            if domains and not (result.get('error') or result.get('search_error')):
                searched = sum(1 for item in result.get('domain_outcomes') or [] if item.get('status') != 'not_run')
                coverage = {**coverage, 'domain_cursor': (start + max(1, searched)) % len(domains)}
        error = result.get('error') or result.get('search_error') or ''
        outcome = {'status': 'error' if error else 'completed' if result.get('found') else 'no_results',
                   'last_error': str(error)[:500], 'found': result.get('found', 0),
                   'saved': result.get('saved_count', 0), 'domain_outcomes': result.get('domain_outcomes', []),
                   'target': result.get('target', 0), 'target_met': result.get('target_met', False),
                   'scanned_posts': result.get('scanned_posts', 0), 'scan_warnings': result.get('scan_warnings', []),
                   **coverage}
    except Exception as exc:
        outcome = {'status': 'error', 'last_error': str(exc)[:500] or type(exc).__name__, 'found': 0, 'saved': 0,
                   'domain_outcomes': [], 'scan_warnings': [], 'scanned_posts': 0}
    next_run = (max(datetime.utcnow(), now + timedelta(minutes=10)) if mode == 'client'
                else datetime.utcnow() + timedelta(minutes=config.get('interval_minutes', 60)))
    await db['lead_bots'].update_one({'_id': mode, 'lease_token': token}, {
        '$set': {**outcome, 'last_finished': datetime.utcnow(),
                 'next_run': next_run, **(_cooldown_state() or {})},
        '$unset': {'lease_until': '', 'lease_token': ''},
    })


async def collect_due_naukri(db):
    now, token = datetime.utcnow(), uuid.uuid4().hex
    config = await db['lead_bots'].find_one_and_update({
        '_id': 'naukri', 'enabled': True,
        '$and': [
            {'$or': [{'next_run': {'$lte': now}}, {'next_run': {'$exists': False}}]},
            {'$or': [{'lease_until': {'$lte': now}}, {'lease_until': {'$exists': False}}]},
        ],
    }, {'$set': {'lease_until': now + timedelta(minutes=20), 'lease_token': token,
                 'status': 'running', 'last_started': now}})
    if not config:
        return
    try:
        from app.routes.trainer_profile_leads import SearchPublicRequest, search_public_trainer_leads
        domains = list(dict.fromkeys(d.strip() for d in config.get('domains', []) if d.strip()))[:4]
        result = await asyncio.wait_for(search_public_trainer_leads(SearchPublicRequest(
            source='naukri', domains=domains, location=config.get('location') or 'India',
            max_results=30, max_queries=len(domains),
        ), db), timeout=900)
        error = result.get('search_error') or result.get('error') or ''
        outcome = {
            'status': 'error' if error and not result.get('found') else 'completed' if result.get('found') else 'no_results',
            'last_error': str(error)[:500],
            'found': result.get('found', 0),
            'saved': result.get('saved_count', 0),
        }
    except Exception as exc:
        outcome = {'status': 'error', 'last_error': str(exc)[:500] or type(exc).__name__, 'found': 0, 'saved': 0}
    await db['lead_bots'].update_one({'_id': 'naukri', 'lease_token': token}, {
        '$set': {**outcome, 'last_finished': datetime.utcnow(),
                 'next_run': datetime.utcnow() + timedelta(minutes=config.get('interval_minutes', 360))},
        '$unset': {'lease_until': '', 'lease_token': ''},
    })


MAX_SEARCH_RETRY_ATTEMPTS = 5


async def collect_pending_trainer_searches(db):
    """Retry a single queued trainer search per cycle without user intervention."""
    if _cooldown_state():
        # The LinkedIn account is paused; searching now would extend the restriction.
        return
    now = datetime.utcnow()
    task = await db['lead_search_retries'].find_one_and_update(
        {'mode': 'trainer', 'status': 'queued', 'next_attempt_at': {'$lte': now},
         '$or': [{'lease_until': {'$exists': False}}, {'lease_until': {'$lte': now}}]},
        {'$set': {'status': 'running', 'lease_until': now + timedelta(minutes=15), 'updated_at': now}, '$inc': {'attempt_count': 1}},
        sort=[('next_attempt_at', 1)],
        return_document=True,
    )
    if not task:
        return
    try:
        result = await asyncio.wait_for(search_linkedin_leads(LinkedInLeadSearchRequest(
            mode='trainer', domains=[task['domain']], location=task.get('location') or '',
            search_provider='auto', save=True, max_results=60, max_queries=2,
            queue_retry_on_blocked=False,
        ), db), timeout=700)
        from app.routes.linkedin_leads import RETRYABLE_SEARCH_STATUSES
        blocked = any(str(row.get('status') or '').lower() in RETRYABLE_SEARCH_STATUSES
                      for row in result.get('domain_outcomes') or [])
        attempts = int(task.get('attempt_count') or 0)
        status = 'completed' if not blocked else 'failed' if attempts >= MAX_SEARCH_RETRY_ATTEMPTS else 'queued'
        update = {'status': status, 'last_result': {
            'found': result.get('found', 0), 'saved': result.get('saved_count', 0),
        }, 'updated_at': datetime.utcnow()}
        if status == 'queued':
            outcome = (result.get('domain_outcomes') or [{}])[0]
            update['next_attempt_at'] = _retry_after(outcome)
        elif status == 'failed':
            update['last_reason'] = f'Stopped after {attempts} attempts; search this domain manually.'
        await db['lead_search_retries'].update_one({'_id': task['_id']}, {'$set': update, '$unset': {'lease_until': ''}})
    except Exception as exc:
        attempts = int(task.get('attempt_count') or 0)
        await db['lead_search_retries'].update_one({'_id': task['_id']}, {'$set': {
            'status': 'failed' if attempts >= MAX_SEARCH_RETRY_ATTEMPTS else 'queued',
            'next_attempt_at': datetime.utcnow() + timedelta(minutes=60),
            'last_reason': str(exc)[:800] or type(exc).__name__, 'updated_at': datetime.utcnow(),
        }, '$unset': {'lease_until': ''}})


def _retry_after(outcome):
    from app.routes.linkedin_leads import _retry_after_from_outcome
    return _retry_after_from_outcome(outcome or {})


def _cooldown_state():
    """Schedule blocked collectors after the persisted account cooldown."""
    state = connection_status()
    if state.get('state') != 'paused':
        return None
    until = datetime.fromisoformat(state['retry_after'])
    if until.tzinfo is None:
        until = until.replace(tzinfo=timezone.utc)
    # MongoDB scheduling elsewhere uses naive UTC datetimes.
    until = until.astimezone(timezone.utc).replace(tzinfo=None)
    if until <= datetime.utcnow():
        return None
    return {'status': 'paused', 'next_run': until + timedelta(seconds=30),
            'last_error': state['message']}


async def _run_mode(mode):
    while True:
        try:
            db = await get_db()
            if mode == 'trainer':
                await collect_pending_trainer_searches(db)
            if mode == 'client':
                # Upgrade persisted hourly settings without enabling paused bots.
                await db['lead_bots'].update_one(
                    {'_id': mode, 'interval_minutes': {'$ne': 10}},
                    {'$set': {'interval_minutes': 10, 'next_run': datetime.utcnow()}})
                await db['lead_bots'].update_one(
                    {'_id': mode, 'domain_source': 'it_catalog'},
                    {'$set': {'domain_source': 'all', 'next_run': datetime.utcnow()}})
            await collect_due(db, mode)
        except Exception:
            logger.exception('Lead collection cycle failed')
        await asyncio.sleep(30)


async def _run_naukri():
    while True:
        try:
            db = await get_db()
            await collect_due_naukri(db)
        except Exception:
            logger.exception('Naukri recruiter collection cycle failed')
        await asyncio.sleep(30)


async def run_loop():
    # Keep independent schedules when trainer discovery takes over ten minutes.
    async with asyncio.TaskGroup() as group:
        for mode in ('trainer', 'client'):
            group.create_task(_run_mode(mode))
        group.create_task(_run_naukri())
