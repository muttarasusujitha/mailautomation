"""Find saved trainer profiles or client posts for one skill, ranked by points that can be explained.

GET /api/v1/linkedin-leads/find?mode=trainer|client&q=<skill>&location=<city>&limit=<1..200>

MongoDB returns at most _CANDIDATE_LIMIT candidates whose text fields contain the skill, one of
its aliases, or its most specific word. Python then checks the skill properly (word boundaries,
every word of the skill, aliases), merges copies of one profile or post, and scores each lead.

Points (the total is clamped to 0-100):

  trainer profile                         client post
  skill in the headline/name      +40     skill in the post title         +35
  skill in the profile text/URL   +15     skill in the post text          +15
  only the saved search domain    +10     only the saved search domain    +10
  trainer wording                 +15     asks for a trainer              +15
  location named                  +10     location named                  +10
  has email / has phone        +8 / +7    has email / has phone        +8 / +7
  each extra source (max 2)        +5     each extra source (max 2)        +5
  found in the last 90 days        +5     posted in the last 30 days      +25
                                          posted 31-60 days ago            +5
                                          posted over 60 days ago         -50
  status rejected                 -40     status rejected                 -40

A lead with no skill match at all is left out. Ties are ordered by newest first, then lead ID.
"""
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Literal, Optional, Tuple

from fastapi import APIRouter, Depends, HTTPException, Query
from motor.motor_asyncio import AsyncIOMotorDatabase

from shared.database.service import get_db

router = APIRouter()

_CANDIDATE_LIMIT = 2000
_SUMMARY_LENGTH = 280

TRAINER_TITLE_FIELDS = ('headline', 'name', 'trainer_name')
TRAINER_BODY_FIELDS = ('snippet', 'profile_text', 'post_text', 'notes')
CLIENT_TITLE_FIELDS = ('company_name',)
CLIENT_BODY_FIELDS = ('post_text', 'notes')
_TAG_FIELDS = {'trainer': ('domain',), 'client': ('domain', 'matched_domains')}
_CONTACT_FIELDS = ('email', 'contact_email', 'phone', 'contact_phone')
_OTHER_FIELDS = ('lead_id', 'status', 'created_at', 'updated_at', 'last_found_at', 'source', 'source_url',
                 'linkedin_url', 'linkedin_slug', 'profile_key', 'post_key', 'location', 'discovery_provider',
                 'found_by', 'import_method', 'contact_name', 'company_name')

_PROVIDER_LABELS = {
    'linkedin_account': 'LinkedIn account',
    'pc_agent_account': 'PC agent',
    'pc_agent_web': 'PC agent',
    'public': 'Public web search',
    'public_fallback': 'Public web search',
    'public_search': 'Public web search',
    'tavily': 'Tavily',
}
_REJECTED = 'rejected'


# ---------------------------------------------------------------- skill terms

def skill_terms(query: str) -> Tuple[str, List[str], List[str]]:
    """(core skill, phrases to look for, words that must all appear).

    The phrases are the skill and its aliases in both directions: AWS finds "Amazon Web Services",
    and "Kubernetes" finds "K8s". The aliases are the trainer finder's SKILL_ALIASES.
    """
    from app.clients.trainer_finder import SKILL_ALIASES, _skill_text, skill_aliases
    from app.routes.linkedin_leads import _domain_terms

    core = _skill_text(query)
    phrases: List[str] = []

    def add(text):
        text = ' '.join(str(text or '').split())
        if text and text.lower() not in (item.lower() for item in phrases):
            phrases.append(text)

    add(core)
    for alias in skill_aliases(core):
        add(alias)
    for short, longs in SKILL_ALIASES.items():
        if core.lower() in (item.lower() for item in longs):
            add(short)
    return core, phrases, _domain_terms(core)


def _words(text: str) -> List[str]:
    return re.findall(r'[a-z0-9+#.]+', text.lower())


def _phrase_regex(phrase: str) -> Optional[re.Pattern]:
    words = _words(phrase)
    if not words:
        return None
    body = r'[\W_]*'.join(re.escape(word) for word in words)
    return re.compile(r'(?<![a-z0-9])' + body + r'(?![a-z0-9])', re.IGNORECASE)


def prefilter(mode: str, phrases: List[str], tokens: List[str]) -> Dict[str, Any]:
    """A MongoDB filter that every lead the Python check accepts also matches (a superset).

    Each phrase matches without word boundaries and with any separators, so "SoftSkills" and
    "soft-skills" pass; the longest skill word covers leads that name every word apart.
    """
    patterns = []
    for phrase in phrases:
        words = _words(phrase)
        if words:
            patterns.append(r'[\W_]*'.join(re.escape(word) for word in words))
    if tokens:
        patterns.append(re.escape(max(tokens, key=len)))
    pattern = '|'.join(dict.fromkeys(patterns)) or re.escape(phrases[0] if phrases else '')
    fields = _text_fields(mode) + _TAG_FIELDS[mode] + (('source_url',) if mode == 'trainer' else ())
    return {'$or': [{field: {'$regex': pattern, '$options': 'i'}} for field in fields]}


def _text_fields(mode: str) -> Tuple[str, ...]:
    if mode == 'client':
        return CLIENT_TITLE_FIELDS + CLIENT_BODY_FIELDS
    return TRAINER_TITLE_FIELDS + TRAINER_BODY_FIELDS


class SkillMatcher:
    def __init__(self, query: str):
        self.core, self.phrases, self.tokens = skill_terms(query)
        self.patterns = [(phrase, _phrase_regex(phrase)) for phrase in self.phrases]

    def find(self, text: str) -> str:
        """The phrase found in text ('' for none): the skill, an alias, or the skill's words apart."""
        from app.routes.linkedin_leads import _text_has_domain
        if not text.strip():
            return ''
        for phrase, pattern in self.patterns:
            if pattern is not None and pattern.search(text):
                return phrase
        if self.tokens and _text_has_domain(text.lower(), self.tokens):
            return self.core
        return ''

    def label(self, phrase: str) -> str:
        if phrase.lower() == self.core.lower():
            return self.core
        return f'{phrase} (alias of {self.core})'


# ---------------------------------------------------------------- leads

def _text(doc: Dict[str, Any], fields: Iterable[str]) -> str:
    parts = []
    for field in fields:
        value = doc.get(field)
        if isinstance(value, list):
            parts.extend(str(item) for item in value if isinstance(item, str))
        elif isinstance(value, str):
            parts.append(value)
    return '\n'.join(part for part in parts if part.strip())


def lead_identity(doc: Dict[str, Any], mode: str) -> str:
    """The key copies of one profile or post share: trainer_lead_key or post_identity."""
    if mode == 'client':
        if isinstance(doc.get('post_key'), str) and doc['post_key']:
            return doc['post_key']
        from app.clients.client_post_identity import post_identity
        for field in ('source_url', 'linkedin_url'):
            try:
                if doc.get(field):
                    return post_identity(doc[field])
            except ValueError:
                continue
    else:
        if isinstance(doc.get('profile_key'), str) and doc['profile_key']:
            return doc['profile_key']
        from app.clients.lead_identity import lead_key
        key = lead_key(doc)
        if key:
            return key
    return 'lead:' + str(doc.get('lead_id') or id(doc))


def _as_datetime(value) -> Optional[datetime]:
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc).replace(tzinfo=None) if value.tzinfo else value
    if isinstance(value, str) and value.strip():
        try:
            parsed = datetime.fromisoformat(value.strip().replace('Z', '+00:00'))
        except ValueError:
            return None
        return parsed.astimezone(timezone.utc).replace(tzinfo=None) if parsed.tzinfo else parsed
    return None


def post_date(doc: Dict[str, Any], now: datetime) -> Optional[datetime]:
    """When a LinkedIn post was published, from its activity ID (milliseconds << 22)."""
    from urllib.parse import unquote
    from app.clients.serp_engines import _ACTIVITY
    for field in ('post_key', 'source_url', 'linkedin_url'):
        match = _ACTIVITY.search(unquote(str(doc.get(field) or '')))
        if match:
            try:
                posted = datetime.fromtimestamp((int(match.group(1)) >> 22) / 1000, tz=timezone.utc).replace(tzinfo=None)
            except (OverflowError, OSError, ValueError):
                continue
            if datetime(2010, 1, 1) <= posted <= now + timedelta(days=1):
                return posted
    return None


def _engine_labels() -> Dict[str, str]:
    from app.clients.serp_engines import ENGINES
    return {engine.name: engine.label for engine in ENGINES}


def lead_sources(doc: Dict[str, Any], engine_labels: Dict[str, str]) -> List[str]:
    labels: List[str] = []

    def add(label):
        if label and label not in labels:
            labels.append(label)

    add(_PROVIDER_LABELS.get(str(doc.get('discovery_provider') or '')))
    for engine in doc.get('found_by') or ():
        if isinstance(engine, str) and engine.strip():
            name = engine.strip()
            add(engine_labels.get(name.lower()) or name[:40].title())
    if doc.get('import_method') == 'resdex_export':
        add('Naukri Resdex')
    elif str(doc.get('source') or '').lower() == 'naukri':
        add('Naukri')
    if not labels:
        add('Web search' if doc.get('discovery_provider') == 'trainer_finder' else 'Saved lead')
    return labels


def _first(docs: List[Dict[str, Any]], *fields: str) -> str:
    for doc in docs:
        for field in fields:
            value = doc.get(field)
            if isinstance(value, str) and value.strip():
                return value.strip()
    return ''


def _summary(text: str) -> str:
    text = ' '.join(str(text or '').split())
    return text if len(text) <= _SUMMARY_LENGTH else text[:_SUMMARY_LENGTH - 1].rstrip() + '\u2026'


def _iso(value) -> str:
    moment = _as_datetime(value)
    return moment.isoformat() + 'Z' if moment else ''


def _age_days(moment: datetime, now: datetime) -> int:
    return max(0, (now - moment).days)


def _day_word(days: int) -> str:
    return 'today' if days == 0 else '1 day ago' if days == 1 else f'{days} days ago'


def score_group(docs: List[Dict[str, Any]], mode: str, matcher: SkillMatcher, location: str, now: datetime,
                engine_labels: Dict[str, str]) -> Optional[Dict[str, Any]]:
    """One result for the copies of one lead (oldest first), or None without any skill match."""
    from app.clients.search_accuracy import has_trainer_language
    from app.routes.linkedin_leads import _looks_like_client_requirement_post

    primary = docs[0]
    client = mode == 'client'
    title_fields = CLIENT_TITLE_FIELDS if client else TRAINER_TITLE_FIELDS
    body_fields = CLIENT_BODY_FIELDS if client else TRAINER_BODY_FIELDS
    title_text = '\n'.join(_text(doc, title_fields) for doc in docs)
    body_text = '\n'.join(_text(doc, body_fields) for doc in docs)
    if not client:
        # Profile URLs such as /in/aws-corporate-trainer name the skill, as in _normalize_result.
        body_text += '\n' + ' '.join(str(doc.get('source_url') or '').replace('-', ' ') for doc in docs)
    tag_text = '\n'.join(_text(doc, _TAG_FIELDS[mode]) for doc in docs)

    score, reasons = 0, []
    where_title = 'the post title' if client else 'the headline'
    where_body = 'the post text' if client else 'the profile text'
    title_hit = matcher.find(title_text)
    body_hit = matcher.find(body_text)
    if title_hit:
        score += 35 if client else 40
        reasons.append(f'{matcher.label(title_hit)} in {where_title}')
    if body_hit:
        score += 15
        reasons.append(f'{matcher.label(body_hit)} in {where_body}')
    if not (title_hit or body_hit):
        tag_hit = matcher.find(tag_text)
        if not tag_hit:
            return None
        score += 10
        reasons.append(f'Saved from a {matcher.label(tag_hit)} search')

    combined = f'{title_text}\n{body_text}'
    if client:
        if _looks_like_client_requirement_post(combined.lower()):
            score += 15
            reasons.append('Post asks for a trainer')
    elif has_trainer_language({'title': title_text, 'content': body_text}):
        score += 15
        reasons.append('Uses trainer wording')

    if location:
        place = _phrase_regex(location)
        saved_place = ' '.join(_text(doc, ('location',)) for doc in docs)
        if place is not None and (place.search(combined) or place.search(saved_place)):
            score += 10
            reasons.append(f'Mentions {location}')

    email = _first(docs, 'email', 'contact_email')
    phone = _first(docs, 'phone', 'contact_phone')
    if email:
        score += 8
        reasons.append('Has email')
    if phone:
        score += 7
        reasons.append('Has phone')

    sources: List[str] = []
    for doc in docs:
        for label in lead_sources(doc, engine_labels):
            if label not in sources:
                sources.append(label)
    if len(sources) > 1:
        score += 5 * min(2, len(sources) - 1)
        reasons.append(f'Found by {len(sources)} sources')

    created = _as_datetime(primary.get('created_at'))
    if client:
        posted = post_date(primary, now) or created
        if posted:
            days = _age_days(posted, now)
            if days <= 30:
                score += 25
                reasons.append(f'Posted {_day_word(days)}')
            elif days <= 60:
                score += 5
                reasons.append(f'Posted {days} days ago')
            else:
                score -= 50
                reasons.append(f'Posted {days} days ago; likely closed')
    else:
        seen = max((moment for doc in docs for moment in (_as_datetime(doc.get('last_found_at')),
                                                         _as_datetime(doc.get('created_at'))) if moment),
                   default=None)
        if seen and _age_days(seen, now) <= 90:
            score += 5
            reasons.append(f'Found {_day_word(_age_days(seen, now))}')

    status = str(primary.get('status') or '')
    if status.lower() == _REJECTED:
        score -= 40
        reasons.append('Status is rejected')

    if client:
        name = _first(docs, 'contact_name', 'company_name')
        headline = _first(docs, 'company_name')
        summary = _first(docs, 'post_text', 'notes')
    else:
        name = _first(docs, 'trainer_name', 'name')
        headline = _first(docs, 'headline', 'name', 'trainer_name')
        summary = _first(docs, 'snippet', 'profile_text', 'post_text', 'notes')
    return {
        'lead_id': str(primary.get('lead_id') or ''),
        'kind': 'client_post' if client else 'trainer_profile',
        'name': name,
        'headline': headline,
        'summary': _summary(summary),
        'domain': str(primary.get('domain') or ''),
        'location': _first(docs, 'location'),
        'source_url': _first(docs, 'source_url', 'linkedin_url'),
        'email': email,
        'phone': phone,
        'status': status,
        'created_at': _iso(primary.get('created_at')),
        'score': max(0, min(100, int(score))),
        'match_reasons': reasons,
        'sources': sources,
        '_sort_time': created or datetime.min,
    }


def rank_leads(docs: List[Dict[str, Any]], mode: str, query: str, location: str = '',
               now: Optional[datetime] = None) -> List[Dict[str, Any]]:
    """Merge copies of one lead, drop leads without a skill match, and sort best first."""
    now = now or datetime.utcnow()
    matcher = SkillMatcher(query)
    groups: Dict[str, List[Dict[str, Any]]] = {}
    for doc in docs:
        groups.setdefault(lead_identity(doc, mode), []).append(doc)
    engine_labels = _engine_labels()
    results = []
    for copies in groups.values():
        # The oldest copy is the original: its ID and status are the ones the pages act on.
        copies.sort(key=lambda doc: (_as_datetime(doc.get('created_at')) or datetime.max, str(doc.get('lead_id') or '')))
        result = score_group(copies, mode, matcher, location, now, engine_labels)
        if result:
            results.append(result)
    results.sort(key=lambda row: (-row['score'], -(row['_sort_time'] - datetime.min).total_seconds(), row['lead_id']))
    for row in results:
        row.pop('_sort_time', None)
    return results


@router.get('/find')
async def find_leads(
    q: str = Query('', max_length=200),
    mode: Literal['trainer', 'client'] = 'trainer',
    location: str = Query('', max_length=120),
    limit: int = Query(50, ge=1, le=200),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    """Saved leads for one skill, best first, with the reasons for each score."""
    query = ' '.join((q or '').split())
    if not query:
        raise HTTPException(400, 'Enter a skill or topic (q).')
    place = ' '.join((location or '').split())
    _, phrases, tokens = skill_terms(query)
    table = db['client_leads' if mode == 'client' else 'trainer_profile_leads']
    fields = _text_fields(mode) + _TAG_FIELDS[mode] + _CONTACT_FIELDS + _OTHER_FIELDS
    projection = {name: 1 for name in fields}
    projection['_id'] = 0
    cursor = table.find(prefilter(mode, phrases, tokens), projection).sort([('created_at', -1)]).limit(_CANDIDATE_LIMIT)
    docs = [doc async for doc in cursor]
    ranked = rank_leads(docs, mode, query, place)
    return {'success': True, 'mode': mode, 'query': query, 'location': place, 'total': len(ranked),
            'results': ranked[:limit]}
