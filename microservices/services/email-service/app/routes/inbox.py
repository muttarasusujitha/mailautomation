"""Gmail inbox polling and inbound client requirement processing."""
import asyncio
import base64
import html
import hashlib
import io
import json
import logging
import math
import re
import subprocess
import tempfile
import uuid
from pathlib import Path
from datetime import datetime, timedelta, timezone
from email.utils import parseaddr
from typing import Annotated, Any, Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx
from fastapi import APIRouter, BackgroundTasks, Depends, Query
from motor.motor_asyncio import AsyncIOMotorDatabase
from pydantic import BaseModel
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError

from app.config import get_settings
from app.agents.email_classifier import SAFETY_SCENARIOS, classify_email
from app.agents.po_document import extract_purchase_order_attachments
from app.agents.natural_voice import ANNAPURNA, MURALI, apply_voice, greeting_line, signature_for
from app.agents.reply_templates import build_auto_reply, render_delivery_reply, reply_subject
from app.calendar_client import (
    add_google_calendar_attendees,
    cancel_google_calendar_event,
    create_google_meet_event,
)
from shared.database.service import get_db
from shared.trainer_identity import linkedin_profile_url
from shared.trainer_certifications import extract_certification_requirements
from shared.trainer_availability import sync_trainer_date_reservations
from app.gmail_client import check_gmail_api_replies, check_imap_replies, generate_message_id, send_email_async
from app.routes.templates import (
    GenericSimpleRequest,
    compose_mail5_rejection,
    compose_mail5_selection,
)

router = APIRouter()
logger = logging.getLogger(__name__)
settings = get_settings()


class OfflineCoordinationCompleteRequest(BaseModel):
    booking_complete: bool = False
    actual_expenses: Dict[str, float] = {}
    whatsapp_invite_link: str = ""

CORE_API_URL = settings.CORE_API_URL.rstrip("/")
TRAINER_SERVICE_URL = settings.TRAINER_SERVICE_URL.rstrip("/")
CURRICULUM_SERVICE_URL = settings.CURRICULUM_SERVICE_URL.rstrip("/")
DOCUMENT_SERVICE_URL = "http://document-service:8006"
LOCAL_TZ = timezone(timedelta(hours=5, minutes=30))


def _sample_availability_slots() -> str:
    """Return three fresh weekday examples, clearly marked as format only."""
    times = ("10:00 AM to 11:00 AM IST", "2:00 PM to 3:00 PM IST", "11:00 AM to 12:00 PM IST")
    day = datetime.now(LOCAL_TZ).date()
    slots: List[str] = []
    while len(slots) < 3:
        day += timedelta(days=1)
        if day.weekday() < 5:
            slots.append(f"- {day.strftime('%d %b %Y')}, {times[len(slots)]}")
    return "\n".join(slots)
LOCAL_SERVICE_FALLBACKS = {
    "https://core-api:8001": "http://127.0.0.1:8001",
    "http://core-api:8001": "http://127.0.0.1:8001",
    "https://trainer-service:8004": "http://127.0.0.1:8004",
    "http://trainer-service:8004": "http://127.0.0.1:8004",
    "http://document-service:8006": "http://127.0.0.1:8006",
    "https://intelligence-service:8005": "http://127.0.0.1:8005",
    "http://intelligence-service:8005": "http://127.0.0.1:8005",
    "http://127.0.0.1:8001": "http://127.0.0.1:8001",
    "http://127.0.0.1:8004": "http://127.0.0.1:8004",
    "http://127.0.0.1:8005": "http://127.0.0.1:8005",
    "http://127.0.0.1:8006": "http://127.0.0.1:8006",
}
REPLY_OUTBOUND_MAIL_PRIORITY = {
    "mail1": 10,
    "mail1_reminder": 11,
    "mail1_toc_correction": 12,
    "mail2": 20,
    "mail2_followup": 21,
    "trainer_commercials_to_client": 30,
    "commercial_details_notification": 31,
    "commercial_negotiation": 40,
    "trainer_rate_discussion": 41,
    "mail3": 50,
    "mail3_slot_followup": 51,
    "mail3_too_many_slots": 52,
    "client_slots": 60,
    "client_interview_schedule": 70,
    "mail4": 80,
    "mail5": 90,
    "mail5_ok": 91,
    "mail5_selection": 92,
    "mail5_no": 93,
    "mail5_rejection": 94,
    "mail6": 100,
    "mail6_toc": 101,
    "toc-request": 102,
    "mail7": 110,
    "mail7_confirm": 111,
    "training_confirmation": 112,
}
TRAINER_REPLY_SOURCE_MAIL_TYPES = {
    "mail1",
    "mail1_reminder",
    "mail1_toc_correction",
    "mail2",
    "mail2_followup",
    "trainer_commercials_to_client",
    "commercial_negotiation",
    "trainer_rate_discussion",
    "client_budget_revision_request",
    "mail3",
    "mail3_slot_followup",
    "mail3_too_many_slots",
    "mail4_reschedule_request",
    "mail5",
    "mail5_ok",
    "mail5_selection",
    "mail6_toc",
    "toc-request",
    "mail7",
    "mail7_confirm",
    "training_confirmation",
    "trainer_post_selection_logistics",
    "client_slots",
    "client_interview_schedule",
    "mail4",
}
CLIENT_REPLY_SOURCE_MAIL_TYPES = {
    "client_auto_reply",
    "client_reply",
    "office_auto_reply",
    "trainer_commercials_to_client",
    "commercial_details_notification",
    "client_budget_acknowledgment",
    "client_budget_revision_request",
    "client_slots",
    "client_interview_schedule",
    "client_interview_reschedule_request",
    "client_po_request",
    "client_toc_details_request",
    "client_toc_details_followup",
    "client_post_selection_logistics",
}

FINAL_CLIENT_STATUSES = {"auto_sent", "sent", "reviewed_no_reply", "approved", "rejected", "spam", "ignored", "deleted"}
BLOCKED_CLIENT_STATUSES = {"rejected", "spam", "ignored"}
TRAINING_SIGNALS = (
    "trainer",
    "training",
    "requirement",
    "workshop",
    "profiles",
    "profile",
    "commercials",
    "duration",
    "audience level",
    "mode",
)
KNOWN_TECHNOLOGIES = (
    "DevOps",
    "AWS",
    "Azure",
    "GCP",
    "Kubernetes",
    "Docker",
    "Python",
    "Java",
    "React",
    "Angular",
    "Salesforce",
    "SAP",
    "ServiceNow",
    "Power BI",
    "Tableau",
    "Machine Learning",
    "Generative AI",
    "Gen AI",
    "Kubernetes",
    "Docker",
    "Terraform",
    "Jenkins",
    "Linux",
    "Git",
    "CI/CD",
    "React",
    "Angular",
    "Node.js",
    "JavaScript",
    "TypeScript",
    "Java",
    "Python",
    "SQL",
    "PostgreSQL",
    "MongoDB",
    "Kafka",
    "Spark",
    "Databricks",
    "Airflow",
    "Power BI",
    "Tableau",
    "ServiceNow",
    "Salesforce",
    "SAP",
    "Cybersecurity",
    "SRE",
)
NON_TECH_CANDIDATE_WORDS = {
    "availability",
    "budget",
    "commercials",
    "date",
    "dates",
    "duration",
    "hour",
    "hours",
    "mode",
    "next",
    "participants",
    "profile",
    "profiles",
    "rate",
    "resume",
    "schedule",
    "slot",
    "slots",
    "today",
    "tomorrow",
    "week",
}
AUTOMATED_SENDER_LOCALS = {
    "bounce",
    "do-not-reply",
    "donotreply",
    "mail",
    "mailer-daemon",
    "newsletter",
    "no-reply",
    "noreply",
    "notification",
    "notifications",
    "onlinecourses",
    "postmaster",
    "recommendationnc",
    "security",
    "support",
    "system",
    "updates",
    "updates-noreply",
}
BULK_SENDER_DOMAINS = {
    "alison.com",
    "facebookmail.com",
    "github.com",
    "instagram.com",
    "linkedin.com",
    "naukri.com",
    "nptel.iitm.ac.in",
    "support.whatsapp.com",
    "whatsapp.com",
    "reliancedigital.in",
}
NON_CLIENT_BULK_SIGNALS = (
    "unsubscribe",
    "manage your preferences",
    "view in browser",
    "exclusive deals",
    "newsletter",
    "promotion",
    "promotional",
    "sale",
    "offer",
    "password reset",
    "otp",
    "verification code",
    "reacted to this",
    "commented a post",
    "join our whatsapp channel",
)
DIRECT_REQUEST_PATTERNS = (
    r"\b(?:need|require|required|looking\s+for|seeking|want|hire)\b.{0,90}\b(?:trainer|training|workshop|instructor|profiles?|resource|consultant)\b",
    r"\b(?:trainer|training|workshop|instructor)\b.{0,90}\b(?:need|required|requirement|profiles?|commercials?|available|availability|share|send|provide)\b",
    r"\brequirement\s+(?:for|of)\b.{0,90}\b(?:trainer|training|workshop|instructor|facilitator)\b",
    r"\b(?:please|kindly)\s+(?:share|send|provide)\b.{0,90}\b(?:trainer|profiles?|resume|commercials?|availability)\b",
    r"\b(?:corporate|classroom|online|offline|virtual|onsite|on-site)\s+training\s+(?:requirement|program|session|workshop)\b",
)
PROCEED_NOW_PATTERNS = (
    r"\b(?:please\s+)?proceed(?:\s+(?:now|further|ahead|with))?\b",
    r"\b(?:we|you|clahan)\s+can\s+proceed\b",
    r"\bproceed\b.{0,60}\b(?:available|current|existing|shared|these|same)\s+details?\b",
    r"\b(?:available|current|existing|shared|these|same)\s+details?\b.{0,60}\b(?:proceed|start|begin|continue)\b",
    r"\bproceed\b.{0,60}\b(?:information|info)\s+(?:available|currently\s+available|we\s+have)\b",
    r"\bgo\s+ahead\b",
    r"\bmove\s+ahead\b",
    r"\bmove\s+forward\b",
    r"\bcontinue\b.{0,40}\b(?:search|shortlist|process|trainer|with)\b",
    r"\bonwards?\b",
    r"\bstart\b.{0,40}\b(?:search|shortlist|process|trainer)\b",
    r"\bbegin\b.{0,40}\b(?:search|shortlist|process|trainer)\b",
    r"\b(?:please\s+)?share\b.{0,50}\b(?:profile|profiles|trainer profiles)\b",
    r"\b(?:send|provide)\b.{0,50}\b(?:profile|profiles|trainer profiles)\b",
    r"\b(?:suitable|relevant|available)\s+(?:trainer|trainer profile|trainer profiles|profiles)\b",
)
DETAILS_LATER_PATTERNS = (
    r"\b(?:send|sent|share|provide)\b.{0,50}\blater\b",
    r"\bwill\s+(?:send|share|provide)\b.{0,50}\blater\b",
    r"\bwill\s+(?:send|share|provide)\b.{0,80}\b(?:remaining|missing|more|other)\s+details?\b",
    r"\b(?:remaining|missing|more|other)\s+details?\b.{0,80}\bwill\s+(?:send|share|provide)\b",
    r"\blater\b.{0,50}\b(?:send|share|provide|details?)\b",
    r"\bdetails?\s+(?:later|will\s+follow|to\s+follow|will\s+be\s+provided\s+later)\b",
    r"\bwill\s+share\s+details?\s+later\b",
    r"\b(?:details?|dates?|timings?|duration|budget|commercials?)\s+(?:are|is)\s+(?:not\s+)?(?:final|finalized|finalised|available)\b",
    r"\bremaining\s+details?\b",
    r"\bonce\s+.*\b(?:available|finali[sz]ed)\b",
)
OPEN_REQUIREMENT_EXCLUDED_STATUSES = {"closed", "completed", "cancelled", "canceled", "inactive", "deleted"}


class PollRequest(BaseModel):
    since_days: int = 7
    max_messages: int = 50
    from_emails: Optional[list] = None
    search_query: str = ""


class ProcessPendingRequest(BaseModel):
    limit: int = 100


def _now() -> datetime:
    return datetime.utcnow()


def _today_start_utc() -> datetime:
    local_now = datetime.now(LOCAL_TZ)
    local_start = local_now.replace(hour=0, minute=0, second=0, microsecond=0)
    return local_start.astimezone(timezone.utc).replace(tzinfo=None)


def _parse_datetime(value: Any) -> Optional[datetime]:
    if isinstance(value, datetime):
        parsed = value
    else:
        raw = str(value or "").strip()
        if not raw:
            return None
        try:
            parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            return None
    if parsed.tzinfo:
        parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
    return parsed


def _message_time(email_doc: Dict[str, Any]) -> Optional[datetime]:
    return (
        _parse_datetime(email_doc.get("received_at"))
        or _parse_datetime(email_doc.get("updated_at"))
        or _parse_datetime(email_doc.get("created_at"))
    )


def _inbox_process_after() -> Optional[datetime]:
    """Return the reset boundary for inbound mail, if one is configured."""
    return _parse_datetime(get_settings().INBOX_PROCESS_AFTER)


def _is_today_or_newer(email_doc: Dict[str, Any]) -> bool:
    cutoff = _inbox_process_after()
    if not cutoff:
        return True
    message_time = _message_time(email_doc)
    return bool(message_time and message_time >= cutoff)


def _today_client_email_query() -> Dict[str, Any]:
    # Do not limit pending work to today only.
    return {}


def _clean(value: Any) -> str:
    value = re.sub(r"[*_`]+", "", str(value or ""))
    return re.sub(r"\s+", " ", value).strip(" \t\r\n:-")


def _fix_mojibake(value: Any) -> str:
    text = str(value or "")
    markers = tuple(chr(code) for code in (0x00C3, 0x00C2, 0x00E2, 0x00F0, 0x00EF))
    for _ in range(3):
        if not any(marker in text for marker in markers):
            break
        try:
            repaired = text.encode("cp1252").decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            break
        current_score = sum(text.count(marker) for marker in markers)
        repaired_score = sum(repaired.count(marker) for marker in markers)
        if repaired == text or repaired_score >= current_score:
            break
        text = repaired
    return text

def _plain_text(value: Any) -> str:
    text = _fix_mojibake(value)
    text = re.sub(r"(?is)<(script|style).*?</\1>", " ", text)
    text = re.sub(r"(?s)<[^>]+>", " ", text)
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def _plain_text_lines(value: Any) -> str:
    text = _fix_mojibake(value)
    text = re.sub(r"(?is)<(script|style).*?</\1>", " ", text)
    text = re.sub(r"(?s)<br\s*/?>", "\n", text)
    text = re.sub(r"(?s)</(?:p|div|li|tr|h[1-6])>", "\n", text)
    text = re.sub(r"(?s)<[^>]+>", " ", text)
    text = html.unescape(text).replace("\r\n", "\n").replace("\r", "\n")
    lines = [re.sub(r"\s+", " ", line).strip() for line in text.split("\n")]
    return "\n".join(line for line in lines if line)


def _strip_quoted_email_history(value: Any) -> str:
    text = _plain_text_lines(value)
    if not text:
        return ""

    kept: List[str] = []
    quote_markers = (
        r"^On .{0,160} wrote:$",
        r"^From:\s+",
        r"^Sent:\s+",
        r"^To:\s+",
        r"^Subject:\s+",
        r"^-{2,}\s*Original Message\s*-{2,}$",
        r"^_{5,}$",
    )
    marker_re = re.compile("|".join(f"(?:{marker})" for marker in quote_markers), flags=re.IGNORECASE)
    for line in text.splitlines():
        clean_line = line.strip()
        if not clean_line:
            if kept:
                kept.append("")
            continue
        if clean_line.startswith(">") or marker_re.search(clean_line):
            break
        kept.append(clean_line)

    stripped = "\n".join(kept).strip()
    return stripped or text


def _email_address(value: Any) -> str:
    return _clean(parseaddr(str(value or ""))[1] or value).lower()


def _subject_thread_key(subject: Any) -> str:
    value = _clean(subject).lower()
    while True:
        stripped = re.sub(r"^\s*(?:re|fw|fwd)\s*:\s*", "", value, flags=re.IGNORECASE)
        if stripped == value:
            break
        value = stripped
    value = re.sub(r"\[[a-z]+-[a-z0-9]+\]", " ", value, flags=re.IGNORECASE)
    value = re.sub(r"\b(?:urgent|immediate)\b", " ", value, flags=re.IGNORECASE)
    return re.sub(r"\s+", " ", value).strip()


def _subjects_match_thread(left: Any, right: Any) -> bool:
    left_key = _subject_thread_key(left)
    right_key = _subject_thread_key(right)
    if not left_key or not right_key:
        return False
    if left_key == right_key:
        return True
    shortest, longest = sorted((left_key, right_key), key=len)
    if len(shortest) >= 12 and shortest in longest:
        return True

    stopwords = {"for", "the", "and", "with", "about"}
    left_terms = {term for term in re.findall(r"[a-z0-9]+", left_key) if len(term) > 2 and term not in stopwords}
    right_terms = {term for term in re.findall(r"[a-z0-9]+", right_key) if len(term) > 2 and term not in stopwords}
    if not left_terms or not right_terms:
        return False
    shared = left_terms & right_terms
    return len(shared) >= min(3, len(left_terms), len(right_terms)) and (
        len(shared) / max(1, min(len(left_terms), len(right_terms))) >= 0.75
    )


def _message_id_candidates(*values: Any) -> List[str]:
    candidates: List[str] = []
    for value in values:
        raw = str(value or "").strip()
        if not raw:
            continue
        tokens = re.findall(r"<[^>]+>", raw)
        if not tokens and " " not in raw:
            tokens = [raw]
        for token in tokens:
            token = token.strip()
            if token and token not in candidates:
                candidates.append(token)
    return candidates


def _clean_message_id(value: Any) -> str:
    candidates = _message_id_candidates(value)
    return candidates[0] if candidates else str(value or "").strip()


def _extract_trainer_reply_ref(*values: Any) -> Dict[str, str]:
    text = "\n".join(str(value or "") for value in values if value)
    if not text:
        return {}
    # Prefer explicit "Ref: REQ-... / TR-..." but tolerate missing boundaries
    match = re.search(r"\bRef\s*:\s*(REQ-[A-Z0-9-]+)\s*/\s*(TR-[A-Z0-9-]+)", text, flags=re.IGNORECASE)
    if not match:
        # Fallback: find any REQ-... / TR-... pair in the text
        match = re.search(r"(REQ-[A-Z0-9-]+)\s*/\s*(TR-[A-Z0-9-]+)", text, flags=re.IGNORECASE)
        if not match:
            return {}
    return {
        "requirement_id": match.group(1).upper(),
        "trainer_id": match.group(2).upper(),
    }


def _outbound_reply_stage_priority(log: Dict[str, Any]) -> int:
    return REPLY_OUTBOUND_MAIL_PRIORITY.get(str(log.get("mail_type") or "").strip(), 0)


def _safe_int(value: Any, default: int = 0) -> int:
    try:
        return int(float(str(value).replace(",", "")))
    except (TypeError, ValueError):
        return default


def _safe_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(str(value).replace(",", ""))
    except (TypeError, ValueError):
        return default


def _coerce_bool(value: Any, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() not in {"0", "false", "no", "off", "disabled"}


def _normalise_threshold(value: Any, default: float = 0.7) -> float:
    threshold = _safe_float(value, default)
    if threshold > 1:
        threshold /= 100
    return max(0.0, min(threshold, 1.0))


async def _post_with_local_fallback(
    client: httpx.AsyncClient,
    url: str,
    **kwargs: Any,
) -> httpx.Response:
    try:
        return await client.post(url, **kwargs)
    except httpx.RequestError:
        for docker_base, local_base in LOCAL_SERVICE_FALLBACKS.items():
            if url.startswith(docker_base):
                fallback_url = local_base + url[len(docker_base):]
                return await client.post(fallback_url, **kwargs)
        raise


async def _get_with_local_fallback(
    client: httpx.AsyncClient,
    url: str,
    **kwargs: Any,
) -> httpx.Response:
    try:
        return await client.get(url, **kwargs)
    except httpx.RequestError:
        for docker_base, local_base in LOCAL_SERVICE_FALLBACKS.items():
            if url.startswith(docker_base):
                fallback_url = local_base + url[len(docker_base):]
                return await client.get(fallback_url, **kwargs)
        raise


def _configured_mailbox_addresses(settings_doc: Dict[str, Any]) -> List[str]:
    email_cfg = settings_doc.get("emailCfg") or {}
    candidates = [
        settings.GMAIL_USER,
        settings.FROM_EMAIL,
        email_cfg.get("smtpUser"),
        email_cfg.get("fromEmail"),
        email_cfg.get("imapUser"),
    ]
    addresses: List[str] = []
    for candidate in candidates:
        address = _email_address(candidate)
        if address and address not in addresses:
            addresses.append(address)
    return addresses


def _fill_missing(target: Dict[str, Any], key: str, value: Any) -> None:
    if value in (None, ""):
        return
    if target.get(key) in (None, ""):
        target[key] = value


def _merge_unique_detail_values(*values: Any) -> List[str]:
    """Combine client-requested detail lists without losing prior thread context."""
    merged: List[str] = []
    seen = set()
    for value in values:
        items = value if isinstance(value, (list, tuple, set)) else [value]
        for item in items:
            text = _clean(item)
            key = text.lower()
            if text and key not in seen:
                seen.add(key)
                merged.append(text)
    return merged


def _merge_settings_doc(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    merged = dict(base or {})
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = {**merged[key], **value}
        else:
            merged[key] = value
    return merged


def _normalise_admin_settings_doc(settings_doc: Dict[str, Any]) -> Dict[str, Any]:
    """Support both current nested settings and older top-level helper-script keys."""
    doc = dict(settings_doc or {})

    email_cfg = dict(doc.get("emailCfg") or {})
    for key in (
        "smtpHost",
        "smtpPort",
        "smtpUser",
        "smtpPass",
        "imapHost",
        "imapPort",
        "imapUser",
        "imapPass",
        "fromName",
        "fromEmail",
    ):
        _fill_missing(email_cfg, key, doc.get(key))

    legacy_mail_user = doc.get("gmailUser") or doc.get("GMAIL_USER")
    legacy_mail_pass = doc.get("gmailPass") or doc.get("gmailAppPassword") or doc.get("gmailPassword")
    _fill_missing(email_cfg, "smtpUser", legacy_mail_user)
    _fill_missing(email_cfg, "imapUser", legacy_mail_user)
    _fill_missing(email_cfg, "smtpPass", legacy_mail_pass)
    _fill_missing(email_cfg, "imapPass", legacy_mail_pass)
    if email_cfg:
        doc["emailCfg"] = email_cfg

    client_inbox_cfg = dict(doc.get("clientInboxCfg") or {})
    for legacy_key in (
        "inboxProvider",
        "autoSendEnabled",
        "autoSendThreshold",
        "clientDomainsWhitelist",
        "replySignature",
        "vendorWhatsAppNumber",
    ):
        _fill_missing(client_inbox_cfg, legacy_key, doc.get(legacy_key))
    if client_inbox_cfg:
        doc["clientInboxCfg"] = client_inbox_cfg

    auto_send_cfg = dict(doc.get("autoSendCfg") or {})
    _fill_missing(auto_send_cfg, "enabled", doc.get("autoSendEnabled"))
    _fill_missing(auto_send_cfg, "threshold", doc.get("autoSendThreshold"))
    if auto_send_cfg:
        doc["autoSendCfg"] = auto_send_cfg

    return doc


async def _load_admin_settings(db: AsyncIOMotorDatabase) -> Dict[str, Any]:
    legacy_doc = await db["admin_settings"].find_one({"_id": "default"}, {"_id": 0}) or {}
    current_doc = await db["admin_settings"].find_one({"settings_id": "default"}, {"_id": 0}) or {}
    return _normalise_admin_settings_doc(_merge_settings_doc(legacy_doc, current_doc))


def _parse_retry_after(value: Any) -> Optional[datetime]:
    match = re.search(r"Retry after\s+([0-9T:.\-+Z]+)", str(value or ""), flags=re.IGNORECASE)
    if not match:
        return None
    try:
        parsed = datetime.fromisoformat(match.group(1).replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo:
        parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
    return parsed


def _client_handoff_retry_after(value: Any, now: Optional[datetime] = None) -> datetime:
    """Choose a bounded automatic retry time for a transient client handoff failure."""
    current = now or _now()
    candidates: List[Any] = [value]
    while candidates:
        candidate = candidates.pop(0)
        if isinstance(candidate, datetime):
            if candidate.tzinfo:
                candidate = candidate.astimezone(timezone.utc).replace(tzinfo=None)
            if candidate > current:
                return candidate
            continue
        if isinstance(candidate, dict):
            retry_at = candidate.get("retry_after")
            if retry_at is not None:
                candidates.append(retry_at)
            candidates.extend(candidate.get(key) for key in ("detail", "upstream_detail", "error") if candidate.get(key) is not None)
            continue
        raw = _clean(candidate)
        if not raw:
            continue
        parsed = _parse_retry_after(raw)
        if not parsed:
            try:
                parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
                if parsed.tzinfo:
                    parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
            except ValueError:
                parsed = None
        if parsed and parsed > current:
            return parsed
    return current + timedelta(minutes=5)


def _client_handoff_retry_pending(result: Dict[str, Any]) -> bool:
    """Only delivery/transient failures are retried; invalid trainer data is not."""
    return bool(not result.get("success") and result.get("retry_pending"))


def _auto_send_retry_due(email_doc: Dict[str, Any]) -> bool:
    retry_after = email_doc.get("auto_send_retry_after")
    if isinstance(retry_after, str):
        retry_after = _parse_retry_after(f"Retry after {retry_after}")
    return not retry_after or retry_after <= _now()


def _current_inbound_message_id(email_doc: Dict[str, Any]) -> str:
    return _clean_message_id(email_doc.get("latest_gmail_message_id") or email_doc.get("gmail_message_id") or "")


def _has_replied_to_latest_message(email_doc: Dict[str, Any]) -> bool:
    if not email_doc.get("reply_sent"):
        return False

    current_message_id = _current_inbound_message_id(email_doc)
    if not current_message_id:
        return True

    replied_message_id = _clean_message_id(
        email_doc.get("reply_sent_for_message_id")
        or email_doc.get("replied_to_gmail_message_id")
        or ""
    )
    if replied_message_id:
        return replied_message_id == current_message_id

    original_message_id = _clean_message_id(email_doc.get("gmail_message_id") or "")
    if original_message_id and original_message_id != current_message_id:
        return False
    return True


def _is_reply_thread(subject: str, email_doc: Dict[str, Any]) -> bool:
    if email_doc.get("in_reply_to"):
        return True
    return bool(re.match(r"^\s*(?:re|fw|fwd)\s*:", subject or "", flags=re.IGNORECASE))


def _should_attempt_auto_reply(
    email_doc: Dict[str, Any],
    settings: Dict[str, Any],
    auto_send_eligible: bool,
    reply: Dict[str, str],
    confidence: Optional[float] = None,
) -> bool:
    risk_reason = _auto_send_risk_reason(email_doc)
    if risk_reason:
        logger.info(
            "Auto-reply blocked: risk category %s. email_id=%s",
            risk_reason,
            email_doc.get("email_id"),
        )
        return False
    safety_hold = _classifier_safety_hold(email_doc.get("email_classification"))
    if safety_hold:
        logger.info(
            "Auto-reply blocked: classifier requires human review (%s). email_id=%s",
            safety_hold,
            email_doc.get("email_id"),
        )
        return False
    confidence_score = (
        _safe_float(confidence, 0)
        if confidence is not None
        else _safe_float(email_doc.get("auto_send_confidence", email_doc.get("confidence", 0)), 0)
    )
    if not bool(reply):
        logger.debug("Auto-reply blocked: no generated reply. email_id=%s", email_doc.get("email_id"))
        return False
    if not settings["enabled"]:
        logger.debug("Auto-reply blocked: auto-send disabled. email_id=%s", email_doc.get("email_id"))
        return False
    if not auto_send_eligible:
        logger.debug("Auto-reply blocked: not eligible for auto-send. email_id=%s", email_doc.get("email_id"))
        return False
    if _has_replied_to_latest_message(email_doc):
        logger.debug("Auto-reply blocked: already replied. email_id=%s", email_doc.get("email_id"))
        return False
    status = email_doc.get("status")
    reply_status = email_doc.get("reply_status")
    already_replied_to_latest = _has_replied_to_latest_message(email_doc)
    if status in BLOCKED_CLIENT_STATUSES:
        logger.debug("Auto-reply blocked: blocked status %s. email_id=%s", status, email_doc.get("email_id"))
        return False
    if reply_status in BLOCKED_CLIENT_STATUSES:
        logger.debug("Auto-reply blocked: blocked reply_status %s. email_id=%s", reply_status, email_doc.get("email_id"))
        return False
    if status in FINAL_CLIENT_STATUSES and already_replied_to_latest:
        logger.debug("Auto-reply blocked: final status %s. email_id=%s", email_doc.get("status"), email_doc.get("email_id"))
        return False
    if reply_status in FINAL_CLIENT_STATUSES and already_replied_to_latest:
        logger.debug("Auto-reply blocked: final reply_status %s. email_id=%s", email_doc.get("reply_status"), email_doc.get("email_id"))
        return False
    if confidence_score < settings.get("threshold", 0):
        logger.debug("Auto-reply blocked: confidence below threshold %s. email_id=%s", confidence_score, email_doc.get("email_id"))
        return False
    if not _auto_send_retry_due(email_doc):
        logger.debug("Auto-reply blocked: retry not due. email_id=%s retry_after=%s", email_doc.get("email_id"), email_doc.get("auto_send_retry_after"))
        return False
    return True


def _auto_send_risk_reason(email_doc: Dict[str, Any]) -> str:
    """Return a deterministic reason when an inbound email requires payment approval.

    This gate intentionally runs independently of LLM classification so a model
    can never override the payment-only approval gate.
    """
    runtime_settings = get_settings()
    keywords = [
        keyword.strip().lower()
        for keyword in runtime_settings.AUTO_SEND_RISK_KEYWORDS.split(",")
        if keyword.strip()
    ]
    subject = str(email_doc.get("subject") or "")
    body = str(
        email_doc.get("classification_body")
        or email_doc.get("clean_body")
        or email_doc.get("raw_body")
        or email_doc.get("body")
        or ""
    )
    text = f"{subject}\n{body}".lower()
    for keyword in keywords:
        # Whole words only: "quote" must not match "quoted", nor "contract" "contractor".
        # A plain plural suffix is allowed so "refunds"/"payments" still match.
        if re.search(rf"(?<!\w){re.escape(keyword)}(?:s|es)?(?!\w)", text):
            return f"risky_keyword:{keyword}"
    return ""


def _classifier_safety_hold(classification: Optional[Dict[str, Any]]) -> str:
    """Return why the original classifier result must be held for a human.

    Only safety scenarios and angry sentiment hold a reply. Critical urgency and
    frustrated sentiment fire on everyday words ("ASAP", "issue", "delay").
    """
    classification = classification or {}
    stored_reason = str(classification.get("classifier_safety_hold") or "").strip()
    if stored_reason:
        return stored_reason
    scenario = str(classification.get("scenario") or "").strip().lower()
    if scenario in SAFETY_SCENARIOS:
        return scenario
    if str(classification.get("sentiment") or "").strip().lower() == "angry":
        return "angry"
    return ""


NEUTRAL_ACKNOWLEDGMENT_TEXT = (
    "Thank you for your email. We have received your message and will get back to you shortly."
)
# Automated senders get no reply at all, not even the neutral acknowledgment.
# Fraud/phishing mail gets none either: any reply confirms the mailbox is live.
NO_ACKNOWLEDGMENT_HOLDS = {"ooo", "bounce", "system_notification", "fraud_security"}
NO_ACKNOWLEDGMENT_PERSON_TYPES = {"ooo", "bounce", "system"}
# Plain-words version of the PO validation blockers from po_document.py.
PO_BLOCKER_PLAIN_WORDS = (
    ("PO is marked draft", "The PO is marked as draft or not yet approved"),
    ("PO contains placeholder values", "Some fields contain placeholder values such as TBD"),
    ("PO currency is missing", "Currency missing or not in INR"),
    ("PO amount or tax basis is ambiguous", "It is not clear whether the amount includes GST"),
    ("PO subtotal, GST rate, and grand total do not reconcile", "Totals do not add up"),
    ("PO does not state a GST rate", "GST rate missing"),
    ("PO supplier is missing", "Supplier name missing or not Clahan Technologies"),
    ("Missing required PO field: po number", "PO number missing"),
    ("Missing required PO field: po date", "PO date missing"),
    ("Missing required PO field: total amount", "Total amount missing"),
    ("Missing required PO field: client name", "Client name missing"),
    ("Missing required PO field: vendor name", "Supplier name missing or not Clahan Technologies"),
)


def _attention_reason(payment_reason: str, safety_hold: str) -> str:
    if payment_reason:
        return f"payment_keyword:{payment_reason.split(':', 1)[-1]}"
    if safety_hold:
        return f"requires_human_review:{safety_hold}"
    return ""


def _fixed_reply_first_name(email_doc: Dict[str, Any]) -> str:
    first = (_clean(email_doc.get("from_name")).split() or [""])[0].strip(",")
    return first.title() if first.isalpha() and len(first) > 1 and not _looks_like_company_name(first) else ""


def _neutral_acknowledgment_reply(email_doc: Dict[str, Any]) -> Dict[str, str]:
    """Content-free reply for emails that must not get the generated reply."""
    body = (
        f"{greeting_line(_fixed_reply_first_name(email_doc))}\n\n"
        f"{NEUTRAL_ACKNOWLEDGMENT_TEXT}\n\n"
        f"{_reply_signature()}"
    )
    return {"subject": email_doc.get("subject") or "Your email", "body": body, "template_key": "neutral_acknowledgment"}


def _neutral_acknowledgment_allowed(
    email_doc: Dict[str, Any],
    classification: Dict[str, Any],
    settings: Dict[str, Any],
    reply: Dict[str, Any],
    payment_reason: str,
    safety_hold: str,
) -> bool:
    """True when the reply is held only by a risk keyword or classifier hold and a person sent it."""
    if not (payment_reason or safety_hold) or not reply or not settings.get("enabled"):
        return False
    if safety_hold in NO_ACKNOWLEDGMENT_HOLDS:
        return False
    if str(classification.get("scenario") or "").strip().lower() in NO_ACKNOWLEDGMENT_HOLDS:
        return False
    if str(classification.get("person_type") or "").strip().lower() in NO_ACKNOWLEDGMENT_PERSON_TYPES:
        return False
    if _is_obvious_non_client_email(
        email_doc.get("from_email") or email_doc.get("sender") or "",
        email_doc.get("subject") or "",
        email_doc.get("clean_body") or email_doc.get("raw_body") or email_doc.get("body") or "",
    ):
        return False
    if email_doc.get("status") in BLOCKED_CLIENT_STATUSES or email_doc.get("reply_status") in BLOCKED_CLIENT_STATUSES:
        return False
    return not _has_replied_to_latest_message(email_doc)


async def _send_neutral_acknowledgment(
    db: AsyncIOMotorDatabase,
    send_email_doc: Dict[str, Any],
    attention_reason: str,
    requirement_id: str = "",
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Send the neutral acknowledgment once; return (mail_automation entry, email update)."""
    result = await _send_client_auto_reply(
        db,
        send_email_doc,
        _neutral_acknowledgment_reply(send_email_doc),
        requirement_id,
        fixed_reply_kind="neutral_acknowledgment",
    )
    summary = {
        "sent": bool(result.get("success")),
        "neutral_acknowledgment": True,
        "to": result.get("to"),
        "subject": result.get("subject"),
        "error": result.get("error", ""),
    }
    update: Dict[str, Any] = {
        "needs_attention": True,
        "attention_reason": attention_reason,
        "attention_resolved": False,
        "auto_send_candidate": False,
        "auto_send_eligible": False,
        "auto_send_ready": False,
    }
    if result.get("success"):
        update.update({
            "acknowledgment_sent": True,
            "acknowledgment_sent_at": result.get("sent_at"),
            "acknowledgment_for_message_id": result.get("source_gmail_message_id"),
            "acknowledgment_body": result.get("body"),
            "auto_send_error": "",
        })
    else:
        error = result.get("error") or result.get("reason") or "Send failed"
        update.update({"acknowledgment_sent": False, "auto_send_error": error, "reply_error": error})
    return summary, update


def _po_correction_problems(blockers: List[str]) -> List[str]:
    problems = []
    for blocker in blockers or []:
        text = str(blocker or "")
        for prefix, plain in PO_BLOCKER_PLAIN_WORDS:
            if text.startswith(prefix):
                problems.append(plain)
                break
    return list(dict.fromkeys(problems))


def _po_correction_reply(email_doc: Dict[str, Any], problems: List[str]) -> Dict[str, str]:
    body = (
        f"{greeting_line(_fixed_reply_first_name(email_doc), MURALI)}\n\n"
        "Thank you for the purchase order. We could not process it because of the following:\n"
        + "\n".join(f"- {problem}" for problem in problems)
        + "\n\nPlease share a corrected PO with these details.\n\n"
        + signature_for(MURALI)
    )
    return {"subject": email_doc.get("subject") or "Purchase Order", "body": body, "template_key": "po_correction_request"}


def _has_training_domain(extracted: Dict[str, Any]) -> bool:
    return bool(
        extracted.get("technology_needed")
        or extracted.get("technology")
        or extracted.get("domain")
    )


def _has_training_duration(extracted: Dict[str, Any]) -> bool:
    return bool(
        extracted.get("duration_days")
        or extracted.get("duration_hours")
        or extracted.get("duration_text")
    )


def _has_minimum_details_for_trainer_search(extracted: Dict[str, Any]) -> bool:
    return bool(
        not extracted.get("is_non_client_email")
        and _has_training_domain(extracted)
        and _has_training_duration(extracted)
    )


def _has_details_for_trainer_search(extracted: Dict[str, Any]) -> bool:
    if _has_minimum_details_for_trainer_search(extracted):
        return True
    if not extracted.get("is_training_request"):
        return False
    has_technology = _has_training_domain(extracted)
    if has_technology and extracted.get("direct_request_language") and not extracted.get("is_non_client_email"):
        return True
    if not extracted.get("needs_clarification"):
        return True
    has_timing = bool(extracted.get("timing"))
    return bool(has_technology and has_timing)


def _has_all_required_client_details(extracted: Dict[str, Any]) -> bool:
    if not extracted.get("is_training_request") or extracted.get("is_non_client_email"):
        return False
    if extracted.get("needs_clarification"):
        return False
    has_budget = bool(
        extracted.get("budget_range")
        or extracted.get("budget_total")
        or extracted.get("budget_per_day")
        or extracted.get("commercials")
    )
    return bool(
        _has_training_domain(extracted)
        and _has_training_duration(extracted)
        and (
            extracted.get("training_dates")
            or extracted.get("preferred_dates")
            or extracted.get("timeline_start")
            or extracted.get("timing")
        )
        and (extracted.get("mode") or extracted.get("location"))
        and has_budget
    )


def _has_client_toc_attachment(extracted: Dict[str, Any], email_doc: Dict[str, Any]) -> bool:
    """True when the client mail actually attached a ToC, not merely mentioned one."""
    if extracted.get("attachment_topics"):
        return True
    for attachment in (email_doc or {}).get("attachments") or []:
        if not isinstance(attachment, dict):
            continue
        analysis = attachment.get("analysis") or {}
        if analysis.get("attachment_type") == "toc":
            return True
        filename = str(attachment.get("filename") or "")
        if re.search(r"\b(?:toc|agenda|curriculum|syllabus|course[ _-]?outline)\b", filename, flags=re.IGNORECASE):
            return True
    return False


def _confirmed_intake_ready_for_trainer_mail(
    extracted: Dict[str, Any],
    email_doc: Dict[str, Any],
    client_text: str,
) -> bool:
    """A complete confirmed first mail can start Mail 1 without a later authorization reply."""
    if not extracted or extracted.get("is_non_client_email") or not extracted.get("is_training_request"):
        return False
    if _requirement_flow_from_email(extracted, client_text) != "confirmed":
        return False
    if not _has_training_domain(extracted) or not _has_training_duration(extracted):
        return False
    # Confirmed batches can start sourcing before optional logistics or headcount
    # are finalized. The client can supply those details later in the thread.
    has_commercial = any(
        _flow_has_value(extracted.get(key))
        for key in ("budget_total", "budget_per_day", "budget_range", "client_budget_per_day")
    )
    if not has_commercial:
        return False
    return True


def _should_start_trainer_automation(subject: str, email_doc: Dict[str, Any], extracted: Dict[str, Any]) -> bool:
    if not extracted.get("is_training_request"):
        return False
    if email_doc.get("trainer_automation_status") in {"started", "no_trainers_emailed"}:
        return False
    existing_mail = (email_doc.get("mail_automation") or {}).get("trainer_mail") or {}
    if _safe_int(existing_mail.get("sent"), 0) > 0:
        return False
    return (
        bool(email_doc.get("pending_trainer_automation"))
        or _client_wants_to_proceed_now(subject, email_doc.get("clean_body") or email_doc.get("raw_body") or email_doc.get("body") or "")
        or _has_details_for_trainer_search(extracted)
    )


def _confirmed_requirement_on_first_client_mail(
    subject: str,
    email_doc: Dict[str, Any],
    extracted: Dict[str, Any],
) -> bool:
    """Mail 1 starts on the opening confirmed client mail, without a later authorizing reply."""
    if extracted.get("is_non_client_email") or not _has_training_domain(extracted):
        return False
    if email_doc.get("trainer_automation_status") in {"started", "no_trainers_emailed"}:
        return False
    if _is_reply_thread(subject, email_doc):
        return False
    source = _strip_quoted_email_history(
        email_doc.get("classification_body")
        or email_doc.get("clean_body")
        or email_doc.get("raw_body")
        or email_doc.get("body")
        or extracted.get("client_requirement_text")
        or ""
    )
    return _requirement_flow_from_email(extracted, source) == "confirmed"


def _should_send_trainer_mail1_now(
    *,
    automation_ready: bool,
    confirmed_first_mail: bool,
    is_first_client_mail: bool,
    explicit_trainer_authorization: bool,
    details_ready_on_client_reply: bool,
    is_training_request: bool,
    has_domain: bool,
) -> bool:
    """Confirmed intake sends Mail 1 immediately. Other mail waits for authorization."""
    return bool(
        (automation_ready or confirmed_first_mail)
        and (
            confirmed_first_mail
            or (
                not is_first_client_mail
                and (explicit_trainer_authorization or details_ready_on_client_reply)
            )
        )
        and (is_training_request or confirmed_first_mail)
        and has_domain
    )


def _trainer_automation_update(send_result: Dict[str, Any]) -> Dict[str, Any]:
    sent_count = _safe_int(send_result.get("sent"), 0)
    total_count = _safe_int(send_result.get("total"), 0)
    already_sent_count = sum(
        1 for item in send_result.get("results", [])
        if item.get("status") == "skipped_already_sent"
    )
    retry_after = _parse_retry_after(str(send_result))
    now = _now()

    if send_result.get("handoff") == "shortlist1":
        return {
            "trainer_automation_status": "shortlist1_handoff",
            "trainer_automation_started_at": now,
            "pending_trainer_automation": False,
            "auto_send_retry_after": None,
        }
    if sent_count > 0 or already_sent_count > 0:
        return {
            "trainer_automation_status": "started",
            "trainer_automation_started_at": now,
            "trainer_automation_error": "",
            "pending_trainer_automation": False,
            "auto_send_retry_after": None,
        }
    if total_count > 0:
        return {
            "trainer_automation_status": "failed",
            "trainer_automation_error": str(send_result)[:2000],
            "trainer_automation_failed_at": now,
            "pending_trainer_automation": True,
            "auto_send_retry_after": retry_after,
        }
    return {
        "trainer_automation_status": "no_trainers_emailed",
        "trainer_automation_started_at": now,
        "pending_trainer_automation": False,
    }


def _field_value(text: str, labels: List[str]) -> str:
    label_pattern = "|".join(re.escape(label) for label in sorted(labels, key=len, reverse=True))
    pattern = re.compile(
        rf"(?im)^\s*(?:[-*\u2022]\s*)?(?:\*\*)?\s*(?:{label_pattern})"
        rf"(?![A-Za-z0-9])\s*(?:\*\*)?\s*[:\-=\u2013\u2014]\s*(.+?)\s*$"
    )
    match = pattern.search(text or "")
    return _clean(match.group(1)) if match else ""


def _field_value_loose(text: str, labels: List[str]) -> str:
    direct = _field_value(text, labels)
    if direct:
        return direct
    label_pattern = "|".join(re.escape(label) for label in sorted(labels, key=len, reverse=True))
    start_pattern = re.compile(
        rf"(?im)^\s*(?:[-*\u2022]\s*)?(?:\*\*)?\s*(?:{label_pattern})"
        rf"(?![A-Za-z0-9])\s*(?:\*\*)?\s*:?\s*$"
    )
    lines = str(text or "").splitlines()
    for index, line in enumerate(lines):
        if not start_pattern.match(line):
            continue
        for continuation in lines[index + 1:index + 6]:
            value = _clean(continuation)
            if value:
                return value
    return ""


def _field_block_value(text: str, labels: List[str]) -> str:
    label_pattern = "|".join(re.escape(label) for label in sorted(labels, key=len, reverse=True))
    start_pattern = re.compile(
        rf"(?i)^\s*(?:[-*\u2022]\s*)?(?:\*\*)?\s*(?:{label_pattern})"
        rf"(?![A-Za-z0-9])\s*(?:\*\*)?\s*[:\-]\s*(.*?)\s*$"
    )
    next_label_pattern = re.compile(
        r"(?i)^\s*(?:[-*\u2022]\s*)?(?:\*\*)?\s*[A-Z][A-Za-z /&()]{1,45}"
        r"\s*(?:\*\*)?\s*[:\-]\s*"
    )
    lines = str(text or "").splitlines()
    for index, line in enumerate(lines):
        match = start_pattern.match(line)
        if not match:
            continue
        values = [_clean(match.group(1))]
        for continuation in lines[index + 1:]:
            if not continuation.strip() or next_label_pattern.match(continuation):
                break
            values.append(_clean(continuation))
        return _clean(" ".join(value for value in values if value))
    return ""


def _has_direct_training_request_language(subject: str, body: str) -> bool:
    text = _plain_text(f"{subject}\n{body}").lower()
    return any(re.search(pattern, text, flags=re.IGNORECASE | re.DOTALL) for pattern in DIRECT_REQUEST_PATTERNS)


def _client_wants_to_proceed_now(subject: str, body: str) -> bool:
    text = _plain_text(f"{subject}\n{body}").lower()
    has_proceed_signal = any(
        re.search(pattern, text, flags=re.IGNORECASE | re.DOTALL)
        for pattern in PROCEED_NOW_PATTERNS
    )
    return bool(has_proceed_signal)


def _client_will_send_details_later(subject: str, body: str) -> bool:
    text = _plain_text(f"{subject}\n{body}").lower()
    return any(
        re.search(pattern, text, flags=re.IGNORECASE | re.DOTALL)
        for pattern in DETAILS_LATER_PATTERNS
    )


def _client_provided_requirement_details(subject: str, body: str, extracted: Optional[Dict[str, Any]] = None) -> bool:
    text = _plain_text(f"{subject}\n{body}").lower()
    labelled_detail = any(
        re.search(pattern, text, flags=re.IGNORECASE | re.DOTALL)
        for pattern in (
            r"\btraining\s+duration\b\s*[:\-]",
            r"\b(?:preferred\s+)?(?:dates?|timings?|schedule)\b\s*[:\-]",
            r"\b(?:training\s+)?(?:mode|location|venue)\b\s*[:\-]",
            r"\bparticipant\s+count\b\s*[:\-]",
            r"\b(?:budget|commercials?|commercial\s+range|expected\s+commercial)\b\s*[:\-]",
        )
    )
    natural_detail = any(
        re.search(pattern, text, flags=re.IGNORECASE | re.DOTALL)
        for pattern in (
            r"\b\d+\s*(?:days?|hours?|hrs?)\b",
            r"\b(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:t|tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\s+\d{1,2}(?:st|nd|rd|th)?\s+(?:to|until|through|till|-|–|—)\s+(?:(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:t|tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\s+)?\d{1,2}(?:st|nd|rd|th)?\b",
            r"\b\d+\s*(?:participants?|learners?|trainees?|people|pax)\b",
            r"\b(?:online|offline|onsite|on-site|virtual|hybrid)\b",
            r"\b(?:inr|rs\.?|₹|\$)\s*[0-9][0-9,]*(?:\s*(?:per|/)\s*(?:day|hour|hr|session))?\b",
        )
    )
    if labelled_detail or natural_detail:
        return True
    return bool(extracted and _has_details_for_trainer_search(extracted))


def _is_obvious_non_client_email(sender_email: str, subject: str, body: str) -> bool:
    email = _email_address(sender_email)
    local = email.split("@", 1)[0] if "@" in email else email
    domain = email.split("@", 1)[1] if "@" in email else ""
    automated_sender = (
        local in AUTOMATED_SENDER_LOCALS
        # Providers use names such as googleaistudio-noreply.  Treat any
        # no-reply marker in the local part as automated, not just prefixes.
        or "noreply" in local
        or "no-reply" in local
        or local.startswith(("bounce", "no-reply", "noreply", "donotreply", "do-not-reply"))
        or "mailer-daemon" in local
    )
    bulk_domain = any(domain == item or domain.endswith(f".{item}") for item in BULK_SENDER_DOMAINS)
    if automated_sender or bulk_domain:
        return True

    if _has_direct_training_request_language(subject, body):
        return False
    text = _plain_text(f"{subject}\n{body}").lower()
    bulk_content = any(signal in text for signal in NON_CLIENT_BULK_SIGNALS)
    return bulk_content


def _client_company_from_email(email: str, fallback: str = "") -> str:
    email = _email_address(email)
    domain = (email or "").split("@")[-1].lower()
    if not domain or domain in {"gmail.com", "outlook.com", "hotmail.com", "yahoo.com"}:
        fallback_name = _clean(fallback)
        if fallback_name and "@" not in fallback_name:
            return fallback_name
        local_name = _extract_person_name_from_local_part((email or "").split("@")[0])
        return local_name or "Client"
    return _clean(domain.split(".")[0]).title()


def _looks_like_company_name(name: str) -> bool:
    if not name:
        return False
    cleaned = _clean(name).lower()
    company_keywords = [
        "inc", "ltd", "llp", "corp", "company", "solutions", "services", "technologies",
        "group", "net", "org", "com", "co", "tech",
    ]
    known_brand_names = {"spotify", "google", "microsoft", "amazon", "facebook", "meta", "apple", "ibm", "oracle", "accenture"}
    if cleaned in known_brand_names:
        return True
    if any(keyword in cleaned for keyword in company_keywords):
        return True
    if re.match(r"^[a-z0-9_.+-]+$", cleaned) and cleaned.endswith(("inc", "ltd", "llp", "corp", "co", "tech")):
        return True
    if cleaned in {"info", "contact", "support", "sales", "admin", "hello", "team", "recruiter"}:
        return True
    return False


def _extract_person_name_from_local_part(local_part: str) -> str:
    cleaned = _clean(local_part)
    if not cleaned or _looks_like_company_name(cleaned):
        return ""
    compact = re.sub(r"[^a-z]", "", cleaned.lower())
    if compact.startswith("murali") and "mohan" in compact:
        return "Murali Mohan"
    tokens = [token for token in re.split(r"[._+-]", cleaned) if token]
    if not tokens:
        return ""
    if any(not token.isalpha() for token in tokens):
        return ""
    if len(tokens) == 1:
        return tokens[0].title() if len(tokens[0]) > 1 else ""
    if 1 < len(tokens) <= 3:
        return " ".join(token.title() for token in tokens)
    return ""


def _infer_technology(subject: str, body: str) -> str:
    text = f"{subject}\n{body}"
    explicit = _field_value_loose(text, ["Training name", "Training Name", "Technology", "Tech", "Domain", "Course", "Topic"])
    topic = _field_value_loose(text, ["Topic"])
    if topic and explicit and topic.lower().startswith(explicit.lower()) and len(topic) > len(explicit):
        explicit = topic
    # Topic fields often contain a composite course name (for example,
    # "DevOps & CI/CD"). Preserve that explicit label instead of reducing it
    # to the first recognized technology later in candidate normalization.
    if topic and re.search(r"[&/]", topic) and any(
        re.match(rf"\s*{re.escape(known)}\b", topic, flags=re.IGNORECASE)
        for known in KNOWN_TECHNOLOGIES
    ):
        return _clean(topic).strip(" .;,:-")
    candidates = []

    subject_match = re.search(
        r"\btraining\s+requirements?\s*[-:]\s*([^\n\r]{3,100})",
        subject,
        flags=re.IGNORECASE,
    )
    if subject_match:
        candidates.append(subject_match.group(1))
    candidates.append(explicit)

    phrase_patterns = [
        r"requirement\s+for\s+(?:an?\s+|the\s+)?([A-Za-z0-9][A-Za-z0-9 .+#/&-]{1,70}?)\s+(?:trainer|training|course|workshop)\b",
        r"(?:need|require|looking\s+for)\s+(?:an?\s+)?([A-Za-z0-9][A-Za-z0-9 .+#/&-]{1,70}?)\s+(?:trainer|training|course|workshop)\b",
        r"(?:trainer|training|course|workshop)\s+(?:for|on|in)\s+([A-Za-z0-9][A-Za-z0-9 .+#/&-]{1,70})\b",
        r"(?:need|require|looking\s+for)\s+(?:an?\s+)?(?:trainer|training|course|workshop)\s+(?:for|on|in)\s+([A-Za-z0-9][A-Za-z0-9 .+#/&-]{1,70})\b",
    ]
    for pattern in phrase_patterns:
        match = re.search(pattern, text, flags=re.IGNORECASE)
        if match:
            candidates.append(match.group(1))

    for tech in KNOWN_TECHNOLOGIES:
        if re.search(rf"\b{re.escape(tech)}\b", text, flags=re.IGNORECASE):
            candidates.append(tech)

    known_technology_names = {item.lower() for item in KNOWN_TECHNOLOGIES}
    for candidate in candidates:
        candidate = re.split(r"[.;,\n\r]|\bplease\b", _clean(candidate), maxsplit=1, flags=re.IGNORECASE)[0]
        candidate = re.sub(
            r"\b(?:trainer|training|course|workshop|profiles?|requirement)\b.*$",
            "",
            candidate,
            flags=re.IGNORECASE,
        )
        candidate_words = {word.lower() for word in re.findall(r"[A-Za-z]+", candidate)}
        if candidate.lower() not in known_technology_names and not re.search(r"\b(?:advanced|beginner|intermediate|expert|foundation|fundamentals|professional|associate|certified|level)\b", candidate, flags=re.IGNORECASE):
            for known in KNOWN_TECHNOLOGIES:
                match = re.search(rf"(?<![A-Za-z0-9+#]){re.escape(known)}(?![A-Za-z0-9+#])", candidate, flags=re.IGNORECASE)
                if match:
                    candidate = match.group(0)
                    candidate_words = {word.lower() for word in re.findall(r"[A-Za-z]+", candidate)}
                    break
        if candidate_words <= {"below", "mentioned", "training", "requirement", "details", "detail"}:
            continue
        if candidate_words & NON_TECH_CANDIDATE_WORDS:
            continue
        if 1 < len(candidate) <= 60:
            return candidate
    return ""


def _extract_required_scope_skills(subject: str, body: str, technology: str, topics: str = "") -> List[str]:
    """Extract named technologies from client scope while retaining the primary domain."""
    source = "\n".join(part for part in (subject, body, topics) if part)
    found: List[Tuple[int, str]] = []
    for skill in KNOWN_TECHNOLOGIES:
        pattern = rf"(?<![A-Za-z0-9+#]){re.escape(skill)}(?![A-Za-z0-9+#])"
        for match in re.finditer(pattern, source, flags=re.IGNORECASE):
            found.append((match.start(), skill))
    found.sort(key=lambda item: item[0])
    result = [technology] if technology else []
    seen = {item.lower() for item in result}
    for _, skill in found:
        if skill.lower() not in seen:
            seen.add(skill.lower())
            result.append(skill)
    return result


def _extract_duration(text: str) -> Dict[str, Any]:
    raw = _field_value(text, ["Duration", "Training Duration"])
    source = raw or text
    # Clients commonly write "20 Training Days" rather than simply
    # "20 Days".  Treat the descriptive word as part of the duration label,
    # not as a reason to discard an otherwise explicit duration.
    match = re.search(
        r"(\d+(?:\.\d+)?)\s*(?:(?:training|working)\s+)?(days?|weeks?|months?|hours?|hrs?)",
        source,
        flags=re.IGNORECASE,
    )
    if not match:
        return {"duration_text": raw}

    amount = _safe_float(match.group(1))
    unit = match.group(2).lower()
    result: Dict[str, Any] = {"duration_text": raw or match.group(0)}
    if unit.startswith("hour") or unit.startswith("hr"):
        result["duration_hours"] = amount
        result["duration_days"] = max(1, round(amount / 7, 2))
    elif unit.startswith("week"):
        result["duration_days"] = int(amount * 5)
    elif unit.startswith("month"):
        result["duration_days"] = int(amount * 20)
    else:
        result["duration_days"] = int(amount) if amount.is_integer() else amount
    return result


def _normalise_date_text(value: str) -> str:
    return _clean(re.sub(r"\b(\d{1,2})(?:st|nd|rd|th)\b", r"\1", value or "", flags=re.IGNORECASE))


MONTHS = {
    "jan": 1, "january": 1,
    "feb": 2, "february": 2,
    "mar": 3, "march": 3,
    "apr": 4, "april": 4,
    "may": 5,
    "jun": 6, "june": 6,
    "jul": 7, "july": 7,
    "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10,
    "nov": 11, "november": 11,
    "dec": 12, "december": 12,
}


def _date_piece(value: str, default_month: int = 0, default_year: int = 0) -> Optional[datetime]:
    clean = _normalise_date_text(value)
    match = re.search(
        r"\b(\d{1,2})\s+([A-Za-z]+)?(?:\s+(\d{4}))?\b",
        clean,
        flags=re.IGNORECASE,
    )
    if not match:
        month_first = re.search(
            r"\b([A-Za-z]+)\s+(\d{1,2})(?:\s*,?\s*(\d{4}))?\b",
            clean,
            flags=re.IGNORECASE,
        )
        if month_first:
            day = _safe_int(month_first.group(2), 0)
            month = MONTHS.get((month_first.group(1) or "").lower(), 0)
            year = _safe_int(month_first.group(3), 0) or default_year
            if day and month and year:
                try:
                    return datetime(year, month, day)
                except ValueError:
                    return None
    if not match:
        return None
    day = _safe_int(match.group(1), 0)
    month = MONTHS.get((match.group(2) or "").lower(), 0) or default_month
    year = _safe_int(match.group(3), 0) or default_year
    if not day or not month or not year:
        return None
    try:
        return datetime(year, month, day)
    except ValueError:
        return None


def _working_days_between(start: datetime, end: datetime) -> int:
    if end < start:
        start, end = end, start
    days = 0
    current = start
    while current.date() <= end.date():
        if current.weekday() < 5:
            days += 1
        current += timedelta(days=1)
    return max(days, 1)


def _training_working_days_from_dates(dates_text: Any) -> int:
    text = _normalise_date_text(str(dates_text or ""))
    if not text:
        return 0
    parts = re.split(r"\s+(?:to|until|through|till)\s+|\s+[\u2013\u2014-]\s+", text, maxsplit=1, flags=re.IGNORECASE)
    if len(parts) != 2:
        single = _date_piece(text, default_year=datetime.utcnow().year)
        return 1 if single else 0
    end = _date_piece(parts[1], default_year=datetime.utcnow().year)
    if not end:
        return 0
    start = _date_piece(parts[0], default_month=end.month, default_year=end.year)
    if not start:
        return 0
    return _working_days_between(start, end)


def _extract_preferred_dates(text: str) -> Dict[str, Any]:
    raw = _field_value(text, [
        "Preferred Training Dates",
        "Preferred dates or timings",
        "Preferred Dates or Timings",
        "Preferred Dates",
        "Dates/Timings",
        "Dates and Timings",
        "Training Dates",
        "Training Date",
        "Training Start Date",
        "Start Date",
        "Dates",
        "Date",
    ])
    if not raw:
        month_names = "|".join(re.escape(name) for name in MONTHS)
        range_match = re.search(
            rf"\b(?:{month_names})\s+\d{{1,2}}(?:st|nd|rd|th)?\s+"
            rf"(?:to|until|through|till|-|\u2013|\u2014)\s+"
            rf"(?:(?:{month_names})\s+)?\d{{1,2}}(?:st|nd|rd|th)?(?:\s*,?\s*\d{{4}})?\b",
            text or "",
            flags=re.IGNORECASE,
        )
        if range_match:
            raw = range_match.group(0)
    if not raw:
        month_names = "|".join(re.escape(name) for name in MONTHS)
        range_match = re.search(
            rf"\b\d{{1,2}}(?:st|nd|rd|th)?\s+(?:{month_names})(?:\s*,?\s*\d{{4}})?\s+"
            rf"(?:to|until|through|till|-|\u2013|\u2014)\s+"
            rf"\d{{1,2}}(?:st|nd|rd|th)?\s+(?:{month_names})(?:\s*,?\s*\d{{4}})?\b",
            text or "",
            flags=re.IGNORECASE,
        )
        if range_match:
            raw = range_match.group(0)
    if not raw:
        return {}

    preferred_dates = _normalise_date_text(raw)
    result: Dict[str, Any] = {
        "preferred_dates": preferred_dates,
        "training_dates": preferred_dates,
    }
    parts = re.split(r"\s+(?:to|until|through|till)\s+|\s+[\u2013\u2014-]\s+", preferred_dates, maxsplit=1, flags=re.IGNORECASE)
    if len(parts) == 2:
        result["timeline_start"] = _normalise_date_text(parts[0])
        result["timeline_end"] = _normalise_date_text(parts[1])
    return result


def _extract_budget(text: str) -> Dict[str, Any]:
    # Gmail bodies can occasionally arrive with a UTF-8 rupee sign decoded as
    # the literal mojibake sequence "â‚¹".  Accept both representations.
    rupee = rf"(?:{re.escape(chr(0x20B9))}|â‚¹)"
    raw = _field_value(text, [
        "Budget",
        "Budget Range",
        "Commercial Range",
        "Commercials",
        "Commercial",
        "Rate",
        "Cost",
        "Price",
    ])
    source = raw or text
    # Handle labels such as “Commercial Budget” even when the currency symbol
    # was mangled during mail decoding.
    direct_total = re.search(
        r"\b(?:commercial\s+)?budget\b[^\n\r]{0,80}?([\d][\d,]*(?:\.\d+)?)",
        source,
        flags=re.IGNORECASE,
    )
    if direct_total:
        amount = _safe_float(direct_total.group(1))
        if amount > 0:
            return {"budget_currency": "INR", "budget_range": _clean(direct_total.group(0)), "budget_total": amount}
    per_day_amount = re.search(
        rf"(?:INR|Rs\.?|{rupee})\s*([\d,]+(?:\.\d+)?)(?:\s*/-)?\s*(?:per\s*day|/day|daily)",
        source,
        flags=re.IGNORECASE,
    )
    if per_day_amount:
        amount = _safe_float(per_day_amount.group(1))
        if amount > 0:
            return {
                "budget_currency": "INR",
                "budget_range": _clean(per_day_amount.group(0)),
                "budget_per_day": amount,
            }
    marker_match = re.search(r"(?:budget|commercials?|commercial\s+budget|rate|cost|price)[^\n\r]{0,160}", source, flags=re.IGNORECASE)
    if not raw and not marker_match:
        return {}
    search_text = marker_match.group(0) if marker_match else source
    amounts = [
        _safe_float(match.group(1))
        for match in re.finditer(rf"(?:INR|Rs\.?|{rupee}|USD|\$)?\s*([\d,]+(?:\.\d+)?)", search_text, flags=re.IGNORECASE)
    ]
    amounts = [amount for amount in amounts if amount > 0]
    if not amounts:
        return {}

    currency = "USD" if "$" in search_text or "USD" in search_text.upper() else "INR"
    per_day = bool(re.search(r"per\s*day|/day|daily", search_text, flags=re.IGNORECASE))
    low = min(amounts)
    high = max(amounts)
    result = {
        "budget_currency": currency,
        "budget_range": _clean(raw or search_text),
    }
    if len(amounts) > 1:
        result["budget_min"] = low
        result["budget_max"] = high
    result["budget_per_day" if per_day else "budget_total"] = high
    return result


def _is_unconfirmed_value(value: Any) -> bool:
    text = _clean(value).lower()
    return bool(re.search(r"\b(?:to be confirmed|to be discussed|tbc|tbd)\b", text))


def _requirement_is_proposal(requirement: Dict[str, Any]) -> bool:
    target = _clean(requirement.get("pipeline_target") or requirement.get("pipeline_page")).lower().strip("/")
    if target == "shortlist":
        return True
    if target == "shortlist1":
        return False
    flow = _clean(
        requirement.get("batch_flow") or requirement.get("batch_type") or requirement.get("requirement_type")
    ).lower()
    return "proposal" in flow


def _explicit_open_logistics(extracted: Dict[str, Any]) -> List[str]:
    """Fields the client explicitly left open. Urgency does not close them."""
    fields = []
    if _is_unconfirmed_value(extracted.get("mode")):
        fields.append("Training mode")
    if _is_unconfirmed_value(extracted.get("duration_text")) or _is_unconfirmed_value(extracted.get("duration")):
        fields.append("Training duration")
    if _is_unconfirmed_value(extracted.get("location") or extracted.get("preferred_location")):
        fields.append("Location or dates")
    return fields


def _is_commercial_only_reply(text: Any) -> bool:
    """A bare or commercial 'yes' supplies neither a profile nor dated slots."""
    reply = _strip_quoted_email_history(text)
    lower = _clean(reply).lower()
    if not lower:
        return False
    if _dated_interview_slot_count(reply) > 0 or _linkedin_profile_url(reply):
        return False
    if re.search(
        r"\b(?:available|availability|cv|resume|profile attached|attached profile|certification|certified|experience|linkedin)\b",
        lower,
    ):
        return False
    if re.fullmatch(r"(?:yes|yeah|yep|ok|okay|sure|confirmed|fine|i confirm)[.!]?", lower):
        return True
    return bool(
        re.search(r"\b(?:yes|ok|okay|sure|confirm(?:ed)?|accept(?:ed)?|agree(?:d)?|fine|works)\b", lower)
        and re.search(r"\b(?:commercials?|rate|charges?|offer(?:ed)?|pricing)\b", lower)
        and len(lower) <= 240
    )


def _has_requirement_value(value: Any) -> bool:
    """Return whether an extracted field contains a usable, non-placeholder value."""
    if value is None or value is False:
        return False
    if isinstance(value, (list, tuple, set)):
        return any(_has_requirement_value(item) for item in value)
    text = _clean(value).strip().lower()
    if not text or text in {
        "n/a", "na", "none", "null", "unknown", "tbd", "to be decided",
        "to be confirmed", "not confirmed", "not specified", "unspecified",
        "pending", "-", "—",
    }:
        return False
    try:
        return float(text.replace(",", "")) > 0
    except ValueError:
        return True


def _missing_training_details(details: Dict[str, Any]) -> List[str]:
    missing = []
    duration_known = bool(
        details.get("duration_days") or details.get("duration_hours") or _clean(details.get("duration_text"))
    ) and not _is_unconfirmed_value(details.get("duration_text"))
    if not duration_known:
        missing.append("Training duration")
    if not any(_has_requirement_value(details.get(key)) for key in (
        "timing", "preferred_dates", "training_dates", "timeline_start",
    )):
        missing.append("Preferred dates or timings")
    if not details.get("mode") or _is_unconfirmed_value(details.get("mode")):
        missing.append("Training mode/location")
    audience_known = bool(_clean(details.get("audience_level"))) and not _is_unconfirmed_value(details.get("audience_level"))
    if details.get("participant_count") is None and not audience_known:
        missing.append("Participant count")
    schedule_known = bool(
        _clean(details.get("mode"))
        and not _is_unconfirmed_value(details.get("mode"))
        and (details.get("duration_days") or details.get("duration_hours"))
        and (
            (_clean(details.get("location")) and not _is_unconfirmed_value(details.get("location")))
            or (_clean(details.get("timing")) and not _is_unconfirmed_value(details.get("timing")))
        )
    )
    if not (details.get("budget_total") or details.get("budget_per_day")) and not schedule_known:
        missing.append("Budget or expected commercial range, if available")
    return missing


def _client_thread_coordination_intent(text: Any) -> str:
    latest = _strip_quoted_email_history(text)
    lower = latest.lower()
    if not lower:
        return ""

    # A new requirement can request a ToC among several trainer documents.
    # That is not a revision request unless the client explicitly refers to an
    # earlier/shared ToC.
    is_new_requirement = bool(re.search(
        r"\b(?:proposed|new|upcoming|corporate)\b.{0,80}\b(?:training\s+)?requirement\b",
        lower,
        flags=re.IGNORECASE,
    ))

    if re.search(r"\b(?:additional|new|more|alternate|another)\b.{0,80}\b(?:slots?|availability|dates?)\b", lower, flags=re.IGNORECASE):
        if re.search(r"\b(?:tech(?:nical)?\s+call|discussion|interview|evaluation|client\s+call)\b", lower, flags=re.IGNORECASE):
            return "request_additional_trainer_slots"
    if re.search(r"\b(?:share|send|provide)\b.{0,80}\b(?:slots?|availability)\b", lower, flags=re.IGNORECASE):
        if re.search(r"\b(?:tomorrow|monday|tuesday|wednesday|thursday|friday|next\s+week|this\s+week|tech(?:nical)?\s+call)\b", lower, flags=re.IGNORECASE):
            return "request_additional_trainer_slots"
    if re.search(r"\b(?:preferred|confirm|confirmed|selected|schedule|scheduled)\b.{0,80}\b(?:slot|time|date|discussion|interview|tech(?:nical)?\s+call)\b", lower, flags=re.IGNORECASE):
        return "client_selected_slot"
    if re.search(r"\b(?:lab\s+cost|lab\s+charges?|separate\s+lab|lab\s+setup)\b", lower, flags=re.IGNORECASE):
        return "lab_cost_clarification"
    if not is_new_requirement and re.search(r"\b(?:revised|updated|add(?:ed)?|review)\b.{0,100}\b(?:toc|table\s+of\s+content|course\s+content|topics?|scope)\b", lower, flags=re.IGNORECASE):
        return "toc_revision_requested"
    if re.search(r"\bpfa\b.{0,80}\b(?:profile|toc|content|lab|details)\b", lower, flags=re.IGNORECASE):
        return "trainer_submission_forwarded"
    if re.search(r"\b(?:any\s+updates?|update\s+regarding|check\s+and\s+confirm)\b", lower, flags=re.IGNORECASE):
        return "client_followup"
    return ""


def _is_technology_catalogue_inquiry(subject: str, body: str) -> bool:
    text = _plain_text(f"{subject}\n{body}").lower()
    return bool(re.search(
        r"\b(?:list|catalog(?:ue)?)\s+(?:of\s+)?(?:available\s+|current(?:ly)?\s+)?(?:training\s+)?(?:technolog(?:y|ies)|courses?|programs?)\b"
        r"|\b(?:what|which)\s+(?:technolog(?:y|ies)|courses?|trainings?|programs?)\s+(?:do\s+you|are\s+(?:you|currently))\s+(?:teach|offer|conduct|provid)",
        text,
    ))


def _is_lab_cost_inquiry(subject: str, body: str) -> bool:
    text = _plain_text(f"{subject}\n{body}").lower()
    return bool(re.search(
        r"\blab(?:oratory)?\s*(?:cost|price|charges?|quote|quotation|commercials?)\b"
        r"|\b(?:cost|price|charges?|quote|quotation|commercials?)\b.{0,50}\blab(?:oratory)?\b",
        text,
    ))


def _is_lab_cost_only_inquiry(subject: str, body: str) -> bool:
    """Keep standalone lab-cost work out of trainer batch pipelines.

    A domain, ToC or a few listed topics are inputs to costing, not evidence
    that the client wants trainer sourcing.  Only an explicit trainer/profile
    request is allowed to enter a confirmed/proposal trainer workflow.
    """
    if not _is_lab_cost_inquiry(subject, body):
        return False
    text = _plain_text(f"{subject}\n{body}").lower()
    trainer_request = re.search(
        r"\b(?:need|require|share|source|find|shortlist)\b.{0,70}"
        r"\b(?:trainer|trainer profile|cv|resume|linkedin|interview slots?)\b"
        r"|\btrainer\b.{0,70}\b(?:profile|cv|resume|availability|shortlist)\b",
        text,
        flags=re.IGNORECASE,
    )
    proposal_batch_request = re.search(
        r"\b(?:propose|proposed|proposal)\b.{0,120}\b(?:training|batch|program(?:me)?|workshop)\b"
        r"|\bproposed\s+batch\s+details\b",
        text,
        flags=re.IGNORECASE,
    )
    return not bool(trainer_request or proposal_batch_request)


def _is_toc_only_inquiry(subject: str, body: str) -> bool:
    """Identify a request for course content without trainer sourcing."""
    text = _plain_text(f"{subject}\n{body}").lower()
    asks_toc = bool(re.search(
        r"\b(?:toc|table\s+of\s+contents?|course\s+agenda|curriculum|syllabus|day[-\s]?wise\s+(?:toc|content|agenda))\b",
        text,
        flags=re.IGNORECASE,
    ))
    if not asks_toc:
        return False
    trainer_request = re.search(
        r"\b(?:need|require|share|source|find|shortlist)\b.{0,70}"
        r"\b(?:trainer|trainer profile|cv|resume|linkedin|interview slots?)\b"
        r"|\btrainer\b.{0,70}\b(?:profile|cv|resume|availability|shortlist)\b",
        text,
        flags=re.IGNORECASE,
    )
    explicit_commercials = re.search(
        r"\b(?:share|send|provide)\b.{0,100}\b(?:commercials?|pricing|quotation|quote)\b"
        r"|\b(?:commercials?|pricing|quotation|quote)\b.{0,80}\b(?:trainer|training|batch)\b",
        text,
        flags=re.IGNORECASE,
    )
    return not bool(trainer_request or explicit_commercials)


def _looks_like_general_client_question(subject: str, body: str) -> bool:
    text = _plain_text(f"{subject}\n{body}").lower()
    question_language = bool(
        "?" in text
        or re.search(r"\b(?:could|can|would|will|do|does|is|are|what|which|when|where|how|please)\b", text)
    )
    business_topic = bool(re.search(
        r"\b(?:training|trainer|course|technology|institute|workshop|toc|curriculum|lab|cost|price|commercial|"
        r"invoice|purchase order|\bpo\b|schedule|date|timing|availability|certificate|material|profile|resume|"
        r"payment|service|proposal|assessment|recording|online|offline|corporate)\b",
        text,
    ))
    return question_language and business_topic


def _is_linked_trainer_thread(email_doc: Dict[str, Any]) -> bool:
    """Return True only for an inbound reply linked to a trainer workflow."""
    # Workflow identifiers contain underscores; `_clean` intentionally strips
    # underscores from prose and therefore must not be used here.
    source_mail_type = str(email_doc.get("source_outbound_mail_type") or "").strip().lower()
    return bool(
        email_doc.get("requirement_id")
        and email_doc.get("trainer_id")
        and source_mail_type in TRAINER_REPLY_SOURCE_MAIL_TYPES
    )


def _latest_authored_email_text(value: Any) -> str:
    """Return only the new message, without falling back to quoted history.

    This is deliberately stricter than ``_strip_quoted_email_history``.  The
    latter preserves its input when a message contains only quoted material,
    which is useful for display/extraction fallbacks but unsafe for intent
    classification: an old request must never be attributed to the trainer's
    newest reply.
    """
    text = _plain_text_lines(value)
    if not text:
        return ""
    quote_marker = re.compile(
        r"^On .{0,160} wrote:$|^From:\s+|^Sent:\s+|^To:\s+|^Subject:\s+|"
        r"^-{2,}\s*Original Message\s*-{2,}$|^_{5,}$",
        flags=re.IGNORECASE,
    )
    kept: List[str] = []
    for line in text.splitlines():
        clean_line = line.strip()
        if clean_line.startswith(">") or quote_marker.search(clean_line):
            break
        kept.append(clean_line)
    return "\n".join(kept).strip()


def _is_linked_trainer_question(email_doc: Dict[str, Any], subject: str, body: str) -> bool:
    """Detect a real question before a trainer reply can advance the pipeline."""
    if not _is_linked_trainer_thread(email_doc):
        return False
    authored = _latest_authored_email_text(body)
    latest = _plain_text(authored).strip().lower()
    if not latest:
        return False
    # Mail 1 requests three interview/discussion options.  A trainer who
    # supplies exactly those options is responding to that request, not
    # asking a clarification question.  This guard is intentionally before
    # question detection because a quoted original message can contain words
    # such as "please confirm" (or a stray question mark) in some mail
    # clients.
    if _slot_reply_intent(authored) in {"valid_slots", "unclear_slots", "too_many_slots"}:
        return False
    # Do not mistake normal acceptance/details statements such as "I can take
    # the training" for questions merely because they contain the word "can".
    explicit_question = bool(
        "?" in latest
        or re.search(
            r"^(?:hi\b[^\n]*\n+\s*)?(?:could|can|would|will|do|does|is|are|what|which|when|where|how|why)\b",
            latest,
            flags=re.IGNORECASE,
        )
        or re.search(
            r"\b(?:i have (?:a )?(?:question|doubt)|please (?:clarify|confirm|advise)|"
            r"need clarification|could you (?:clarify|confirm|share)|can you (?:clarify|confirm|share))\b",
            latest,
            flags=re.IGNORECASE,
        )
    )
    return explicit_question and _looks_like_general_client_question(subject, latest)


async def _global_ai_wording_enabled(db: AsyncIOMotorDatabase) -> bool:
    """The one UI switch is the only authority for AI email wording."""
    setting = await db["automation_settings"].find_one({"key": "generation_mode"}, {"_id": 0}) or {}
    return _clean(setting.get("value")).lower() == "ai"


def _approved_question_reply(sender_name: str = "") -> Dict[str, str]:
    name = _clean(sender_name)
    greeting = f"Hi {name}," if name and "@" not in name else "Hi,"
    return {
        "subject": "Re: Your Enquiry",
        "body": apply_voice(
            f"{greeting}\n\n"
            "Thanks for your question. We are checking the relevant training details and will share a confirmed response shortly. "
            "If you need an immediate update on a specific item, please tell us the requirement or topic.\n\n"
            "Thanks,\nClahan Technologies",
            ANNAPURNA,
        ),
    }


async def _generate_general_client_question_reply(
    db: AsyncIOMotorDatabase,
    email_doc: Dict[str, Any],
    classification: Dict[str, Any],
    extracted: Dict[str, Any],
    subject: str,
    body: str,
) -> Optional[Dict[str, str]]:
    """Use the LLM only after deterministic workflow routes have had priority."""
    if not await _global_ai_wording_enabled(db):
        return None
    try:
        from app.routes.inbox_actions import _ai_draft_reply, _load_reply_workflow_context

        context = await _load_reply_workflow_context(db, email_doc, classification, extracted, body)
        context["verified_conversation_history"] = await _verified_question_history(db, email_doc)
        catalogue = await _technology_catalogue_reply(db, subject)
        context["company_identity"] = {
            "name": "Clahan Technologies",
            "role": "corporate training coordination and delivery services",
        }
        context["current_training_catalogue_reference"] = catalogue.get("body", "")[:5000]
        safe_reference = {
            "body": (
                "Dear Client,\n\nThank you for your question. We will answer using the information currently "
                "available in our records. If a requested commercial, availability, policy, or delivery commitment "
                "is not verified, we will clearly state that it requires confirmation.\n\nBest Regards,\n"
                "Recruitment Team\nClahan Technologies"
            )
        }
        generated = await _ai_draft_reply(
            subject=subject,
            body=body,
            hint=(
                "Answer the client's actual question directly as Clahan Technologies. Do not redirect a general "
                "question into the trainer-shortlisting workflow. Use only facts in the authoritative context. "
                "If the answer is not present, say that the Clahan team will verify that specific point and respond; "
                "do not invent it. Follow the concise Clahan/Hostinger sent-mail style: brief acknowledgement, "
                "direct answer or next step, and simple professional close."
            ),
            workflow_context=context,
            reference_reply=safe_reference,
            require_openai=True,
        )
        if not _clean(generated):
            return None
        return {
            "subject": reply_subject(subject, "Your Enquiry"),
            "body": generated.strip(),
            "reply_analysis": context.get("reply_analysis") or {},
        }
    except Exception:
        logger.exception("General client-question generation failed for %s", email_doc.get("email_id"))
        return None


async def _generate_verified_question_reply(
    db: AsyncIOMotorDatabase,
    *,
    email_doc: Dict[str, Any],
    classification: Dict[str, Any],
    extracted: Dict[str, Any],
    subject: str,
    body: str,
    reference_reply: Dict[str, str],
    recipient_kind: str,
) -> Optional[Dict[str, str]]:
    """Answer a trainer/client question from its thread and verified workflow state."""
    if not await _global_ai_wording_enabled(db):
        return None
    try:
        from app.routes.inbox_actions import _ai_draft_reply, _load_reply_workflow_context

        context = await _load_reply_workflow_context(db, email_doc, classification, extracted, body)
        context["verified_conversation_history"] = await _verified_question_history(db, email_doc)
        context["question_recipient_kind"] = recipient_kind
        generated = await _ai_draft_reply(
            subject=subject,
            body=body,
            hint=(
                "Answer the sender's actual question directly and briefly. Check the current requirement first, then "
                "the bounded conversation history. A client inbound message or an already-sent Clahan response in "
                "that same requirement/thread can confirm a fact; a trainer question cannot. Use only verified facts. "
                "If the answer is not confirmed, say exactly that it is being checked; "
                "do not invent commercial, date, slot, trainer, attachment, policy, or delivery commitments."
            ),
            workflow_context=context,
            reference_reply=reference_reply,
            require_openai=True,
        )
        if _clean(generated):
            return {"subject": reply_subject(subject, "Your Enquiry"), "body": generated.strip(),
                    "reply_analysis": context.get("reply_analysis") or {}}
    except Exception:
        logger.exception("Verified AI question reply failed for %s", email_doc.get("email_id"))
    return None


def _history_datetime(value: Any) -> datetime:
    if isinstance(value, datetime):
        moment = value
    else:
        raw = _clean(value)
        if not raw:
            return datetime.min
        try:
            moment = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except (TypeError, ValueError):
            return datetime.min
    if moment.tzinfo:
        return moment.astimezone(timezone.utc).replace(tzinfo=None)
    return moment


async def _verified_question_history(
    db: AsyncIOMotorDatabase, email_doc: Dict[str, Any], limit: int = 12
) -> List[Dict[str, Any]]:
    """Load recent client, trainer, and Clahan messages as one labeled timeline."""
    requirement_id = _clean(email_doc.get("requirement_id"))
    thread_id = _clean(email_doc.get("gmail_thread_id") or email_doc.get("thread_id"))
    current_email_id = _clean(email_doc.get("email_id"))
    current_sender = _email_address(email_doc.get("from_email") or email_doc.get("sender"))
    current_classification = email_doc.get("email_classification") or {}
    if not isinstance(current_classification, dict):
        current_classification = {}
    current_type = _clean(current_classification.get("person_type")).lower()
    current_role = "trainer" if "trainer" in current_type else "client" if "client" in current_type else "external sender"
    identity_clauses: List[Dict[str, Any]] = []
    if requirement_id:
        identity_clauses.append({"requirement_id": requirement_id})
    if thread_id:
        identity_clauses.append({"gmail_thread_id": thread_id})
        identity_clauses.append({"thread_id": thread_id})
    if not identity_clauses:
        return []

    filters: List[Dict[str, Any]] = [{"$or": identity_clauses}]
    if current_email_id:
        filters.extend((
            {"email_id": {"$ne": current_email_id}},
            {"source_email_id": {"$ne": current_email_id}},
        ))
    query: Dict[str, Any] = {"$and": filters}
    history: List[Dict[str, Any]] = []

    def append_message(message: Dict[str, Any], *, default_direction: str) -> None:
        body = _strip_quoted_email_history(
            message.get("clean_body") or message.get("body") or message.get("body_snippet") or ""
        )
        if not body:
            return
        direction = _clean(message.get("direction")).lower() or default_direction
        sender = _email_address(message.get("from_email"))
        recipient = _email_address(message.get("to_email") or message.get("recipient"))
        mail_type = _clean(message.get("mail_type"))
        if direction == "outbound":
            client_recipient = _email_address(message.get("client_email"))
            if client_recipient and recipient == client_recipient:
                role = "Clahan to client"
            elif "client" in mail_type.lower():
                role = "Clahan to client"
            elif "trainer" in mail_type.lower() or _clean(message.get("trainer_id")):
                role = "Clahan to trainer"
            else:
                role = "Clahan"
            source = "sent_clahan_email"
        else:
            classification = message.get("email_classification") or {}
            if not isinstance(classification, dict):
                classification = {}
            person_type = _clean(classification.get("person_type")).lower()
            role = "trainer" if "trainer" in person_type else (
                "client" if "client" in person_type else "external sender"
            )
            if current_sender and sender == current_sender:
                role = current_role
            source = "inbound_email"
        if direction == "outbound" and _clean(message.get("status")).lower() in {"failed", "send_failed"}:
            return
        timestamp_value = message.get("created_at") or message.get("sent_at") or message.get("received_at")
        moment = _history_datetime(timestamp_value)
        history.append({
            "source": source,
            "direction": direction or ("inbound" if source == "inbound_email" else "outbound"),
            "role": role,
            "from": sender,
            "to": recipient,
            "subject": _clean(message.get("subject"))[:300],
            "mail_type": mail_type,
            "timestamp": moment.isoformat() if moment != datetime.min else "",
            "text": body[:1200],
            "_sort_at": moment,
        })

    try:
        cursor = db["email_logs"].find(
            query,
            {"_id": 0, "email_id": 1, "source_email_id": 1, "direction": 1, "body": 1,
             "subject": 1, "mail_type": 1, "status": 1, "from_email": 1, "to_email": 1,
             "recipient": 1, "client_email": 1, "trainer_id": 1, "body_snippet": 1,
             "created_at": 1, "sent_at": 1},
        ).sort("created_at", -1).limit(limit)
        async for message in cursor:
            append_message(message, default_direction="outbound")
    except Exception:
        logger.exception("Unable to load email-log history for question %s", current_email_id)

    # Fetch inbound records independently of sent logs, then merge and sort.
    # A shared limit previously let outgoing Clahan messages crowd client and
    # trainer replies out of the context completely.
    try:
        cursor = db["client_emails"].find(
            query,
            {"_id": 0, "email_id": 1, "body": 1, "clean_body": 1, "subject": 1,
             "from_email": 1, "email_classification": 1, "received_at": 1, "created_at": 1},
        ).sort("received_at", -1).limit(limit)
        async for message in cursor:
            append_message(message, default_direction="inbound")
    except Exception:
        logger.exception("Unable to load inbox history for question %s", current_email_id)

    deduplicated: Dict[tuple, Dict[str, Any]] = {}
    for item in history:
        key = (item["timestamp"], item["direction"], item["from"], item["to"], item["subject"], item["text"])
        deduplicated.setdefault(key, item)
    timeline = sorted(deduplicated.values(), key=lambda item: item["_sort_at"])
    recent = timeline[-max(0, limit):] if limit > 0 else []
    for item in recent:
        item.pop("_sort_at", None)
    return recent


_PERSONALIZED_REQUIREMENT_TEMPLATES = {
    "proposal_batch_ack",
    "client_full_details_received",
    "client_missing_details",
    "client_proceed_ack",
}


def _engine_reply_analysis(
    plan_summary: Dict[str, Any],
    outcome: str,
    problems: Optional[List[str]] = None,
    llm_analysis: Optional[Dict[str, Any]] = None,
    provider: str = "personalization_engine",
) -> Dict[str, Any]:
    """Decision record for an engine reply. The engine's checks replace human review."""
    llm_analysis = dict(llm_analysis or {})
    return {
        "sender_intent": f"{plan_summary.get('batch_type', 'proposal')} batch requirement",
        "observed_tone": str(llm_analysis.get("observed_tone") or "Professional"),
        "communication_stage": "first client requirement reply",
        "verified_facts": list(llm_analysis.get("verified_facts") or [])[:5],
        "unresolved_questions": list(plan_summary.get("missing") or []) + list(plan_summary.get("conflicts") or []),
        "reply_strategy": (
            "Trainer first, then the requested items in the client's order, then only the missing "
            "details and conflicts found by the pre-check."
        ),
        "commitments_to_avoid": ["No dates, attachments, trainer rates, margins, or internal details."],
        "needs_human_review": False,
        "human_review_reason": "",
        "llm_review_note": str(llm_analysis.get("human_review_reason") or ""),
        "post_check_outcome": outcome,
        "post_check_problems": list(problems or []),
        "reply_plan": plan_summary,
        "confidence": 0.9,
        "provider": provider,
        "source": "personalization_engine",
    }


async def _personalized_requirement_reply(
    db: AsyncIOMotorDatabase,
    email_doc: Dict[str, Any],
    classification: Dict[str, Any],
    extracted: Dict[str, Any],
    subject: str,
    body: str,
    verified_reply: Dict[str, str],
    reply_plan: Dict[str, Any],
) -> Dict[str, str]:
    """Write a first requirement reply with at most one LLM call.

    Template mode: the rule-based plan drives the reply, no LLM call.
    AI mode: one LLM call reads the email into structured JSON. Python checks
    every value against the email, applies it to the plan, and writes the
    reply from templates. If the call fails or the result fails the checks,
    the rule-based reply is sent instead; nothing waits for review.
    """
    from app.agents.reply_precheck import check_reply, plan_summary, render_plan_reply

    rule_body = render_plan_reply(reply_plan)
    rule_summary = plan_summary(reply_plan)

    def build(body_text: str, summary: Dict[str, Any], outcome: str, source: str,
              problems: Optional[List[str]] = None, understanding: Optional[Dict[str, Any]] = None,
              provider: str = "personalization_engine") -> Dict[str, Any]:
        analysis = _engine_reply_analysis(summary, outcome, problems, None, provider)
        if understanding is not None:
            analysis["requirement_understanding"] = understanding
        return {
            **verified_reply,
            "body": body_text,
            "template_reference_body": verified_reply.get("body", ""),
            "generation_source": source,
            "reply_plan": summary,
            "reply_analysis": analysis,
        }

    try:
        setting = await db["automation_settings"].find_one({"key": "generation_mode"}, {"_id": 0}) or {}
        ai_mode = _clean(setting.get("value")).lower() == "ai"
    except Exception:
        ai_mode = False
    if not ai_mode:
        return build(rule_body, rule_summary, "template_mode", "personalization_engine")

    from app.agents.requirement_understanding import apply_understanding
    from app.routes.inbox_actions import _understand_requirement

    understanding, provider, failure = await _understand_requirement(subject, body)
    if not understanding:
        return build(rule_body, rule_summary, failure or "understanding_unavailable", "personalization_engine")
    if not understanding.get("is_training_requirement", True):
        # The model reads this as a pitch, newsletter, or no-ask reply: keep the workflow template.
        logger.info("Understanding for %s says this is not a training requirement", email_doc.get("email_id"))
        if _clean(reply_plan.get("batch_type")).lower() == "confirmed":
            # The deterministic intake check has already identified this as a
            # confirmed training batch. Do not let a contradictory AI label
            # replace its detailed client reply with the shorter acknowledgement.
            return build(
                rule_body,
                rule_summary,
                "understanding_conflicted_with_confirmed_batch",
                "personalization_engine",
                [],
                understanding,
                provider,
            )
        from app.routes.inbox_actions import _workflow_reply_analysis

        analysis = _workflow_reply_analysis(classification, extracted, email_doc)
        analysis.update({"requirement_understanding": understanding,
                         "post_check_outcome": "not_a_training_requirement"})
        return {**verified_reply, "generation_source": "template", "reply_analysis": analysis}

    understood_plan = apply_understanding(reply_plan, understanding)
    understood_body = render_plan_reply(understood_plan)
    understood_summary = plan_summary(understood_plan)
    problems = check_reply(understood_body, understood_plan)
    if problems:
        logger.info("Understood reply for %s failed the post-check (%s); sending the rule-based reply",
                    email_doc.get("email_id"), ", ".join(problems))
        return build(rule_body, rule_summary, "understanding_failed_check", "personalization_engine",
                     problems, understanding, provider)
    return build(understood_body, understood_summary, "understood_by_llm", f"personalization_engine+{provider}",
                 [], understanding, provider)


async def _humanize_verified_client_reply(
    db: AsyncIOMotorDatabase,
    email_doc: Dict[str, Any],
    classification: Dict[str, Any],
    extracted: Dict[str, Any],
    subject: str,
    body: str,
    verified_reply: Dict[str, str],
    reply_plan: Optional[Dict[str, Any]] = None,
) -> Dict[str, str]:
    """Let the configured provider phrase verified facts naturally."""
    if reply_plan:
        return await _personalized_requirement_reply(
            db, email_doc, classification, extracted, subject, body, verified_reply, reply_plan,
        )
    try:
        setting = await db["automation_settings"].find_one({"key": "generation_mode"}, {"_id": 0}) or {}
        if _clean(setting.get("value")).lower() != "ai":
            return {**verified_reply, "generation_source": "template"}
    except Exception:
        return {**verified_reply, "generation_source": "template"}

    context: Dict[str, Any] = {}
    try:
        from app.routes.inbox_actions import _ai_draft_reply, _load_reply_workflow_context

        context = await _load_reply_workflow_context(db, email_doc, classification, extracted, body)
        context["verified_conversation_history"] = await _verified_question_history(db, email_doc)
        generated = await _ai_draft_reply(
            subject=subject,
            body=body,
            hint=(
                "Rewrite the verified reference as one natural email from one person. "
                "The reference already chose the situation: ToC, lab cost, both together, invoice, or purchase order. "
                "Keep every file, amount, date, and restriction from that reference in this single body. "
                "Annapurna U signs ToC, lab cost, and coordination. Murali Mohan M signs invoice, payment, and purchase order. "
                "When the reference includes both a ToC and a lab cost, keep both in this email. "
                "When the request is only a ToC, only a lab cost, or both, do not mention trainer shortlisting, the trainer pipeline, or a trainer requirement. "
                "Personalize the explanation to explicit company, industry, business context, and requested scope in workflow context. "
                "Explain briefly how the requested ToC or lab work supports the client's stated domain or goal. "
                "If only the domain is known, tailor to that domain and do not pretend to know company-specific systems, projects, or problems. "
                "Do not write a second email, a generic acknowledgement, or the other person's signature. "
                "Do not add facts or promises."
            ),
            workflow_context=context,
            reference_reply=verified_reply,
            require_openai=True,
        )
        if _clean(generated):
            return {**verified_reply, "body": generated.strip(),
                    "generation_source": (context.get("reply_analysis") or {}).get("provider", "openai"),
                    "reply_analysis": context.get("reply_analysis") or {}}
    except Exception:
        logger.exception("Client reply humanization failed for %s", email_doc.get("email_id"))
    return {**verified_reply, "llm_generation_failed": True, "generation_source": "verified_reference_only",
            "reply_analysis": context.get("reply_analysis") or {}}


async def _technology_catalogue_reply(db: AsyncIOMotorDatabase, subject: str) -> Dict[str, str]:
    # Public-facing programme families follow Clahan's published positioning.
    # Individual trainer keywords are deliberately not dumped into client mail.
    programmes = [
        "DevOps and DevSecOps with AWS, Microsoft Azure, and Google Cloud",
        "Cloud Engineering and Multi-Cloud Operations",
        "Kubernetes, OpenShift, Docker, and Cloud-Native Engineering",
        "Site Reliability Engineering (SRE), Observability, and Monitoring",
        "GitOps, CI/CD, Infrastructure as Code, and Automation",
        "Cloud Security, SecOps, and Compliance",
        "FinOps and Cloud Cost Optimization",
        "MLOps, Artificial Intelligence, Generative AI, and AI Agents",
        "Data Science, Data Engineering, and Analytics",
        "Python, Java, Go, and Full-Stack Development",
        "Red Hat Linux, VMware, and Enterprise Infrastructure",
    ]
    technology_lines = "\n".join(f"- {programme}" for programme in programmes)
    return {
        "subject": f"Re: {subject}" if subject else "Available Training Technologies",
        "body": (
            "Hi Sujitha,\n\n"
            "Thanks for your enquiry. Our primary corporate training capabilities include:\n\n"
            f"{technology_lines}\n\n"
            "We can also arrange customized corporate training based on your required technology, audience level, "
            "duration, delivery mode, and preferred dates. Please share the technology you are interested in, and "
            "we will provide the relevant course outline, trainer profile, availability, and commercials.\n\n"
            f"{signature_for(ANNAPURNA)}"
        ),
    }


def _client_coordination_reply(intent: str, extracted: Dict[str, Any], subject: str) -> Dict[str, str]:
    technology = _clean(extracted.get("technology") or extracted.get("technology_needed") or "the training")
    subject_prefix = f"Re: {subject}" if subject else "Training requirement update"
    messages = {
        "request_additional_trainer_slots": (
            "We will check the trainer's availability for the requested technical-call slots and share the additional options shortly."
        ),
        "client_selected_slot": (
            "We will coordinate the confirmed meeting and share the interview link with all participants."
        ),
        "lab_cost_clarification": (
            "We will confirm the lab charges and the training commercials shortly."
        ),
        "toc_revision_requested": (
            "We will arrange the revised day-wise TOC and share it for your review."
        ),
        "trainer_submission_forwarded": (
            "We will review the trainer profile, TOC, and lab information and coordinate the next steps."
        ),
        "client_followup": (
            "We are coordinating the requested details and will share an update shortly."
        ),
    }
    message = messages.get(intent)
    if not message:
        return {}
    opening = f"Thank you for your message regarding {technology}." if technology and technology != "the training" else "Thank you for your message."
    return {
        "subject": subject_prefix,
        "body": apply_voice(
            f"Dear Team,\n\n{opening}\n\n{message}\n\nRegards,\nClahan Technologies",
            ANNAPURNA,
        ),
    }


def _requirement_line_items(body: Any) -> List[Dict[str, str]]:
    """Extract client requirements from bullets, ordinary sentences, and paragraphs."""
    items: List[Dict[str, str]] = []
    seen: set[str] = set()
    # `_plain_text` deliberately flattens whitespace for intent detection.
    # Requirement extraction must instead retain line breaks, otherwise a
    # multi-bullet request is accidentally treated as one long sentence.
    source = _plain_text_lines(body) or _plain_text(body)
    for raw_line in str(source).replace("\r\n", "\n").replace("\r", "\n").splitlines():
        is_bullet = bool(re.match(r"^\s*(?:[-*\u2022]|\d+[.)])\s*", raw_line))
        line = re.sub(r"^\s*(?:[-*\u2022]|\d+[.)])\s*", "", raw_line).strip()
        line = re.sub(r"\s+", " ", line)
        lower = line.lower()
        if not line:
            continue
        category = ""
        automation = ""
        if re.search(r"\b(?:once|after)\b.{0,120}\b(?:receive|received|finali[sz]e|allocation|setup)\b", lower):
            category, automation = "workflow_condition", "record_completion_condition"
        elif re.search(r"\b(?:toc|table of contents?|course agenda)\b", lower):
            category, automation = "toc", "generate_toc"
        elif re.search(r"\blab(?:oratory)?\b.{0,80}\b(?:requirements?|required tools?|tools?)\b", lower):
            category, automation = "lab_requirements", "generate_lab_cost_estimate"
        elif re.search(r"\b(?:local|cloud)\s+lab(?:oratory)?\b|\blab(?:oratory)?\s+preference\b", lower):
            category, automation = "lab_delivery_preference", "generate_lab_cost_estimate"
        elif re.search(r"\b(?:trainer\s+)?(?:cv|resume|profile)\b", lower):
            category, automation = "trainer_profile", "attach_client_aligned_profile"
        elif re.search(r"\b(?:commercials?|budget|quote|quotation|price|charges?)\b", lower):
            category, automation = "commercials", "prepare_client_commercials"
        elif re.search(r"\b(?:confirm|confirmed|confirmation)\b.{0,100}\b(?:program|training|batch|requirement)\b", lower):
            category, automation = "batch_confirmation", "record_confirmed_batch"
        elif re.search(r"\b(?:dates?|schedule|timings?|duration|days?)\b", lower):
            category, automation = "training_schedule", "record_training_schedule"
        elif re.search(r"\b(?:participants?|learners?|trainees?|pax|batch\s+size)\b", lower):
            category, automation = "participants", "record_participant_count"
        elif re.search(r"\b(?:certificate|certification)\b", lower):
            category, automation = "certification", "record_certification_requirement"
        elif re.search(r"\b(?:program|training|course)\b.{0,100}\b(?:cover|include|topics?|scope|capstone|project)\b", lower):
            category, automation = "training_scope", "build_toc_and_lab_scope"
        elif re.search(r"\b(?:confirm|confirmed|confirmation)\b.{0,100}\b(?:program|training|batch|requirement)\b", lower):
            category, automation = "batch_confirmation", "record_confirmed_batch"
        elif re.search(r"\b(?:tax|gst|inclusive|exclusive)\b", lower):
            category, automation = "taxes", "record_commercial_tax_terms"

        # A meaningful ordinary sentence and every bullet are retained. This
        # avoids treating greetings/signatures as requirements while ensuring
        # a client can write requirements in any normal email structure.
        if not category:
            meaningful_sentence = bool(re.search(
                r"\b(?:need|require|request|share|send|provide|confirm|approve|"
                r"training|course|program|batch|lab|toc|table of contents|trainer|"
                r"cv|profile|commercial|budget|date|duration|participant|tool|cloud|local)\b",
                lower,
                flags=re.IGNORECASE,
            ))
            if not is_bullet and not meaningful_sentence:
                continue
            category, automation = "other_requirement", "preserve_for_workflow"
        # Keep repeated requirements when their wording differs (for example,
        # a bullet that requests a ToC and a later sentence that makes the ToC
        # a condition for finalising the batch). Only an exact duplicate line
        # from rich-email rendering is collapsed.
        dedupe_key = f"{category}:{lower}"
        if dedupe_key not in seen:
            items.append({"category": category, "source_line": line, "automation": automation})
            seen.add(dedupe_key)
    return items


def _extract_requirement_from_email(subject: str, body: str, sender_email: str = "", sender_name: str = "") -> Dict[str, Any]:
    sender_email = _email_address(sender_email)
    body_text = _plain_text(body)
    latest_body_text = _strip_quoted_email_history(body_text)
    field_body = _plain_text_lines(body) or body_text
    requirement_source_text = _plain_text_lines(body) or body_text
    text = f"Subject: {subject}\n{field_body}"
    lower = f"Subject: {subject}\n{body_text}".lower()
    # Keep the original email layout for the client requirement checklist.
    # `body_text` is intentionally flattened for language detection, but it
    # must not be used here because it would merge multiple bullet points.
    requirement_items = _requirement_line_items(body)
    requirement_categories = {item["category"] for item in requirement_items}
    # Initial proposal requests often list a TOC among the requested trainer
    # documents. Only a reply thread can be a request to revise that TOC.
    is_reply_thread = bool(re.match(r"^\s*(?:re|fw|fwd)\s*:", subject or "", flags=re.IGNORECASE))
    latest_coordination_intent = _client_thread_coordination_intent(body_text) if is_reply_thread else ""
    direct_request = _has_direct_training_request_language(subject, latest_body_text or body_text)
    latest_message = latest_body_text or body_text
    explicit_requirement_brief = bool(
        re.search(
            r"\b(?:we\s+have|there\s+is|there\s+was)\s+(?:a\s+)?(?:new\s+)?requirement\s+for\b",
            latest_message,
            flags=re.IGNORECASE,
        )
        and len(re.findall(
            r"\b(?:start\s+date|duration|location|participants?|level|mode|budget|total\s+commercial)\b\s*:",
            latest_message,
            flags=re.IGNORECASE,
        )) >= 2
    )
    if explicit_requirement_brief:
        # A detailed new brief in an existing conversation is still a client
        # request even when its closing sentence also asks for coordination.
        latest_coordination_intent = ""
    elif latest_coordination_intent:
        direct_request = False
    non_client_email = _is_obvious_non_client_email(sender_email, subject, body_text)
    technology = _infer_technology(subject, field_body)
    if not technology:
        technology = _field_value_loose(text, ["Training name", "Training Name", "Training"])
    mode = _field_value_loose(
        text,
        [
            "Mode",
            "Training Mode",
            "Mode of Training",
            "Delivery Mode",
            "Training Mode/Location",
            "Mode/Location",
        ],
    )
    location = _field_value_loose(
        text,
        ["Location", "Venue", "Training Location", "Preferred Location"],
    )
    if not mode:
        # "To be confirmed (Online/Offline)" is an open choice, not a selected mode.
        if re.search(r"\bto be confirmed\b", lower) and re.search(r"online\s*/\s*offline", lower):
            mode = "To be confirmed (Online/Offline)"
        elif re.search(r"\bonline\b|\bvirtual\b", lower) and not re.search(r"online\s*/\s*offline", lower):
            mode = "Online"
        elif "offline" in lower or "onsite" in lower or "on-site" in lower:
            mode = "Offline"
        elif "hybrid" in lower:
            mode = "Hybrid"

    audience_level = _field_value_loose(text, ["Participant Level", "Audience Level", "Learner Level", "Training Level", "Level", "Audience", "Batch size", "Batch Size"])
    timing = _field_value_loose(text, ["Training Timings", "Training Time", "Daily Training Timings", "Preferred Timings", "Timings", "Timing", "Time", "Schedule"])
    hands_on_lab = _field_value_loose(text, ["Hands-on Lab", "Hands on Lab", "Daily Lab", "Lab Duration", "Lab Hours"])
    # For a confirmed training requirement, requesting lab requirements,
    # tools, setup, access, or a local/cloud choice means Clahan must prepare
    # the lab-cost estimate. Clients often do not use the literal words
    # "lab cost" in this kind of request.
    lab_delivery_requested = "lab_requirements" in requirement_categories or "lab_delivery_preference" in requirement_categories or bool(re.search(
        r"\blab(?:oratory)?\s+(?:requirements?|required\s+tools?|setup|access|support|availability|preference|environment)\b"
        r"|\b(?:local|cloud)\s+lab(?:oratory)?\b"
        r"|\blab(?:oratory)?\b.{0,80}\b(?:required\s+tools?|local|cloud|access)\b",
        lower,
        flags=re.IGNORECASE | re.DOTALL,
    ))
    explicit_lab_cost_requested = bool(re.search(
        r"\blab(?:oratory)?\b.{0,50}\b(?:cost|price|charges?|quote|quotation|commercials?|estimate)\b"
        r"|\b(?:cost|price|charges?|quote|quotation|commercials?|estimate)\b.{0,50}\blab(?:oratory)?\b",
        lower,
        flags=re.IGNORECASE | re.DOTALL,
    ))
    # Only an explicit lab-cost request attaches the workbook. A mention of
    # lab tools, setup, access, or a local/cloud lab must not force it.
    lab_cost_requested = explicit_lab_cost_requested
    lab_hours_per_day = None
    total_lab_duration_hours = None
    lab_daily_match = re.search(
        r"\b(?:lab(?:oratory)?\s+(?:duration|access|preference|requirements?)\s*:?\s*)?"
        r"(\d+(?:\.\d+)?)\s*hours?\s*(?:per\s*day|/\s*day|daily)\b",
        text,
        flags=re.IGNORECASE,
    )
    if lab_daily_match and (lab_cost_requested or lab_delivery_requested):
        lab_hours_per_day = _safe_float(lab_daily_match.group(1))
    lab_total_match = re.search(r"\btotal\s+lab\s+duration\s*:\s*(\d+(?:\.\d+)?)\s*hours?", text, flags=re.IGNORECASE)
    if lab_total_match:
        total_lab_duration_hours = _safe_float(lab_total_match.group(1))
    travel_policy = _client_labeled_logistics_value(text, "travel")
    accommodation_policy = _client_labeled_logistics_value(text, "accommodation")
    food_policy = _client_labeled_logistics_value(text, "food")
    cloud_platforms = []
    if re.search(r"\baws\b|\bamazon\s+web\s+services\b", lower):
        cloud_platforms.append("AWS")
    if re.search(r"\bazure\b|\bmicrosoft\s+azure\b", lower):
        cloud_platforms.append("Azure")
    if re.search(r"\b(?:gcp|google\s+cloud)\b", lower):
        cloud_platforms.append("GCP")
    cloud_provider = " & ".join(cloud_platforms)
    duration = _extract_duration(text)
    budget = _extract_budget(text)
    dates = _extract_preferred_dates(text)
    if not (duration.get("duration_days") or duration.get("duration_hours") or duration.get("duration_text")):
        inferred_days = _training_working_days_from_dates(dates.get("training_dates") or dates.get("preferred_dates"))
        if inferred_days:
            duration = {
                "duration_days": inferred_days,
                "duration_text": f"{inferred_days} working days",
                "duration_inferred_from_dates": True,
            }
    client_company = _field_value_loose(text, [
        "Client Company", "Company Name", "Company", "Organization Name", "Organisation Name", "Organization", "Organisation",
    ]) or _client_company_from_email(sender_email, sender_name)
    client_domain = _field_value_loose(text, ["Client Domain", "Client Industry", "Industry", "Business Domain"])
    client_business_context = _field_block_value(text, [
        "Company Context", "Client Business Context", "Business Context", "Company Profile", "Business Profile",
    ])
    client_goals = _field_block_value(text, ["Client Goals", "Business Goals", "Desired Outcomes", "Training Outcomes", "Objectives"])
    business_challenges = _field_block_value(text, ["Business Challenges", "Client Challenges", "Current Challenges", "Pain Points"])
    topics = _field_block_value(text, ["Topics to be Covered", "Topics", "Tools", "Scope", "Scope of the delivery", "Table of Content", "TOC"])
    requested_skills = _extract_required_scope_skills(subject, field_body, technology, topics)
    certification_requirements = extract_certification_requirements(
        f"{subject}\n{latest_body_text or body_text}"
    )

    participants = None
    participant_text = _field_value(text, [
        "Participants", "Participant Count", "Number of Participants", "Learners", "Trainees",
        "No. of Pax", "No of Pax", "Pax", "Batch size", "Batch Size",
    ])
    participant_match = re.search(
        r"\b(?:participants?|learners?|trainees?|people|pax)\s*"
        r"(?:increased|updated|changed|revised|added|now|:|to|are|is|will be)?\s*"
        r"(?:to\s*)?(\d+)\b"
        r"|\b(\d+)\s*(?:new|additional|total|confirmed)?\s*"
        r"(?:participants?|learners?|trainees?|people|pax)\b",
        f"{participant_text or ''}\n{text}",
        flags=re.IGNORECASE,
    )
    if participant_match:
        participants = _safe_int(participant_match.group(1) or participant_match.group(2))
    elif participant_text:
        participant_number = re.search(r"\d+\s*[-\u2013]\s*(\d+)|\d+", participant_text)
        if participant_number:
            participants = _safe_int(participant_number.group(1) or participant_number.group(0))
    if participants is None:
        pax_match = re.search(r"\bno\.?\s*of\s*pax\s*:\s*(\d+)(?:\s*[-\u2013]\s*(\d+))?", text, flags=re.IGNORECASE)
        if pax_match:
            participants = _safe_int(pax_match.group(2) or pax_match.group(1))
    if not audience_level and participant_text and participants is None and not re.search(r"\d", participant_text):
        audience_level = participant_text

    experience_required = _field_value_loose(
        text,
        ["Experience Required", "Minimum Experience", "Relevant Experience", "Experience"],
    )
    min_experience_years = None
    experience_match = re.search(r"(\d{1,2})\s*\+", experience_required or "", flags=re.IGNORECASE)
    if experience_match:
        min_experience_years = _safe_int(experience_match.group(1))

    total_sessions = _field_value(text, ["Total Sessions", "Number of Sessions", "Sessions"])
    duration_per_session = _field_value(text, ["Duration per Session", "Hours per Session", "Session Duration"])
    total_training_hours = _field_value(text, ["Total Training Hours", "Total Hours"])
    hours_per_session = None
    session_hours_match = re.search(r"(\d+(?:\.\d+)?)", duration_per_session or "")
    if session_hours_match:
        hours_per_session = _safe_float(session_hours_match.group(1))

    signals = sum(1 for signal in TRAINING_SIGNALS if signal in lower)
    confidence = 0.15
    if technology:
        confidence += 0.4
    if direct_request:
        confidence += 0.2
    if "trainer" in lower:
        confidence += 0.15
    if "requirement" in lower:
        confidence += 0.1
    if duration.get("duration_days") or duration.get("duration_hours"):
        confidence += 0.08
    if mode:
        confidence += 0.06
    if "share suitable trainer profiles" in lower or "trainer profiles" in lower:
        confidence += 0.08
    confidence = min(0.98, confidence + min(signals, 4) * 0.02)
    if technology and direct_request:
        # A named training request is safe for the acknowledgement template,
        # even when the client has not supplied the batch logistics yet.
        confidence = max(confidence, 0.9)
    if non_client_email:
        confidence = min(confidence, 0.25)

    requested_details = []
    clahan_managed_details = []
    # A line such as "Training Commercial: INR 540,000" supplies the
    # client's budget; it does not ask us to send trainer commercials back.
    # Only retain commercials as a requested deliverable when the same line
    # actually asks for a quote/rate/commercial response.
    commercial_lines = _plain_text_lines(text).splitlines()
    commercial_requested_explicitly = any(
        re.search(
            r"\b(?:share|send|provide|submit|quote|require|need|kindly\s+share)\b.{0,70}"
            r"\b(?:commercials?|rates?|pricing|quote|quotation)\b"
            r"|\b(?:commercials?|rates?|pricing|quote|quotation)\b.{0,70}"
            r"\b(?:share|send|provide|submit|required|needed)\b",
            line,
            flags=re.IGNORECASE,
        )
        or (
            re.match(r"(?i)^\s*(?:[-*\u2022]\s*)?commercials?\b", line)
            and not re.search(r"\d", line)
        )
        for line in commercial_lines
    )
    detail_map = {
        "cv": "Updated CV / Trainer Profile",
        "resume": "Updated Resume",
        "trainer profile": "Updated CV / Trainer Profile",
        "consultant profile": "Updated CV / Trainer Profile",
        "updated profile": "Updated CV / Trainer Profile",
        "current location": "Current Location",
        "total experience": "Total Experience",
        "relevant experience": "Relevant Experience",
        "implementation experience": "Relevant Experience",
        "relevant training experience": "Relevant Training Experience",
        "availability": "Availability",
        "available dates for training": "Available dates for training",
        "available time slots": "Available time slots for technical call",
        "technical call": "Available time slots for technical call",
        "commercials": "Commercials (per hour/day)",
        "commercial": "Commercials (per hour/day)",
        "per hour": "Commercials (per hour/day)",
        "per day": "Commercials (per hour/day)",
        "linkedin": "LinkedIn Profile",
        "toc": "ToC",
        "table of contents": "ToC",
        "table of content": "ToC",
        "day wise content": "Day-wise ToC / course content",
        "day-wise content": "Day-wise ToC / course content",
        "course agenda": "ToC",
        "training agenda": "ToC",
        "detailed training proposal": "Training Proposal",
        "training proposal": "Training Proposal",
        "proposal": "Training Proposal",
        "methodology": "Methodology",
        "certification cost": "Certification cost, if applicable",
        "certifications": "Relevant Certifications",
        "relevant certifications": "Relevant Certifications",
        "similar technology": "Number of similar batches delivered",
        "batches delivered": "Number of similar batches delivered",
        "client names": "Client names where similar trainings were delivered",
        "system requirement": "System requirements / hardware",
        "hardware": "System requirements / hardware",
        "software required": "Software required for training",
        "availability of required software": "Availability of required software from trainer side",
    }
    for needle, label in detail_map.items():
        if label == "Commercials (per hour/day)" and not commercial_requested_explicitly:
            continue
        if needle in lower and label not in requested_details:
            requested_details.append(label)
    if lab_cost_requested:
        clahan_managed_details.append("Lab availability and cost")

    toc_requested = any(
        any(token in str(item or "").lower() for token in ("toc", "table of content", "course agenda", "day-wise", "day wise", "scope"))
        for item in requested_details
    )
    clahan_toc_request = bool(re.search(
        r"\b(?:prepare|create|generate|draft|share|send)\b.{0,80}\b(?:toc|table\s+of\s+content|course\s+agenda|day[-\s]?wise\s+content)\b",
        lower,
        flags=re.IGNORECASE | re.DOTALL,
    ))
    trainer_toc_request = bool(re.search(
        r"\b(?:trainer|consultant|faculty)\b.{0,80}\b(?:share|send|provide)\b.{0,80}\b(?:toc|table\s+of\s+content|course\s+agenda|day[-\s]?wise\s+content)\b",
        lower,
        flags=re.IGNORECASE | re.DOTALL,
    ))
    scope_attached = bool(re.search(r"\b(?:scope\s+of\s+the\s+delivery\s+attached|scope\s+attached|attached\s+scope|attachment)\b", lower))
    # When a client supplies scope and asks for day-wise content from the
    # trainer, preserve that scope and request a trainer-aligned delivery plan.
    if toc_requested and scope_attached and (
        trainer_toc_request
        or bool(re.search(r"\b(?:from\s+your\s+end|aligned\s+with\s+(?:the\s+)?(?:attached|shared)\s+scope)\b", lower))
    ):
        toc_action = "trainer_validate_scope"
    elif toc_requested:
        toc_action = "generate_by_clahan"
    else:
        toc_action = ""

    labeled_training_schedule = bool(
        technology
        and (duration.get("duration_days") or duration.get("duration_hours"))
        and mode
        and not _is_unconfirmed_value(mode)
        and re.search(r"(?im)^\s*mode\s*:", field_body)
    )
    if labeled_training_schedule and not non_client_email and not latest_coordination_intent:
        direct_request = True
    is_training_request = bool(technology) and direct_request and not non_client_email and not latest_coordination_intent
    inferred_client_name = _clean(sender_name)
    if "@" in inferred_client_name:
        inferred_client_name = ""
    if not inferred_client_name:
        local_part = _clean((sender_email or "").split("@")[0])
        inferred_client_name = _extract_person_name_from_local_part(local_part)

    return {
        "technology_needed": technology,
        "technology": technology,
        "domain": technology,
        "required_skills": requested_skills,
        **certification_requirements,
        "requested_topics": requested_skills[1:],
        "mode": mode,
        "location": location,
        "delivery_mode": mode,
        "location": location,
        "preferred_location": location,
        "audience_level": audience_level,
        "timing": timing,
        "experience_required": experience_required,
        "min_experience_years": min_experience_years,
        "total_sessions": total_sessions,
        "duration_per_session": duration_per_session,
        "hours_per_session": hours_per_session,
        "total_training_hours": total_training_hours,
        "hands_on_lab": hands_on_lab,
        "lab_hours_per_day": lab_hours_per_day,
        "total_lab_duration_hours": total_lab_duration_hours,
        "cloud_provider": cloud_provider,
        "travel_policy": travel_policy,
        "accommodation_policy": accommodation_policy,
        "food_policy": food_policy,
        "lab_cost_requested": lab_cost_requested,
        "explicit_lab_cost_requested": explicit_lab_cost_requested,
        "lab_required_tools_requested": "lab_requirements" in requirement_categories,
        "lab_delivery_preference": "local_or_cloud_to_be_confirmed" if "lab_delivery_preference" in requirement_categories else "",
        "trainer_cv_approval_requested": "trainer_profile" in requirement_categories,
        "requirement_items": requirement_items,
        "client_domain": client_domain,
        "client_industry": client_domain,
        "topics": topics,
        "custom_topics": topics,
        "participant_count": participants,
        "client_company": client_company,
        "client_business_context": client_business_context,
        "company_context": client_business_context,
        "company_profile": _field_block_value(text, ["Company Profile", "Business Profile"]),
        "business_context": client_business_context,
        "client_goals": client_goals,
        "business_challenges": business_challenges,
        "client_name": inferred_client_name or "Client",
        "client_email": _clean(sender_email),
        "requirement_source_text": requirement_source_text,
        "email_summary": _build_summary(technology, mode, duration.get("duration_text"), timing),
        "requested_details": requested_details,
        "clahan_managed_details": clahan_managed_details,
        "toc_requested": toc_requested,
        "toc_action": toc_action,
        "scope_attached": scope_attached,
        "scope_text": topics,
        "needs_clarification": _missing_training_details({
            "budget_total": budget.get("budget_total"),
            "budget_per_day": budget.get("budget_per_day"),
            "duration_days": duration.get("duration_days"),
            "duration_hours": duration.get("duration_hours"),
            "duration_text": duration.get("duration_text"),
            "timing": timing,
            "preferred_dates": dates.get("preferred_dates"),
            "training_dates": dates.get("training_dates"),
            "timeline_start": dates.get("timeline_start"),
            "mode": mode,
            "location": location,
            "audience_level": audience_level,
            "participant_count": participants,
        }),
        "urgency": "urgent" if "immediate" in lower or "earliest" in lower or "urgent" in lower else "normal",
        "confidence": round(confidence, 2),
        "is_training_request": is_training_request,
        "latest_coordination_intent": latest_coordination_intent,
        "latest_message_text": latest_body_text,
        "direct_request_language": direct_request,
        "is_non_client_email": non_client_email,
        "extraction_method": "deterministic_email_parser",
        **duration,
        **dates,
        **budget,
    }


def _merge_existing_requirement_context(
    extracted: Dict[str, Any],
    email_doc: Dict[str, Any],
) -> Dict[str, Any]:
    previous = email_doc.get("extracted") or {}
    if not previous:
        return extracted

    merged = dict(extracted)
    carry_fields = (
        "technology_needed",
        "technology",
        "domain",
        "required_skills",
        "required_certifications",
        "preferred_certifications",
        "certification_required",
        "mode",
        "delivery_mode",
        "audience_level",
        "location",
        "preferred_location",
        "timing",
        "preferred_dates",
        "training_dates",
        "timeline_start",
        "timeline_end",
        "participant_count",
        "lab_hours_per_day",
        "total_lab_duration_hours",
        "cloud_provider",
        "travel_policy",
        "travel_arrangement",
        "travel_reimbursement",
        "accommodation_policy",
        "stay_details",
        "food_policy",
        "meal_arrangement",
        "food_reimbursement",
        "local_transport_policy",
        "duration_text",
        "duration",
        "duration_days",
        "duration_hours",
        "budget_total",
        "budget_per_day",
        "budget_min",
        "budget_max",
        "budget_range",
        "budget_currency",
        "client_domain",
        "client_industry",
        "topics",
        "custom_topics",
        "client_company",
        "client_name",
        "client_email",
    )
    for field in carry_fields:
        value = merged.get(field)
        if value in (None, "", []):
            previous_value = previous.get(field)
            if previous_value not in (None, "", []):
                merged[field] = previous_value

    # Keep previously extracted credentials when a follow-up email omits them.
    for field in ("required_certifications", "preferred_certifications"):
        merged[field] = _merge_unique_detail_values(previous.get(field), merged.get(field))
    merged["certification_required"] = bool(
        previous.get("certification_required") or merged.get("certification_required")
    )

    # A client may add a ToC, lab-cost, or other request in a later reply.
    # Retain the entire thread's requested deliverables rather than replacing
    # them with only the most recent message.
    merged["requested_details"] = _merge_unique_detail_values(
        previous.get("requested_details"), merged.get("requested_details"),
    )
    merged["clahan_managed_details"] = _merge_unique_detail_values(
        previous.get("clahan_managed_details"), merged.get("clahan_managed_details"),
    )
    merged["toc_requested"] = bool(previous.get("toc_requested") or merged.get("toc_requested"))
    if not merged.get("toc_action"):
        merged["toc_action"] = previous.get("toc_action") or ""

    budget_range = str(merged.get("budget_range") or "")
    if re.search(r"\bSubject:\b|\bTraining Dates?:\b", budget_range, flags=re.IGNORECASE):
        for field in ("budget_total", "budget_per_day", "budget_min", "budget_max", "budget_range", "budget_currency"):
            merged.pop(field, None)

    technology = merged.get("technology_needed") or merged.get("technology") or merged.get("domain")
    if technology:
        merged["technology_needed"] = technology
        merged["technology"] = technology
        merged["domain"] = technology
        if not merged.get("required_skills"):
            merged["required_skills"] = [technology]

    merged["needs_clarification"] = _missing_training_details(merged)
    if (
        technology
        and not merged.get("is_non_client_email")
        and (email_doc.get("requirement_id") or _has_training_duration(merged))
    ):
        merged["direct_request_language"] = True
        merged["is_training_request"] = True
    return merged


async def _merge_requirement_record_context(
    db: AsyncIOMotorDatabase,
    extracted: Dict[str, Any],
    requirement_id: Any,
) -> Dict[str, Any]:
    requirement_id = _clean(requirement_id)
    if not requirement_id:
        return extracted

    requirement = await db["requirements"].find_one({"requirement_id": requirement_id}, {"_id": 0})
    if not requirement:
        return extracted

    merged = dict(extracted)
    field_map = {
        "technology_needed": "technology_needed",
        "technology": "technology_needed",
        "domain": "domain",
        "required_skills": "required_skills",
        "required_certifications": "required_certifications",
        "preferred_certifications": "preferred_certifications",
        "certification_required": "certification_required",
        "mode": "mode",
        "delivery_mode": "mode",
        "audience_level": "audience_level",
        "timing": "timing",
        "preferred_dates": "preferred_dates",
        "training_dates": "training_dates",
        "timeline_start": "timeline_start",
        "timeline_end": "timeline_end",
        "participant_count": "participant_count",
        "lab_hours_per_day": "lab_hours_per_day",
        "total_lab_duration_hours": "total_lab_duration_hours",
        "cloud_provider": "cloud_provider",
        "travel_policy": "travel_policy",
        "travel_arrangement": "travel_arrangement",
        "travel_reimbursement": "travel_reimbursement",
        "accommodation_policy": "accommodation_policy",
        "stay_details": "stay_details",
        "food_policy": "food_policy",
        "meal_arrangement": "meal_arrangement",
        "food_reimbursement": "food_reimbursement",
        "local_transport_policy": "local_transport_policy",
        "duration_text": "duration_text",
        "duration_days": "duration_days",
        "duration_hours": "duration_hours",
        "budget_total": "budget_total",
        "budget_per_day": "budget_per_day",
        "budget_min": "budget_min",
        "budget_max": "budget_max",
        "budget_range": "budget_range",
        "budget_currency": "budget_currency",
        "client_domain": "client_domain",
        "client_industry": "client_industry",
        "topics": "topics",
        "custom_topics": "custom_topics",
        "client_company": "client_company",
        "client_name": "client_name",
        "client_email": "client_email",
    }
    for target_field, source_field in field_map.items():
        value = merged.get(target_field)
        if value in (None, "", []):
            requirement_value = requirement.get(source_field)
            if requirement_value not in (None, "", []):
                merged[target_field] = requirement_value

    merged["requested_details"] = _merge_unique_detail_values(
        requirement.get("requested_details") or (requirement.get("metadata") or {}).get("requested_details"),
        merged.get("requested_details"),
    )
    merged["clahan_managed_details"] = _merge_unique_detail_values(
        requirement.get("clahan_managed_details") or (requirement.get("metadata") or {}).get("clahan_managed_details"),
        merged.get("clahan_managed_details"),
    )
    merged["toc_requested"] = bool(requirement.get("toc_requested") or merged.get("toc_requested"))
    if not merged.get("toc_action"):
        merged["toc_action"] = requirement.get("toc_action") or ""

    technology = merged.get("technology_needed") or merged.get("technology") or merged.get("domain")
    if technology:
        merged["technology_needed"] = technology
        merged["technology"] = technology
        merged["domain"] = technology
        if not merged.get("required_skills"):
            merged["required_skills"] = [technology]
        if not merged.get("is_non_client_email"):
            merged["direct_request_language"] = True
            merged["is_training_request"] = True
            merged["confidence"] = max(_safe_float(merged.get("confidence"), 0), 0.9)

    merged["needs_clarification"] = _missing_training_details(merged)
    return merged


def _build_summary(technology: str, mode: str, duration: Any, timing: str) -> str:
    parts = [part for part in [technology, mode, duration, timing] if part]
    return " / ".join(parts) if parts else "Training requirement details pending"


def _client_salutation(extracted: Dict[str, Any]) -> str:
    name = _clean(extracted.get("client_name"))
    if not name or name.lower() in {"client", "team"} or "@" in name or _looks_like_company_name(name):
        return "Client"
    return name[:1].upper() + name[1:]


def _client_time_greeting(name: str) -> str:
    clean_name = _clean(name) or "Team"
    hour = datetime.now(LOCAL_TZ).hour
    if hour < 12:
        greeting = "Good morning"
    elif hour < 17:
        greeting = "Good afternoon"
    else:
        greeting = "Good evening"
    return f"{greeting} {clean_name}"


def _reply_signature() -> str:
    return signature_for(ANNAPURNA)


def _display_quantity(value: float) -> str:
    return str(int(value)) if float(value).is_integer() else str(value)


def _join_phrases(items: list[str]) -> str:
    if not items:
        return ""
    if len(items) == 1:
        return items[0]
    if len(items) == 2:
        return f"{items[0]} and {items[1]}"
    return f"{', '.join(items[:-1])}, and {items[-1]}"


def _known_lab_hours(extracted: Dict[str, Any]) -> float:
    return _safe_float(extracted.get("lab_hours_per_day") or extracted.get("hours_per_day"), 0)


def _lab_is_clahan_managed(extracted: Dict[str, Any]) -> bool:
    return "Lab availability and cost" in (extracted.get("clahan_managed_details") or [])


# placed in the sentence. There is no template per domain name. When none of
# those fields is present, the note says "training requirement".
# Eight professional notes. Version 1 and version 10 keep the reference tone.
# Versions 4 and 5 are retired and are never selected. The other six are
# separate emails: the facts sit in different sentences, not in one shared
# "we have noted a, b, c, and d" line. A missing fact is left out of that
# version's own sentence. Openings stay "Thank you ...", never "Thanks for
# sharing", so apply_voice does not prefix "Greetings of the day!".
# First distinct requirement for a client is version 1, the next is version 10,
# then 2, 3, 6, 7, 8, 9.
_ACK_ROTATION = (0, 9, 1, 2, 5, 6, 7, 8)
_RETIRED_ACK_INDEXES = frozenset((3, 4))
_ACK_VERSIONS = (
    {
        "thanks": "Thank you for sharing the {domain} requirement.",
        "noted": "We have noted {facts}.",
        "topics": "the topics",
        "duration": "training_days",
        "mode": "delivery_mode",
        "hours": "lab_hours",
        "order": ("topics", "duration", "mode", "hours"),
        "close": "We’ll be in touch shortly with the next update.",
        "cv": "the relevant CV",
        "lines": {
            "both": "We’ll prepare the ToC and lab cost from the details you shared, then send {noun} for your review.",
            "toc": "We’ll prepare the ToC from the details you shared and send {noun} for your review.",
            "lab": "We’ll prepare the lab cost from the details you shared and send {noun} for your review.",
            "share": "We’ll send {noun} over for your review.",
            "both_only": "We’ll prepare the ToC and lab cost from the details you shared.",
            "toc_only": "We’ll prepare the ToC from the details you shared.",
            "lab_only": "We’ll prepare the lab cost from the details you shared.",
        },
    },
    {
        "shape": "schedule_first",
        "close": "We’ll get back to you shortly.",
        "cv": "the CV",
    },
    {
        "shape": "documents_first",
        "close": "We’ll share the next update with you shortly.",
        "cv": "the CV",
    },
    {
        # Version 4 is retired. "Our team" is not used.
        "retired": True,
        "close": "We’ll get back to you shortly.",
        "cv": "the CV",
    },
    {
        # Version 5 is retired. "connecting with you again soon" is not used.
        "retired": True,
        "close": "We’ll share the next update with you shortly.",
        "cv": "the CV",
    },
    {
        "shape": "topics_cover",
        "close": "We’ll come back to you shortly with the next steps.",
        "cv": "the CV",
    },
    {
        "shape": "length_first",
        "close": "You’ll hear from us shortly with the next update.",
        "cv": "the CV",
    },
    {
        "shape": "mode_first",
        "close": "We’ll keep you posted on the next steps.",
        "cv": "the CV",
    },
    {
        "shape": "topics_decide",
        "close": "We’ll update you shortly.",
        "cv": "the CV",
    },
    {
        "thanks": "Thank you for sharing the {domain} requirement.",
        "noted": "We have noted {facts}.",
        "topics": "the topics",
        "duration": "the_day_training_duration",
        "mode": "mode",
        "hours": "lab_hours",
        "order": ("topics", "duration", "mode", "hours"),
        "close": "We’ll send these over to you shortly.",
        "cv": "the trainer's CV",
        "lines": {
            "both": "We will put together the ToC and lab cost based on the details you provided and share {noun} for your review.",
            "toc": "We will put together the ToC based on the details you provided and share {noun} for your review.",
            "lab": "We will put together the lab cost based on the details you provided and share {noun} for your review.",
            "share": "We will share {noun} for your review.",
            "both_only": "We will put together the ToC and lab cost based on the details you provided.",
            "toc_only": "We will put together the ToC based on the details you provided.",
            "lab_only": "We will put together the lab cost based on the details you provided.",
        },
    },
)


def _ack_topics_key(extracted: Dict[str, Any]) -> str:
    def _as_text(raw: Any) -> str:
        if isinstance(raw, (list, tuple, set)):
            return ", ".join(str(item or "").strip() for item in raw if str(item or "").strip())
        return str(raw or "").strip()

    text = _as_text(extracted.get("topics"))
    if text:
        return text
    return _as_text(extracted.get("custom_topics"))


def _ack_client_key(extracted: Dict[str, Any]) -> str:
    """Email identifies the client. The name is the fallback."""
    email = _clean(extracted.get("client_email"))
    if email:
        return email.lower()
    name = _clean(extracted.get("client_name"))
    if name and name.lower() not in {"client", "team"}:
        return name.lower()
    return "client"


# client email -> {requirement fingerprint -> version index}
# A new fingerprint takes the next version. The same fingerprint keeps its version.
_CLIENT_ACK_VERSIONS: Dict[str, Dict[str, int]] = {}
_ACK_BOOK_PATH = Path(__file__).resolve().parents[2] / "data" / "client_ack_versions.json"
_ACK_BOOK_LOADED = False


def _requirement_fingerprint(extracted: Dict[str, Any]) -> str:
    """Facts that make one requirement different from the next."""
    duration = _safe_float(extracted.get("duration_days"), 0)
    hours = _known_lab_hours(extracted)
    domain = _ack_technology(extracted).lower() or "training"
    return "|".join([
        domain,
        _display_quantity(duration) if duration else "",
        _clean(extracted.get("mode")).lower(),
        _ack_topics_key(extracted).lower(),
        _display_quantity(hours) if hours else "",
        "lab" if _lab_is_clahan_managed(extracted) else "nolab",
    ])


def _load_ack_book() -> None:
    """Remember version choices across restarts. A missing file starts a new cycle."""
    global _ACK_BOOK_LOADED
    if _ACK_BOOK_LOADED:
        return
    _ACK_BOOK_LOADED = True
    try:
        raw = json.loads(_ACK_BOOK_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, TypeError, ValueError):
        return
    if not isinstance(raw, dict):
        return
    for client, book in raw.items():
        if not isinstance(book, dict):
            continue
        cleaned: Dict[str, int] = {}
        for fingerprint, index in book.items():
            if isinstance(index, int) and not isinstance(index, bool):
                cleaned[str(fingerprint)] = index
        if cleaned:
            _CLIENT_ACK_VERSIONS[str(client)] = cleaned


def _save_ack_book() -> None:
    try:
        _ACK_BOOK_PATH.parent.mkdir(parents=True, exist_ok=True)
        temporary = _ACK_BOOK_PATH.with_suffix(".json.tmp")
        temporary.write_text(
            json.dumps(_CLIENT_ACK_VERSIONS, indent=2, sort_keys=True),
            encoding="utf-8",
        )
        temporary.replace(_ACK_BOOK_PATH)
    except OSError:
        return


def _ack_variant_index(extracted: Dict[str, Any], salt: str, size: int) -> int:
    """Walk versions for this client.

    The key is the client email, or the name when there is no email, plus the
    requirement fingerprint. The same facts stay on the version already given
    to that fingerprint. The first distinct requirement is version 1, the next
    is version 10, then versions 2, 3, 6, 7, 8, and 9. Versions 4 and 5 are
    never selected.
    """
    del salt
    if size <= 1:
        return 0
    _load_ack_book()
    client = _ack_client_key(extracted)
    fingerprint = _requirement_fingerprint(extracted)
    book = _CLIENT_ACK_VERSIONS.setdefault(client, {})
    saved = book.get(fingerprint)
    if isinstance(saved, int) and not isinstance(saved, bool) and (saved % size) in _ACK_ROTATION:
        return saved % size
    already = [
        key
        for key, value in book.items()
        if key != fingerprint
        and isinstance(value, int)
        and not isinstance(value, bool)
        and (value % size) in _ACK_ROTATION
    ]
    version = _ACK_ROTATION[len(already) % len(_ACK_ROTATION)]
    book[fingerprint] = version
    _save_ack_book()
    return version


def _duration_phrase(style: str, days: float) -> str:
    number = _display_quantity(days)
    if style == "training_days":
        unit = "day" if float(days) == 1 else "days"
        return f"{number} training {unit}"
    if style == "day_duration":
        return f"{number}-day duration"
    if style == "day_training_schedule":
        return f"{number}-day training schedule"
    if style == "day_schedule":
        return f"{number}-day schedule"
    return f"the {number}-day training duration"


def _mode_phrase(style: str, mode: str) -> str:
    word = _clean(mode)
    phrases = {
        "delivery_mode": f"{word} delivery mode",
        "mode": f"{word} mode",
        "delivery": f"{word} delivery",
        "format": f"{word} format",
        "training_mode": f"{word} training mode",
    }
    return phrases.get(style, f"{word} mode")


def _lab_hours_phrase(style: str, hours: float) -> str:
    number = _display_quantity(hours)
    if style == "hours_of_lab":
        unit = "hour" if float(hours) == 1 else "hours"
        return f"{number} {unit} of lab work per day"
    unit = "lab hour" if float(hours) == 1 else "lab hours"
    return f"{number} {unit} per day"


def _explicit_request_labels(extracted: Dict[str, Any]) -> list[str]:
    """Labels the client actually asked for. An empty request list stays empty."""
    requested_details = extracted.get("requested_details") or []
    if not isinstance(requested_details, (list, tuple, set)):
        return []
    request_texts = [str(item or "").lower() for item in requested_details if str(item or "").strip()]
    if not request_texts:
        return []
    labels: list[str] = []

    def add(label: str) -> None:
        if label not in labels:
            labels.append(label)

    for text in request_texts:
        if any(key in text for key in ("cv", "resume")):
            add("CV")
        elif "profile" in text and "linkedin" not in text and "linked in" not in text:
            add("CV")
    checks = [
        (("linkedin", "linked in"), "LinkedIn profile"),
        (("toc", "table of contents", "course agenda", "agenda", "curriculum"), "ToC"),
        (("experience", "implementation"), "relevant experience"),
        (("current location", "location"), "current location"),
        (("availability", "available"), "availability"),
        (("technical call", "slots", "time slots"), "technical call slots"),
        (("commercial", "commercials", "rate"), "commercials"),
        (("software", "hardware", "system requirement"), "software/hardware requirements"),
        (("certification", "certifications"), "certifications"),
    ]
    for keys, label in checks:
        if any(any(key in text for key in keys) for text in request_texts):
            add(label)
    return labels


def _ack_share_noun(version: Dict[str, Any], labels: list[str]) -> str:
    extras = [label for label in labels if label not in {"CV", "ToC"}]
    if "CV" in labels:
        if not extras:
            return str(version["cv"])
        return _join_phrases([str(version["cv"]), *extras])
    named = [label if label.lower().startswith("the ") else f"the {label}" for label in extras]
    return _join_phrases(named)


def _prepare_sentence(version: Dict[str, Any], *, toc: bool, lab: bool, noun: str, has_facts: bool) -> str:
    """That version's prepare sentence, with only the missing document left out."""
    lines = version["lines"]
    if toc and lab:
        key = "both" if noun else "both_only"
    elif toc:
        key = "toc" if noun else "toc_only"
    elif lab:
        key = "lab" if noun else "lab_only"
    elif noun:
        key = "share"
    else:
        return ""
    if not has_facts and f"{key}_plain" in lines:
        key = f"{key}_plain"
    shown = noun[:1].upper() + noun[1:] if noun else ""
    return str(lines[key]).format(noun=noun, Noun=shown)


def _ack_noted_sentence(version: Dict[str, Any], extracted: Dict[str, Any]) -> str:
    duration = _safe_float(extracted.get("duration_days"), 0)
    mode = _clean(extracted.get("mode"))
    participants = _safe_int(extracted.get("participant_count"), 0)
    audience_level = _clean(extracted.get("audience_level")).lower()
    if duration and mode and participants:
        duration_part = f"{_display_quantity(duration)}-day"
        audience = f"{participants} {audience_level} participants" if audience_level else f"{participants} participants"
        return f"We’ve noted the {duration_part} {mode.lower()} training batch for {audience}."

    phrases = []
    hours = _known_lab_hours(extracted)
    for key in version["order"]:
        if key == "topics" and _topics_were_shared(extracted):
            phrases.append(str(version["topics"]))
        elif key == "duration" and duration:
            phrases.append(_duration_phrase(str(version["duration"]), duration))
        elif key == "mode" and mode:
            phrases.append(_mode_phrase(str(version["mode"]), mode))
        elif key == "hours" and hours:
            phrases.append(_lab_hours_phrase(str(version["hours"]), hours))
    if participants:
        phrases.append(f"{participants} participants")
    if audience_level:
        phrases.append(f"{audience_level} level")
    if not phrases:
        return ""
    return str(version["noted"]).format(facts=_join_phrases(phrases))


def _lab_estimate_sentence(extracted: Dict[str, Any]) -> str:
    """Describe the estimate and disclose approved defaults for missing inputs."""
    if not _lab_is_clahan_managed(extracted):
        return ""
    participants = _safe_int(extracted.get("participant_count"), 0) or 1
    hours_per_day = _known_lab_hours(extracted) or 3
    duration_days = _safe_float(extracted.get("duration_days"), 0)
    participant_count = "one" if participants == 1 else str(participants)
    parts = [f"{participant_count} participant{'s' if participants != 1 else ''}"]
    if duration_days:
        parts.append(f"{_display_quantity(duration_days)} days")
    parts.append(f"{_display_quantity(hours_per_day)} hours per day")
    sentence = f"We will prepare the lab estimate for {_join_phrases(parts)}."
    if not _safe_int(extracted.get("participant_count"), 0) or not _known_lab_hours(extracted):
        sentence += " Missing participant or lab-hour values use the approved one-person, three-hour baseline."
    if not _clean(extracted.get("cloud_provider")):
        sentence += " AWS Mumbai pricing will be used if no cloud provider is specified."
    return sentence


def _ack_greeting(extracted: Dict[str, Any]) -> str:
    salutation = _client_salutation(extracted)
    if salutation == "Client":
        return "Hi,"
    return f"Hi {salutation},"


def _ack_technology(extracted: Dict[str, Any]) -> str:
    """Exact domain from the requirement input.

    Read technology_needed, then technology, then domain. The string is placed
    in the sentence as written. Empty means the input did not name a domain,
    so the note says "training requirement" and does not invent one.
    """
    for key in ("technology_needed", "technology", "domain"):
        text = _clean(extracted.get(key))
        if text:
            return text
    return ""


def _topics_were_shared(extracted: Dict[str, Any]) -> bool:
    topics = extracted.get("topics") or extracted.get("custom_topics")
    if isinstance(topics, (list, tuple, set)):
        return any(_clean(item) for item in topics)
    return bool(_clean(topics))


def _ack_should_promise_toc(extracted: Dict[str, Any], labels: List[str]) -> bool:
    """Mention a ToC only when it was requested or assigned to Clahan."""
    return "ToC" in labels or bool(extracted.get("toc_requested")) or (
        _clean(extracted.get("toc_action")).lower() == "generate_by_clahan"
    )


def _ack_requirement_thanks(extracted: Dict[str, Any], template: str) -> str:
    """Place the input domain in a thanks sentence. Do not invent a domain."""
    domain = _ack_technology(extracted)
    if domain:
        return template.replace("{domain}", domain)
    text = template.replace("{domain} training", "training")
    text = text.replace("{domain}", "training")
    text = re.sub(r"\btraining training\b", "training", text, flags=re.IGNORECASE)
    return re.sub(r" {2,}", " ", text).strip()


def _ack_domain_prefix(extracted: Dict[str, Any]) -> str:
    """'Snowflake ' when the input named a domain, otherwise nothing."""
    domain = _ack_technology(extracted)
    return f"{domain} " if domain else ""


def _ack_paragraph(*sentences: str) -> str:
    return " ".join(sentence.strip() for sentence in sentences if sentence and sentence.strip())


def _ack_day_phrase(days: float) -> str:
    number = _display_quantity(days)
    unit = "day" if float(days) == 1 else "days"
    return f"{number} {unit}"


def _ack_hour_phrase(hours: float, *, style: str = "per day") -> str:
    number = _display_quantity(hours)
    unit = "hour" if float(hours) == 1 else "hours"
    if style == "lab a day":
        return f"{number} lab {unit} a day"
    if style == "on each day":
        return f"{number} lab {unit} on each day"
    if style == "of lab":
        return f"{number} {unit} of lab work per day"
    if style == "a day":
        return f"{number} {unit} a day"
    return f"{number} {unit} per day"


def _ack_named(noun: str) -> str:
    text = str(noun or "").strip()
    if not text:
        return ""
    return text[:1].upper() + text[1:]


def _ack_article(word: str) -> str:
    return "An" if str(word or "")[:1].lower() in "aeiou" else "A"


def _ack_shape_schedule_first(
    extracted: Dict[str, Any], *, toc: bool, lab: bool, noun: str,
) -> list[str]:
    """Version 2. The schedule is stated first. Documents follow from it."""
    named = _ack_domain_prefix(extracted)
    topics = _topics_were_shared(extracted)
    days = _safe_float(extracted.get("duration_days"), 0)
    mode = _clean(extracted.get("mode"))
    hours = _known_lab_hours(extracted)
    thanks = _ack_requirement_thanks(extracted, "Thank you for sharing the {domain} requirement.")
    if mode and days:
        schedule = f"This {named}batch is {mode} and runs for {_ack_day_phrase(days)}."
    elif mode:
        schedule = f"This {named}batch is {mode}."
    elif days:
        schedule = f"This {named}batch runs for {_ack_day_phrase(days)}."
    else:
        schedule = ""
    if topics and hours:
        detail = f"The topics are included, and the lab is {_ack_hour_phrase(hours)}."
    elif topics:
        detail = "The topics are included."
    elif hours:
        detail = f"The lab is {_ack_hour_phrase(hours)}."
    else:
        detail = ""
    share = f"we will share {noun} for your review" if noun else ""
    if toc and topics:
        toc_clause = "The ToC will be prepared from the topics"
    elif toc:
        toc_clause = "The ToC will be prepared from the requirement"
    else:
        toc_clause = ""
    sentences: list[str] = []
    if lab and hours:
        sentences.append("The lab cost will use those daily hours.")
    if toc_clause and lab and not hours and share:
        sentences.append(f"{toc_clause}. The lab cost will be prepared with it, and {share}.")
    elif toc_clause and lab and not hours:
        sentences.append(f"{toc_clause}. The lab cost will be prepared with it.")
    elif toc_clause and share:
        sentences.append(f"{toc_clause}, and {share}.")
    elif toc_clause:
        sentences.append(f"{toc_clause}.")
    elif lab and not hours and share:
        sentences.append(f"The lab cost will be prepared from the requirement, and {share}.")
    elif lab and not hours:
        sentences.append("The lab cost will be prepared from the requirement.")
    elif share:
        sentences.append(f"We will share {noun} for your review.")
    paragraphs = [_ack_paragraph(schedule, detail, thanks)]
    work = _ack_paragraph(*sentences)
    if work:
        paragraphs.append(work)
    return paragraphs


def _ack_documents_schedule(topics: bool, days: float, mode: str, hours: float) -> str:
    """Version 3's schedule sentence. A missing fact is left out of this sentence."""
    if topics and days and mode and hours:
        return (
            f"The topics run for {_ack_day_phrase(days)} in {mode} mode, "
            f"with {_ack_hour_phrase(hours, style='on each day')}."
        )
    if topics and days and mode:
        return f"The topics run for {_ack_day_phrase(days)} in {mode} mode."
    if topics and days and hours:
        return (
            f"The topics run for {_ack_day_phrase(days)}, "
            f"with {_ack_hour_phrase(hours, style='on each day')}."
        )
    if topics and mode and hours:
        return (
            f"The topics are delivered {mode}, "
            f"with {_ack_hour_phrase(hours, style='on each day')}."
        )
    if days and mode and hours and not topics:
        return (
            f"The training runs for {_ack_day_phrase(days)} in {mode} mode, "
            f"with {_ack_hour_phrase(hours, style='on each day')}."
        )
    if topics and days:
        return f"The topics run for {_ack_day_phrase(days)}."
    if topics and mode:
        return f"The topics are delivered {mode}."
    if topics and hours:
        return f"The topics include {_ack_hour_phrase(hours, style='on each day')}."
    if days and mode:
        return f"The training runs for {_ack_day_phrase(days)} in {mode} mode."
    if days and hours:
        return (
            f"The training runs for {_ack_day_phrase(days)}, "
            f"with {_ack_hour_phrase(hours, style='on each day')}."
        )
    if mode and hours:
        return f"Delivery is {mode}, with {_ack_hour_phrase(hours, style='on each day')}."
    if topics:
        return "The topics are the ones you sent."
    if days:
        return f"The training runs for {_ack_day_phrase(days)}."
    if mode:
        return f"Delivery is {mode}."
    if hours:
        return f"The lab is {_ack_hour_phrase(hours, style='on each day')}."
    return ""


def _ack_shape_documents_first(
    extracted: Dict[str, Any], *, toc: bool, lab: bool, noun: str,
) -> list[str]:
    """Version 3. The CV, ToC, and lab cost are promised before the schedule."""
    topics = _topics_were_shared(extracted)
    days = _safe_float(extracted.get("duration_days"), 0)
    mode = _clean(extracted.get("mode"))
    hours = _known_lab_hours(extracted)
    thanks = _ack_requirement_thanks(
        extracted, "Thank you for sharing the {domain} training requirement."
    )
    if toc and lab and noun:
        offer = f"We will share {noun} for your review once the ToC and the lab cost are ready."
    elif toc and noun:
        offer = f"We will share {noun} for your review once the ToC is ready."
    elif lab and noun:
        offer = f"We will share {noun} for your review once the lab cost is ready."
    elif noun:
        offer = f"We will share {noun} for your review."
    elif toc and lab:
        offer = "The ToC and the lab cost will be ready for you."
    elif toc:
        offer = "The ToC will be ready for you."
    elif lab:
        offer = "The lab cost will be ready for you."
    else:
        offer = ""
    paragraphs = [_ack_paragraph(thanks, offer)]
    schedule = _ack_documents_schedule(topics, days, mode, hours)
    if schedule:
        paragraphs.append(schedule)
    return paragraphs


def _ack_shape_topics_cover(
    extracted: Dict[str, Any], *, toc: bool, lab: bool, noun: str,
) -> list[str]:
    """Version 6. The ToC is described by the topics and the length, then the lab cost."""
    topics = _topics_were_shared(extracted)
    days = _safe_float(extracted.get("duration_days"), 0)
    mode = _clean(extracted.get("mode"))
    hours = _known_lab_hours(extracted)
    opening = _ack_requirement_thanks(
        extracted, "Thank you for sending us the {domain} requirement."
    )
    sentences: list[str] = []
    if toc and topics and days and mode:
        sentences.append(
            f"The ToC follows the topics you sent and covers {_ack_day_phrase(days)} of {mode} training."
        )
    elif toc and topics and days:
        sentences.append(
            f"The ToC follows the topics you sent and covers {_ack_day_phrase(days)} of training."
        )
    elif toc and topics and mode:
        sentences.append(f"The ToC follows the topics you sent for {mode} training.")
    elif toc and topics:
        sentences.append("The ToC follows the topics you sent.")
    elif toc and days and mode:
        sentences.append(f"The ToC covers {_ack_day_phrase(days)} of {mode} training.")
    elif toc and days:
        sentences.append(f"The ToC covers {_ack_day_phrase(days)} of training.")
    elif toc and mode:
        sentences.append(f"The ToC is arranged for {mode} training.")
    elif toc:
        sentences.append("The ToC will be drafted from the requirement.")
    elif topics and days and mode:
        sentences.append(f"The topics you sent are for {_ack_day_phrase(days)} of {mode} training.")
    elif topics and days:
        sentences.append(f"The topics you sent are for {_ack_day_phrase(days)} of training.")
    elif topics and mode:
        sentences.append(f"The topics you sent are for {mode} training.")
    elif topics:
        sentences.append("The topics are in the note you sent.")
    elif days and mode:
        sentences.append(f"The training is {_ack_day_phrase(days)} and {mode}.")
    elif days:
        sentences.append(f"The training is {_ack_day_phrase(days)}.")
    elif mode:
        sentences.append(f"Delivery is {mode}.")
    named = _ack_named(noun)
    if lab and hours and noun and toc:
        sentences.append(f"The lab cost is based on {_ack_hour_phrase(hours, style='lab a day')}.")
        sentences.append(f"{named} will be shared for your review with that draft.")
    elif lab and hours and noun:
        sentences.append(
            f"The lab cost is based on {_ack_hour_phrase(hours, style='lab a day')}, "
            f"and {noun} will be shared for your review."
        )
    elif lab and hours:
        sentences.append(f"The lab cost is based on {_ack_hour_phrase(hours, style='lab a day')}.")
    elif lab and noun and toc:
        sentences.append(
            f"The lab cost will be set with that draft, and {noun} will be shared for your review."
        )
    elif lab and noun:
        sentences.append(
            f"The lab cost will be prepared from the requirement, and {noun} will be shared for your review."
        )
    elif lab:
        sentences.append("The lab cost will be prepared from the requirement.")
    elif noun:
        sentences.append(f"{named} will be shared for your review.")
    if hours and not lab and not any(_display_quantity(hours) in sentence for sentence in sentences):
        sentences.append(f"The lab is {_ack_hour_phrase(hours)}.")
    paragraphs = [opening]
    work = _ack_paragraph(*sentences)
    if work:
        paragraphs.append(work)
    return paragraphs


def _ack_shape_length_first(
    extracted: Dict[str, Any], *, toc: bool, lab: bool, noun: str,
) -> list[str]:
    """Version 7. The length opens the note. Lab hours explain the documents."""
    named = _ack_domain_prefix(extracted)
    topics = _topics_were_shared(extracted)
    days = _safe_float(extracted.get("duration_days"), 0)
    mode = _clean(extracted.get("mode"))
    hours = _known_lab_hours(extracted)
    thanks = _ack_requirement_thanks(
        extracted, "Thank you for sharing your {domain} training requirements."
    )
    if days and mode:
        length = f"The length of this {mode} {named}training is {_ack_day_phrase(days)}."
    elif days:
        length = f"The length of this {named}training is {_ack_day_phrase(days)}."
    elif mode:
        length = f"This {named}training is delivered {mode}."
    else:
        length = ""
    sentences: list[str] = []
    if topics and days:
        sentences.append("The topics are planned across those days.")
    elif topics:
        sentences.append("The topics are in the note you sent.")
    hours_text = _ack_hour_phrase(hours, style="of lab") if hours else ""
    if hours and toc and lab and noun:
        sentences.append(
            f"With {hours_text}, we will write the lab cost and the ToC, "
            f"and {noun} will be included for your review."
        )
    elif hours and toc and lab:
        sentences.append(f"With {hours_text}, we will write the lab cost and the ToC.")
    elif hours and toc and noun:
        sentences.append(
            f"With {hours_text}, we will write the ToC, and {noun} will be included for your review."
        )
    elif hours and lab and noun:
        sentences.append(
            f"With {hours_text}, we will write the lab cost, and {noun} will be included for your review."
        )
    elif toc and lab and noun:
        sentences.append(
            "The lab cost and the ToC will be written from the requirement, "
            f"and {noun} will be included for your review."
        )
    elif toc and lab:
        sentences.append("The lab cost and the ToC will be written from the requirement.")
    elif toc and noun:
        sentences.append(
            f"The ToC will be written from the requirement, and {noun} will be included for your review."
        )
    elif lab and noun:
        sentences.append(
            f"The lab cost will be written from the requirement, and {noun} will be included for your review."
        )
    elif noun:
        sentences.append(f"{_ack_named(noun)} will be included for your review.")
    elif hours and not lab:
        sentences.append(f"The lab is {_ack_hour_phrase(hours)}.")
    paragraphs = [_ack_paragraph(length, thanks)]
    work = _ack_paragraph(*sentences)
    if work:
        paragraphs.append(work)
    return paragraphs


def _ack_sent(noun: str) -> str:
    return f"{_ack_named(noun)} will be sent"


def _ack_shape_mode_first(
    extracted: Dict[str, Any], *, toc: bool, lab: bool, noun: str,
) -> list[str]:
    """Version 8. Delivery mode opens the note. Days stay with the ToC."""
    named = _ack_domain_prefix(extracted)
    topics = _topics_were_shared(extracted)
    days = _safe_float(extracted.get("duration_days"), 0)
    mode = _clean(extracted.get("mode"))
    hours = _known_lab_hours(extracted)
    thanks = _ack_requirement_thanks(
        extracted, "Thank you for providing the {domain} training requirement."
    )
    lead = f"{mode} delivery is how this {named}training will run." if mode else ""
    sentences: list[str] = []
    if toc and topics and days:
        sentences.append(f"The ToC carries the topics across {_ack_day_phrase(days)}.")
    elif toc and topics:
        sentences.append("The ToC carries the topics.")
    elif toc and days:
        sentences.append(f"The ToC covers {_ack_day_phrase(days)}.")
    elif toc:
        sentences.append("The ToC will be drafted from the requirement.")
    elif topics and days:
        sentences.append(f"The topics are planned across {_ack_day_phrase(days)}.")
    elif topics:
        sentences.append("The topics are in the note you sent.")
    elif days:
        sentences.append(f"The training runs for {_ack_day_phrase(days)}.")
    if lab and hours and noun and toc:
        sentences.append(f"The lab cost is for {_ack_hour_phrase(hours, style='a day')}.")
        sentences.append(f"{_ack_sent(noun)} with both for your review.")
    elif lab and hours and noun:
        sentences.append(
            f"The lab cost is for {_ack_hour_phrase(hours, style='a day')}, "
            f"and {noun} will be sent for your review."
        )
    elif lab and hours:
        sentences.append(f"The lab cost is for {_ack_hour_phrase(hours, style='a day')}.")
    elif lab and noun and toc:
        sentences.append(f"The lab cost will be prepared with the ToC.")
        sentences.append(f"{_ack_sent(noun)} with both for your review.")
    elif lab and noun:
        sentences.append(
            f"The lab cost will be prepared from the requirement, and {noun} will be sent for your review."
        )
    elif lab:
        sentences.append("The lab cost will be prepared from the requirement.")
    elif noun and toc:
        sentences.append(f"{_ack_sent(noun)} with the ToC for your review.")
    elif noun:
        sentences.append(f"{_ack_sent(noun)} for your review.")
    if hours and not lab and not any(_display_quantity(hours) in sentence for sentence in sentences):
        sentences.append(f"The lab is {_ack_hour_phrase(hours)}.")
    paragraphs = [_ack_paragraph(lead, thanks)]
    work = _ack_paragraph(*sentences)
    if work:
        paragraphs.append(work)
    return paragraphs


def _ack_shape_topics_decide(
    extracted: Dict[str, Any], *, toc: bool, lab: bool, noun: str,
) -> list[str]:
    """Version 9. Topics decide the ToC. The batch decides the lab cost."""
    topics = _topics_were_shared(extracted)
    days = _safe_float(extracted.get("duration_days"), 0)
    mode = _clean(extracted.get("mode"))
    hours = _known_lab_hours(extracted)
    opening = _ack_requirement_thanks(
        extracted, "Thank you for sharing the {domain} training details."
    )
    sentences: list[str] = []
    if toc and topics:
        sentences.append("The topics are what the ToC will follow.")
    elif toc:
        sentences.append("The ToC will follow the requirement you sent.")
    elif topics:
        sentences.append("The topics are in the note you sent.")
    if mode and days and hours and lab:
        sentences.append(
            f"{_ack_article(mode)} {mode} batch of {_ack_day_phrase(days)}, "
            f"at {_ack_hour_phrase(hours, style='lab a day')}, is what the lab cost will use."
        )
    elif mode and days and lab:
        sentences.append(
            f"{_ack_article(mode)} {mode} batch of {_ack_day_phrase(days)} is what the lab cost will use."
        )
    elif days and hours and lab:
        sentences.append(
            f"A batch of {_ack_day_phrase(days)}, at {_ack_hour_phrase(hours, style='lab a day')}, "
            f"is what the lab cost will use."
        )
    elif mode and hours and lab:
        sentences.append(
            f"{mode} delivery, at {_ack_hour_phrase(hours, style='lab a day')}, is what the lab cost will use."
        )
    elif hours and lab:
        sentences.append(f"The lab cost will use {_ack_hour_phrase(hours, style='lab a day')}.")
    elif days and lab:
        sentences.append(f"The lab cost will use a batch of {_ack_day_phrase(days)}.")
    elif mode and lab:
        sentences.append(f"The lab cost will use {mode} delivery.")
    elif lab:
        sentences.append("The lab cost will be prepared from the requirement.")
    elif mode and days and hours:
        sentences.append(
            f"The batch is {mode} for {_ack_day_phrase(days)}, and the lab is {_ack_hour_phrase(hours)}."
        )
    elif mode and days:
        sentences.append(f"The batch is {mode} for {_ack_day_phrase(days)}.")
    elif days and hours:
        sentences.append(
            f"The training runs for {_ack_day_phrase(days)}, and the lab is {_ack_hour_phrase(hours)}."
        )
    elif hours:
        sentences.append(f"The lab is {_ack_hour_phrase(hours)}.")
    elif days:
        sentences.append(f"The training runs for {_ack_day_phrase(days)}.")
    elif mode:
        sentences.append(f"Delivery is {mode}.")
    if noun and toc and lab:
        sentences.append(f"{_ack_named(noun)} will be sent with them for your review.")
    elif noun and toc:
        sentences.append(f"{_ack_named(noun)} will be sent with the ToC for your review.")
    elif noun and lab:
        sentences.append(f"{_ack_named(noun)} will be sent with the lab cost for your review.")
    elif noun:
        sentences.append(f"{_ack_named(noun)} will be sent for your review.")
    paragraphs = [opening]
    work = _ack_paragraph(*sentences)
    if work:
        paragraphs.append(work)
    return paragraphs


_ACK_SHAPES = {
    1: _ack_shape_schedule_first,
    2: _ack_shape_documents_first,
    5: _ack_shape_topics_cover,
    6: _ack_shape_length_first,
    7: _ack_shape_mode_first,
    8: _ack_shape_topics_decide,
}


def _render_professional_ack(
    extracted: Dict[str, Any],
    version_index: int,
    ask_missing: bool = True,
) -> str:
    """One professional version, filled with this requirement's facts."""
    index = version_index % len(_ACK_VERSIONS)
    if index in _RETIRED_ACK_INDEXES:
        raise ValueError("acknowledgement versions 4 and 5 are not used")
    version = _ACK_VERSIONS[index]
    labels = _explicit_request_labels(extracted)
    promise_toc = _ack_should_promise_toc(extracted, labels)
    promise_lab = _lab_is_clahan_managed(extracted)
    noun = _ack_share_noun(version, labels)
    missing = _format_missing_details(extracted) if ask_missing else ""
    shape = _ACK_SHAPES.get(index)
    if shape:
        paragraphs = [_ack_greeting(extracted)]
        paragraphs.extend(paragraph for paragraph in shape(
            extracted, toc=promise_toc, lab=promise_lab, noun=noun,
        ) if paragraph)
        if missing:
            paragraphs.append("Please share:\n" + missing)
    else:
        noted = _ack_noted_sentence(version, extracted)
        thanks = _ack_requirement_thanks(extracted, str(version["thanks"]))
        opening = f"{thanks} {noted}".strip() if noted else thanks
        work = _prepare_sentence(
            version,
            toc=promise_toc,
            lab=promise_lab,
            noun=noun,
            has_facts=bool(noted),
        )
        paragraphs = [_ack_greeting(extracted), opening]
        if missing:
            paragraphs.append("Please share:\n" + missing)
        if work:
            paragraphs.append(work)
    estimate = _lab_estimate_sentence(extracted)
    if estimate:
        paragraphs.append(estimate)
    if version.get("close"):
        paragraphs.append(str(version["close"]))
    paragraphs.append(_reply_signature())
    return "\n\n".join(paragraphs)


def _topics_were_shared(extracted: Dict[str, Any]) -> bool:
    raw = extracted.get("topics") or extracted.get("custom_topics") or ""
    if isinstance(raw, (list, tuple, set)):
        return any(str(item or "").strip() for item in raw)
    return bool(str(raw).strip())


def _client_requested_items_for_reply(extracted: Dict[str, Any]) -> str:
    requested_details = extracted.get("requested_details") or []
    if isinstance(requested_details, (list, tuple, set)):
        request_texts = [str(item or "").lower() for item in requested_details]
        items = []
        checks = [
            (("cv", "resume", "profile"), "CV"),
            (("linkedin", "linked in"), "LinkedIn profile"),
            (("toc", "table of contents", "course agenda", "agenda", "curriculum"), "ToC"),
            (("experience", "implementation"), "relevant experience"),
            (("current location", "location"), "current location"),
            (("availability", "available"), "availability"),
            (("technical call", "slots", "time slots"), "technical call slots"),
            (("commercial", "commercials", "rate", "per hour", "per day"), "commercials"),
            (("software", "hardware", "system requirement"), "software/hardware requirements"),
            (("certification", "certifications"), "certifications"),
        ]
        for keys, label in checks:
            if any(any(key in text for key in keys) for text in request_texts) and label not in items:
                items.append(label)
        if items:
            if len(items) == 1:
                return items[0]
            if len(items) == 2:
                return f"{items[0]} and {items[1]}"
            return f"{', '.join(items[:-1])}, and {items[-1]}"

    haystack = " ".join(
        str(value or "")
        for value in extracted.values()
        if not isinstance(value, (dict, list, tuple, set))
    ).lower()
    items = []
    checks = [
        (("cv", "resume", "profile"), "CV"),
        (("linkedin", "linked in"), "LinkedIn profile"),
        (("toc", "table of contents", "course agenda", "agenda", "curriculum"), "ToC"),
        (("experience", "implementation"), "relevant experience"),
        (("current location", "location"), "current location"),
        (("availability", "available"), "availability"),
        (("technical call", "slots", "time slots"), "technical call slots"),
        (("commercial", "commercials", "rate", "per hour", "per day"), "commercials"),
        (("software", "hardware", "system requirement"), "software/hardware requirements"),
        (("certification", "certifications"), "certifications"),
    ]
    for keys, label in checks:
        if any(key in haystack for key in keys) and label not in items:
            items.append(label)
    if not items:
        items = ["CV", "LinkedIn profile", "requested details"]
    if len(items) == 1:
        return items[0]
    if len(items) == 2:
        return f"{items[0]} and {items[1]}"
    return f"{', '.join(items[:-1])}, and {items[-1]}"


def _has_explicit_profile_request(extracted: Dict[str, Any]) -> bool:
    requested_details = extracted.get("requested_details") or []
    if not isinstance(requested_details, (list, tuple, set)):
        return False
    profile_markers = ("cv", "resume", "profile", "linkedin", "linked in")
    return any(
        any(marker in str(item or "").lower() for marker in profile_markers)
        for item in requested_details
    )


def _client_short_requirement_ack(
    extracted: Dict[str, Any],
    intro: str = "",
    ask_missing: bool = True,
) -> Dict[str, str]:
    # The older details-received intro is not the opening. Every requirement
    # acknowledgement uses one version from the professional pool.
    del intro
    domain = _ack_technology(extracted) or "training"
    index = _ack_variant_index(extracted, "version", len(_ACK_VERSIONS))
    body = _render_professional_ack(extracted, index, ask_missing=ask_missing)
    return {"subject": f"Re: {domain} Trainer Requirement", "body": apply_voice(body, ANNAPURNA)}


def _format_missing_details(extracted: Dict[str, Any]) -> str:
    if _has_explicit_profile_request(extracted):
        return ""

    missing = list(extracted.get("needs_clarification") or [])
    if extracted.get("duration_inferred_from_dates") and "Training duration" not in missing:
        missing.insert(0, "Training duration")
    if (
        extracted.get("duration_inferred_from_dates")
        and not _safe_int(extracted.get("participant_count"), 0)
        and "Participant count" not in missing
    ):
        missing.insert(1, "Participant count")
    if not missing:
        return ""

    lines = [f"- {item}" for item in missing]
    return "\n".join(lines)


def _client_reply_for_requirement(extracted: Dict[str, Any]) -> Dict[str, str]:
    return _client_short_requirement_ack(extracted)


def _proposal_batch_ack_reply(extracted: Dict[str, Any], subject: str) -> Dict[str, str]:
    """Acknowledge a proposal without treating its open details as client omissions."""
    client = _clean(extracted.get("client_name") or "Client").split()[0] or "Client"
    technology = _clean(extracted.get("technology_needed") or extracted.get("technology") or "training")
    participants = _safe_int(extracted.get("participant_count"), 0)
    provider = _clean(extracted.get("cloud_provider"))
    details = []
    if participants:
        details.append(f"{participants} participants")
    if _clean(extracted.get("audience_level")):
        details.append(f"{_clean(extracted.get('audience_level'))} level")
    opening = f"Thank you for sharing the proposed {technology} training batch."
    if details:
        opening += " We have noted " + " and ".join(details) + "."
    documents = []
    if extracted.get("toc_requested"):
        documents.append("day-wise ToC")
    if extracted.get("lab_cost_requested"):
        documents.append(f"{provider.upper()} lab-cost estimate" if provider else "lab-cost estimate")
    requested = " ".join(str(item or "").lower() for item in (extracted.get("requested_details") or []))
    if any(word in requested for word in ("commercial", "pricing", "quote")):
        documents.append("commercial proposal")
    if len(documents) > 2:
        document_text = f"{', '.join(documents[:-1])}, and {documents[-1]}"
    elif len(documents) == 2:
        document_text = f"{documents[0]} and {documents[1]}"
    elif documents:
        document_text = documents[0]
    else:
        document_text = "proposal documents"
    body = (
        f"Dear {client},\n\n"
        f"{opening}\n\n"
        f"We will prepare the {document_text}. The duration, delivery mode, location, and training dates are marked as to be confirmed, so the final day-wise schedule and lab estimate will be updated once those details are finalized.\n\n"
        "Thanks,\nAnnapurna U.\nClahan Technologies"
    )
    return {"subject": f"Re: {subject or technology + ' Training Proposal'}", "body": body}


def _client_full_details_reply(extracted: Dict[str, Any]) -> Dict[str, str]:
    return _client_short_requirement_ack(
        extracted,
        "Thank you for sharing the required details for your training requirement.",
    )


def _client_proceed_ack_reply(extracted: Dict[str, Any], details_later: bool = False) -> Dict[str, str]:
    flow = _requirement_flow_from_email(
        extracted,
        extracted.get("requirement_source_text") or extracted.get("client_requirement_text") or "",
    )
    technology = _ack_technology(extracted)
    if flow == "proposal" and technology.lower().startswith("sailpoint"):
        details = []
        if technology:
            details.append(f"- Technology: {technology}")
        years = _safe_int(extracted.get("min_experience_years"), 0)
        if years:
            details.append(f"- Experience required: {years}+ years")
        audience = _clean(extracted.get("audience_level"))
        if audience and not _is_unconfirmed_value(audience):
            details.append(f"- Participants: {audience}")
        requested = _client_requested_items_for_reply(extracted)
        lab = any("lab" in str(item).lower() for item in (extracted.get("clahan_managed_details") or []))
        requested_line = f"- Trainer details requested: {requested}"
        if lab:
            requested_line += "; lab support availability and associated cost, if applicable"
        details.append(requested_line)
        open_fields = _explicit_open_logistics(extracted) if not details_later else []
        ask = "\n".join(f"- {item}" for item in open_fields)
        body = (
            "Hi,\n\n"
            "Greetings of the day! Thanks for sharing your training requirement.\n\n"
            "We have noted the following from your email:\n"
            + "\n".join(details)
            + ("\n\nPlease share:\n" + ask if ask else "")
            + "\n\nThanks,\nAnnapurna U.\nClahan Technologies"
        )
        return {"subject": f"Re: {technology or 'Training'} Trainer Requirement", "body": body}
    if not details_later and not (extracted.get("needs_clarification") or []):
        return _client_short_requirement_ack(
            extracted,
            "Thank you for sharing the required details for your training requirement.",
        )
    return _client_short_requirement_ack(extracted, ask_missing=not details_later)


def _client_clarification_reply(extracted: Dict[str, Any]) -> Dict[str, str]:
    return _client_short_requirement_ack(extracted)


def _trainer_mail2_details_reply(email_doc: Dict[str, Any]) -> Dict[str, str]:
    trainer_name = _clean(email_doc.get("trainer_name") or email_doc.get("from_name") or "Trainer")
    extracted = email_doc.get("extracted") or {}
    requirement = email_doc.get("requirement") or {}
    domain = _clean(
        email_doc.get("technology")
        or extracted.get("technology_needed")
        or requirement.get("technology_needed")
        or "Training"
    )
    has_client_budget = bool(
        requirement.get("budget_total")
        or requirement.get("budget_per_day")
        or extracted.get("budget_total")
        or extracted.get("budget_per_day")
        or requirement.get("budget")
    )
    raw_requested_details = (
        requirement.get("requested_details")
        or extracted.get("requested_details")
        or []
    )
    requested_details = [_clean(item).lower() for item in raw_requested_details if _clean(item)]
    detail_lines: List[str] = []
    missing_requested_details = [
        _clean(item)
        for item in (email_doc.get("missing_requested_details") or [])
        if _clean(item)
    ]
    slot_followup = any("slot" in item.lower() for item in missing_requested_details)
    reply_text = email_doc.get("classification_body") or email_doc.get("clean_body") or email_doc.get("body") or ""
    cutoff = datetime.now(LOCAL_TZ).replace(tzinfo=None) + timedelta(minutes=15)
    qualifying_starts = sorted(
        option["start"]
        for option in _slot_options_from_text(reply_text)
        if option["start"] > cutoff
    )
    additional_slots_needed = max(0, 3 - len(qualifying_starts))
    additional_slots_word = {1: "one", 2: "two", 3: "three"}.get(
        additional_slots_needed, str(additional_slots_needed)
    )

    def add_detail(label: str) -> None:
        line = f"* {label}"
        if line not in detail_lines:
            detail_lines.append(line)

    if missing_requested_details:
        for item in missing_requested_details:
            if "slot" in item.lower():
                if additional_slots_needed:
                    add_detail(
                        "Exactly three interview/discussion slots total; "
                        f"{additional_slots_word} additional slot"
                        f"{'s' if additional_slots_needed != 1 else ''} needed (date, time, and time zone)"
                    )
                else:
                    add_detail("Select exactly three valid interview/discussion slots (date, time, and time zone)")
            else:
                add_detail(item)
        if slot_followup:
            formatted = ", ".join(
                start.strftime("%d %b %Y %I:%M %p") for start in qualifying_starts
            )
            if additional_slots_needed:
                request_text = (
                    f"Please send {additional_slots_word} additional option"
                    f"{'s' if additional_slots_needed != 1 else ''} in date, time, and time-zone format. "
                    "Keep the qualifying options you already sent; there is no need to resend them."
                )
            else:
                request_text = (
                    "You sent more than three qualifying options. Please choose exactly three and send only those."
                )
            example_lines = _sample_availability_slots().splitlines()
            examples = "\n".join(example_lines[:additional_slots_needed]) if additional_slots_needed else ""
            detail_lines.append(
                f"\nYour reply contains {len(qualifying_starts)} qualifying interview "
                f"slot{'s' if len(qualifying_starts) != 1 else ''}."
                + (f" Recognized start times in IST: {formatted}." if qualifying_starts else "")
                + f"\n{request_text} Any new option must start more than 15 minutes from now. "
                "Check the date, AM/PM, and time zone."
                + (
                    "\nExample format only (please use your actual availability):\n" + examples
                    if examples else ""
                )
            )
    else:
        for item in requested_details:
            if any(token in item for token in ("trainer profile", "profile summary", "trainer details")):
                add_detail("Trainer profile")
            elif any(token in item for token in ("cv", "resume")):
                add_detail("CV/resume")
            elif "linkedin" in item or "linked in" in item:
                add_detail("LinkedIn profile")
            elif any(token in item for token in ("availability", "interview", "slot", "time slot", "schedule")):
                add_detail("Availability / interview slots")
            elif any(token in item for token in ("commercial", "budget", "cost", "charges", "rate")):
                if not has_client_budget:
                    add_detail("Commercial expectation per day/session")
            elif any(token in item for token in ("toc", "proposal", "agenda", "course outline")):
                add_detail("Table of Contents (ToC) / course agenda")
            elif "certification" in item or "certificate" in item:
                add_detail("Relevant certifications")

    if not detail_lines:
        detail_lines = [
            "* Trainer profile",
            "* CV/resume",
            "* LinkedIn profile",
        ]

    def first_value(*keys: str) -> str:
        for source in (requirement, extracted, email_doc):
            for key in keys:
                value = _clean(source.get(key) if isinstance(source, dict) else "")
                if value:
                    return value
        return ""

    training_lines = [f"* Technology: {domain}"]
    detail_fields = [
        ("Training dates", first_value("training_dates", "preferred_dates", "timeline_start")),
        (
            "Duration",
            first_value("duration_text")
            or (
                f"{first_value('duration_days')} days"
                if first_value("duration_days")
                else ""
            ),
        ),
        ("Mode", first_value("mode", "training_mode")),
        ("Audience", first_value("audience_level", "audience")),
        ("Participants", first_value("participant_count", "participants")),
        ("Timings", first_value("timing", "session_timing", "training_time")),
    ]
    for label, value in detail_fields:
        if value:
            training_lines.append(f"* {label}: {value}")

    details_heading = (
        "The training details noted for this proposal are below:"
        if _requirement_is_proposal(requirement)
        else "The confirmed training details are below:"
    )
    body = (
        f"Dear {trainer_name},\n\n"
        f"Thank you for your response. {details_heading}\n\n"
        + "\n".join(training_lines)
        + "\n\n"
        "Please share:\n\n"
        + "\n".join(detail_lines)
        + "\n\n"
        "Regards,\n"
        "Clahan Technologies"
    )
    return {"subject": f"Mail 2 Follow-up - Training Requirement - {domain}", "body": apply_voice(body, ANNAPURNA)}


def _trainer_mail_for_requirement(extracted: Dict[str, Any], requirement_id: str) -> Dict[str, str]:
    # sanitize extracted technology to avoid accidental verb phrases like "conducting a corporate"
    raw_tech = _clean(extracted.get("technology_needed") or extracted.get("technology") or "").strip()
    tech = raw_tech
    if not tech or re.search(r"\bconduct(?:ing|ed)?\b|\blooking for\b|\brequirement for\b", tech, flags=re.IGNORECASE) or len(tech) > 60:
        tech = "Training"
    mode = extracted.get("mode") or "To be confirmed"
    location = extracted.get("location") or "To be confirmed"
    if str(mode).strip().casefold() == str(location).strip().casefold():
        mode = "To be confirmed"

    lines = [
        f"Technology: {tech}",
        f"Mode: {mode}",
        f"Location: {location}",
        f"Audience Level: {extracted.get('audience_level') or 'To be confirmed'}",
        f"Duration: {extracted.get('duration_text') or (str(extracted.get('duration_days')) + ' days' if extracted.get('duration_days') else 'To be confirmed')}",
        f"Timings: {extracted.get('timing') or 'To be confirmed'}",
    ]
    training_dates = extracted.get("training_dates") or extracted.get("preferred_dates") or extracted.get("timeline_start")
    if training_dates:
        lines.append(f"Training Dates: {training_dates}")
    if extracted.get("participant_count"):
        lines.append(f"Participants: {extracted['participant_count']}")
    if extracted.get("cloud_provider"):
        lines.append(f"Cloud Platforms: {extracted['cloud_provider']}")
    if extracted.get("lab_hours_per_day"):
        lab_hours = _safe_float(extracted["lab_hours_per_day"], 0)
        display_hours = str(int(lab_hours)) if lab_hours and lab_hours.is_integer() else str(extracted["lab_hours_per_day"])
        lines.append(f"Lab Access: {display_hours} hours per day")

    # Use a concise, single-render template matching the requested clean version.
    body = (
        "Dear Trainer,\n\n"
        "We have an immediate corporate training requirement and would like to check your interest and availability.\n\n"
        "Requirement Details:\n"
        + "\n".join(f"- {line}" for line in lines)
        + "\n\nPlease share the following details if you are interested and available:\n"
        "- Updated resume/profile\n"
        "- Total experience\n"
        "- Relevant training and hands-on implementation experience\n"
        "- Availability\n"
        "- LinkedIn profile, if available\n\n"
        "Please also confirm:\n"
        "- Relevant certifications, if any\n"
        "- Your commercials (per hour and/or per day; please specify currency)\n"
        "- Lab support availability and associated lab cost, if applicable\n\n"
        "Please share three convenient interview/discussion slots that you are actually available for, "
        "including the date, time, and time zone.\n"
        "Example format only; the sample dates and times below are illustrative, not booked appointments. "
        "Please replace them with your actual availability:\n"
        f"{_sample_availability_slots()}\n\n"
        f"Reference: {requirement_id}\n\n"
        + _reply_signature()
    )
    return {"subject": f"Corporate Training Requirement - {tech}", "body": apply_voice(body, ANNAPURNA)}


def _client_email_status_for_reply(reply: dict) -> dict:
    extracted = _extract_requirement_from_email(
        subject=reply.get("subject") or "",
        body=reply.get("clean_body") or reply.get("raw_body") or reply.get("body") or "",
        sender_email=reply.get("from_email") or reply.get("sender") or "",
        sender_name=reply.get("from_name") or "",
    )
    confidence = _safe_float(extracted.get("confidence"), 0)
    return {
        "status": "received",
        "reply_status": "received",
        "auto_send_eligible": False,
        "confidence": confidence,
        "auto_send_confidence": confidence,
        "extracted": extracted,
    }


async def _auto_send_settings(db: AsyncIOMotorDatabase) -> Dict[str, Any]:
    settings_doc = await _load_admin_settings(db)
    runtime_settings = get_settings()
    client_inbox_cfg = settings_doc.get("clientInboxCfg") or {}
    auto_send_cfg = settings_doc.get("autoSendCfg") or {}
    scheduler_cfg = settings_doc.get("schedulerCfg") or {}

    # The Inbox/Admin switch is persisted in Mongo. Honor an explicit saved
    # choice; use the environment value only for deployments with no saved
    # choice yet.
    enabled_value = client_inbox_cfg.get("autoSendEnabled")
    if enabled_value is None:
        enabled_value = auto_send_cfg.get("enabled")
    if enabled_value is None:
        enabled_value = scheduler_cfg.get("autoSendEnabled")
    enabled = _coerce_bool(enabled_value, bool(runtime_settings.AUTO_SEND_ENABLED))

    threshold_value = client_inbox_cfg.get("autoSendThreshold")
    if threshold_value is None:
        threshold_value = auto_send_cfg.get("threshold")
    if threshold_value is None:
        threshold_value = scheduler_cfg.get("autoSendConfidenceThreshold")
    if threshold_value is None:
        threshold_value = runtime_settings.AUTO_SEND_CONFIDENCE_THRESHOLD

    return {
        "enabled": enabled,
        "threshold": _normalise_threshold(threshold_value, 0.85),
        "mailbox_addresses": _configured_mailbox_addresses(settings_doc),
    }


async def _mark_shortlist_pipeline_mail_sent(
    db: AsyncIOMotorDatabase,
    email_doc: Dict[str, Any],
    mail_type: str,
    sent_at: Optional[datetime] = None,
    requirement_id: str = "",
) -> bool:
    if mail_type != "mail2":
        return False

    effective_requirement_id = requirement_id or email_doc.get("requirement_id") or ""
    trainer_id = email_doc.get("trainer_id") or ""
    if not effective_requirement_id or not trainer_id:
        return False

    now = sent_at or _now()
    result = await db["shortlists"].update_one(
        {"requirement_id": effective_requirement_id, "top_trainers.trainer_id": trainer_id},
        {
            "$set": {
                "top_trainers.$.pipeline_status": "mail2",
                "top_trainers.$.last_mail_type": "mail2",
                "top_trainers.$.last_mail_type_attempted": "mail2",
                "top_trainers.$.last_mail_attempted_at": now,
                "top_trainers.$.last_mailed_at": now,
                "top_trainers.$.last_mail_error": "",
                "updated_at": now,
            }
        },
    )
    if result.matched_count:
        logger.info(
            "Advanced shortlist pipeline to mail2 for requirement=%s trainer=%s",
            effective_requirement_id,
            trainer_id,
        )
    return bool(result.matched_count)


async def _mark_shortlist_trainer_reply_received(
    db: AsyncIOMotorDatabase,
    email_doc: Dict[str, Any],
    *,
    stage: str,
    status: str,
    reply_at: Optional[datetime] = None,
    error: str = "",
) -> bool:
    requirement_id = email_doc.get("requirement_id") or ""
    trainer_id = email_doc.get("trainer_id") or ""
    if not requirement_id or not trainer_id:
        return False

    now = reply_at or _now()
    body = email_doc.get("body_snippet") or email_doc.get("clean_body") or email_doc.get("body") or ""
    # A replayed Gmail message must never move a delivered client handoff
    # backwards to ``details_received``.  Inbox polling can legitimately see
    # the same trainer reply again after the client-slot mail has been sent.
    # Keep the handoff stage authoritative in that case.
    existing = await db["shortlists"].find_one(
        {"requirement_id": requirement_id, "top_trainers.trainer_id": trainer_id},
        {"_id": 0, "top_trainers.$": 1},
    ) or {}
    existing_trainer = (existing.get("top_trainers") or [{}])[0]
    delivered_handoff = bool(existing_trainer.get("client_slots_sent")) or (
        _clean(existing_trainer.get("slot_status")).lower() == "sent_to_client"
    )
    current_stage = _clean(existing_trainer.get("pipeline_status") or existing_trainer.get("status")).lower()
    last_mail_type = _clean(existing_trainer.get("last_mail_type") or existing_trainer.get("last_automation_mail_type")).lower()
    has_interview_details = bool(
        existing_trainer.get("interview_date")
        or existing_trainer.get("interview_at")
        or existing_trainer.get("interview_link")
        or existing_trainer.get("meet_link")
    )
    interview_scheduled = has_interview_details and (
        existing_trainer.get("interview_scheduled") is True
        or current_stage == "interview_scheduled"
        or last_mail_type == "mail4"
        or _clean(existing_trainer.get("slot_status")).lower() == "interview_link_sent"
    )
    downstream_stages = {
        "selected", "rejected", "stopped_selected", "toc_requested", "toc_received_pending",
        "training_confirmed", "po_requested", "client_po_received", "invoice_generated", "invoice_sent",
    }
    if current_stage in downstream_stages:
        next_pipeline_stage = current_stage
    elif interview_scheduled:
        next_pipeline_stage = "interview_scheduled"
    elif delivered_handoff:
        next_pipeline_stage = "slot_booked"
    else:
        next_pipeline_stage = status

    set_fields = {
        "top_trainers.$.pipeline_status": next_pipeline_stage,
        "top_trainers.$.reply_status": "received",
        "top_trainers.$.last_reply_at": now,
        "top_trainers.$.last_reply_email_id": email_doc.get("email_id") or "",
        "top_trainers.$.last_reply_snippet": str(body or "")[:500],
        "top_trainers.$.reply_sentiment": email_doc.get("sentiment") or email_doc.get("reply_sentiment") or "",
        "top_trainers.$.updated_at": now,
        "updated_at": now,
    }
    if stage == "mail1":
        set_fields["top_trainers.$.mail1_replied_at"] = now
    elif stage == "mail2":
        set_fields["top_trainers.$.mail2_replied_at"] = now
        set_fields["top_trainers.$.trainer_details_received"] = True
        set_fields["top_trainers.$.trainer_details_received_at"] = now
    if error:
        set_fields["top_trainers.$.last_mail_error"] = error

    result = await db["shortlists"].update_one(
        {"requirement_id": requirement_id, "top_trainers.trainer_id": trainer_id},
        {"$set": set_fields},
    )
    return bool(result.matched_count)


async def _send_missing_trainer_details_followup(
    db: AsyncIOMotorDatabase,
    *,
    email_doc: Dict[str, Any],
    requirement: Dict[str, Any],
    trainer_state: Dict[str, Any],
    missing_details: List[str],
    now: datetime,
) -> Dict[str, Any]:
    """Send one Mail 2 follow-up for real gaps from a positive Mail 1 reply."""
    requirement_id = _clean(email_doc.get("requirement_id"))
    trainer_id = _clean(email_doc.get("trainer_id"))
    if not requirement_id or not trainer_id:
        return {"success": False, "reason": "missing_requirement_or_trainer_link"}

    # Mail 2 is trainer-only. Thread recovery can occasionally attach a client
    # reply to an older trainer thread, so never trust the linked trainer_id by
    # itself when choosing the recipient.
    recipient_email = _email_address(email_doc.get("from_email") or email_doc.get("sender") or "")
    trainer_email = _email_address(
        trainer_state.get("email")
        or trainer_state.get("trainer_email")
        or trainer_state.get("email_address")
        or ""
    )
    requirement_metadata = requirement.get("metadata") or {}
    client_email = _email_address(
        requirement.get("client_email")
        or requirement.get("contact_email")
        or requirement_metadata.get("client_email")
        or requirement_metadata.get("sender_email")
        or ""
    )
    if client_email and recipient_email == client_email:
        return {
            "success": False,
            "blocked": True,
            "reason": "trainer_followup_recipient_is_client",
            "error": "Trainer-only follow-up blocked because the recipient is the client",
        }
    if trainer_email and recipient_email != trainer_email:
        return {
            "success": False,
            "blocked": True,
            "reason": "trainer_followup_recipient_mismatch",
            "error": "Trainer-only follow-up blocked because the recipient does not match the linked trainer",
        }

    # Ask once for documents. A new reply offering invalid slots needs its
    # own correction, even when we previously asked for a different detail.
    message_filter = {}
    source_message = _current_inbound_message_id(email_doc)
    offered_slots = _slot_reply_intent(email_doc.get("classification_body") or email_doc.get("body"))
    if (source_message and offered_slots in {"unclear_slots", "too_many_slots"}
            and missing_details and all("slot" in item.lower() for item in missing_details)):
        message_filter["source_gmail_message_id"] = source_message
    existing = await db["email_logs"].find_one(
        {
            **message_filter,
            "direction": "outbound",
            "requirement_id": requirement_id,
            "trainer_id": trainer_id,
            "mail_type": {"$in": ["mail2_followup", "mail2followup"]},
        },
        {"_id": 0, "email_id": 1, "status": 1, "sent_at": 1, "error_message": 1},
        sort=[("created_at", -1)],
    )
    if existing and existing.get("status") != "failed":
        return {
            "success": existing.get("status") == "sent",
            "already_attempted": existing.get("status") == "sent",
            "email_id": existing.get("email_id") or "",
            "status": existing.get("status") or "",
            "error": existing.get("error_message") or "",
        }

    clean_missing = list(dict.fromkeys(_clean(item) for item in missing_details if _clean(item)))
    if not clean_missing:
        return {"success": False, "reason": "no_missing_details"}

    # Persist exactly what was missing before the email is sent. This makes the
    # message auditable and ensures any later reply is evaluated against the
    # same one-time request.
    await db["shortlists"].update_one(
        {"requirement_id": requirement_id, "top_trainers.trainer_id": trainer_id},
        {"$set": {
            "top_trainers.$.missing_requested_details": clean_missing,
            "top_trainers.$.pipeline_status": "mail1_replied",
            "top_trainers.$.last_reply_at": now,
            "top_trainers.$.last_reply_email_id": email_doc.get("email_id") or "",
            "top_trainers.$.last_reply_snippet": _clean(email_doc.get("classification_body") or email_doc.get("body"))[:500],
            "top_trainers.$.updated_at": now,
            "updated_at": now,
        }},
    )

    followup_doc = {
        **email_doc,
        "trainer_name": email_doc.get("trainer_name") or trainer_state.get("name") or trainer_state.get("trainer_name"),
        "requirement": requirement,
        "missing_requested_details": clean_missing,
        "email_classification": {"person_type": "trainer", "scenario": "trainer_interested"},
        "office_mail_category": "trainer_interested",
    }
    message = _trainer_mail2_details_reply(followup_doc)
    if await _global_ai_wording_enabled(db):
        rewritten, generation_source = await _client_pipeline_email_body(
            db,
            requirement=requirement,
            workflow="trainer_mail2_followup",
            subject=message["subject"],
            reference_body=message["body"],
            context={
                "trainer_name": followup_doc.get("trainer_name") or "",
                "missing_items": clean_missing,
                "batch_type": "proposal" if _requirement_is_proposal(requirement) else "confirmed",
            },
        )
        message = {**message, "body": rewritten, "generation_source": generation_source}
    else:
        message = {**message, "generation_source": "confirmed_body"}
    # Reuse the standard, idempotent sender but explicitly mark this as the
    # one permitted missing-details follow-up, not the old generic Mail 2.
    send_result = await _send_client_auto_reply(
        db,
        followup_doc,
        message,
        requirement_id,
        mail_type_override="mail2_followup",
    )
    success = bool(send_result.get("success"))
    await db["shortlists"].update_one(
        {"requirement_id": requirement_id, "top_trainers.trainer_id": trainer_id},
        {"$set": {
            "top_trainers.$.pipeline_status": "waiting_reply2" if success else "mail1_replied",
            "top_trainers.$.last_mail_type": "mail2_followup" if success else trainer_state.get("last_mail_type"),
            "top_trainers.$.last_mail_type_attempted": "mail2_followup",
            "top_trainers.$.last_mail_attempted_at": now,
            "top_trainers.$.last_mailed_at": now if success else trainer_state.get("last_mailed_at"),
            "top_trainers.$.last_mail_error": "" if success else _clean(send_result.get("error") or send_result.get("reason")),
            "top_trainers.$.updated_at": now,
            "updated_at": now,
        }},
    )
    return {**send_result, "missing_requested_details": clean_missing, "subject": message["subject"]}


def _money_to_int(raw_amount: Any, suffix: str = "") -> int:
    amount = _safe_float(str(raw_amount or "").replace(",", ""), 0)
    suffix = str(suffix or "").lower()
    if suffix in {"k", "thousand"}:
        amount *= 1000
    elif suffix in {"lakh", "lakhs"}:
        amount *= 100000
    return int(round(amount))


def _trainer_profile_commercial_amounts(trainer: Dict[str, Any]) -> List[int]:
    amounts: List[int] = []
    for key in (
        "commercial_amount",
        "commercial_rate",
        "quoted_amount",
        "quoted_rate",
        "day_rate",
        "rate",
        "trainer_target_rate",
    ):
        amount = _money_to_int(trainer.get(key))
        if amount >= 1000 and amount not in amounts:
            amounts.append(amount)

    for key in (
        "commercials",
        "commercial_text",
        "commercial_details",
        "reply_text",
        "last_reply_snippet",
    ):
        text = trainer.get(key)
        if not text:
            continue
        for amount in _trainer_commercial_amounts(text):
            if amount >= 1000 and amount not in amounts:
                amounts.append(amount)

    return sorted(amounts)


def _requested_trainer_details_for_client(requirement: Dict[str, Any], trainer: Dict[str, Any]) -> str:
    requested = {
        _clean(item).lower()
        for item in (
            requirement.get("requested_details")
            or (requirement.get("extracted") or {}).get("requested_details")
            or []
        )
        if _clean(item)
    }
    if not requested:
        requested = {"trainer profile", "cv", "resume", "linkedin profile", "availability", "commercials"}
    proposal_flow = "proposal" in _clean(
        requirement.get("batch_flow") or requirement.get("batch_type") or requirement.get("requirement_type")
    ).lower()
    if proposal_flow:
        managed_terms = ("commercial", "toc", "course agenda", "day-wise", "lab", "hardware", "software")
        requested = {item for item in requested if not any(term in item for term in managed_terms)}

    def wanted(*needles: str) -> bool:
        return any(any(needle in item for needle in needles) for item in requested)

    def first_value(*keys: str) -> str:
        for key in keys:
            value = trainer.get(key)
            if isinstance(value, list):
                text = ", ".join(_clean(item) for item in value if _clean(item))
            else:
                text = _clean(value)
            if text:
                return text
        return ""

    def clean_reply_text(value: str) -> str:
        text = _strip_quoted_email_history(_clean(value))
        lines = []
        for line in text.splitlines():
            stripped = _clean(line)
            if not stripped or stripped.startswith(">"):
                continue
            if re.search(r"(?i)\b(dear|regards),?\s*(clahan|team|trainer|megha|mohit)?\b", stripped):
                continue
            lines.append(stripped)
        return "\n".join(lines).strip()

    reply_detail_text = clean_reply_text(
        first_value("details_reply_text", "trainer_details_text", "mail1_reply_text", "mail2_reply_text", "reply_text", "last_reply_snippet")
    )

    def extract_links(text: str) -> List[str]:
        links = re.findall(r"https?://[^\s<>)]+", text or "", flags=re.IGNORECASE)
        cleaned: List[str] = []
        for link in links:
            clean_link = link.rstrip(".,;:")
            if clean_link not in cleaned:
                cleaned.append(clean_link)
        return cleaned

    def linkedin_link(text: str) -> str:
        return linkedin_profile_url(text)

    def reply_lines(*needles: str, limit: int = 3) -> str:
        matches: List[str] = []
        for line in reply_detail_text.splitlines():
            text = _clean(line)
            if not text:
                continue
            lower = text.lower()
            if any(needle in lower for needle in needles):
                matches.append(text)
            if len(matches) >= limit:
                break
        return "; ".join(matches)

    lines: List[str] = []
    trainer_name = _clean(trainer.get("name") or trainer.get("trainer_name"))
    if trainer_name:
        lines.append(f"- Trainer: {trainer_name}")
    if wanted("trainer profile", "profile"):
        resume = first_value("resume_url", "resume_link", "cv_url", "cv_link", "resume_filename", "source_file")
        if resume:
            lines.append(f"- Trainer profile/CV: attached/shared ({resume})")
        else:
            lines.append("- Trainer profile/CV: attached/shared for review")
    if wanted("cv", "resume"):
        resume = first_value("resume_url", "resume_link", "cv_url", "cv_link", "resume_filename", "source_file")
        if resume:
            resume_line = f"- CV/resume: attached/shared ({resume})"
            if resume_line not in lines:
                lines.append(resume_line)
    if wanted("linkedin", "linked in"):
        linkedin = next((link for key in ("linkedin", "linkedin_url", "linkedin_profile")
                         if (link := linkedin_profile_url(trainer.get(key)))), "") or linkedin_link(reply_detail_text)
        if linkedin:
            lines.append(f"- LinkedIn profile: {linkedin}")
    if wanted("availability", "available", "slot"):
        availability = first_value("availability", "available_dates", "availability_text")
        if availability:
            lines.append(f"- Availability: {clean_reply_text(availability)[:300]}")
    if wanted("commercial", "rate"):
        amounts = _trainer_profile_commercial_amounts(trainer)
        commercial_text = first_value("commercials", "commercial_text", "commercial_details") or reply_lines("commercial", "rate", "charges", "fee", "inr", "rs", "₹")
        if amounts:
            lines.append("- Commercials: " + ", ".join(f"INR {amount:,.0f} per day/session" for amount in amounts))
        elif commercial_text:
            lines.append(f"- Commercials: {commercial_text[:400]}")
    if wanted("toc", "agenda", "curriculum"):
        toc = first_value("toc_reply_text", "toc_text", "toc", "course_agenda", "agenda")
        if toc:
            lines.append(f"- ToC/course agenda: {toc[:800]}")
    if wanted("certification"):
        certifications = first_value("certifications", "certification")
        if certifications:
            lines.append(f"- Certifications: {certifications}")
    return "\n".join(lines)


def _trainer_commercial_amounts(text: Any) -> List[int]:
    reply_text = _strip_quoted_email_history(text)
    if not reply_text:
        return []

    rupee = re.escape(chr(0x20B9))
    amounts: List[int] = []
    range_pattern = (
        rf"(?:INR|Rs\.?|{rupee}|commercials?|rates?|charges?|fees?|cost)?\D{{0,30}}"
        r"([0-9][0-9,]*(?:\.\d+)?)\s*(k|thousand|lakh|lakhs)?\s*(?:-|to|–|—)\s*"
        r"([0-9][0-9,]*(?:\.\d+)?)\s*(k|thousand|lakh|lakhs)?"
    )
    patterns = [
        (rf"(?:INR|Rs\.?|{rupee})\s*([0-9][0-9,]*(?:\.\d+)?)\s*(k|thousand|lakh|lakhs)?", False),
        (r"\b(?:commercials?|rates?|charges?|fees?|cost)\b\D{0,80}([0-9][0-9,]*(?:\.\d+)?)\s*(k|thousand|lakh|lakhs)?", False),
        (r"([0-9][0-9,]*(?:\.\d+)?)\s*(k|thousand|lakh|lakhs)?\s*(?:/-)?\s*(?:per\s*(?:day|session)|/day|/session)", True),
    ]
    contextual_line = re.compile(r"\b(?:commercials?|rates?|charges?|fees?|cost)\b", flags=re.IGNORECASE)
    for line in reply_text.splitlines():
        line_has_money_context = bool(contextual_line.search(line))
        for match in re.finditer(range_pattern, line, flags=re.IGNORECASE):
            suffix = match.group(4) or match.group(2)
            for raw_amount, raw_suffix in ((match.group(1), suffix), (match.group(3), suffix)):
                amount = _money_to_int(raw_amount, raw_suffix)
                if amount >= 1000 and amount not in amounts:
                    amounts.append(amount)
        for pattern, requires_context in patterns:
            for match in re.finditer(pattern, line, flags=re.IGNORECASE):
                if requires_context and not line_has_money_context:
                    continue
                amount = _money_to_int(match.group(1), match.group(2) if len(match.groups()) > 1 else "")
                if amount >= 1000 and amount not in amounts:
                    amounts.append(amount)
    return amounts


def _client_budget_amounts(text: Any) -> List[int]:
    reply_text = _strip_quoted_email_history(text)
    if not reply_text:
        return []

    rupee = re.escape(chr(0x20B9))
    amounts: List[int] = []
    budget_context = re.compile(r"\b(?:budget|commercials?|rates?|charges?|fees?|cost)\b", flags=re.IGNORECASE)
    patterns = [
        (rf"(?:INR|Rs\.?|{rupee})\s*([0-9][0-9,]*(?:\.\d+)?)\s*(k|thousand|lakh|lakhs)?", False),
        (r"\b(?:budget|commercials?|rates?|charges?|fees?|cost)\b\D{0,30}([0-9][0-9,]*(?:\.\d+)?)\s*(k|thousand|lakh|lakhs)?", False),
        (r"([0-9][0-9,]*(?:\.\d+)?)\s*(k|thousand|lakh|lakhs)?\s*(?:/-)?\s*(?:per\s*(?:day|session|hour|hr)|/day|/session|/hour|/hr)?", True),
    ]
    for line in reply_text.splitlines():
        line_has_budget_context = bool(budget_context.search(line))
        for pattern, requires_context in patterns:
            for match in re.finditer(pattern, line, flags=re.IGNORECASE):
                if requires_context and not line_has_budget_context:
                    continue
                amount = _money_to_int(match.group(1), match.group(2) if len(match.groups()) > 1 else "")
                if amount >= 1000 and amount not in amounts:
                    amounts.append(amount)
    return amounts


def _commercial_unit(text: Any) -> str:
    reply_text = _strip_quoted_email_history(text).lower()
    if re.search(r"\b(?:per\s*(?:hour|hr)|/hour|/hr)\b", reply_text):
        return "hour"
    return "day"


def _trainer_rate_from_client_budget(client_budget: float) -> float:
    raw_rate = max(float(client_budget or 0) * 0.70, 0)
    if raw_rate <= 0:
        return 0
    # Present trainer offers in whole-thousand commercial bands while ensuring
    # the trainer's approved 70% share is never rounded down.
    return int(math.ceil(raw_rate / 1000.0) * 1000)


def _client_rate_from_trainer_rate(trainer_rate: float) -> float:
    trainer_rate = float(trainer_rate or 0)
    return trainer_rate / 0.70 if trainer_rate > 0 else 0


def _client_budget_from_requirement(requirement: Dict[str, Any]) -> float:
    return _safe_float(
        requirement.get("client_budget_per_day")
        or requirement.get("budget_per_day")
        or requirement.get("budget"),
        0.0,
    )


def _trainer_target_from_requirement(requirement: Dict[str, Any]) -> float:
    target = _safe_float(
        requirement.get("trainer_visible_budget_per_session")
        or requirement.get("trainer_requested_budget_per_session"),
        0.0,
    )
    if not target:
        target = _trainer_rate_from_client_budget(_client_budget_from_requirement(requirement))
    return target


def _client_rate_for_trainer_quote(trainer_rate: float, requirement: Dict[str, Any], trainer: Optional[Dict[str, Any]] = None) -> float:
    trainer_rate = float(trainer_rate or 0)
    if trainer_rate <= 0:
        return 0
    flow_value = _clean(
        requirement.get("batch_flow")
        or requirement.get("batch_type")
        or requirement.get("requirement_type")
        or requirement.get("pipeline_target")
    ).lower()
    if "proposal" in flow_value:
        target = _clean(requirement.get("pipeline_target") or requirement.get("pipeline_page")).lower().strip("/")
        if target == "shortlist":
            from shared.commercial_policy import shortlist_proposal_offer
            return shortlist_proposal_offer(requirement, trainer).get("client_daily_rate", 0.0)
        return trainer_rate * 1.30
    client_budget = _client_budget_from_requirement(requirement)
    trainer_target = _trainer_target_from_requirement(requirement)
    if client_budget and trainer_target and trainer_rate <= trainer_target:
        return client_budget
    if client_budget and trainer_target and trainer_rate > trainer_target:
        return trainer_rate * 1.30
    # Confirmed batches split the final client commercial 70/30 between
    # trainer and Clahan. Convert the trainer's 70% share back to the
    # client-facing total; proposal pricing keeps its separate 30% markup.
    return _client_rate_from_trainer_rate(trainer_rate)


def _trainer_commercial_matches_requirement(amounts: List[int], requirement: Dict[str, Any]) -> bool:
    if not amounts:
        return False
    trainer_budget = _trainer_target_from_requirement(requirement)
    return bool(trainer_budget and min(amounts) <= trainer_budget)


def _trainer_budget_amounts_from_requirement(requirement: Dict[str, Any]) -> List[int]:
    trainer_budget = _safe_float(
        requirement.get("trainer_visible_budget_per_session")
        or requirement.get("trainer_requested_budget_per_session"),
        0.0,
    )
    if not trainer_budget:
        client_budget = _safe_float(
            requirement.get("client_budget_per_day")
            or requirement.get("budget_per_day")
            or requirement.get("budget"),
            0.0,
        )
        trainer_budget = _trainer_rate_from_client_budget(client_budget)
    return [int(round(trainer_budget))] if trainer_budget >= 1000 else []


def _find_shortlist_trainer(shortlist: Dict[str, Any], trainer_id: str) -> Dict[str, Any]:
    for trainer in shortlist.get("top_trainers") or []:
        if str(trainer.get("trainer_id") or "") == str(trainer_id or ""):
            return trainer
    return {}


async def _find_active_slot_context_by_trainer_email(
    db: AsyncIOMotorDatabase,
    trainer_email: str,
) -> Tuple[str, str, Dict[str, Any], Dict[str, Any]]:
    email = _email_address(trainer_email)
    if not email:
        return "", "", {}, {}
    shortlist = await db["shortlists"].find_one(
        {
            "top_trainers": {
                "$elemMatch": {
                    "$or": [
                        {"email": {"$regex": f"^{re.escape(email)}$", "$options": "i"}},
                        {"trainer_email": {"$regex": f"^{re.escape(email)}$", "$options": "i"}},
                    ],
                    "pipeline_status": {"$in": ["slot_booked", "details_received", "waiting_reply3"]},
                }
            }
        },
        {"_id": 0},
        sort=[("updated_at", -1), ("created_at", -1)],
    )
    if not shortlist:
        return "", "", {}, {}
    for trainer in shortlist.get("top_trainers") or []:
        trainer_addr = _email_address(trainer.get("email") or trainer.get("trainer_email"))
        if trainer_addr == email:
            status = _clean(trainer.get("pipeline_status") or trainer.get("slot_status")).lower()
            if status in {"slot_booked", "details_received", "waiting_reply3", "sent_to_client", "clarification_sent"}:
                return _clean(shortlist.get("requirement_id")), _clean(trainer.get("trainer_id")), shortlist, trainer
    return "", "", {}, {}


def _client_name_from_context(requirement: Dict[str, Any], shortlist: Dict[str, Any]) -> str:
    for source in (requirement, shortlist):
        for key in ("client_name", "client_company", "company_name"):
            value = _clean(source.get(key))
            if value and "@" not in value and value.lower() not in {"client", "unknown", "none"}:
                return value
        email_value = _email_address(source.get("client_email") or source.get("email") or "")
        if email_value:
            inferred = _extract_person_name_from_local_part(email_value.split("@", 1)[0])
            if inferred:
                return inferred
    return "Team"


async def _client_email_from_context(
    db: AsyncIOMotorDatabase,
    requirement_id: str,
    trainer_email: str,
    requirement: Dict[str, Any],
    shortlist: Dict[str, Any],
) -> str:
    for source in (requirement, shortlist):
        for key in ("client_email", "contact_email", "from_email"):
            value = _email_address(source.get(key))
            if value and "@" in value and value != trainer_email:
                return value

    query = {
        "requirement_id": requirement_id,
        "from_email": {"$exists": True, "$nin": ["", None, trainer_email]},
        "$or": [
            {"email_classification.person_type": "corporate_client"},
            {"extracted.is_training_request": True},
            {"is_training_request": True},
        ],
    }
    client_doc = await db["client_emails"].find_one(
        query,
        {"_id": 0, "from_email": 1, "extracted": 1},
        sort=[("created_at", 1), ("received_at", 1)],
    )
    if client_doc:
        value = _email_address(client_doc.get("from_email"))
        if value and "@" in value and value != trainer_email:
            return value
    return ""


def _trainer_commercial_body(
    requirement: Dict[str, Any],
    shortlist: Dict[str, Any],
    trainer: Dict[str, Any],
    client_rates: List[int],
) -> Dict[str, str]:
    technology = _clean(
        requirement.get("technology_needed")
        or requirement.get("technology")
        or requirement.get("domain")
        or shortlist.get("technology_needed")
        or "training"
    )
    if technology.strip().lower() == "devops":
        technology = "DevOps"
    trainer_name = _clean(trainer.get("name") or trainer.get("trainer_name")) or "Trainer"
    client_name = _client_name_from_context(requirement, shortlist)
    certifications = trainer.get("certifications") or []
    if isinstance(certifications, list):
        certifications_text = ", ".join(_clean(item) for item in certifications if _clean(item))
    else:
        certifications_text = _clean(certifications)
    skills = trainer.get("skills") or []
    if isinstance(skills, list):
        skills_text = ", ".join(_clean(item) for item in skills[:8] if _clean(item))
    else:
        skills_text = _clean(skills)
    def _client_safe_profile(value: Any) -> str:
        text = _clean(value)
        if not text:
            return ""
        text = re.sub(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\b(?:email|e-mail|phone|mobile|contact)\s*[:\-]?\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\b\d{10,}\b", "", text)
        text = re.sub(r"\s{2,}", " ", text).strip()
        return text[:900].strip()

    def _fallback_toc() -> str:
        source_topics = (
            requirement.get("topics")
            or requirement.get("scope")
            or requirement.get("requested_topics")
            or requirement.get("extracted", {}).get("topics")
            or shortlist.get("topics")
            or []
        )
        if isinstance(source_topics, str):
            topics = [part.strip(" -") for part in re.split(r"[,;\n]+", source_topics) if part.strip(" -")]
        elif isinstance(source_topics, list):
            topics = [_clean(item) for item in source_topics if _clean(item)]
        else:
            topics = []
        if not topics and skills_text:
            topics = [part.strip() for part in skills_text.split(",") if part.strip()]
        topics = topics[:8] or [technology]
        return "\n".join(f"- {item}" for item in topics)

    profile_text = _client_safe_profile(
        trainer.get("profile_summary")
        or trainer.get("trainer_profile")
        or trainer.get("profile")
        or trainer.get("summary")
    )
    toc_text = _clean(
        trainer.get("toc_reply_text")
        or trainer.get("toc_text")
        or trainer.get("toc")
        or trainer.get("course_agenda")
        or trainer.get("agenda")
    )

    duration_days = _safe_int(
        requirement.get("duration_days")
        or requirement.get("commercial_working_days")
        or requirement.get("number_of_days"),
        0,
    )
    rate_lines_list = []
    for amount in client_rates:
        line = f"- INR {amount:,.0f} per day/session"
        if duration_days > 1:
            line += f" x {duration_days} days = INR {amount * duration_days:,.0f} total"
        rate_lines_list.append(line)
    rate_lines = "\n".join(rate_lines_list)
    details = [
        f"- Trainer: {trainer_name}",
        f"- Technology: {technology}",
    ]
    if certifications_text:
        details.append(f"- Certifications: {certifications_text}")
    if skills_text:
        details.append(f"- Core strengths: {skills_text}")
    profile_lines = []
    if profile_text:
        profile_lines.append("Trainer Profile Summary")
        profile_lines.append(profile_text)
    elif skills_text or certifications_text:
        profile_lines.append("Trainer Profile Summary")
        profile_lines.append("A suitable trainer profile is available for client review, with relevant delivery experience aligned to the requested technology.")
    requested_text = " ".join(
        _clean(item).lower()
        for item in (
            requirement.get("requested_details")
            or (requirement.get("extracted") or {}).get("requested_details")
            or []
        )
    )
    wants_toc = bool(re.search(r"\b(?:toc|table of contents?|course agenda|curriculum|syllabus)\b", requested_text))
    toc_lines = []
    if toc_text:
        toc_lines.append("Proposed ToC / Course Agenda")
        toc_lines.append(toc_text)
    elif wants_toc:
        toc_lines.append("Proposed ToC / Course Agenda")
        toc_lines.append(_fallback_toc())

    subject = f"Shortlisted Trainer Profile - {technology}"
    extra_sections = ""
    if profile_lines:
        extra_sections += "\n\n" + "\n".join(profile_lines)
    if toc_lines:
        extra_sections += "\n\n" + "\n".join(toc_lines)
    spoken = client_name if client_name and str(client_name).lower() not in {"client", "team"} else ""
    hello = f"Hello {spoken}," if spoken else "Hello,"
    body = apply_voice(
        f"{hello}\n\n"
        f"Trainer {trainer_name} has shared the details and commercials for the {technology} requirement.\n\n"
        "Trainer summary:\n"
        f"{chr(10).join(details)}\n\n"
        "Commercials for your review:\n"
        f"{rate_lines}"
        f"{extra_sections}\n\n"
        "Please review and let us know if we should go ahead with this trainer.\n\n"
        "Thanks,\nAnnapurna U.\nClahan Technologies",
        ANNAPURNA,
    )
    return {"subject": subject, "body": body}


def _trainer_budget_negotiation_message(
    trainer: Dict[str, Any],
    requirement: Dict[str, Any],
    shortlist: Dict[str, Any],
    client_budget: int,
    target_amount: int,
    unit: str,
) -> Dict[str, str]:
    technology = _clean(
        requirement.get("technology_needed")
        or requirement.get("technology")
        or requirement.get("domain")
        or shortlist.get("technology_needed")
        or "the training requirement"
    )
    trainer_name = _clean(trainer.get("name") or trainer.get("trainer_name")) or "Trainer"
    unit_text = "per hour" if unit == "hour" else "per day"
    subject = f"Re: Training Requirement - {technology} | Commercial Discussion"
    body = apply_voice(
        f"Hello {trainer_name},\n\n"
        f"Thanks for sharing your commercial for the {technology} requirement.\n\n"
        f"Please confirm if you can do INR {target_amount:,.0f} {unit_text}. Once you confirm, we will take this to the client.\n\n"
        "Thanks,\nAnnapurna U.\nClahan Technologies",
        ANNAPURNA,
    )
    return {"subject": subject, "body": body}


def _commercial_negotiation_reply_intent(text: Any, target_amount: int = 0) -> str:
    reply_text = _strip_quoted_email_history(text)
    lower = reply_text.lower()
    if not lower:
        return "unknown"

    negative_patterns = (
        r"\b(?:not|can't|cannot|cant|unable)\b.{0,40}\b(?:accept|agree|proceed|work|workable|possible|ok|okay)\b",
        r"\b(?:not\s+possible|not\s+workable|not\s+okay|not\s+ok|cannot\s+do|can't\s+do|cant\s+do)\b",
        r"\b(?:decline|declined|reject|rejected|no\s+thanks|commercials?\s+are\s+fixed|rate\s+is\s+fixed)\b",
    )
    if any(re.search(pattern, lower, flags=re.IGNORECASE) for pattern in negative_patterns):
        return "rejected"

    amounts = _trainer_commercial_amounts(reply_text)
    if amounts and target_amount > 0:
        return "accepted" if min(amounts) <= target_amount else "counter_offer"

    acceptance_patterns = (
        r"\bi\s+(?:accept|agree|confirm)\b",
        r"\b(?:accepted|agreed|confirmed)\b",
        r"\baccept(?:ed)?\s+(?:the\s+)?same\b",
        r"\b(?:same\s+is\s+fine|same\s+works|this\s+is\s+fine|this\s+works)\b",
        r"\b(?:ok|okay|sure|yes)\b.{0,40}\b(?:proceed|confirm|accept|agree|workable|fine)\b",
        r"\b(?:workable|fine\s+with\s+me|good\s+to\s+go|let'?s\s+proceed)\b",
    )
    if any(re.search(pattern, lower, flags=re.IGNORECASE) for pattern in acceptance_patterns):
        return "accepted"

    if amounts:
        return "counter_offer"
    return "unknown"


def _client_same_commercial_acceptance(text: Any) -> bool:
    reply_text = _strip_quoted_email_history(text)
    lower = reply_text.lower()
    if not lower:
        return False

    rejection_patterns = (
        r"\b(?:not|cannot|can't|cant|unable)\b.{0,40}\b(?:accept|approve|agree|proceed|work|ok|okay|fine)\b",
        r"\b(?:not\s+approved|not\s+accepted|not\s+okay|not\s+ok|not\s+fine|too\s+high|reduce|negotiate)\b",
    )
    if any(re.search(pattern, lower, flags=re.IGNORECASE) for pattern in rejection_patterns):
        return False

    acceptance_patterns = (
        r"\b(?:same|shared|quoted|mentioned|given|current)\s+(?:commercials?|rates?|charges?|fees?|cost|amount|quote)\b.{0,80}\b(?:accept(?:ed)?|approv(?:e|ed)|agree(?:d)?|confirm(?:ed)?|ok(?:ay)?|fine|work(?:s|able)?|proceed)\b",
        r"\b(?:accept(?:ed)?|approv(?:e|ed)|agree(?:d)?|confirm(?:ed)?|ok(?:ay)?|fine|work(?:s|able)?|proceed)\b.{0,80}\b(?:same|shared|quoted|mentioned|given|current)\s+(?:commercials?|rates?|charges?|fees?|cost|amount|quote)\b",
        r"\b(?:same\s+is\s+fine|same\s+works|same\s+accepted|same\s+approved|same\s+commercials?\s+(?:ok|okay|fine|accepted|approved|workable))\b",
        r"\b(?:go\s+ahead|please\s+proceed|we\s+can\s+proceed|proceed\s+with\s+(?:this|the)\s+trainer)\b",
    )
    return any(re.search(pattern, lower, flags=re.IGNORECASE) for pattern in acceptance_patterns)


def _trainer_initial_reply_intent(text: Any) -> str:
    reply_text = _strip_quoted_email_history(text)
    lower = reply_text.lower()
    if not lower:
        return "unknown"
    negative_patterns = (
        r"\b(?:not|no)\b.{0,35}\b(?:interested|intersted|available|avaliable|possible|able|free)\b",
        r"\b(?:unavailable|unavaliable|decline|declined|reject|rejected|no\s+thanks)\b",
        r"\bsorry\b.{0,45}\b(?:not|can't|cannot|cant|unable)\b",
    )
    if any(re.search(pattern, lower, flags=re.IGNORECASE) for pattern in negative_patterns):
        return "declined"
    positive_patterns = (
        r"\b(?:interested|available|yes|ok|okay|sure|confirm|can\s+do|will\s+do)\b",
    )
    if any(re.search(pattern, lower, flags=re.IGNORECASE) for pattern in positive_patterns):
        return "interested"
    return "unknown"


def _trainer_resume_attachment_present(email_doc: Optional[Dict[str, Any]] = None) -> bool:
    email_doc = email_doc or {}
    # A profile already held in the trainer record is just as authoritative as
    # a newly attached CV.  Do not ask a shortlisted trainer to resend it.
    for profile in email_doc.get("attachment_profiles") or []:
        if not isinstance(profile, dict):
            continue
        if any(_clean(profile.get(key)) for key in (
            "resume_url", "resume_link", "cv_url", "cv_link", "resume_filename",
            "source_file", "profile", "trainer_profile", "resume", "resume_text",
        )) or profile.get("profile_document_present"):
            return True
    # Receiving the requested document and extracting claims from it are
    # separate concerns. A bounded, safely captured CV/profile file satisfies
    # the document handoff even when profile extraction is delayed or fails.
    for attachment in email_doc.get("attachments") or []:
        if not isinstance(attachment, dict) or not attachment.get("safe_client_scope"):
            continue
        filename = str(attachment.get("filename") or "").strip().lower()
        filename_words = re.sub(r"[^a-z0-9]+", " ", filename)
        if filename.endswith((".pdf", ".doc", ".docx", ".rtf", ".odt")) and re.search(
            r"\b(?:cv|resume|profile|biodata)\b", filename_words
        ):
            return True
    return False


def _requested_detail_matches_category(detail: Any, key: str) -> bool:
    text = _clean(detail).lower()
    if not text:
        return False
    if key == "cv" and re.search(r"\b(?:linkedin|linked\s*in)\b", text):
        return False
    checks = {
        "cv": r"\b(?:cv|resume|trainer profile|client profile|updated profile|trainer biodata|biodata)\b",
        "linkedin": r"\b(?:linkedin|linked\s*in)\b",
        "experience": r"\b(?:experience|implementation|hands[-\s]?on|batches delivered|trainings delivered|similar trainings?|experience letter|employment letter)\b",
        "certifications": r"\b(?:certification|certifications|certificate|certified|graduation|degree|education|educational qualification)\b",
        "current_location": r"\b(?:current location|trainer location|consultant location|location)\b",
        "availability": r"\b(?:availability|available|dates?|timings?|schedule|free)\b",
        "technical_slots": r"\b(?:technical call|available time slots|interview slots|discussion slots)\b",
        "training_dates": r"\b(?:available dates for training|training dates availability|dates for training|training dates)\b",
        "commercials": r"\b(?:commercial|commercials|per hour|per day|rate|charges|budget|cost|fee|fees)\b",
        "certification_cost": r"\b(?:certification cost|certificate cost)\b",
        "toc": r"\b(?:toc|table of content|table of contents|day[-\s]?wise|course agenda|curriculum|syllabus|scope of the delivery)\b",
        "similar_batches": r"\b(?:batches delivered|number of similar batches|similar batches)\b",
        "similar_clients": r"\b(?:client names|similar trainings were delivered|similar clients)\b",
        "hardware": r"\b(?:system requirement|system requirements|hardware)\b",
        "software": r"\b(?:software required|required software|software)\b",
    }
    pattern = checks.get(key)
    return bool(pattern and re.search(pattern, text, flags=re.IGNORECASE))


def _trainer_detail_evidence_doc(
    email_doc: Optional[Dict[str, Any]] = None,
    trainer_state: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    email_doc = email_doc or {}
    trainer_state = trainer_state or {}
    text_values: List[str] = []
    for source in (trainer_state, email_doc):
        if not isinstance(source, dict):
            continue
        for key in (
            "classification_body",
            "clean_body",
            "body",
            "body_snippet",
            "details_reply_text",
            "trainer_details_text",
            "mail1_reply_text",
            "mail2_reply_text",
            "reply_text",
            "last_reply_snippet",
            "linkedin",
            "linkedin_url",
            "linkedin_profile",
            "availability",
            "available_dates",
            "availability_text",
            "commercials",
            "commercial_text",
            "commercial_details",
            "current_location",
            "location",
            "certifications",
            "certification",
            "toc_reply_text",
            "toc_text",
            "toc",
            "course_agenda",
            "agenda",
        ):
            value = source.get(key)
            if isinstance(value, list):
                value = ", ".join(_clean(item) for item in value if _clean(item))
            value = _clean(value)
            if value:
                text_values.append(value)

    attachments = list(email_doc.get("attachments") or [])
    profiles = list(email_doc.get("attachment_profiles") or [])
    if any(_clean(trainer_state.get(key)) for key in (
        "resume_url", "resume_link", "cv_url", "cv_link", "resume_filename",
        "source_file", "profile", "trainer_profile", "resume", "resume_text",
    )):
        profiles.append({
            "source": "shortlist",
            "profile_document_present": True,
            "resume_url": trainer_state.get("resume_url") or trainer_state.get("cv_url"),
            "resume_filename": trainer_state.get("resume_filename") or trainer_state.get("source_file"),
            "profile": trainer_state.get("profile") or trainer_state.get("trainer_profile") or trainer_state.get("resume"),
        })

    combined = {
        **email_doc,
        "classification_body": "\n".join(dict.fromkeys(text_values)),
        "clean_body": "\n".join(dict.fromkeys(text_values)),
        "attachments": attachments,
        "attachment_profiles": profiles,
    }
    return combined


def _linkedin_profile_url(value: Any) -> str:
    """Return a supplied personal LinkedIn URL, never a bare mention."""
    return linkedin_profile_url(value)


def _trainer_has_linkedin_profile(reply_text: Any, email_doc: Optional[Dict[str, Any]] = None) -> bool:
    """LinkedIn is complete only when an actual profile URL was supplied."""
    sources: List[Any] = [reply_text]
    for source in (email_doc or {},):
        if not isinstance(source, dict):
            continue
        sources.extend(source.get(key) for key in ("linkedin", "linkedin_url", "linkedin_profile"))
        for profile in source.get("attachment_profiles") or []:
            if isinstance(profile, dict):
                sources.extend(profile.get(key) for key in ("linkedin", "linkedin_url", "linkedin_profile"))
    return any(_linkedin_profile_url(value) for value in sources)


def _trainer_missing_requested_details(
    text: Any,
    requirement: Optional[Dict[str, Any]] = None,
    email_doc: Optional[Dict[str, Any]] = None,
) -> List[str]:
    reply_text = _strip_quoted_email_history(text)
    lower = reply_text.lower()
    requirement = requirement or {}
    proposal_flow = _requirement_is_proposal(requirement)
    commercial_only = proposal_flow and _is_commercial_only_reply(reply_text)
    if not lower:
        return ["Updated CV / Trainer Profile", "LinkedIn Profile", "Relevant training and implementation experience", "Availability"]
    source = " ".join(
        _clean(requirement.get(key))
        for key in ("client_request", "requirement_text", "original_email_body", "email_body", "raw_email", "description")
    ).lower()
    raw_requested_details = requirement.get("requested_details") or (requirement.get("metadata") or {}).get("requested_details") or []
    if not isinstance(raw_requested_details, (list, tuple, set)):
        raw_requested_details = [raw_requested_details] if _clean(raw_requested_details) else []
    requested_details = [_clean(item) for item in raw_requested_details if _clean(item)]
    explicit_requests = " ".join(requested_details).lower()
    has_explicit_requests = bool(requested_details)
    request_context = f"{explicit_requests} {source}".strip()
    technology = _clean(requirement.get("technology_needed") or requirement.get("technology") or requirement.get("domain") or "training")
    requested = [
        ("cv", "Updated CV / Trainer Profile", r"\b(?:cv|resume|trainer profile|client profile|profile attached|attached profile|attached my profile|updated profile|attachment|attached)\b"),
        ("linkedin", "LinkedIn Profile", r"linkedin\.com|linked\s*in|linkedin profile|linkedin"),
        ("experience", f"{technology} implementation and training experience", r"\b(?:experience|implementation|hands[-\s]?on|training experience|trained|delivered|worked on|years?|yrs?)\b"),
        ("certifications", "Relevant certifications", r"\b(?:certification|certifications|certified|certificate|not certified|no certification|none)\b"),
        ("current_location", "Current Location", r"\b(?:current location|location|based in|from|pune|mumbai|bangalore|bengaluru|hyderabad|chennai|delhi|noida|gurgaon|remote|onsite)\b"),
        ("availability", "Availability", r"\b(?:available|availability|slots?|dates?|timings?|schedule|free|can join|can take|from|to|weekdays|weekends|morning|afternoon|evening)\b"),
        ("technical_slots", "Available time slots for technical call", r"\b(?:slot|slots|technical call|discussion|interview|am|pm|ist|available)\b"),
        ("training_dates", "Available dates for training", r"\b(?:available|availability|dates?|from|start|can start|training)\b"),
        ("commercials", "Commercials (per hour/day)", r"\b(?:inr|rs\.?|₹|rate|charges?|commercial|commercials|fee|fees|per day|per hour|per session|cost)\b"),
        ("certification_cost", "Certification cost, if applicable", r"\b(?:certification cost|certificate cost|not applicable|na|n/a|none|included|extra)\b"),
        ("toc", "Table of Content (TOC) / day-wise content", r"\b(?:toc|table of content|table of contents|agenda|curriculum|day[-\s]?wise|scope|content|modules?)\b"),
        ("similar_batches", "Number of similar batches delivered", r"\b(?:batches|trainings delivered|delivered|similar technology|corporate trainings?|count|number)\b"),
        ("similar_clients", "Client names where similar trainings were delivered", r"\b(?:client names?|delivered for|trained for|companies|organizations|confidential|nda)\b"),
        ("hardware", "System requirements / hardware", r"\b(?:hardware|system requirements?|ram|cpu|laptop|machine|browser|not applicable|na|n/a)\b"),
        ("software", "Software required for training", r"\b(?:software|required software|tools?|install|license|availability of required software|not applicable|na|n/a)\b"),
    ]
    fallback_required = {
        "cv": True,
        "linkedin": True,
        "experience": bool(re.search(r"experience|implementation|hands[-\s]?on|batches delivered|trainings delivered", request_context)),
        "certifications": not source or bool(re.search(r"certification|certifications|certificate|certified|graduation|degree|education|educational qualification", source)),
        "current_location": bool(re.search(r"current location|trainer location|consultant location", source)),
        "availability": True,
        "technical_slots": bool(re.search(r"technical call|available time slots|interview slots|discussion slots", source)),
        "training_dates": bool(re.search(r"available dates for training|training dates availability|dates for training", source)),
        "commercials": not source or bool(re.search(r"commercial|commercials|per hour|per day|rate|charges|budget|cost", source)),
        "certification_cost": bool(re.search(r"certification cost", source)),
        "toc": bool(re.search(r"toc|table of content|table of contents|day[-\s]?wise content|scope of the delivery|course agenda", source)),
        "similar_batches": bool(re.search(r"batches delivered|similar technology", source)),
        "similar_clients": bool(re.search(r"client names|similar trainings were delivered", source)),
        "hardware": bool(re.search(r"system requirement|hardware", source)),
        "software": bool(re.search(r"software required|required software", source)),
    }
    resume_attached = _trainer_resume_attachment_present(email_doc)
    positive_intent = _trainer_initial_reply_intent(reply_text) == "interested"
    has_offered_budget = any(requirement.get(key) not in (None, "", []) for key in ("budget_total", "budget_per_day", "client_budget_per_day", "trainer_visible_budget_per_session"))
    client_toc_supplied = False
    for attachment in requirement.get("source_attachments") or []:
        if not isinstance(attachment, dict) or not attachment.get("safe_client_scope"):
            continue
        filename_words = re.sub(r"[^a-z0-9]+", " ", str(attachment.get("filename") or "").lower())
        if re.search(r"\b(?:toc|agenda|curriculum|syllabus|course outline)\b", filename_words):
            client_toc_supplied = True
            break
    missing: List[str] = []
    for key, label, pattern in requested:
        # Commercials, ToC and lab-cost inputs are Clahan-managed in every
        # flow. They are never a trainer quote or a late duplicate request.
        if key in {"commercials", "certification_cost", "toc", "hardware", "software"}:
            continue
        required = (
            any(_requested_detail_matches_category(item, key) for item in requested_details)
            if has_explicit_requests
            else fallback_required.get(key, False)
        )
        supplied_by_resume = resume_attached and key == "cv"
        if key == "experience":
            supplied_by_resume = resume_attached
        supplied_by_intent = positive_intent and not commercial_only and (
            key == "availability" or (key == "commercials" and has_offered_budget)
        )
        if commercial_only and key == "availability":
            # Dated slots are the availability ask. A commercial yes is not one.
            required = False
        supplied_by_client = key == "toc" and client_toc_supplied
        supplied_in_reply = bool(re.search(pattern, lower, flags=re.IGNORECASE))
        # "LinkedIn profile is not available" must not clear the checklist.
        # The document reader and text parser can only mark it complete with
        # a usable LinkedIn URL from the trainer or their structured profile.
        if key == "linkedin":
            supplied_in_reply = _trainer_has_linkedin_profile(reply_text, email_doc)
        if required and not supplied_by_resume and not supplied_by_intent and not supplied_by_client and not supplied_in_reply:
            missing.append(label)
    # A detail-only reply must not be blocked by interview slots unless the
    # client or requirement explicitly requested those slots.
    slots_required = bool(requirement.get("request_interview_slots")) or any(
        _requested_detail_matches_category(item, "technical_slots")
        for item in requested_details
    ) or (not has_explicit_requests and fallback_required.get("technical_slots", False))
    if slots_required and _slot_reply_intent(reply_text) != "valid_slots":
        missing.append("Exactly three interview/discussion slots (date, time, and time zone)")
    if commercial_only and _slot_reply_intent(reply_text) != "valid_slots":
        slot_item = "Exactly three interview/discussion slots (date, time, and time zone)"
        if slot_item not in missing:
            missing.append(slot_item)
    return missing


SLOT_FOLLOWUP_ITEM = "Exactly three interview/discussion slots (date, time, and time zone)"


def _mail1_reply_followup_gaps(missing_details: List[str], slot_intent: str) -> List[str]:
    """One follow-up covers missing profile details and omitted dated slots."""
    gaps = list(dict.fromkeys(_clean(item) for item in (missing_details or []) if _clean(item)))
    if slot_intent != "valid_slots" and SLOT_FOLLOWUP_ITEM not in gaps:
        gaps.append(SLOT_FOLLOWUP_ITEM)
    return gaps


def _with_missing_dated_slots(missing_details: List[str], reply_text: Any) -> List[str]:
    """Include the dated-slot item once until a reply contains exactly three valid slots."""
    gaps = list(dict.fromkeys(_clean(item) for item in (missing_details or []) if _clean(item)))
    slot_items = {
        SLOT_FOLLOWUP_ITEM,
        "Exactly three dated interview/discussion slots (date, time, and time zone)",
    }
    if _slot_reply_intent(reply_text) == "valid_slots":
        return [item for item in gaps if item not in slot_items]
    item = "Exactly three dated interview/discussion slots (date, time, and time zone)"
    if item not in gaps and SLOT_FOLLOWUP_ITEM not in gaps:
        gaps.append(item)
    return gaps


def _trainer_reply_has_requested_details(
    text: Any,
    requirement: Optional[Dict[str, Any]] = None,
    email_doc: Optional[Dict[str, Any]] = None,
) -> bool:
    if _requirement_is_proposal(requirement or {}) and _is_commercial_only_reply(text):
        return False
    return not _trainer_missing_requested_details(text, requirement, email_doc)

def _trainer_slot_booking_message(
    trainer: Dict[str, Any],
    requirement: Dict[str, Any],
    shortlist: Dict[str, Any],
) -> Dict[str, str]:
    technology = _clean(
        requirement.get("technology_needed")
        or requirement.get("technology")
        or requirement.get("domain")
        or shortlist.get("technology_needed")
        or "the training requirement"
    )
    trainer_name = _clean(trainer.get("name") or trainer.get("trainer_name")) or "Trainer"
    slots_text = _sample_availability_slots()
    subject = f"Interview Slot Booking - {technology}"
    body = apply_voice(
        f"Hello {trainer_name},\n\n"
        "Please share three convenient interview/discussion slots that you are actually available for, "
        "including the date, time, and time zone.\n\n"
        "Example format only; these sample dates and times are illustrative, not booked appointments. "
        "Please replace them with your actual availability:\n"
        f"{slots_text}\n\n"
        "Thanks,\nAnnapurna U.\nClahan Technologies",
        ANNAPURNA,
    )
    return {"subject": subject, "body": body}


def _slot_reply_metrics(text: Any) -> Dict[str, int]:
    clean = _strip_quoted_email_history(text).lower()
    if not clean:
        return {"date_hits": 0, "time_hits": 0, "slot_hints": 0, "slot_count": 0}

    date_patterns = (
        r"\b\d{1,2}\s*[/-]\s*\d{1,2}(?:\s*[/-]\s*\d{2,4})?\b",
        r"\b\d{1,2}(?:st|nd|rd|th)?\s+(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\b",
        r"\b(?:mon|tue|wed|thu|fri|sat|sun)(?:day)?\b",
        r"\b(?:today|tomorrow)\b",
    )
    time_patterns = (
        r"\b\d{1,2}(?::\d{2})?\s*(?:am|pm)\b",
        r"\b\d{1,2}(?::\d{2})?\s*[-\u2013]\s*\d{1,2}(?::\d{2})?\s*(?:am|pm)\b",
    )
    date_hits = sum(len(re.findall(pattern, clean, flags=re.IGNORECASE)) for pattern in date_patterns)
    time_hits = sum(len(re.findall(pattern, clean, flags=re.IGNORECASE)) for pattern in time_patterns)
    slot_hints = len(re.findall(r"\b(?:slot|option|available|availability)\b", clean, flags=re.IGNORECASE))
    bullet_slots = len(re.findall(r"(?:^|\n)\s*(?:[-*\u2022]|\d+[.)]|slot\s*\d+)", clean, flags=re.IGNORECASE))
    slot_count = max(date_hits, bullet_slots)
    return {
        "date_hits": date_hits,
        "time_hits": time_hits,
        "slot_hints": slot_hints,
        "slot_count": slot_count,
    }


def _dated_interview_slot_count(text: Any) -> int:
    """Count unique, fully dated options using the same parser used at handoff."""
    clean = _strip_quoted_email_history(text)
    if not clean:
        return 0
    return len(_slot_options_from_text(clean))


def _has_proper_interview_slots(text: Any) -> bool:
    """Require three dated choices that are still available to the client."""
    options = _slot_options_from_text(text)
    earliest_allowed = datetime.now(LOCAL_TZ).replace(tzinfo=None) + timedelta(minutes=15)
    return len(options) == 3 and all(option["start"] > earliest_allowed for option in options)


def _slot_reply_intent(text: Any) -> str:
    lower = _strip_quoted_email_history(text).lower()
    if not lower:
        return "unknown"
    if re.search(r"\b(?:not available|unavailable|not possible|cannot|can't|cant|decline|no thanks)\b", lower, flags=re.IGNORECASE):
        return "rejected"
    if _has_proper_interview_slots(lower):
        return "valid_slots"
    slot_count = _dated_interview_slot_count(lower)
    if slot_count > 3:
        return "too_many_slots"
    metrics = _slot_reply_metrics(lower)
    if slot_count > 0 or metrics["slot_hints"] > 0 or metrics["date_hits"] > 0 or metrics["time_hits"] > 0:
        return "unclear_slots"
    return "unknown"


def _extract_slot_lines(text: Any) -> str:
    reply_text = _strip_quoted_email_history(text)
    lines = [line.strip() for line in reply_text.splitlines() if line.strip()]
    slot_lines: List[str] = []
    for line in lines:
        normalized = re.sub(r"\s+", " ", line).strip()
        if re.search(
            r"(\bslot\s*\d+\b|(?:^|[\s*.-])\d+[.)]\s*|\b(?:mon|tue|wed|thu|fri|sat|sun)(?:day)?\b|\b\d{1,2}(?:st|nd|rd|th)?\s+(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\b|\b\d{1,2}[:.]\d{2}\s*(?:am|pm)\b)",
            normalized,
            flags=re.IGNORECASE,
        ):
            slot_lines.append(normalized)
    return "\n".join(slot_lines) if slot_lines else reply_text


def _client_slots_message(
    requirement: Dict[str, Any],
    shortlist: Dict[str, Any],
    trainer: Dict[str, Any],
    slot_text: str,
) -> Dict[str, str]:
    technology = _clean(
        requirement.get("technology_needed")
        or requirement.get("technology")
        or requirement.get("domain")
        or shortlist.get("technology_needed")
        or "training"
    )
    client_name = _client_name_from_context(requirement, shortlist)
    is_reschedule = bool(trainer.get("reschedule_requested"))
    trainer_details = _requested_trainer_details_for_client(requirement, trainer)
    trainer_details_section = (
        f"Trainer details shared for your review:\n{trainer_details}\n\n"
        if trainer_details and not is_reschedule
        else ""
    )
    subject = f"{'Revised ' if is_reschedule else ''}Interview Slots - {technology}"
    opening = (
        f"The trainer has shared three revised interview slots for the {technology} requirement.\n\n"
        if is_reschedule
        else f"We have received the requested trainer details for the shortlisted {technology} trainer.\n\n"
    )
    spoken = client_name if client_name and str(client_name).lower() not in {"client", "team"} else ""
    hello = f"Hello {spoken}," if spoken else "Hello,"
    body = apply_voice(
        f"{hello}\n\n"
        f"{opening}"
        f"{trainer_details_section}"
        "Available slots:\n"
        f"{slot_text}\n\n"
        "Please confirm one slot. We will then send the Google Meet invite to you and the trainer.\n\n"
        "Thanks,\nAnnapurna U.\nClahan Technologies",
        ANNAPURNA,
    )
    return {"subject": subject, "body": body}


def _client_interview_schedule_message(
    *,
    client_name: str,
    trainer_name: str,
    technology: str,
    requirement_id: str,
    interview_date: str,
    meeting_link: str,
    extra_paragraph: str = "",
) -> Dict[str, str]:
    subject = f"Interview Schedule Confirmation - {technology} | Ref: {requirement_id}"
    date_line = f"Date & Time: {interview_date}\n" if interview_date else ""
    link = _clean(meeting_link)
    extra = f"{_clean(extra_paragraph)}\n\n" if _clean(extra_paragraph) else ""
    body = apply_voice(
        f"Hi {client_name or ''},\n\n"
        f"The interview for the shortlisted {technology} trainer is confirmed.\n\n"
        "Interview Details:\n"
        f"{date_line}"
        "Platform: Google Meet\n"
        f"Meeting Link: {link}\n\n"
        f"{extra}"
        "Please join on time and let us know if any change is required.\n\n"
        "Thanks,\n"
        "Clahan Technologies",
        ANNAPURNA,
    )
    return {"subject": subject, "body": body}


def _trainer_interview_schedule_message(
    *,
    trainer_name: str,
    technology: str,
    requirement_id: str,
    interview_date: str,
    meeting_link: str,
) -> Dict[str, str]:
    subject = f"Interview Schedule Confirmation - {technology} | Ref: {requirement_id}"
    date_line = f"Date & Time: {interview_date}\n" if interview_date else ""
    body = apply_voice(
        f"Hi {trainer_name or ''},\n\n"
        f"The interview for the {technology} requirement is confirmed.\n\n"
        "Interview Details:\n"
        f"{date_line}"
        "Platform: Google Meet\n"
        f"Meeting Link: {_clean(meeting_link)}\n\n"
        "Please join on time and reply if a change is required.\n\n"
        "Thanks,\n"
        "Clahan Technologies"
    )
    return {"subject": subject, "body": body}


def _toc_request_messages(
    requirement: Dict[str, Any],
    shortlist: Dict[str, Any],
    trainer: Dict[str, Any],
) -> Dict[str, Dict[str, str]]:
    technology = _clean(
        requirement.get("technology_needed")
        or requirement.get("technology")
        or requirement.get("domain")
        or shortlist.get("technology_needed")
        or trainer.get("domain")
        or "training"
    )
    requirement_id = _clean(requirement.get("requirement_id") or shortlist.get("requirement_id"))
    trainer_name = _clean(trainer.get("name") or trainer.get("trainer_name")) or "Trainer"
    client_name = _client_name_from_context(requirement, shortlist)
    ref = f" | Ref: {requirement_id}" if requirement_id else ""
    trainer_body = (
        f"Dear {trainer_name},\n\n"
        f"Thank you for confirming your interest in the {technology} requirement.\n\n"
        "Before we proceed with interview slot booking, please share the Table of Contents (ToC) / Course Agenda for the proposed training delivery.\n\n"
        "This will help us align the discussion with the client requirement.\n\n"
        "Regards,\n"
        "Clahan Technologies"
    )
    client_body = (
        f"{_client_time_greeting(client_name)},\n\n"
        f"We are proceeding with Trainer {trainer_name} for the {technology} requirement. Before slot booking, "
        "we have requested the trainer to share the Table of Contents (ToC) / Course Agenda.\n\n"
        "We will share the ToC once received and then proceed with interview slot coordination.\n\n"
        "Regards,\n"
        "Clahan Technologies"
    )
    return {
        "trainer": {
            "subject": f"ToC / Course Agenda Request - {technology}{ref}",
            "body": trainer_body,
        },
        "client": {
            "subject": f"ToC / Course Agenda Requested - {technology}{ref}",
            "body": client_body,
        },
    }


async def _send_toc_request_before_slot_if_missing(
    db: AsyncIOMotorDatabase,
    requirement_id: str,
    trainer_id: str,
    trainer: Dict[str, Any],
    requirement: Dict[str, Any],
    shortlist: Dict[str, Any],
    source_email_id: str = "",
    source_gmail_message_id: str = "",
) -> Dict[str, Any]:
    existing_trainer = await db["email_logs"].find_one(
        {
            "direction": "outbound",
            "status": "sent",
            "mail_type": {"$in": ["mail6", "mail6_toc", "toc-request"]},
            "requirement_id": requirement_id,
            "trainer_id": trainer_id,
        },
        {"_id": 0, "email_id": 1, "sent_at": 1, "to_email": 1, "recipient": 1},
        sort=[("created_at", -1)],
    )
    existing_client = await db["email_logs"].find_one(
        {
            "direction": "outbound",
            "status": "sent",
            "mail_type": "client_toc_details_request",
            "requirement_id": requirement_id,
            "trainer_id": trainer_id,
        },
        {"_id": 0, "email_id": 1, "sent_at": 1, "to_email": 1, "recipient": 1},
        sort=[("created_at", -1)],
    )
    if existing_trainer and existing_client:
        sent_at = existing_trainer.get("sent_at") or _now()
        await db["shortlists"].update_one(
            {"requirement_id": requirement_id, "top_trainers.trainer_id": trainer_id},
            {"$set": {
                "top_trainers.$.pipeline_status": "toc_requested",
                "top_trainers.$.toc_status": "requested",
                "top_trainers.$.toc_email_id": existing_trainer.get("email_id") or "",
                "top_trainers.$.client_toc_email_id": existing_client.get("email_id") or "",
                "top_trainers.$.last_mail_type": "mail6_toc",
                "top_trainers.$.last_mail_type_attempted": "mail6_toc",
                "top_trainers.$.last_mailed_at": sent_at,
                "top_trainers.$.last_mail_error": "",
                "top_trainers.$.updated_at": _now(),
                "updated_at": _now(),
            }},
        )
        return {
            "success": True,
            "already_sent": True,
            "trainer_email_id": existing_trainer.get("email_id"),
            "client_email_id": existing_client.get("email_id"),
            "reason": "toc_already_requested_before_slot",
        }

    trainer_email = _email_address(trainer.get("email") or trainer.get("trainer_email"))
    client_email = await _client_email_from_context(db, requirement_id, trainer_email, requirement, shortlist)
    if not trainer_email:
        return {"success": False, "reason": "missing_trainer_email", "error": "Trainer email missing"}
    if not client_email:
        return {"success": False, "reason": "missing_client_email", "error": "Client email missing"}

    messages = _toc_request_messages(requirement, shortlist, trainer)
    settings_doc = await _load_admin_settings(db)
    smtp_config = settings_doc.get("emailCfg") or None
    now = _now()

    async def _send_and_log(to_email: str, message: Dict[str, str], mail_type: str) -> Dict[str, Any]:
        message_id_header = generate_message_id()
        success, error = await _send_verified_workflow_email(db, requirement_id, trainer_id, mail_type,
            to=to_email,
            subject=message["subject"],
            body=message["body"],
            smtp_config=smtp_config,
            message_id_header=message_id_header,
        )
        email_id = f"EML-{uuid.uuid4().hex[:10].upper()}"
        await db["email_logs"].insert_one({
            "email_id": email_id,
            "direction": "outbound",
            "recipient": to_email,
            "to_email": to_email,
            "subject": message["subject"],
            "gmail_message_id": message_id_header,
            "message_id_header": message_id_header,
            "body": message["body"],
            "body_snippet": message["body"][:300],
            "status": "sent" if success else "failed",
            "error_message": error if not success else "",
            "mail_type": mail_type,
            "source_email_id": source_email_id,
            "source_gmail_message_id": source_gmail_message_id,
            "requirement_id": requirement_id,
            "trainer_id": trainer_id,
            "trainer_name": trainer.get("name") or trainer.get("trainer_name") or "",
            "client_email": client_email,
            "client_name": requirement.get("client_name") or shortlist.get("client_name") or "",
            "sent_at": now if success else None,
            "created_at": now,
            "updated_at": now,
        })
        return {"success": bool(success), "error": error or "", "email_id": email_id, "to": to_email}

    trainer_result = existing_trainer or await _send_and_log(trainer_email, messages["trainer"], "mail6_toc")
    client_result = existing_client or await _send_and_log(client_email, messages["client"], "client_toc_details_request")
    overall_success = bool(trainer_result.get("success", True) and client_result.get("success", True))
    await db["shortlists"].update_one(
        {"requirement_id": requirement_id, "top_trainers.trainer_id": trainer_id},
        {"$set": {
            "top_trainers.$.pipeline_status": "toc_requested" if overall_success else "toc_request_failed",
            "top_trainers.$.toc_status": "requested" if overall_success else "request_failed",
            "top_trainers.$.toc_email_id": trainer_result.get("email_id") or "",
            "top_trainers.$.client_toc_email_id": client_result.get("email_id") or "",
            "top_trainers.$.toc_requested_at": now if overall_success else None,
            "top_trainers.$.last_mail_type": "mail6_toc" if overall_success else trainer.get("last_mail_type", ""),
            "top_trainers.$.last_mail_type_attempted": "mail6_toc",
            "top_trainers.$.last_mailed_at": now if overall_success else trainer.get("last_mailed_at"),
            "top_trainers.$.last_mail_error": "" if overall_success else (trainer_result.get("error") or client_result.get("error") or "ToC request send failed"),
            "top_trainers.$.updated_at": now,
            "updated_at": now,
        }},
    )
    return {
        "success": overall_success,
        "reason": "toc_requested_before_slot" if overall_success else "toc_request_failed",
        "trainer_email_id": trainer_result.get("email_id"),
        "client_email_id": client_result.get("email_id"),
        "trainer": trainer_result,
        "client": client_result,
    }


def _client_requested_toc_or_proposal(requirement: Dict[str, Any], shortlist: Dict[str, Any]) -> bool:
    sources = [requirement, shortlist, requirement.get("extracted") or {}, shortlist.get("extracted") or {}]
    requested: List[str] = []
    for source in sources:
        values = source.get("requested_details") or []
        if isinstance(values, str):
            requested.append(values)
        else:
            requested.extend(str(item) for item in values)
        for key in ("raw_body", "body", "clean_body", "email_summary", "notes", "client_notes"):
            if source.get(key):
                requested.append(str(source.get(key)))
    text = " ".join(requested).lower()
    return bool(re.search(r"\b(?:toc|table\s+of\s+contents?|course\s+agenda|training\s+agenda|day[-\s]?wise\s+content|curriculum|syllabus|methodology)\b", text))


async def _send_next_step_after_commercial_approval(
    db: AsyncIOMotorDatabase,
    requirement_id: str,
    trainer_id: str,
    trainer: Dict[str, Any],
    requirement: Dict[str, Any],
    shortlist: Dict[str, Any],
    source_email_id: str = "",
    source_gmail_message_id: str = "",
) -> Dict[str, Any]:
    # Mail 1 already contains the trainer's ToC and asks for exactly three
    # dated slots. Commercial processing must never reactivate the retired
    # ToC/Mail 3 chain and create a second trainer email.
    return {
        "success": True,
        "skipped": True,
        "reason": "slots_and_toc_already_in_mail1",
    }

    if _client_requested_toc_or_proposal(requirement, shortlist):
        return await _send_toc_request_before_slot_if_missing(
            db,
            requirement_id,
            trainer_id,
            trainer,
            requirement,
            shortlist,
            source_email_id=source_email_id,
            source_gmail_message_id=source_gmail_message_id,
        )
    return await _send_trainer_mail3_if_missing(
        db,
        requirement_id,
        trainer_id,
        trainer,
        requirement,
        shortlist,
        source_email_id=source_email_id,
        source_gmail_message_id=source_gmail_message_id,
    )


async def _send_client_toc_received_email(
    db: AsyncIOMotorDatabase,
    email_doc: Dict[str, Any],
    requirement: Dict[str, Any],
    shortlist: Dict[str, Any],
    trainer: Dict[str, Any],
    toc_text: str,
) -> Dict[str, Any]:
    requirement_id = email_doc.get("requirement_id") or requirement.get("requirement_id") or ""
    trainer_id = email_doc.get("trainer_id") or trainer.get("trainer_id") or ""
    trainer_email = _email_address(trainer.get("email") or trainer.get("trainer_email") or email_doc.get("from_email"))
    client_email = await _client_email_from_context(db, requirement_id, trainer_email, requirement, shortlist)
    if not client_email:
        return {"success": False, "reason": "missing_client_email", "error": "Client email missing"}
    technology = _clean(
        requirement.get("technology_needed")
        or requirement.get("technology")
        or requirement.get("domain")
        or shortlist.get("technology_needed")
        or "training"
    )
    client_name = _client_name_from_context(requirement, shortlist)
    trainer_name = _clean(trainer.get("name") or trainer.get("trainer_name") or email_doc.get("trainer_name")) or "Trainer"
    subject = f"Trainer ToC / Course Agenda - {technology}"
    body = (
        f"{_client_time_greeting(client_name)},\n\n"
        f"The shortlisted trainer has shared the ToC / Course Agenda for the {technology} requirement.\n\n"
        "ToC / Course Agenda:\n"
        f"{toc_text}\n\n"
        "We will now proceed with interview slot booking.\n\n"
        "Regards,\n"
        "Clahan Technologies"
    )
    settings_doc = await _load_admin_settings(db)
    message_id_header = generate_message_id()
    success, error = await _send_verified_workflow_email(db, requirement_id, trainer_id, "client_reply",
        to=client_email,
        subject=subject,
        body=body,
        smtp_config=settings_doc.get("emailCfg") or None,
        message_id_header=message_id_header,
    )
    now = _now()
    email_id = f"EML-{uuid.uuid4().hex[:10].upper()}"
    await db["email_logs"].insert_one({
        "email_id": email_id,
        "direction": "outbound",
        "recipient": client_email,
        "to_email": client_email,
        "subject": subject,
        "gmail_message_id": message_id_header,
        "message_id_header": message_id_header,
        "body": body,
        "body_snippet": body[:300],
        "status": "sent" if success else "failed",
        "error_message": error if not success else "",
        "mail_type": "client_toc_received",
        "source_email_id": email_doc.get("email_id") or "",
        "source_gmail_message_id": _current_inbound_message_id(email_doc),
        "requirement_id": requirement_id,
        "trainer_id": trainer_id,
        "trainer_name": trainer_name,
        "client_email": client_email,
        "sent_at": now if success else None,
        "created_at": now,
        "updated_at": now,
    })
    return {"success": bool(success), "error": error or "", "email_id": email_id, "to": client_email, "subject": subject}


async def _client_pipeline_email_body(
    db: AsyncIOMotorDatabase,
    *,
    requirement: Dict[str, Any],
    workflow: str,
    subject: str,
    reference_body: str,
    context: Dict[str, Any],
) -> Tuple[str, str]:
    """Use global AI wording mode while keeping workflow facts authoritative."""
    setting = await db["automation_settings"].find_one({"key": "generation_mode"}, {"_id": 0}) or {}
    if _clean(setting.get("value")).lower() != "ai":
        return reference_body, "template"
    try:
        from app.routes.inbox_actions import _ai_draft_reply

        ai_context = {
            **context,
            "workflow": workflow,
            "requirement_id": requirement.get("requirement_id"),
            "technology": requirement.get("technology_needed") or requirement.get("technology") or requirement.get("domain"),
        }
        if workflow.startswith("client_"):
            ai_context["client_personalization"] = {
                "company": _clean(requirement.get("client_company") or requirement.get("company_name") or requirement.get("client_name")),
                "industry": _clean(requirement.get("client_industry") or requirement.get("client_domain") or requirement.get("industry")),
                "business_context": _clean(requirement.get("client_business_context") or requirement.get("company_context") or requirement.get("business_context"))[:2000],
                "stated_goals": _clean(requirement.get("client_goals") or requirement.get("training_outcomes"))[:1200],
                "scope_evidence": _clean(requirement.get("client_requirement_text") or requirement.get("requirement_source_text"))[:3000],
                "rule": "Use only these client-stated facts to connect the training domain to their work. Do not infer company systems, pain points, or strategy from its name or email domain.",
            }
            client_email = _clean(requirement.get("client_email")).lower()
            requirement_id = _clean(requirement.get("requirement_id"))
            if client_email and requirement_id:
                address = {"$regex": "^" + re.escape(client_email) + "$", "$options": "i"}
                history_query = {
                    "requirement_id": requirement_id,
                    "$or": [
                        {"to_email": address}, {"recipient": address},
                        {"from_email": address}, {"sender_email": address},
                        {"client_email": address},
                    ],
                }
                cursor = db["email_logs"].find(history_query, {
                    "_id": 0, "direction": 1, "subject": 1, "body": 1,
                    "body_snippet": 1, "sent_reply_body": 1, "created_at": 1, "sent_at": 1,
                }).sort("created_at", -1).limit(6)
                history = await cursor.to_list(length=6)
                ai_context["verified_conversation_history"] = [
                    {
                        "direction": "Client message" if item.get("direction") == "inbound" else "Clahan message",
                        "subject": _clean(item.get("subject"))[:180],
                        "body": _clean(item.get("body") or item.get("sent_reply_body") or item.get("body_snippet"))[:1000],
                    }
                    for item in reversed(history)
                    if _clean(item.get("body") or item.get("sent_reply_body") or item.get("body_snippet"))
                ]

        generated = await _ai_draft_reply(
            subject=subject,
            body=reference_body,
            hint=(
                "Write this as one client email from the person already signing the reference. "
                "If the reference includes a ToC and a lab-cost estimate, keep both in this same body. "
                "Preserve every verified fact exactly, especially meeting links, dates, times, attachments and the requested "
                "next action. Do not invent trainer availability, commercial values, documents, decisions, "
                "or completion status. Do not add a second email or the other person's signature."
            ),
            workflow_context=ai_context,
            reference_reply={"body": reference_body},
            require_openai=True,
        )
        is_logistics_workflow = (
            workflow.startswith("trainer_logistics_")
            or workflow == "client_logistics_clarification"
        )
        meeting_link = _clean(context.get("meeting_link"))
        # Calendar creates one authoritative Meet URL for both attendees.
        # Never permit separately generated trainer/client wording to replace,
        # omit, or add a second Meet URL.  Falling back to the deterministic
        # reference body is safer than delivering contradictory invitations.
        if meeting_link and not _has_exact_authoritative_meet_link(generated, meeting_link):
            logger.warning(
                "Rejected AI interview-confirmation wording with a changed Meet link for %s",
                requirement.get("requirement_id"),
            )
            return reference_body, "template_fallback"
        if _clean(generated) and (
            not is_logistics_workflow
            or _logistics_ai_output_is_grounded(generated, reference_body)
        ):
            return generated.strip(), "ai"
        if _clean(generated):
            logger.warning("Rejected ungrounded AI logistics wording for %s", requirement.get("requirement_id"))
    except Exception:
        logger.exception("AI client pipeline wording failed for %s", requirement.get("requirement_id"))
    return reference_body, "template_fallback"


async def _send_client_interview_schedule_email(
    db: AsyncIOMotorDatabase,
    *,
    client_email: str,
    client_name: str,
    trainer_name: str,
    technology: str,
    requirement_id: str,
    trainer_id: str,
    meeting_link: str,
    interview_date: str,
    smtp_config: Optional[Dict[str, Any]] = None,
    interview_start: Optional[datetime] = None,
    interview_end: Optional[datetime] = None,
    calendar_event: Optional[Dict[str, Any]] = None,
    source_email_id: str = "",
    source_gmail_message_id: str = "",
    source_trainer_email_id: str = "",
    slot_text: str = "",
    timezone_name: str = "",
    now: Optional[datetime] = None,
    extra_paragraph: str = "",
    attachments: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    sent_at = now or _now()
    if not _clean(meeting_link):
        error = "Meeting link missing; client interview schedule mail was not sent."
        await db["email_logs"].insert_one({
            "email_id": f"CAL-{uuid.uuid4().hex[:10].upper()}",
            "direction": "internal",
            "subject": f"Client Interview Schedule Blocked - {technology} | {requirement_id}",
            "body": (
                "Client interview schedule mail was blocked because the meeting link is missing.\n\n"
                f"Requirement: {requirement_id}\n"
                f"Trainer: {trainer_name}\n"
                f"Client Email: {client_email}\n"
                f"Interview Date: {interview_date}\n"
                f"Slot Text: {slot_text}"
            ),
            "body_snippet": error,
            "status": "needs_manual_review",
            "error_message": error,
            "mail_type": "calendar_failure_report",
            "source_email_id": source_email_id,
            "source_gmail_message_id": source_gmail_message_id,
            "source_trainer_email_id": source_trainer_email_id,
            "requirement_id": requirement_id,
            "trainer_id": trainer_id,
            "trainer_name": trainer_name,
            "client_email": client_email,
            "interview_date": interview_date,
            "slot_text": slot_text,
            "created_at": sent_at,
            "updated_at": sent_at,
        })
        return {"success": False, "reason": "missing_meeting_link_no_mail_sent", "error": error, "email_id": "", "to": client_email}
    # Claim the delivery before SMTP. Inbox polling and manual sync may reach
    # one client reply concurrently; only one process may send this email.
    send_claim = await db["shortlists"].update_one(
        {
            "requirement_id": requirement_id,
            "top_trainers": {"$elemMatch": {
                "trainer_id": trainer_id,
                "client_schedule_sending": {"$ne": True},
                # A replacement Meet link is a new client delivery even
                # though the old interview invitation was already sent.
                "$or": [
                    {"client_email_sent": {"$ne": True}},
                    {"meet_link": {"$ne": meeting_link}},
                    {"interview_link": {"$ne": meeting_link}},
                ],
            }},
        },
        {"$set": {"top_trainers.$.client_schedule_sending": True, "top_trainers.$.updated_at": sent_at, "updated_at": sent_at}},
    )
    if not send_claim.modified_count:
        existing_delivery = await db["email_logs"].find_one(
            {
                "direction": "outbound", "status": "sent", "mail_type": "client_interview_schedule",
                "requirement_id": requirement_id, "trainer_id": trainer_id, "interview_link": meeting_link,
            },
            {"_id": 0, "email_id": 1, "to_email": 1, "recipient": 1, "subject": 1, "sent_at": 1},
            sort=[("created_at", -1)],
        )
        if existing_delivery:
            return {"success": True, "already_sent": True, "email_id": existing_delivery.get("email_id") or "", "to": existing_delivery.get("to_email") or existing_delivery.get("recipient") or client_email, "subject": existing_delivery.get("subject") or "", "sent_at": existing_delivery.get("sent_at")}
        return {"success": True, "send_in_progress": True, "email_id": "", "to": client_email}

    message = _client_interview_schedule_message(
        client_name=client_name,
        trainer_name=trainer_name,
        technology=technology,
        requirement_id=requirement_id,
        interview_date=interview_date,
        meeting_link=meeting_link,
        extra_paragraph=extra_paragraph,
    )
    requirement = await db["requirements"].find_one({"requirement_id": requirement_id}, {"_id": 0}) or {}
    message_body, generation_source = await _client_pipeline_email_body(
        db,
        requirement=requirement,
        workflow="client_interview_confirmation",
        subject=message["subject"],
        reference_body=message["body"],
        context={
            "client_name": client_name,
            "trainer_name": trainer_name,
            "meeting_link": meeting_link,
            "interview_date": interview_date,
            "calendar_invite_attached": bool(calendar_event),
        },
    )
    message_id_header = generate_message_id()
    success, error = await _send_verified_workflow_email(db, requirement_id, trainer_id, "client_reply",
        to=client_email,
        subject=message["subject"],
        body=message_body,
        smtp_config=smtp_config,
        message_id_header=message_id_header,
        attachments=attachments or None,
    )
    email_id = f"EML-{uuid.uuid4().hex[:10].upper()}"
    event = calendar_event or {}
    await db["email_logs"].insert_one({
        "email_id": email_id,
        "direction": "outbound",
        "recipient": client_email,
        "to_email": client_email,
        "subject": message["subject"],
        "gmail_message_id": message_id_header,
        "message_id_header": message_id_header,
        "body": message_body,
        "body_snippet": message_body[:300],
        "status": "sent" if success else "failed",
        "error_message": error if not success else "",
        "mail_type": "client_interview_schedule",
        "generation_source": generation_source,
        "source_email_id": source_email_id,
        "source_gmail_message_id": source_gmail_message_id,
        "source_trainer_email_id": source_trainer_email_id,
        "requirement_id": requirement_id,
        "trainer_id": trainer_id,
        "trainer_name": trainer_name,
        "client_email": client_email,
        "client_name": client_name,
        "slot_text": slot_text,
        "interview_date": interview_date,
        "date_time_text": interview_date,
        "interview_at": interview_start,
        "interview_end_at": interview_end,
        "interview_link": meeting_link,
        "meet_link": meeting_link,
        "calendar_event": event,
        "calendar_event_id": event.get("event_id") or "",
        "calendar_html_link": event.get("html_link") or "",
        "timezone": timezone_name,
        "interview_scheduled": bool(success),
        "client_email_sent": bool(success),
        "trainer_email_sent": False,
        "sent_at": sent_at if success else None,
        "created_at": sent_at,
        "updated_at": sent_at,
    })
    await db["shortlists"].update_one(
        {"requirement_id": requirement_id, "top_trainers.trainer_id": trainer_id},
        {"$set": {"top_trainers.$.client_schedule_sending": False, "top_trainers.$.updated_at": _now(), "updated_at": _now()}},
    )
    return {
        "success": success,
        "error": error or "",
        "email_id": email_id,
        "to": client_email,
        "subject": message["subject"],
        "sent_at": sent_at if success else None,
        "attachments_included": bool(success and attachments),
    }


async def _latest_mail3_log(
    db: AsyncIOMotorDatabase,
    email_doc: Dict[str, Any],
    requirement_id: str,
    trainer_id: str,
) -> Optional[Dict[str, Any]]:
    source_email_id = email_doc.get("source_outbound_email_id")
    if source_email_id:
        source_log = await db["email_logs"].find_one(
            {"email_id": source_email_id, "mail_type": {"$in": ["mail2", "mail3", "mail3_slot_followup", "mail3_too_many_slots"]}},
            {"_id": 0},
            sort=[("created_at", -1)],
        )
        if source_log:
            return source_log

    if not requirement_id or not trainer_id:
        return None
    return await db["email_logs"].find_one(
        {
            "direction": "outbound",
            "status": "sent",
            "mail_type": {"$in": ["mail2", "mail3", "mail3_slot_followup", "mail3_too_many_slots"]},
            "requirement_id": requirement_id,
            "trainer_id": trainer_id,
        },
        {"_id": 0},
        sort=[("created_at", -1)],
    )


async def _latest_client_commercial_log(
    db: AsyncIOMotorDatabase,
    email_doc: Dict[str, Any],
    requirement_id: str,
    trainer_id: str,
) -> Optional[Dict[str, Any]]:
    source_email_id = email_doc.get("source_outbound_email_id")
    if source_email_id:
        source_log = await db["email_logs"].find_one(
            {"email_id": source_email_id, "mail_type": "trainer_commercials_to_client"},
            {"_id": 0},
            sort=[("created_at", -1)],
        )
        if source_log:
            return source_log

    if not requirement_id or not trainer_id:
        return None
    return await db["email_logs"].find_one(
        {
            "direction": "outbound",
            "status": "sent",
            "mail_type": "trainer_commercials_to_client",
            "requirement_id": requirement_id,
            "trainer_id": trainer_id,
        },
        {"_id": 0},
        sort=[("created_at", -1)],
    )


async def _latest_commercial_negotiation_log(
    db: AsyncIOMotorDatabase,
    email_doc: Dict[str, Any],
    requirement_id: str,
    trainer_id: str,
) -> Optional[Dict[str, Any]]:
    source_email_id = email_doc.get("source_outbound_email_id")
    if source_email_id:
        source_log = await db["email_logs"].find_one(
            {
                "email_id": source_email_id,
                "mail_type": {"$in": ["commercial_negotiation", "trainer_rate_discussion"]},
            },
            {"_id": 0},
            sort=[("created_at", -1)],
        )
        if source_log:
            return source_log

    if not requirement_id or not trainer_id:
        return None
    return await db["email_logs"].find_one(
        {
            "direction": "outbound",
            "status": "sent",
            "mail_type": {"$in": ["commercial_negotiation", "trainer_rate_discussion"]},
            "requirement_id": requirement_id,
            "trainer_id": trainer_id,
        },
        {"_id": 0},
        sort=[("created_at", -1)],
    )


async def _handle_trainer_commercial_negotiation_reply(
    db: AsyncIOMotorDatabase,
    email_doc: Dict[str, Any],
) -> Dict[str, Any]:
    source_mail_type = str(email_doc.get("source_outbound_mail_type") or "").strip()
    subject = str(email_doc.get("subject") or "")
    is_negotiation_thread = (
        source_mail_type in {"commercial_negotiation", "trainer_rate_discussion"}
        or bool(re.search(r"(Commercial Discussion|Rate Discussion)", subject, flags=re.IGNORECASE))
    )
    if not is_negotiation_thread:
        return {"attempted": False, "reason": "not_commercial_negotiation_thread"}

    requirement_id = email_doc.get("requirement_id") or ""
    trainer_id = email_doc.get("trainer_id") or ""
    if not requirement_id or not trainer_id:
        return {"attempted": False, "reason": "missing_requirement_or_trainer_link"}

    shortlist = await db["shortlists"].find_one({"requirement_id": requirement_id}, {"_id": 0}) or {}
    requirement = await db["requirements"].find_one({"requirement_id": requirement_id}, {"_id": 0}) or {}
    trainer = _find_shortlist_trainer(shortlist, trainer_id)
    if not trainer:
        trainer = await db["trainers"].find_one({"trainer_id": trainer_id}, {"_id": 0}) or {}
    if not trainer:
        trainer = {"trainer_id": trainer_id, "name": email_doc.get("trainer_name") or "Trainer"}

    source_log = await _latest_commercial_negotiation_log(db, email_doc, requirement_id, trainer_id)
    target_amount = _safe_int(
        (source_log or {}).get("trainer_target_rate")
        or trainer.get("trainer_target_rate")
        or trainer.get("target_rate")
        or 0
    )
    reply_text = email_doc.get("classification_body") or email_doc.get("clean_body") or email_doc.get("raw_body") or email_doc.get("body") or ""
    intent = _commercial_negotiation_reply_intent(reply_text, target_amount)
    now = _now()

    if intent == "rejected":
        await db["shortlists"].update_one(
            {"requirement_id": requirement_id, "top_trainers.trainer_id": trainer_id},
            {"$set": {
                "top_trainers.$.pipeline_status": "rejected",
                "top_trainers.$.commercial_status": "rejected_by_trainer",
                "top_trainers.$.commercial_rejected_at": now,
                "top_trainers.$.updated_at": now,
                "updated_at": now,
            }},
        )
        return {"attempted": True, "success": True, "reason": "trainer_rejected_commercial", "intent": intent}

    if intent != "accepted":
        status = "counter_offer_from_trainer" if intent == "counter_offer" else "needs_manual_review"
        await db["shortlists"].update_one(
            {"requirement_id": requirement_id, "top_trainers.trainer_id": trainer_id},
            {"$set": {
                "top_trainers.$.commercial_status": status,
                "top_trainers.$.commercial_reply_review_at": now,
                "top_trainers.$.updated_at": now,
                "updated_at": now,
            }},
        )
        return {"attempted": True, "success": False, "reason": status, "intent": intent}

    # Commercial negotiation is not a trigger for a second slot request.
    # Current Mail 1 already asks for exactly three slots; keep the accepted
    # status recorded and wait for the Mail 1/Mail 2 slot reply.
    await db["shortlists"].update_one(
        {"requirement_id": requirement_id, "top_trainers.trainer_id": trainer_id},
        {"$set": {
            "top_trainers.$.pipeline_status": "details_received",
            "top_trainers.$.commercial_status": "accepted_by_trainer",
            "top_trainers.$.commercial_accepted_at": now,
            "top_trainers.$.last_mail_error": "",
            "top_trainers.$.updated_at": now,
            "updated_at": now,
        }},
    )
    return {
        "attempted": True,
        "success": True,
        "skipped": True,
        "reason": "commercial_accepted_slots_already_requested_in_mail1",
        "intent": intent,
    }

    source_email_id = email_doc.get("email_id")
    source_negotiation_email_id = (source_log or {}).get("email_id") or email_doc.get("source_outbound_email_id") or ""
    source_gmail_message_id = _current_inbound_message_id(email_doc)
    existing_filters: List[Dict[str, Any]] = []
    if source_email_id:
        existing_filters.append({"source_email_id": source_email_id})
    if source_negotiation_email_id:
        existing_filters.append({"source_commercial_negotiation_email_id": source_negotiation_email_id})
    if source_gmail_message_id:
        existing_filters.append({"source_gmail_message_id": source_gmail_message_id})
    if target_amount:
        existing_filters.append({"trainer_target_rate": target_amount})
    existing_query: Dict[str, Any] = {
        "direction": "outbound",
        "status": "sent",
        "mail_type": "mail3",
        "requirement_id": requirement_id,
        "trainer_id": trainer_id,
        "$or": existing_filters or [{"source_email_id": source_email_id or ""}],
    }
    existing = await db["email_logs"].find_one(
        existing_query,
        {"_id": 0, "email_id": 1, "sent_at": 1, "recipient": 1, "to_email": 1},
        sort=[("created_at", -1)],
    )
    if existing:
        sent_at = existing.get("sent_at") or now
        await db["shortlists"].update_one(
            {"requirement_id": requirement_id, "top_trainers.trainer_id": trainer_id},
            {"$set": {
                "top_trainers.$.pipeline_status": "slot_booked",
                "top_trainers.$.last_mail_type": "mail3",
                "top_trainers.$.last_mail_type_attempted": "mail3",
                "top_trainers.$.last_mail_attempted_at": sent_at,
                "top_trainers.$.last_mailed_at": sent_at,
                "top_trainers.$.last_mail_error": "",
                "top_trainers.$.commercial_status": "accepted_by_trainer",
                "top_trainers.$.commercial_accepted_at": sent_at,
                "top_trainers.$.updated_at": now,
                "updated_at": now,
            }},
        )
        return {
            "attempted": True,
            "success": True,
            "already_sent": True,
            "email_id": existing.get("email_id"),
            "to": existing.get("to_email") or existing.get("recipient"),
            "intent": intent,
        }

    trainer_email = _email_address(trainer.get("email") or trainer.get("trainer_email") or email_doc.get("from_email"))
    if not trainer_email:
        return {"attempted": True, "success": False, "reason": "missing_trainer_email", "error": "Trainer email missing", "intent": intent}

    message = _trainer_slot_booking_message(trainer, requirement, shortlist)
    settings_doc = await _load_admin_settings(db)
    smtp_config = settings_doc.get("emailCfg") or None
    message_id_header = generate_message_id()
    success, error = await _send_verified_workflow_email(db, requirement_id, trainer_id, "trainer_reply",
        to=trainer_email,
        subject=message["subject"],
        body=message["body"],
        smtp_config=smtp_config,
        message_id_header=message_id_header,
    )
    email_id = f"EML-{uuid.uuid4().hex[:10].upper()}"
    await db["email_logs"].insert_one({
        "email_id": email_id,
        "direction": "outbound",
        "recipient": trainer_email,
        "to_email": trainer_email,
        "subject": message["subject"],
        "gmail_message_id": message_id_header,
        "message_id_header": message_id_header,
        "body": message["body"],
        "body_snippet": message["body"][:300],
        "status": "sent" if success else "failed",
        "error_message": error if not success else "",
        "mail_type": "mail3",
        "source_email_id": source_email_id,
        "source_gmail_message_id": source_gmail_message_id,
        "source_commercial_negotiation_email_id": source_negotiation_email_id,
        "requirement_id": requirement_id,
        "trainer_id": trainer_id,
        "trainer_name": trainer.get("name") or email_doc.get("trainer_name") or "",
        "client_email": requirement.get("client_email") or "",
        "client_name": requirement.get("client_name") or requirement.get("client_company") or "",
        "trainer_target_rate": target_amount,
        "commercial_unit": (source_log or {}).get("commercial_unit") or trainer.get("commercial_unit") or "day",
        "sent_at": now if success else None,
        "created_at": now,
        "updated_at": now,
    })

    set_fields = {
        "top_trainers.$.pipeline_status": "slot_booked" if success else "waiting_reply2",
        "top_trainers.$.last_mail_type_attempted": "mail3",
        "top_trainers.$.last_mail_attempted_at": now,
        "top_trainers.$.commercial_status": "accepted_by_trainer" if success else "slot_booking_send_failed",
        "top_trainers.$.commercial_accepted_at": now,
        "top_trainers.$.updated_at": now,
        "updated_at": now,
    }
    if success:
        set_fields.update({
            "top_trainers.$.last_mail_type": "mail3",
            "top_trainers.$.last_mailed_at": now,
            "top_trainers.$.last_mail_error": "",
        })
    else:
        set_fields["top_trainers.$.last_mail_error"] = error or "Slot booking email failed"

    await db["shortlists"].update_one(
        {"requirement_id": requirement_id, "top_trainers.trainer_id": trainer_id},
        {"$set": set_fields},
    )

    return {
        "attempted": True,
        "success": success,
        "error": error or "",
        "email_id": email_id,
        "to": trainer_email,
        "subject": message["subject"],
        "intent": intent,
        "trainer_target_rate": target_amount,
    }


async def _send_trainer_mail3_if_missing(
    db: AsyncIOMotorDatabase,
    requirement_id: str,
    trainer_id: str,
    trainer: Dict[str, Any],
    requirement: Dict[str, Any],
    shortlist: Dict[str, Any],
    source_email_id: str = "",
    source_gmail_message_id: str = "",
) -> Dict[str, Any]:
    # Slots belong in Mail 1.  The legacy Mail 3 stage is retired and must
    # never send a second standalone trainer slot request.  A partial Mail 1
    # reply is handled by the single Mail 2 missing-details follow-up instead.
    return {
        "success": False,
        "skipped": True,
        "reason": "mail3_slot_request_retired",
        "error": "Slots are requested in Mail 1; use the one permitted Mail 2 follow-up only for missing slots.",
    }

    existing = await db["email_logs"].find_one(
        {
            "direction": "outbound",
            "status": "sent",
            "mail_type": "mail3",
            "requirement_id": requirement_id,
            "trainer_id": trainer_id,
        },
        {"_id": 0, "email_id": 1, "sent_at": 1, "recipient": 1, "to_email": 1},
        sort=[("created_at", -1)],
    )
    if existing:
        sent_at = existing.get("sent_at") or _now()
        await db["shortlists"].update_one(
            {"requirement_id": requirement_id, "top_trainers.trainer_id": trainer_id},
            {"$set": {
                "top_trainers.$.pipeline_status": "slot_booked",
                "top_trainers.$.last_mail_type": "mail3",
                "top_trainers.$.last_mail_type_attempted": "mail3",
                "top_trainers.$.last_mail_attempted_at": sent_at,
                "top_trainers.$.last_mailed_at": sent_at,
                "top_trainers.$.last_mail_error": "",
                "top_trainers.$.updated_at": _now(),
                "updated_at": _now(),
            }},
        )
        return {
            "success": True,
            "already_sent": True,
            "email_id": existing.get("email_id"),
            "to": existing.get("to_email") or existing.get("recipient"),
        }

    trainer_email = _email_address(trainer.get("email") or trainer.get("trainer_email"))
    if not trainer_email:
        return {"success": False, "reason": "missing_trainer_email", "error": "Trainer email missing"}

    # Make mail3 idempotent when two inbox workers process the same reply together.
    lock_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"mail3|{requirement_id}|{trainer_id}|{trainer_email.lower()}"))
    try:
        await db["email_send_locks"].insert_one({
            "_id": lock_id,
            "mail_type": "mail3",
            "requirement_id": requirement_id,
            "trainer_id": trainer_id,
            "created_at": _now(),
        })
    except DuplicateKeyError:
        return {"success": True, "already_sent": True, "already_sending": True, "to": trainer_email}

    message = _trainer_slot_booking_message(trainer, requirement, shortlist)
    settings_doc = await _load_admin_settings(db)
    message_id_header = generate_message_id()
    success, error = await _send_verified_workflow_email(db, requirement_id, trainer_id, "trainer_reply",
        to=trainer_email,
        subject=message["subject"],
        body=message["body"],
        smtp_config=settings_doc.get("emailCfg") or None,
        message_id_header=message_id_header,
    )
    now = _now()
    email_id = f"EML-{uuid.uuid4().hex[:10].upper()}"
    await db["email_logs"].insert_one({
        "email_id": email_id,
        "direction": "outbound",
        "recipient": trainer_email,
        "to_email": trainer_email,
        "subject": message["subject"],
        "gmail_message_id": message_id_header,
        "message_id_header": message_id_header,
        "body": message["body"],
        "body_snippet": message["body"][:300],
        "status": "sent" if success else "failed",
        "error_message": error if not success else "",
        "mail_type": "mail3",
        "source_email_id": source_email_id,
        "source_gmail_message_id": source_gmail_message_id,
        "requirement_id": requirement_id,
        "trainer_id": trainer_id,
        "trainer_name": trainer.get("name") or trainer.get("trainer_name") or "",
        "client_email": requirement.get("client_email") or shortlist.get("client_email") or "",
        "client_name": requirement.get("client_name") or requirement.get("client_company") or shortlist.get("client_name") or "",
        "sent_at": now if success else None,
        "created_at": now,
        "updated_at": now,
    })
    set_fields = {
        "top_trainers.$.pipeline_status": "slot_booked" if success else "details_received",
        "top_trainers.$.last_mail_type_attempted": "mail3",
        "top_trainers.$.last_mail_attempted_at": now,
        "top_trainers.$.updated_at": now,
        "updated_at": now,
    }
    if success:
        set_fields.update({
            "top_trainers.$.last_mail_type": "mail3",
            "top_trainers.$.last_mailed_at": now,
            "top_trainers.$.last_mail_error": "",
        })
    else:
        set_fields["top_trainers.$.last_mail_error"] = error or "Mail 3 slot booking send failed"
    await db["shortlists"].update_one(
        {"requirement_id": requirement_id, "top_trainers.trainer_id": trainer_id},
        {"$set": set_fields},
    )
    return {
        "success": bool(success),
        "error": error or "",
        "email_id": email_id,
        "to": trainer_email,
        "subject": message["subject"],
    }


async def _handle_trainer_slot_reply(
    db: AsyncIOMotorDatabase,
    email_doc: Dict[str, Any],
) -> Dict[str, Any]:
    source_mail_type = str(email_doc.get("source_outbound_mail_type") or "").strip()
    if source_mail_type in {"client_slots", "client_interview_schedule", "client_interview_reschedule_request"}:
        return {"attempted": False, "reason": "client_thread_not_trainer_slot_reply"}
    subject = str(email_doc.get("subject") or "")
    reply_text_preview = _strip_quoted_email_history(
        email_doc.get("classification_body")
        or email_doc.get("clean_body")
        or email_doc.get("raw_body")
        or email_doc.get("body")
        or ""
    )
    probable_slot_reply = _slot_reply_intent(reply_text_preview) in {"valid_slots", "unclear_slots", "too_many_slots"}
    is_slot_thread = (
        source_mail_type in {"mail3", "mail3_slot_followup", "mail3_too_many_slots", "mail4_reschedule_request"}
        or bool(re.search(r"(Interview Slot Booking|Slot Booking|Interview Availability|Trainer Availability Slots)", subject, flags=re.IGNORECASE))
        or probable_slot_reply
    )
    if not is_slot_thread:
        return {"attempted": False, "reason": "not_slot_reply_thread"}

    requirement_id = email_doc.get("requirement_id") or ""
    trainer_id = email_doc.get("trainer_id") or ""
    inferred_shortlist: Dict[str, Any] = {}
    inferred_trainer: Dict[str, Any] = {}
    if not requirement_id or not trainer_id:
        inferred_requirement_id, inferred_trainer_id, inferred_shortlist, inferred_trainer = await _find_active_slot_context_by_trainer_email(
            db,
            email_doc.get("from_email") or email_doc.get("sender") or "",
        )
        requirement_id = requirement_id or inferred_requirement_id
        trainer_id = trainer_id or inferred_trainer_id
    if not requirement_id or not trainer_id:
        return {"attempted": False, "reason": "missing_requirement_or_trainer_link"}

    shortlist = inferred_shortlist or await db["shortlists"].find_one({"requirement_id": requirement_id}, {"_id": 0}) or {}
    requirement = await db["requirements"].find_one({"requirement_id": requirement_id}, {"_id": 0}) or {}
    trainer = inferred_trainer or _find_shortlist_trainer(shortlist, trainer_id)
    if not trainer:
        trainer = await db["trainers"].find_one({"trainer_id": trainer_id}, {"_id": 0}) or {}
    if not trainer:
        trainer = {"trainer_id": trainer_id, "name": email_doc.get("trainer_name") or "Trainer"}

    sender_email = _email_address(email_doc.get("from_email") or email_doc.get("sender"))
    linked_trainer_email = _email_address(trainer.get("email") or trainer.get("trainer_email"))
    if sender_email and linked_trainer_email and sender_email.lower() != linked_trainer_email.lower():
        return {"attempted": False, "reason": "sender_not_linked_trainer"}

    is_reschedule_slot_reply = bool(
        source_mail_type == "mail4_reschedule_request"
        and trainer.get("reschedule_requested")
    )
    # A later/repeated trainer availability email must never move a completed
    # interview back to "Slot Booked".  The client handoff and calendar invite
    # are already complete when both delivery flags and the Meet link exist.
    existing_meet_link = _clean(trainer.get("meet_link") or trainer.get("interview_link"))
    if (
        trainer.get("interview_scheduled_at")
        and existing_meet_link
        and trainer.get("client_email_sent")
        and trainer.get("trainer_email_sent")
        and not is_reschedule_slot_reply
    ):
        return {
            "attempted": True,
            "success": True,
            "already_scheduled": True,
            "reason": "interview_already_scheduled",
            "interview_link": existing_meet_link,
        }

    trainer_email = _email_address(trainer.get("email") or trainer.get("trainer_email") or email_doc.get("from_email"))
    reply_text = reply_text_preview
    intent = _slot_reply_intent(reply_text)
    # A trainer may say that the original date is unavailable and immediately
    # provide three replacements.  Those usable replacements take precedence
    # over the unavailable wording.
    if is_reschedule_slot_reply and _has_proper_interview_slots(reply_text):
        intent = "valid_slots"
    now = _now()
    source_log = await _latest_mail3_log(db, email_doc, requirement_id, trainer_id)
    source_time = (source_log or {}).get("sent_at") or (source_log or {}).get("created_at")

    if intent == "rejected":
        if is_reschedule_slot_reply:
            client_email = await _client_email_from_context(db, requirement_id, trainer_email, requirement, shortlist)
            client_name = _client_name_from_context(requirement, shortlist)
            technology = _clean(
                requirement.get("technology_needed")
                or requirement.get("technology")
                or requirement.get("domain")
                or shortlist.get("technology_needed")
                or "training"
            )
            requested_date = _clean(trainer.get("reschedule_requested_date"))
            if not client_email:
                await db["shortlists"].update_one(
                    {"requirement_id": requirement_id, "top_trainers.trainer_id": trainer_id},
                    {"$set": {
                        "top_trainers.$.pipeline_status": "interview_reschedule_requested",
                        "top_trainers.$.slot_status": "reschedule_needs_client_date",
                        "top_trainers.$.reschedule_trainer_reply": reply_text,
                        "top_trainers.$.last_mail_error": "Client email missing for reschedule date request.",
                        "top_trainers.$.updated_at": now,
                        "updated_at": now,
                    }},
                )
                return {
                    "attempted": True,
                    "success": False,
                    "reason": "missing_client_email_for_reschedule",
                    "intent": intent,
                    "error": "Client email missing for reschedule date request.",
                }
            subject_line = f"Alternate Interview Date Required - {technology}"
            unavailable_date = f" for {requested_date}" if requested_date else ""
            reference_body = (
                f"{_client_time_greeting(client_name)},\n\n"
                f"The trainer is not available{unavailable_date}.\n\n"
                "Please share your preferred alternate interview date, including the time zone. "
                "Once you confirm the date, we will ask the trainer for exactly three convenient slots on that date.\n\n"
                "Regards,\nClahan Technologies"
            )
            body, generation_source = await _reschedule_mail_body(
                db=db,
                requirement=requirement,
                recipient_kind="client",
                subject=subject_line,
                inbound_text=reply_text,
                reference_body=reference_body,
                requested_date=requested_date,
            )
            settings_doc = await _load_admin_settings(db)
            message_id_header = generate_message_id()
            success, error = await _send_verified_workflow_email(db, requirement_id, trainer_id, "client_reply",
                to=client_email,
                subject=subject_line,
                body=body,
                smtp_config=settings_doc.get("emailCfg") or None,
                message_id_header=message_id_header,
            )
            email_id = f"EML-{uuid.uuid4().hex[:10].upper()}"
            await db["email_logs"].insert_one({
                "email_id": email_id,
                "direction": "outbound",
                "recipient": client_email,
                "to_email": client_email,
                "subject": subject_line,
                "gmail_message_id": message_id_header,
                "message_id_header": message_id_header,
                "body": body,
                "body_snippet": body[:300],
                "status": "sent" if success else "failed",
                "error_message": error if not success else "",
                "mail_type": "client_interview_reschedule_date_request",
                "source_email_id": email_doc.get("email_id"),
                "source_gmail_message_id": _current_inbound_message_id(email_doc),
                "requirement_id": requirement_id,
                "trainer_id": trainer_id,
                "trainer_name": trainer.get("name") or trainer.get("trainer_name") or "Trainer",
                "client_email": client_email,
                "client_name": client_name,
                "reschedule_requested": True,
                "reschedule_requested_date": requested_date,
                "generation_source": generation_source,
                "sent_at": now if success else None,
                "created_at": now,
                "updated_at": now,
            })
            await db["shortlists"].update_one(
                {"requirement_id": requirement_id, "top_trainers.trainer_id": trainer_id},
                {"$set": {
                    "top_trainers.$.pipeline_status": "interview_reschedule_requested",
                    "top_trainers.$.slot_status": "reschedule_waiting_client_date" if success else "reschedule_client_date_send_failed",
                    "top_trainers.$.reschedule_requested": True,
                    "top_trainers.$.reschedule_requested_by": "client",
                    "top_trainers.$.reschedule_trainer_reply": reply_text,
                    "top_trainers.$.reschedule_client_date_email_id": email_id if success else "",
                    "top_trainers.$.last_mail_type": "client_interview_reschedule_date_request",
                    "top_trainers.$.last_mail_error": "" if success else error,
                    "top_trainers.$.updated_at": now,
                    "updated_at": now,
                }},
            )
            return {
                "attempted": True,
                "success": bool(success),
                "reason": "trainer_unavailable_asked_client_for_alternate_date",
                "intent": intent,
                "email_id": email_id,
                "to": client_email,
                "error": error or "",
                "sent_at": now if success else None,
            }
        await db["shortlists"].update_one(
            {"requirement_id": requirement_id, "top_trainers.trainer_id": trainer_id},
            {"$set": {
                "top_trainers.$.pipeline_status": "rejected",
                "top_trainers.$.slot_status": "rejected_by_trainer",
                "top_trainers.$.slot_rejected_at": now,
                "top_trainers.$.updated_at": now,
                "updated_at": now,
            }},
        )
        return {"attempted": True, "success": True, "reason": "trainer_rejected_slot", "intent": intent}

    if intent in {"too_many_slots", "unclear_slots", "unknown"}:
        # Mail 1 already asks for exactly three dated slots.  The only valid
        # follow-up is the one idempotent Mail 2 request for that missing
        # item.  The former Mail 3 wording asking for "2-3" slots is retired.
        followup_result = await _send_missing_trainer_details_followup(
            db,
            email_doc={
                **email_doc,
                "trainer_name": email_doc.get("trainer_name") or trainer.get("name") or trainer.get("trainer_name"),
                "classification_body": reply_text,
            },
            requirement=requirement,
            trainer_state=trainer,
            missing_details=["Exactly three interview/discussion slots (date, time, and time zone)"],
            now=now,
        )
        success = bool(followup_result.get("success") or followup_result.get("already_attempted"))
        return {
            "attempted": True,
            "success": success,
            "error": "" if success else _clean(followup_result.get("error") or followup_result.get("reason")),
            "email_id": followup_result.get("email_id") or "",
            "to": trainer_email,
            "intent": intent,
            "mail_type": "mail2_followup",
            "reason": "one_missing_slot_followup",
        }

    client_email = await _client_email_from_context(db, requirement_id, trainer_email, requirement, shortlist)
    if not client_email:
        await db["shortlists"].update_one(
            {"requirement_id": requirement_id, "top_trainers.trainer_id": trainer_id},
            {"$set": {
                "top_trainers.$.slot_status": "missing_client_email",
                "top_trainers.$.client_slot_error": "Client email missing; trainer slots were not sent to client.",
                "top_trainers.$.slot_reply_at": now,
                "top_trainers.$.slot_reply_text": reply_text,
                "top_trainers.$.updated_at": now,
                "updated_at": now,
            }},
        )
        return {"attempted": True, "success": False, "reason": "missing_client_email", "intent": intent, "error": "Client email missing"}

    duplicate_terms = []
    if email_doc.get("email_id"):
        duplicate_terms.append({"source_email_id": email_doc.get("email_id")})
    source_gmail_message_id = _current_inbound_message_id(email_doc)
    if source_gmail_message_id:
        duplicate_terms.append({"source_gmail_message_id": source_gmail_message_id})
    duplicate_query = {
        "direction": "outbound",
        "status": "sent",
        "mail_type": "client_slots",
        "requirement_id": requirement_id,
        "trainer_id": trainer_id,
    }
    if duplicate_terms:
        duplicate_query["$or"] = duplicate_terms
    elif source_time:
        duplicate_query["created_at"] = {"$gte": source_time}
    existing = await db["email_logs"].find_one(
        duplicate_query,
        {"_id": 0, "email_id": 1, "to_email": 1, "recipient": 1, "sent_at": 1},
        sort=[("created_at", -1)],
    )
    if existing:
        sent_at = existing.get("sent_at") or now
        await db["shortlists"].update_one(
            {"requirement_id": requirement_id, "top_trainers.trainer_id": trainer_id},
            {"$set": {
                "top_trainers.$.pipeline_status": "slot_booked",
                "top_trainers.$.slot_status": "sent_to_client",
                "top_trainers.$.slot_reply_at": now,
                "top_trainers.$.slot_reply_text": reply_text,
                "top_trainers.$.client_slots_sent": True,
                "top_trainers.$.client_slots_sent_at": sent_at,
                "top_trainers.$.client_slots_email_id": existing.get("email_id"),
                "top_trainers.$.client_slot_error": "",
                "top_trainers.$.client_handoff_error_detail": "",
                "top_trainers.$.client_handoff_retry_after": None,
                "top_trainers.$.updated_at": now,
                "updated_at": now,
            }},
        )
        return {
            "attempted": True,
            "success": True,
            "already_sent": True,
            "email_id": existing.get("email_id"),
            "to": existing.get("to_email") or existing.get("recipient"),
            "intent": intent,
        }

    pending_retry_after = trainer.get("client_handoff_retry_after")
    from shared.handoff_inputs import handoff_input_version
    input_version = handoff_input_version(requirement)
    if (trainer.get("slot_status") == "client_handoff_needs_input"
            and trainer.get("client_handoff_input_version") == input_version):
        # Retry once after requirement inputs change; unchanged invalid inputs
        # stay paused without repeated document generation or failed mail logs.
        return {
            "attempted": False,
            "success": False,
            "needs_input": True,
            "reason": "client_handoff_needs_input",
            "intent": intent,
            "error": "Client handoff needs client input before delivery.",
        }
    if isinstance(pending_retry_after, str):
        pending_retry_after = _parse_retry_after(f"Retry after {pending_retry_after}")
    if isinstance(pending_retry_after, datetime) and pending_retry_after > now:
        return {
            "attempted": True,
            "success": False,
            "retry_pending": True,
            "reason": "client_handoff_retry_pending",
            "retry_after": pending_retry_after,
            "intent": intent,
            "error": "Client handoff is queued for automatic retry.",
        }

    parsed_options = _slot_options_from_text(reply_text)
    slot_text = "\n".join(
        option["start"].strftime("%d %B %Y, %I:%M %p IST")
        for option in parsed_options
    ) if len(parsed_options) == 3 else _extract_slot_lines(reply_text)
    if not _has_proper_interview_slots(slot_text):
        await db["shortlists"].update_one(
            {"requirement_id": requirement_id, "top_trainers.trainer_id": trainer_id},
            {"$set": {
                "top_trainers.$.pipeline_status": "slot_booked",
                "top_trainers.$.slot_status": "invalid_slot_text",
                "top_trainers.$.slot_reply_at": now,
                "top_trainers.$.slot_reply_text": reply_text,
                "top_trainers.$.client_slot_error": "Trainer reply did not include dated time slots; client slot mail was not sent.",
                "top_trainers.$.updated_at": now,
                "updated_at": now,
            }},
        )
        return {
            "attempted": True,
            "success": False,
            "reason": "invalid_slot_text",
            "error": "Trainer reply did not include dated time slots; client slot mail was not sent.",
        }
    # The trainer may include details and slots in one reply.  Initialise this
    # before the optional lookup so client handoff never fails when there is
    # no earlier, separate details-only reply.
    detail_reply_text = ""
    detail_reply_query = {
        "direction": {"$in": ["inbound", "received"]},
        "requirement_id": requirement_id,
        "source_outbound_mail_type": {"$nin": ["mail3", "mail3_slot_booking", "mail3_slot_followup", "mail3_too_many_slots"]},
        "mail_type": {"$nin": ["mail3", "mail3_slot_booking", "mail3_slot_followup", "mail3_too_many_slots"]},
        "$or": [
            {"trainer_id": trainer_id},
            {"from_email": {"$regex": f"^{re.escape(_email_address(trainer.get('email') or trainer.get('trainer_email')))}$", "$options": "i"}},
            {"sender": {"$regex": f"^{re.escape(_email_address(trainer.get('email') or trainer.get('trainer_email')))}$", "$options": "i"}},
        ],
    }
    if email_doc.get("created_at"):
        detail_reply_query["created_at"] = {"$lte": email_doc.get("created_at")}
    latest_detail_reply = await db["email_logs"].find_one(
        detail_reply_query,
        {"_id": 0, "body": 1, "body_snippet": 1, "reply_text": 1, "mail_type": 1, "created_at": 1, "sent_at": 1},
        sort=[("created_at", -1)],
    )
    if latest_detail_reply:
        detail_reply_text = _clean(latest_detail_reply.get("body") or latest_detail_reply.get("reply_text") or latest_detail_reply.get("body_snippet"))
        if detail_reply_text:
            trainer = {
                **trainer,
                "reply_text": trainer.get("reply_text") or detail_reply_text,
                "last_reply_snippet": trainer.get("last_reply_snippet") or detail_reply_text[:800],
                "details_reply_text": trainer.get("details_reply_text") or detail_reply_text,
            }
    message = _client_slots_message(requirement, shortlist, trainer, slot_text)
    settings_doc = await _load_admin_settings(db)
    smtp_config = settings_doc.get("emailCfg") or None
    message_id_header = ""
    email_id = f"EML-{uuid.uuid4().hex[:10].upper()}"
    retry_after: Optional[datetime] = None
    technical_error = ""
    handoff_in_progress = False
    needs_input = False
    try:
        async with httpx.AsyncClient(timeout=300) as client:
            response = await _post_with_local_fallback(
                client,
                f"{TRAINER_SERVICE_URL}/api/v1/shortlists/send-client-slots",
                json={
                    "requirement_id": requirement_id,
                    "trainer_id": trainer_id,
                    "trainer_name": trainer.get("name") or email_doc.get("trainer_name") or "",
                    "client_email": client_email,
                    "client_name": _client_name_from_context(requirement, shortlist),
                    "slot_text": slot_text,
                    "trainer_details_text": detail_reply_text,
                    "smtp_config": smtp_config,
                },
            )
            response.raise_for_status()
            sent = response.json()
        if sent.get("pending_approval"):
            # Preparation is complete, but no email has been authorized. Do
            # not create a failed/sent log or schedule more preparation retries.
            return {
                "attempted": True, "success": False, "pending_approval": True,
                "reason": "client_handoff_pending_approval", "error": "",
                "package_id": sent.get("package_id"), "slot_text": slot_text,
            }
        if sent.get("needs_input") or sent.get("status") == "needs_input":
            # A 422 from document/lab generation is a client-input problem,
            # not a transient transport failure. Keep it visible and stop the
            # inbox retry loop until the missing requirement data is confirmed.
            needs_input = True
            success = False
            technical_error = _clean(sent.get("message") or sent.get("error") or "Required client inputs are missing.")
            error = "Client handoff needs client input before delivery."
            retry_after = None
            email_id = ""
        else:
            # The client handoff is complete only after the downstream service
            # confirms an actual outbound email record.  A generic 200 response
            # must not turn the UI green when SMTP delivery did not occur.
            downstream_email_id = _clean(sent.get("email_id"))
            success = bool(sent.get("success")) and bool(downstream_email_id)
            error = "" if success else _clean(
                sent.get("error")
                or sent.get("error_message")
                or sent.get("message")
                or "Client handoff was not confirmed as delivered."
            )
            email_id = downstream_email_id or email_id
    except httpx.HTTPStatusError as exc:
        response = exc.response
        try:
            response_detail: Any = response.json()
        except Exception:
            response_detail = response.text
        if isinstance(response_detail, dict):
            response_detail = response_detail.get("detail") or response_detail.get("error") or response_detail
        technical_error = _clean(response_detail) or f"Trainer service returned HTTP {response.status_code}"
        handoff_in_progress = response.status_code == 409 and "progress" in technical_error.lower()
        retry_after = _client_handoff_retry_after(response_detail, now)
        success = False
        needs_input = response.status_code == 422
        error = (
            "Another worker is completing the client handoff. Delivery status will update automatically."
            if handoff_in_progress
            else "Client handoff needs client input before delivery."
            if needs_input
            else "Client handoff is temporarily delayed and will retry automatically."
        )
        if needs_input:
            retry_after = None
    except Exception as exc:
        technical_error = str(exc)
        retry_after = _client_handoff_retry_after(technical_error, now)
        success = False
        error = "Client handoff is temporarily delayed and will retry automatically."

    if not success:
        technical_error = technical_error or error
        retry_after = retry_after or _client_handoff_retry_after(technical_error, now)

    # The email-service has already atomically claimed the idempotency key.
    # A competing worker must not overwrite the successful worker's shortlist
    # state with a false failure while that claimed send is still running.
    if handoff_in_progress:
        return {
            "attempted": True,
            "success": False,
            "retry_pending": True,
            "reason": "client_handoff_in_progress",
            "retry_after": retry_after,
            "intent": intent,
            "error": error,
        }

    # A needs-input response is a paused workflow, not an attempted email.
    # Do not create a misleading failed delivery record; the handoff state
    # below remains visible on the shortlist and resumes when inputs change.
    if not success and not needs_input:
        await db["email_logs"].insert_one({
            "email_id": email_id,
            "direction": "outbound",
            "recipient": client_email,
            "to_email": client_email,
            "subject": message["subject"],
            "gmail_message_id": message_id_header,
            "message_id_header": message_id_header,
            "body": message["body"],
            "body_snippet": message["body"][:300],
            "status": "sent" if success else "failed",
            "error_message": error if not success else "",
            "error_detail": technical_error if not success else "",
            "mail_type": "client_slots",
            "source_email_id": email_doc.get("email_id"),
            "source_gmail_message_id": source_gmail_message_id,
            "source_mail3_email_id": (source_log or {}).get("email_id") or "",
            "requirement_id": requirement_id,
            "trainer_id": trainer_id,
            "trainer_name": trainer.get("name") or email_doc.get("trainer_name") or "",
            "client_email": client_email,
            "slot_text": slot_text,
            "sent_at": now if success else None,
            "created_at": now,
            "updated_at": now,
        })
    retry_pending = not success and not needs_input
    update_filter: Dict[str, Any] = {
        "requirement_id": requirement_id,
        "top_trainers.trainer_id": trainer_id,
    }
    if not success:
        # A concurrent successful sender wins.  Do not regress a delivered
        # handoff back to a retry state.
        update_filter["top_trainers"] = {
            "$elemMatch": {
                "trainer_id": trainer_id,
                "client_slots_sent": {"$ne": True},
            }
        }
    update_fields = {
        "top_trainers.$.pipeline_status": "slot_booked",
        "top_trainers.$.slot_status": "sent_to_client" if success else ("client_handoff_needs_input" if needs_input else "client_handoff_retry_pending"),
        "top_trainers.$.slot_reply_at": now,
        "top_trainers.$.slot_reply_text": slot_text,
        "top_trainers.$.client_slots_sent": bool(success),
        "top_trainers.$.client_slots_sent_at": now if success else None,
        "top_trainers.$.client_slots_email_id": email_id if success else "",
        "top_trainers.$.client_slot_error": "" if success else error,
        "top_trainers.$.client_handoff_error_detail": "" if success else technical_error,
        "top_trainers.$.client_handoff_retry_after": None if success or needs_input else retry_after,
        "top_trainers.$.last_mail_error": "" if success else error,
        "top_trainers.$.reschedule_slots_sent_at": now if success and trainer.get("reschedule_requested") else trainer.get("reschedule_slots_sent_at"),
        "top_trainers.$.updated_at": now,
        "updated_at": now,
    }
    if needs_input:
        update_fields["pipeline_summary.current_stage"] = "client_handoff_needs_input"
        update_fields["top_trainers.$.client_handoff_input_version"] = input_version
    update_doc: Dict[str, Any] = {"$set": update_fields}
    if not success:
        update_doc["$inc"] = {"top_trainers.$.client_handoff_attempts": 1}
    await db["shortlists"].update_one(
        update_filter,
        update_doc,
    )
    return {
        "attempted": True,
        "success": success,
        "retry_pending": retry_pending,
        "needs_input": needs_input,
        "retry_after": retry_after if retry_pending else None,
        "error": error or "",
        "error_detail": technical_error if not success else "",
        "email_id": email_id,
        "to": client_email,
        "intent": intent,
        "slot_text": slot_text,
    }


def _extract_slot_selection_text(text: Any) -> str:
    reply_text = _strip_quoted_email_history(text)
    lines = [line.strip() for line in reply_text.splitlines() if line.strip()]
    for line in lines:
        if re.search(r"\b(slot\s*\d+|\d{1,2}[:.]\d{2}|\b(?:am|pm)\b|date|on)\b", line, flags=re.IGNORECASE):
            return line
    return lines[0] if lines else reply_text


def _normalise_slot_text(text: Any) -> str:
    return (
        str(text or "")
        .replace("\u00a0", " ")
        .replace("\u202f", " ")
        .replace("\r\n", "\n")
        .replace("\r", "\n")
        .replace("\u2013", "-")
        .replace("\u2014", "-")
        .replace("\u2212", "-")
        .replace("\ufffd", "-")
        .replace("a.m.", "am")
        .replace("p.m.", "pm")
        .replace("a.m", "am")
        .replace("p.m", "pm")
        .replace("*", " ")
    )


_SLOT_MONTHS = {
    "jan": 1, "january": 1, "feb": 2, "february": 2,
    "mar": 3, "march": 3, "apr": 4, "april": 4, "may": 5,
    "jun": 6, "june": 6, "jul": 7, "july": 7, "aug": 8,
    "august": 8, "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10, "nov": 11, "november": 11,
    "dec": 12, "december": 12,
}
_SLOT_MONTH_PATTERN = (
    r"jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|"
    r"jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:t(?:ember)?)?|"
    r"oct(?:ober)?|nov(?:ember)?|dec(?:ember)?"
)


def _slot_date_value(day: Any, month: Any, year: Any = None) -> Optional[datetime]:
    try:
        parsed_day = int(day)
        parsed_month = int(month)
        if year is not None:
            parsed_year = int(year)
            if parsed_year < 100:
                parsed_year += 2000
            return datetime(parsed_year, parsed_month, parsed_day)

        # Yearless dates use their next plausible occurrence. Keep dates just
        # passed this month in the current year so stale replies are rejected
        # instead of silently becoming appointments next year.
        today = datetime.now(LOCAL_TZ).date()
        candidate_year = today.year
        for _ in range(9):
            try:
                candidate = datetime(candidate_year, parsed_month, parsed_day)
            except ValueError:
                candidate_year += 1
                continue
            if candidate.date() >= today - timedelta(days=30):
                return candidate
            candidate_year += 1
        return None
    except (TypeError, ValueError):
        return None


def _slot_date_matches(text: Any) -> List[Dict[str, Any]]:
    """Find explicit date values and their positions in ordinary email prose."""
    clean = _normalise_slot_text(text)
    matches: List[Dict[str, Any]] = []
    seen: set[Tuple[int, int]] = set()

    def add(match: re.Match, day: Any, month: Any, year: Any) -> None:
        value = _slot_date_value(day, month, year)
        span = match.span()
        if value and span not in seen:
            matches.append({"start": span[0], "end": span[1], "value": value})
            seen.add(span)

    # ISO dates are common in calendar exports and should not be interpreted
    # using the Indian DD/MM order used for the other numeric format.
    for match in re.finditer(r"\b(20\d{2})\s*[-/.]\s*(\d{1,2})\s*[-/.]\s*(\d{1,2})\b", clean):
        add(match, match.group(3), match.group(2), match.group(1))
    # Do not allow spaces inside numeric dates: otherwise a slot label such as
    # "Slot 1 - 08/09/2026" can be misread as 1-Aug-2009. Slash dates use
    # day/month order; ISO dates above are handled separately.
    def numeric_date_parts(first: str, second: str) -> Tuple[int, int]:
        first_value, second_value = int(first), int(second)
        # Prefer India-style DD/MM. If only the second component can be a day,
        # accept the common US MM/DD order as well.
        if first_value <= 12 < second_value:
            return second_value, first_value
        return first_value, second_value

    for match in re.finditer(r"\b(\d{1,2})[/.](\d{1,2})[/.](\d{2,4})\b", clean):
        day, month = numeric_date_parts(match.group(1), match.group(2))
        add(match, day, month, match.group(3))
    # A yearless dotted number such as 4.30 is a common time format; only
    # accept compact slash dates without a year to avoid reading it as Apr 30.
    for match in re.finditer(r"\b(\d{1,2})/(\d{1,2})\b(?!\s*[/.-]\s*\d{2,4}\b)", clean):
        day, month = numeric_date_parts(match.group(1), match.group(2))
        add(match, day, month, None)
    for match in re.finditer(
        rf"\b(\d{{1,2}})(?:st|nd|rd|th)?(?:\s+of)?\s+({_SLOT_MONTH_PATTERN})(?:\s*,?\s+(\d{{2,4}}))?\b",
        clean,
        flags=re.IGNORECASE,
    ):
        add(match, match.group(1), _SLOT_MONTHS.get(match.group(2).lower()), match.group(3))
    for match in re.finditer(
        rf"\b({_SLOT_MONTH_PATTERN})\s+(\d{{1,2}})(?:st|nd|rd|th)?(?:\s*,?\s+(\d{{2,4}}))?\b",
        clean,
        flags=re.IGNORECASE,
    ):
        add(match, match.group(2), _SLOT_MONTHS.get(match.group(1).lower()), match.group(3))

    today = datetime.now(LOCAL_TZ).date()
    relative_dates = (
        (r"\b(?:the\s+)?day[\s-]+after[\s-]+tomorrow\b", 2),
        (r"\b(?:the\s+)?day[\s-]+before[\s-]+yesterday\b", -2),
        (r"\btomorrow\b", 1),
        (r"\byesterday\b", -1),
        (r"\btoday\b", 0),
    )
    relative_spans: List[Tuple[int, int]] = []
    for pattern, offset in relative_dates:
        for match in re.finditer(pattern, clean, flags=re.IGNORECASE):
            if any(start <= match.start() and match.end() <= end for start, end in relative_spans):
                continue
            value = datetime.combine(today + timedelta(days=offset), datetime.min.time())
            if match.span() not in seen:
                matches.append({"start": match.start(), "end": match.end(), "value": value})
                seen.add(match.span())
                relative_spans.append(match.span())

    weekday_numbers = {
        "monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3,
        "friday": 4, "saturday": 5, "sunday": 6,
    }
    weekday_pattern = (
        r"\b(?:(next|this(?:\s+coming)?|coming)\s+)?"
        r"(monday|mon|tuesday|tues|tue|wednesday|weds|wed|thursday|thurs|thur|thu|"
        r"friday|fri|saturday|satur|sat|sunday|sun)\b"
    )
    weekday_aliases = {
        "mon": "monday", "tue": "tuesday", "tues": "tuesday",
        "wed": "wednesday", "weds": "wednesday", "thu": "thursday",
        "thur": "thursday", "thurs": "thursday", "fri": "friday",
        "sat": "saturday", "satur": "saturday", "sun": "sunday",
    }
    for match in re.finditer(weekday_pattern, clean, flags=re.IGNORECASE):
        modifier = re.sub(r"\s+coming$", "", (match.group(1) or "").lower())
        weekday_text = match.group(2).lower()
        weekday_name = weekday_aliases.get(weekday_text, weekday_text)
        target_weekday = weekday_numbers.get(weekday_name)
        if target_weekday is None:
            continue
        delta = target_weekday - today.weekday()
        if modifier in {"next", "coming"}:
            delta %= 7
            if delta == 0:
                delta = 7
        elif modifier != "this":
            delta %= 7
        value = datetime.combine(today + timedelta(days=delta), datetime.min.time())
        if match.span() not in seen:
            matches.append({"start": match.start(), "end": match.end(), "value": value})
            seen.add(match.span())
    return sorted(matches, key=lambda item: item["start"])


def _parse_slot_date(text: str) -> Optional[datetime]:
    matches = _slot_date_matches(text)
    return matches[0]["value"] if matches else None


def _time_to_24h(hour: int, minute: int, meridiem: str) -> tuple[int, int]:
    meridiem = (meridiem or "").lower().replace(".", "")
    if meridiem == "pm" and hour != 12:
        hour += 12
    if meridiem == "am" and hour == 12:
        hour = 0
    return hour, minute


def _ist_wall_time_to_utc(value: datetime) -> datetime:
    """Store parsed interview slots as UTC while preserving their IST wall time.

    Slot text is parsed as a naive local time (for example, 6:00 PM IST).
    MongoDB treats naive datetimes as UTC, so persisting it unchanged makes
    schedulers run 5 hours 30 minutes late.
    """
    return value.replace(tzinfo=LOCAL_TZ).astimezone(timezone.utc).replace(tzinfo=None)


def _slot_time_candidates(text: Any) -> List[Dict[str, Any]]:
    """Extract every time or time range without relying on email line breaks."""
    clean = _normalise_slot_text(text)
    candidates: List[Dict[str, Any]] = []
    # Do not mistake the numeric part of a timezone offset (UTC+05:30) for
    # another appointment time.
    occupied: List[Tuple[int, int]] = [
        match.span()
        for match in re.finditer(
            r"\b(?:UTC|GMT)\s*[+-]\s*\d{1,2}(?::?\d{2})?\b",
            clean,
            flags=re.IGNORECASE,
        )
    ]
    occupied.extend((item["start"], item["end"]) for item in _slot_date_matches(clean))
    meridiem = r"a\.?m\.?|p\.?m\.?"

    def add(
        match: re.Match,
        start_hour: Any,
        start_minute: Any,
        start_meridiem: Any,
        end_hour: Any = None,
        end_minute: Any = None,
        end_meridiem: Any = None,
    ) -> None:
        try:
            start_hour_value = int(start_hour)
            start_minute_value = int(start_minute or 0)
            end_hour_value = int(end_hour) if end_hour is not None else None
            end_minute_value = int(end_minute or 0) if end_hour is not None else None
        except (TypeError, ValueError):
            return
        if not 0 <= start_minute_value <= 59 or (end_minute_value is not None and not 0 <= end_minute_value <= 59):
            return
        start_meridiem_value = str(start_meridiem or "").lower().replace(".", "")
        end_meridiem_value = str(end_meridiem or "").lower().replace(".", "")
        if start_meridiem_value:
            if not 1 <= start_hour_value <= 12:
                return
        elif not 0 <= start_hour_value <= 23:
            return
        if end_hour_value is not None:
            if end_meridiem_value:
                if not 1 <= end_hour_value <= 12:
                    return
            elif not 0 <= end_hour_value <= 23:
                return
        candidates.append({
            "start": match.start(), "end": match.end(),
            "start_hour": start_hour_value, "start_minute": start_minute_value,
            "start_meridiem": start_meridiem_value,
            "end_hour": end_hour_value, "end_minute": end_minute_value,
            "end_meridiem": end_meridiem_value,
        })
        occupied.append(match.span())

    def overlaps(span: Tuple[int, int]) -> bool:
        return any(span[0] < end and start < span[1] for start, end in occupied)

    # Accept both full ranges (10 AM - 10:30 AM) and abbreviated ranges
    # (10 - 11 AM). The end meridiem is propagated to the start when omitted.
    for match in re.finditer(
        rf"(?<![\w:])(?P<start_hour>0?[1-9]|1[0-2])(?:(?::|\.)(?P<start_minute>[0-5]\d))?\s*"
        rf"(?P<start_meridiem>{meridiem})?\s*(?:-|to|until)\s*"
        rf"(?P<end_hour>0?[1-9]|1[0-2])(?:(?::|\.)(?P<end_minute>[0-5]\d))?\s*"
        rf"(?P<end_meridiem>{meridiem})(?!\w)",
        clean,
        flags=re.IGNORECASE,
    ):
        if not overlaps(match.span()):
            add(
                match, match.group("start_hour"), match.group("start_minute"),
                match.group("start_meridiem") or match.group("end_meridiem"),
                match.group("end_hour"), match.group("end_minute"), match.group("end_meridiem"),
            )
    for match in re.finditer(
        r"(?<![\w:])(?P<start_hour>[01]?\d|2[0-3])(?::|\.)(?P<start_minute>[0-5]\d)\s*"
        r"(?:-|to|until)\s*(?P<end_hour>[01]?\d|2[0-3])(?::|\.)(?P<end_minute>[0-5]\d)(?!\d)",
        clean,
        flags=re.IGNORECASE,
    ):
        if not overlaps(match.span()):
            add(
                match, match.group("start_hour"), match.group("start_minute"), "",
                match.group("end_hour"), match.group("end_minute"), "",
            )

    for match in re.finditer(
        rf"(?<![\w:])(?P<hour>0?[1-9]|1[0-2])(?:(?::|\.)(?P<minute>[0-5]\d))?\s*"
        rf"(?P<meridiem>{meridiem})(?!\w)",
        clean,
        flags=re.IGNORECASE,
    ):
        if not overlaps(match.span()):
            add(match, match.group("hour"), match.group("minute"), match.group("meridiem"))
    for match in re.finditer(
        r"(?<![\w:])(?P<hour>[01]?\d|2[0-3])(?::|\.)(?P<minute>[0-5]\d)(?!\d)",
        clean,
    ):
        if not overlaps(match.span()):
            add(match, match.group("hour"), match.group("minute"), "")
    return sorted(candidates, key=lambda item: item["start"])


_SLOT_TIMEZONE_ABBREVIATIONS = {
    "UTC": timezone.utc, "GMT": timezone.utc, "Z": timezone.utc,
    "IST": timezone(timedelta(hours=5, minutes=30)),
    "EST": timezone(timedelta(hours=-5)), "EDT": timezone(timedelta(hours=-4)),
    "CST": timezone(timedelta(hours=-6)), "CDT": timezone(timedelta(hours=-5)),
    "MST": timezone(timedelta(hours=-7)), "MDT": timezone(timedelta(hours=-6)),
    "PST": timezone(timedelta(hours=-8)), "PDT": timezone(timedelta(hours=-7)),
    "WET": timezone.utc, "WEST": timezone(timedelta(hours=1)),
    "CET": timezone(timedelta(hours=1)), "CEST": timezone(timedelta(hours=2)),
    "EET": timezone(timedelta(hours=2)), "EEST": timezone(timedelta(hours=3)),
    "JST": timezone(timedelta(hours=9)), "KST": timezone(timedelta(hours=9)),
    "SGT": timezone(timedelta(hours=8)), "HKT": timezone(timedelta(hours=8)),
    "AEST": timezone(timedelta(hours=10)), "AEDT": timezone(timedelta(hours=11)),
    "NZST": timezone(timedelta(hours=12)), "NZDT": timezone(timedelta(hours=13)),
}
_SLOT_TIMEZONE_NAMES = {
    "india standard time": _SLOT_TIMEZONE_ABBREVIATIONS["IST"],
    "eastern standard time": _SLOT_TIMEZONE_ABBREVIATIONS["EST"],
    "eastern daylight time": _SLOT_TIMEZONE_ABBREVIATIONS["EDT"],
    "central standard time": _SLOT_TIMEZONE_ABBREVIATIONS["CST"],
    "central daylight time": _SLOT_TIMEZONE_ABBREVIATIONS["CDT"],
    "mountain standard time": _SLOT_TIMEZONE_ABBREVIATIONS["MST"],
    "mountain daylight time": _SLOT_TIMEZONE_ABBREVIATIONS["MDT"],
    "pacific standard time": _SLOT_TIMEZONE_ABBREVIATIONS["PST"],
    "pacific daylight time": _SLOT_TIMEZONE_ABBREVIATIONS["PDT"],
    "central european time": _SLOT_TIMEZONE_ABBREVIATIONS["CET"],
    "central european summer time": _SLOT_TIMEZONE_ABBREVIATIONS["CEST"],
}


def _slot_timezone_from_text(text: Any):
    clean = _normalise_slot_text(text)
    offset_match = re.search(
        r"\b(?:UTC|GMT)\s*([+-])\s*(\d{1,2})(?::?(\d{2}))?\b",
        clean,
        flags=re.IGNORECASE,
    )
    if offset_match:
        hours = int(offset_match.group(2))
        minutes = int(offset_match.group(3) or 0)
        if hours <= 14 and minutes < 60 and not (hours == 14 and minutes):
            delta = timedelta(hours=hours, minutes=minutes)
            return timezone(delta if offset_match.group(1) == "+" else -delta)

    iana_match = re.search(
        r"\b(?:Africa|America|Antarctica|Asia|Atlantic|Australia|Europe|Indian|Pacific)/[A-Za-z0-9_+.-]+(?:/[A-Za-z0-9_+.-]+)?\b",
        clean,
    )
    if iana_match:
        try:
            return ZoneInfo(iana_match.group(0))
        except ZoneInfoNotFoundError:
            return None

    lowered = clean.lower()
    for label, zone in _SLOT_TIMEZONE_NAMES.items():
        if re.search(rf"\b{re.escape(label)}\b", lowered):
            return zone

    abbreviation_match = re.search(
        r"\b(UTC|GMT|Z|IST|EST|EDT|CST|CDT|MST|MDT|PST|PDT|WET|WEST|CET|CEST|EET|EEST|JST|KST|SGT|HKT|AEST|AEDT|NZST|NZDT)\b",
        clean,
        flags=re.IGNORECASE,
    )
    if abbreviation_match:
        return _SLOT_TIMEZONE_ABBREVIATIONS[abbreviation_match.group(1).upper()]
    return None


def _slot_timezone_for_candidate(text: str, candidate: Dict[str, Any]):
    line_start = text.rfind("\n", 0, candidate["start"]) + 1
    line_end = text.find("\n", candidate["end"])
    if line_end < 0:
        line_end = len(text)
    time_candidates = _slot_time_candidates(text)
    prior_times = [item for item in time_candidates if item["end"] <= candidate["start"]]
    next_times = [item for item in time_candidates if item["start"] >= candidate["end"]]
    after_end = min(line_end, next_times[0]["start"] if next_times else line_end)
    after_zone = _slot_timezone_from_text(text[candidate["end"]:after_end])
    if after_zone:
        return after_zone
    before_start = max(line_start, prior_times[-1]["end"] if prior_times else line_start)
    before_zone = _slot_timezone_from_text(text[before_start:candidate["start"]])
    if before_zone:
        return before_zone

    line_zone = _slot_timezone_from_text(text[line_start:line_end])
    if line_zone:
        return line_zone

    prior_lines = text[:line_start].splitlines()
    for line in reversed(prior_lines):
        if not line.strip():
            continue
        if not re.search(r"\b(?:all\s+times?|times?\s+are|time\s*zone|timezone|local\s+time)\b", line, re.IGNORECASE):
            continue
        shared_zone = _slot_timezone_from_text(line)
        if shared_zone:
            return shared_zone

    zones = [
        _slot_timezone_from_text(line)
        for line in text.splitlines()
        if _slot_timezone_from_text(line) is not None
    ]
    if zones and all(str(zone) == str(zones[0]) for zone in zones):
        return zones[0]
    return LOCAL_TZ


def _slot_time_options(
    text: Any,
    date_value: datetime,
    timezone_context: Optional[str] = None,
    candidate_offset: int = 0,
) -> List[Dict[str, Any]]:
    clean = _normalise_slot_text(text)
    context = _normalise_slot_text(timezone_context) if timezone_context is not None else clean
    options: List[Dict[str, Any]] = []
    for candidate in _slot_time_candidates(clean):
        start_hour = candidate["start_hour"]
        start_minute = candidate["start_minute"]
        if candidate["start_meridiem"]:
            start_hour, start_minute = _time_to_24h(start_hour, start_minute, candidate["start_meridiem"])
        timezone_candidate = {
            **candidate,
            "start": candidate["start"] + candidate_offset,
            "end": candidate["end"] + candidate_offset,
        }
        source_timezone = _slot_timezone_for_candidate(context, timezone_candidate)
        start = date_value.replace(hour=start_hour, minute=start_minute, second=0, microsecond=0)
        if candidate["end_hour"] is None:
            end = start + timedelta(minutes=30)
        else:
            end_hour = candidate["end_hour"]
            end_minute = candidate["end_minute"] or 0
            if candidate["end_meridiem"]:
                end_hour, end_minute = _time_to_24h(end_hour, end_minute, candidate["end_meridiem"])
            end = date_value.replace(hour=end_hour, minute=end_minute, second=0, microsecond=0)
            if end <= start:
                end += timedelta(days=1)
        start = start.replace(tzinfo=source_timezone).astimezone(LOCAL_TZ).replace(tzinfo=None)
        end = end.replace(tzinfo=source_timezone).astimezone(LOCAL_TZ).replace(tzinfo=None)
        options.append({
            **candidate,
            "start_datetime": start,
            "end_datetime": end,
            "label": f"{start.strftime('%d/%m/%Y, %I:%M %p')} - {end.strftime('%I:%M %p')}",
        })
    return options


def _parse_time_range(text: str, date_value: datetime) -> Optional[tuple[datetime, datetime, str]]:
    options = _slot_time_options(text, date_value)
    if not options:
        return None
    first = options[0]
    return first["start_datetime"], first["end_datetime"], first["label"]


def _selected_slot_number(text: str) -> Optional[int]:
    clean = _normalise_slot_text(text)
    match = re.search(r"\b(?:slot|option)\s*(\d+)\b", clean, flags=re.IGNORECASE)
    if match:
        return _safe_int(match.group(1), 0) or None
    match = re.search(r"(?:^|\s)(\d{1,2})\s*[\).:#-]\s*(?:slot|option)\b", clean, flags=re.IGNORECASE)
    if match:
        return _safe_int(match.group(1), 0) or None
    return None


def _slot_options_from_text(source_text: Any) -> List[Dict[str, Any]]:
    clean = _normalise_slot_text(_strip_quoted_email_history(source_text))
    lines: List[str] = []
    inside_format_example = False
    for line in clean.splitlines():
        if re.search(r"example format only|illustrative, not booked appointments", line, flags=re.IGNORECASE):
            inside_format_example = True
            continue
        if inside_format_example:
            if not line.strip():
                continue
            if _slot_date_matches(line) and _slot_time_candidates(line):
                continue
            inside_format_example = False
        lines.append(line)
    clean = "\n".join(lines)
    date_matches = _slot_date_matches(clean)
    options: List[Dict[str, Any]] = []
    seen_starts: set[datetime] = set()
    for time_candidate in _slot_time_candidates(clean):
        previous_dates = [item for item in date_matches if item["end"] <= time_candidate["start"]]
        if previous_dates:
            date_value = previous_dates[-1]["value"]
        else:
            # Support the natural wording "10 AM on 6 September 2026" while
            # preventing a date from a different paragraph being borrowed.
            next_dates = [item for item in date_matches if item["start"] >= time_candidate["end"]]
            if not next_dates:
                continue
            following = next_dates[0]
            between = clean[time_candidate["end"]:following["start"]]
            if "\n" in between or len(between) > 60:
                continue
            date_value = following["value"]
        line_start = clean.rfind("\n", 0, time_candidate["start"]) + 1
        line_end = clean.find("\n", time_candidate["end"])
        if line_end < 0:
            line_end = len(clean)
        candidate_options = _slot_time_options(
            clean[time_candidate["start"]:time_candidate["end"]],
            date_value,
            timezone_context=clean,
            candidate_offset=time_candidate["start"],
        )
        if not candidate_options:
            continue
        parsed = candidate_options[0]
        start = parsed["start_datetime"]
        if start in seen_starts:
            continue
        seen_starts.add(start)
        line_start = clean.rfind("\n", 0, time_candidate["start"]) + 1
        prefix = clean[line_start:time_candidate["start"]]
        inline_number = re.search(r"(?:^|\b(?:slot|option)\s+)(\d{1,2})\s*[\).:#-]", prefix, flags=re.IGNORECASE)
        if not inline_number:
            previous_line = clean[:line_start].rstrip().splitlines()
            if previous_line:
                inline_number = re.fullmatch(r"\s*(?:slot\s*)?(\d{1,2})[\).:]?\s*", previous_line[-1], flags=re.IGNORECASE)
        proposed_number = _safe_int(inline_number.group(1), 0) if inline_number else 0
        used_numbers = {option["number"] for option in options}
        slot_number = proposed_number if proposed_number and proposed_number not in used_numbers else len(options) + 1
        line_end = clean.find("\n", time_candidate["end"])
        line = clean[line_start:] if line_end < 0 else clean[line_start:line_end]
        options.append({
            "number": slot_number,
            "start": start,
            "end": parsed["end_datetime"],
            "label": parsed["label"],
            "line": _clean(line),
        })
    return options


def _resolve_interview_slot_datetime(
    reply_text: Any,
    source_slot_text: Any,
) -> Dict[str, Any]:
    reply_clean = _normalise_slot_text(_strip_quoted_email_history(reply_text))
    selected_number = _selected_slot_number(reply_clean)
    options = _slot_options_from_text(source_slot_text)
    if selected_number:
        for option in options:
            if option.get("number") == selected_number:
                return {**option, "selected_number": selected_number, "source": "source_slot_options"}

    reply_date = _parse_slot_date(reply_clean)
    parsed_reply = _parse_time_range(reply_clean, reply_date) if reply_date else None
    if parsed_reply:
        start, end, label = parsed_reply
        return {"start": start, "end": end, "label": label, "selected_number": selected_number, "source": "client_reply"}

    # Clients commonly reply with only the chosen time (for example,
    # "2:00 PM - 2:30 PM IST"). Match that time to the dated options that
    # were sent in the preceding client-slots email.
    for option in options:
        option_start = option.get("start")
        if not isinstance(option_start, datetime):
            continue
        reply_time = _parse_time_range(reply_clean, option_start)
        if not reply_time:
            continue
        start, end, _label = reply_time
        if (start.hour, start.minute, end.hour, end.minute) == (
            option_start.hour,
            option_start.minute,
            option["end"].hour,
            option["end"].minute,
        ):
            return {**option, "selected_number": selected_number, "source": "client_time_matched_to_source_slot"}

    if len(options) == 1:
        return {**options[0], "selected_number": selected_number, "source": "single_source_slot"}
    return {"selected_number": selected_number, "source": "unresolved"}


def _is_google_meet_link(value: Any) -> bool:
    return "meet.google.com" in str(value or "").lower()


def _has_exact_authoritative_meet_link(body: Any, meeting_link: Any) -> bool:
    """Require a generated interview email to contain exactly the Calendar URL.

    Google Meet conference IDs are URL-safe and Calendar returns the canonical
    ``https://meet.google.com/<code>`` form.  A confirmation containing no
    Meet URL or more than one URL is rejected, avoiding different links for
    the trainer and client when AI wording is enabled.
    """
    expected = _clean(meeting_link)
    if not expected:
        return False
    found = re.findall(r"https://meet\.google\.com/[A-Za-z0-9-]+", str(body or ""), flags=re.IGNORECASE)
    return len(found) == 1 and found[0] == expected


def _is_reschedule_request(text: Any) -> bool:
    lower = _strip_quoted_email_history(text).lower()
    if not lower:
        return False
    return bool(re.search(
        r"\b(?:reschedul(?:e|ed|ing)|re-schedul(?:e|ed|ing)|postpone|prepone|change\s+(?:the\s+)?(?:time|slot|date)|new\s+(?:slot|time|date)|another\s+(?:slot|time|date)|busy|not\s+available|unavailable|cannot\s+attend|can't\s+attend|cant\s+attend)\b",
        lower,
        flags=re.IGNORECASE,
    ))


def _slot_confirmation_intent(text: Any) -> str:
    lower = _strip_quoted_email_history(text).lower()
    if not lower:
        return "unknown"
    if _is_reschedule_request(lower):
        return "reschedule"
    if re.search(r"\b(?:not available|unavailable|not possible|cannot|can't|cant|decline|no thanks|nope|sorry)\b", lower, flags=re.IGNORECASE):
        return "rejected"
    if re.search(r"\bslot\s*\d+\b", lower, flags=re.IGNORECASE):
        return "selected_slot_number"
    # Clients often reply conversationally rather than writing "Slot 3".
    # A dated time following "I am/was available at" is an explicit choice,
    # not a request for more availability details.
    if re.search(
        r"\b(?:i\s*(?:am|was)|we\s*(?:are|were))\s+available\s+(?:at|on|for)\b"
        r"[\s\S]*\b\d{1,2}(?::\d{2})?\s*(?:am|pm)\b",
        lower,
        flags=re.IGNORECASE,
    ):
        return "selected_slot_details"
    if len(_slot_options_from_text(lower)) == 1:
        return "selected_slot_details"
    if re.search(r"\b(book|confirm|select|choose|pick)\b[\s\S]*\bslot\b", lower, flags=re.IGNORECASE) and re.search(r"\b\d{1,2}(?::\d{2})?\s*(?:am|pm)\b", lower, flags=re.IGNORECASE):
        return "selected_slot_details"
    if re.search(r"\b(preferred slot|preferred option|selected slot|confirm(ed|ation)?|works for|works well|suits (?:me|us)|available|available for)\b", lower, flags=re.IGNORECASE):
        return "selected_slot"
    return "unknown"


async def _reschedule_mail_body(
    *,
    db: AsyncIOMotorDatabase,
    requirement: Dict[str, Any],
    recipient_kind: str,
    subject: str,
    inbound_text: str,
    reference_body: str,
    requested_date: str = "",
) -> Tuple[str, str]:
    """Use AI wording only when this requirement explicitly selected AI mode.

    The approved reference keeps the operational rule authoritative. AI can
    phrase it naturally but cannot change the recipient, slot count, or
    meeting-link promise. Failures always fall back to the reference text.
    """
    setting = await db["automation_settings"].find_one({"key": "generation_mode"}, {"_id": 0}) or {}
    generation_mode = _clean(setting.get("value")).lower() or "template"
    if generation_mode != "ai":
        return reference_body, "template"
    try:
        from app.routes.inbox_actions import _ai_draft_reply

        generated = await _ai_draft_reply(
            subject=subject,
            body=inbound_text,
            hint=(
                "Write a concise interview-reschedule email to the stated recipient. "
                "Preserve the exact operational request in the reference: if the recipient is the trainer, "
                "ask for exactly three alternate slots with date, time, and time zone on the stated requested "
                "date. If that date is unavailable, ask the trainer for their nearest available date and exactly "
                "three slots on it. If the recipient is the client, ask for a preferred alternate date. Do not "
                "invent any date, availability, meeting link, "
                "commercial, or confirmation. Keep the Clahan Technologies sign-off."
            ),
            workflow_context={
                "workflow": "interview_reschedule",
                "generation_mode": generation_mode,
                "recipient_kind": recipient_kind,
                "requirement_id": requirement.get("requirement_id"),
                "technology": requirement.get("technology_needed") or requirement.get("domain"),
                "requested_date": requested_date,
                "required_action": "three alternate slots on the requested date" if recipient_kind == "trainer" else "one preferred alternate date",
            },
            reference_reply={"body": reference_body},
            require_openai=True,
        )
        if _clean(generated):
            return generated.strip(), "ai"
    except Exception:
        logger.exception("AI reschedule wording failed for %s", requirement.get("requirement_id"))
    return reference_body, "template_fallback"


def _is_trainer_logistics_question(text: str) -> bool:
    return bool(re.search(
        r"\b(?:travel|travelling|traveling|accommodation|stay|hotel|transport|local conveyance|reimbursement|expense|expenses|food|meals?|lunch|dinner|breakfast|per diem)\b",
        _plain_text(text), flags=re.IGNORECASE,
    ))


def _requested_reschedule_date(text: Any) -> str:
    """Return the client-requested reschedule date without inventing one."""
    clean = _strip_quoted_email_history(text)
    lowered = clean.lower()
    if re.search(r"\b(?:tomorrow|tmrw|tmw)\b", lowered, flags=re.IGNORECASE):
        return (datetime.now(LOCAL_TZ).date() + timedelta(days=1)).strftime("%d %B %Y")
    parsed = _parse_slot_date(clean)
    if parsed:
        return parsed.strftime("%d %B %Y")
    return ""


def _email_subject_key(subject: Any) -> str:
    """Normalize reply prefixes so a logistics reply stays on its own thread."""
    value = _clean(subject).lower()
    while True:
        normalized = re.sub(r"^(?:re|fw|fwd)\s*:\s*", "", value, flags=re.IGNORECASE).strip()
        if normalized == value:
            return normalized
        value = normalized


def _verified_logistics_details(requirement: Dict[str, Any]) -> List[str]:
    """Return only logistics facts explicitly stored on the requirement."""
    return [
        str(requirement.get(key) or "").strip()
        for key in (
            "travel_policy", "travel_arrangement", "travel_reimbursement",
            "accommodation_policy", "stay_details", "location",
            "food_policy", "meal_arrangement", "food_reimbursement", "local_transport_policy",
        )
        if str(requirement.get(key) or "").strip()
    ]


def _logistics_missing_topics(requirement: Dict[str, Any], text: str) -> List[str]:
    groups = (
        (r'travel|flight|train fare', 'travel arrangements and reimbursement terms', ('travel_policy', 'travel_arrangement', 'travel_reimbursement')),
        (r'accommodation|stay|hotel', 'accommodation arrangements and charges', ('accommodation_policy', 'stay_details')),
        (r'food|meal|lunch|dinner|breakfast|per diem', 'food provision and meal reimbursement terms', ('food_policy', 'meal_arrangement', 'food_reimbursement')),
        (r'transport|conveyance|taxi|cab', 'local transport arrangements and charges', ('local_transport_policy',)),
        (r'location|venue|address', 'training venue', ('location',)),
    )
    requested = [group for group in groups if re.search(group[0], text, re.I)]
    if not requested:
        requested = list(groups[:4])
    return [label for _, label, keys in requested if not any(
        _clean(requirement.get(key)).lower() not in ('', 'tbd', 'pending', 'unknown', 'to be confirmed') for key in keys
    )]


def _has_expense_commitment(text: str) -> bool:
    """Detect an affirmative commitment to cover or reimburse logistics costs."""
    return bool(re.search(
        r"\b(?:will|shall|is|are)\s+(?:be\s+)?(?:covered|reimbursed|paid|arranged|provided)\b"
        r"|\b(?:cover|reimburse|pay|arrange|provide)\s+(?:your\s+|all\s+|the\s+)?"
        r"(?:travel|stay|hotel|accommodation|transport|expense|expenses|food|meals?|lunch|dinner|breakfast)\b",
        _plain_text(text),
        flags=re.IGNORECASE,
    ))


def _logistics_ai_output_is_grounded(generated: str, reference: str) -> bool:
    """Reject AI wording that turns a clarification into an expense approval."""
    currency = re.compile(r"(?:₹|\$|\b(?:inr|rs\.?|usd)\b)\s*[\d,]+", re.IGNORECASE)
    reference_amounts = {item.lower() for item in currency.findall(reference)}
    generated_amounts = {item.lower() for item in currency.findall(generated)}
    if not generated_amounts.issubset(reference_amounts):
        return False
    return not _has_expense_commitment(generated) or _has_expense_commitment(reference)


async def _handle_trainer_logistics_question(db: AsyncIOMotorDatabase, email_doc: Dict[str, Any]) -> Dict[str, Any]:
    """Answer verified logistics facts or obtain them from the client."""
    requirement_id, trainer_id = _clean(email_doc.get("requirement_id")), _clean(email_doc.get("trainer_id"))
    text = _strip_quoted_email_history(email_doc.get("classification_body") or email_doc.get("body") or "")
    if not requirement_id or not trainer_id or not _is_trainer_logistics_question(text):
        return {"attempted": False}
    req = await db["requirements"].find_one({"requirement_id": requirement_id}, {"_id": 0}) or {}
    trainer = _find_shortlist_trainer(await db["shortlists"].find_one({"requirement_id": requirement_id}, {"_id": 0}) or {}, trainer_id) or {}
    trainer_email = _email_address(trainer.get("email") or trainer.get("trainer_email") or email_doc.get("from_email"))
    client_email = _email_address(req.get("client_email") or req.get("from_email") or req.get("requester_email"))
    trainer_name = _clean(trainer.get("name") or trainer.get("trainer_name") or email_doc.get("from_name") or "Trainer")
    technology = _clean(req.get("technology_needed") or req.get("technology") or req.get("domain") or "training")
    known = _verified_logistics_details(req)
    missing_topics = _logistics_missing_topics(req, text)
    settings_doc = await _load_admin_settings(db)
    if known and not missing_topics and trainer_email:
        reference = f"Hi {trainer_name},\n\nRegarding your travel/stay query for the {technology} requirement:\n\n" + "\n".join(f"- {item}" for item in known) + "\n\nRegards,\nClahan Technologies"
        body, source = await _client_pipeline_email_body(db, requirement=req, workflow="trainer_logistics_answer", subject=f"Travel / Stay Details - {technology}", reference_body=reference, context={"trainer_name": trainer_name, "question": text, "verified_logistics": known})
        ok, error = await _send_verified_workflow_email(db, requirement_id, trainer_id, "trainer_reply", to=trainer_email, subject=f"Travel / Stay Details - {technology}", body=body, smtp_config=settings_doc.get("emailCfg") or None, message_id_header=generate_message_id())
        return {"attempted": True, "success": bool(ok), "generation_source": source, "error": error or ""}
    if not client_email:
        return {"attempted": True, "success": False, "error": "Client email unavailable for logistics clarification"}
    subject = f"Travel / Stay Clarification Required - {technology}"
    reference = f"Dear {req.get('client_name') or 'Team'},\n\nThe shortlisted trainer has asked about travel, stay, or related expense arrangements for the {technology} requirement.\n\nPlease confirm the travel policy, accommodation/stay arrangement, local transport or reimbursement terms, and training location.\n\nRegards,\nClahan Technologies"
    reference = (
        f"Dear {req.get('client_name') or 'Team'},\n\nThe shortlisted trainer asked:\n{text}\n\n"
        + "Please confirm " + "; ".join(missing_topics) + ". "
        + "For each expense, specify whether you provide it directly, reimburse it, or expect the trainer to include it in the rate. Please include any limits and receipt requirements.\n\nRegards,\nClahan Technologies"
    )
    body, source = await _client_pipeline_email_body(db, requirement=req, workflow="client_logistics_clarification", subject=subject, reference_body=reference, context={"trainer_name": trainer_name, "trainer_question": text, "technology": technology})
    message_id = generate_message_id()
    ok, error = await _send_verified_workflow_email(db, requirement_id, trainer_id, "client_reply", to=client_email, subject=subject, body=body, smtp_config=settings_doc.get("emailCfg") or None, message_id_header=message_id)
    query_id = f"LQ-{uuid.uuid4().hex[:10].upper()}"
    await db["trainer_logistics_queries"].insert_one({"query_id": query_id, "requirement_id": requirement_id, "trainer_id": trainer_id, "trainer_name": trainer_name, "trainer_email": trainer_email, "client_email": client_email, "clarification_subject": subject, "clarification_message_id": message_id, "trainer_question": text, "status": "client_asked" if ok else "client_ask_failed", "generation_source": source, "created_at": _now(), "updated_at": _now()})
    return {"attempted": True, "success": bool(ok), "asked_client": True, "query_id": query_id, "error": error or ""}


async def _relay_client_logistics_answer(db: AsyncIOMotorDatabase, email_doc: Dict[str, Any]) -> Dict[str, Any]:
    sender = _email_address(email_doc.get("from_email") or "")
    text = _strip_quoted_email_history(email_doc.get("classification_body") or email_doc.get("body") or "")
    # A client commonly replies "Yes, that is included" without repeating
    # travel/stay vocabulary.  An open logistics query, matched to the client
    # sender, is the authoritative context for relaying that response.
    if not sender or not text:
        return {"attempted": False}
    query_filter = {"client_email": {"$regex": f"^{re.escape(sender)}$", "$options": "i"}, "status": "client_asked"}
    for field in ("requirement_id", "trainer_id"):
        if email_doc.get(field):
            query_filter[field] = email_doc[field]
    query = await db["trainer_logistics_queries"].find_one(query_filter, {"_id": 0}, sort=[("created_at", -1)])
    if not query or not _email_address(query.get("trainer_email")):
        return {"attempted": False}
    query_subject = _email_subject_key(query.get("clarification_subject"))
    inbound_subject = _email_subject_key(email_doc.get("subject"))
    # Queries created before this field existed remain eligible only when the
    # inbound mail is already linked to the clarification outbound message.
    source_message_id = _clean(email_doc.get("source_gmail_message_id") or email_doc.get("in_reply_to") or "")
    if query_subject and inbound_subject != query_subject:
        return {"attempted": False}
    if not query_subject and query.get("clarification_message_id") and source_message_id != _clean(query.get("clarification_message_id")):
        return {"attempted": False}
    req = await db["requirements"].find_one({"requirement_id": query.get("requirement_id")}, {"_id": 0}) or {}
    subject = f"Client Update: Travel / Stay Details - {_clean(req.get('technology_needed') or req.get('technology') or 'Training')}"
    required_fields = set(query.get("required_fields") or ("venue", "map", "travel"))
    client_venue = _client_confirmed_venue(text) or _clean(query.get("partial_client_venue")) or (
        _clean(req.get("location") or req.get("preferred_location")) if "venue" not in required_fields else ""
    )
    client_map_url = _client_confirmed_google_maps_url(text) or _clean(query.get("partial_client_maps_url"))
    # Labeled lines first; otherwise plain sentences such as "We'll book the tickets and provide lunch".
    stated = _client_offline_logistics(text)
    travel_value = _client_labeled_logistics_value(text, "travel") or (stated.get("travel") or {}).get("answer", "")
    accommodation_value = (_client_labeled_logistics_value(text, "accommodation")
                           or (stated.get("accommodation") or {}).get("answer", "")
                           or _clean(query.get("partial_accommodation")))
    food_value = (_client_labeled_logistics_value(text, "food") or (stated.get("food") or {}).get("answer", "")
                  or _clean(query.get("partial_food")))
    client_travel_terms = _client_confirmed_travel_terms(text) or travel_value or _clean(query.get("partial_client_travel_terms"))
    if (
        not accommodation_value
        and "accommodation" in required_fields
        and client_travel_terms.startswith("Client authorized Clahan to book/arrange:")
    ):
        # A direct booking instruction in response to the combined logistics
        # request also authorizes the requested stay booking. Do not ask again
        # for a payer, cap, or the same booking permission.
        accommodation_value = client_travel_terms
    logistics_answers = {
        "travel": travel_value or client_travel_terms,
        "accommodation": accommodation_value,
        "food": food_value,
    }
    logistics_owners = {
        key: (stated.get(key) or {}).get("owner") or _logistics_owner(value)
        for key, value in logistics_answers.items() if value
    }
    missing_confirmations = []
    if "venue" in required_fields and not client_venue:
        missing_confirmations.append("the exact training address")
    if "map" in required_fields and not client_map_url:
        missing_confirmations.append("the client-confirmed Google Maps pin")
    if "travel" in required_fields and not client_travel_terms:
        missing_confirmations.append("the agreed travel/stay budget and who will pay or book")
    if "accommodation" in required_fields and not accommodation_value:
        missing_confirmations.append("the accommodation or stay arrangement and charges")
    if "food" in required_fields and not food_value:
        missing_confirmations.append("the food or meal arrangement and charges")

    # Keep the trainer's final travel package on hold until every required
    # client confirmation is explicit. Partial replies stay linked to this
    # open query so the client can answer the clarification in the same thread.
    if missing_confirmations:
        # Keep the same subject so the client's clarification reply remains
        # attached to this open logistics query.
        clarification_subject = _clean(query.get("clarification_subject") or email_doc.get("subject") or "Travel and venue confirmation")
        clarification_requests = []
        if "venue" in required_fields and not client_venue:
            clarification_requests.append("Please confirm the training venue address.")
        if "map" in required_fields and not client_map_url:
            clarification_requests.append("Please share a Google Maps pin for the venue.")
        if "travel" in required_fields and not client_travel_terms:
            clarification_requests.append("Please let us know what travel arrangements are planned for the trainer. If you would like Clahan to book them, just say so and we will proceed based on your instruction.")
        if "accommodation" in required_fields and not accommodation_value:
            clarification_requests.append("Please confirm what accommodation will be available for the trainer. If you would like Clahan to arrange it, just let us know.")
        if "food" in required_fields and not food_value:
            clarification_requests.append("Please let us know whether meals will be provided during the training.")
        clarification_body = (
            "Hi there,\n\n"
            "Thanks for the update. Could you please help us confirm the following details?\n\n"
            + "\n".join(clarification_requests) + "\n\n"
            "If any arrangements have already been made, you can share the booking details.\n\n"
            "The final travel package is on hold until we confirm these items.\n\n"
            "We will share the final confirmed details with the selected trainer after the required items are complete.\n\n"
            "Regards,\nClahan Technologies"
        )
        settings_doc = await _load_admin_settings(db)
        clarify_ok, clarify_error = await _send_verified_workflow_email(
            db, query.get("requirement_id"), query.get("trainer_id"), "client_reply",
            to=query["client_email"], subject=clarification_subject, body=clarification_body,
            smtp_config=settings_doc.get("emailCfg") or None,
            message_id_header=generate_message_id(),
        )
        now = _now()
        pending_documents = list(query.get("pending_booking_documents") or [])
        pending_contents = {item.get("content_base64") for item in pending_documents if isinstance(item, dict)}
        pending_documents.extend(
            item for item in _safe_client_logistics_pdfs(email_doc.get("attachments"))
            if item.get("content_base64") not in pending_contents
        )
        bounded_documents: List[Dict[str, Any]] = []
        total_pending_bytes = 0
        for item in pending_documents:
            if not isinstance(item, dict):
                continue
            try:
                item_size = len(base64.b64decode(_clean(item.get("content_base64")), validate=True))
            except (ValueError, TypeError):
                continue
            if item_size <= 4 * 1024 * 1024 and total_pending_bytes + item_size <= 6 * 1024 * 1024:
                bounded_documents.append(item)
                total_pending_bytes += item_size
        pending_documents = bounded_documents
        await db["trainer_logistics_queries"].update_one({"query_id": query["query_id"]}, {"$set": {
            "status": "client_asked",
            "partial_client_answer": text[:5000],
            "partial_client_venue": client_venue,
            "partial_client_maps_url": client_map_url,
            "partial_client_travel_terms": client_travel_terms,
            "partial_accommodation": accommodation_value,
            "partial_food": food_value,
            "logistics_answers": logistics_answers,
            "logistics_owners": logistics_owners,
            "pending_booking_documents": pending_documents,
            "missing_confirmations": missing_confirmations,
            "updated_at": now,
        }})
        await db["shortlists"].update_one(
            {"requirement_id": query.get("requirement_id"), "top_trainers.trainer_id": query.get("trainer_id")},
            {"$set": {
                "top_trainers.$.post_interview_logistics.client_partial_answer": text[:5000],
                "top_trainers.$.post_interview_logistics.missing_client_confirmations": missing_confirmations,
                "top_trainers.$.post_interview_logistics.client_confirmed_venue": client_venue,
                "top_trainers.$.post_interview_logistics.client_confirmed_maps_url": client_map_url,
                "top_trainers.$.post_interview_logistics.client_confirmed_travel_terms": client_travel_terms,
                "top_trainers.$.post_interview_logistics.map_pin_confirmed": bool(client_map_url),
                "top_trainers.$.post_interview_logistics.status": "awaiting_client_confirmation",
                "top_trainers.$.updated_at": now,
            }},
        )
        return {
            "attempted": True,
            "success": bool(clarify_ok),
            "waiting_for_client_confirmation": True,
            "missing_confirmations": missing_confirmations,
            "error": clarify_error or "",
        }

    confirmed_venue = client_venue
    trainer_map_url = client_map_url
    venue_details = f"\nConfirmed training venue: {confirmed_venue}" if confirmed_venue else ""
    map_details = f"\nClient-confirmed Google Maps pin: {client_map_url}" if client_map_url else ""
    travel_details = f"\nTravel / stay budget and terms confirmed by client: {client_travel_terms}" if client_travel_terms else ""
    expense_details = "".join(f"\n{label}: {value}" for label, value in (
        ("Accommodation", accommodation_value), ("Food", food_value),
    ) if value)
    reference = (
        f"Hi {query.get('trainer_name') or 'Trainer'},\n\n"
        "The client has shared the following response to the post-interview venue and travel coordination:\n\n"
        f"{venue_details}{map_details}{travel_details}{expense_details}\n\n"
        "Any attached ticket or stay booking PDFs are included for your reference. Please follow only the confirmed details in the client's message.\n\n"
        "Regards,\nClahan Technologies"
    )
    body, source = await _client_pipeline_email_body(db, requirement=req, workflow="trainer_logistics_client_answer", subject=subject, reference_body=reference, context={"trainer_name": query.get("trainer_name"), "client_answer": text})
    settings_doc = await _load_admin_settings(db)
    forwarded_attachments: List[Dict[str, Any]] = []
    forwarded_names: List[str] = []
    forwarded_size = 0
    booking_attachments = list(query.get("pending_booking_documents") or []) + list(email_doc.get("attachments") or [])
    seen_booking_pdfs = set()
    for attachment in booking_attachments:
        if not isinstance(attachment, dict):
            continue
        filename = _clean(attachment.get("filename"))
        encoded = _clean(attachment.get("content_base64"))
        if not filename.lower().endswith(".pdf") or not encoded or attachment.get("safe_client_scope") is not True:
            continue
        try:
            content = base64.b64decode(encoded, validate=True)
        except (ValueError, TypeError):
            logger.warning("Skipping invalid client logistics PDF %s", filename)
            continue
        if not content or len(content) > 4 * 1024 * 1024 or forwarded_size + len(content) > 6 * 1024 * 1024:
            continue
        digest = hashlib.sha256(content).hexdigest()
        if digest in seen_booking_pdfs:
            continue
        seen_booking_pdfs.add(digest)
        forwarded_size += len(content)
        forwarded_names.append(filename)
        forwarded_attachments.append({"filename": filename, "content_type": "application/pdf", "subtype": "pdf", "content": content})
    ok, error = await _send_verified_workflow_email(
        db, query.get("requirement_id"), query.get("trainer_id"), "trainer_reply",
        to=query["trainer_email"], subject=subject, body=body,
        smtp_config=settings_doc.get("emailCfg") or None,
        message_id_header=generate_message_id(), attachments=forwarded_attachments or None,
    )
    whatsapp_result = {"success": False, "status": "not_attempted", "error": ""}
    if ok:
        shortlist = await db["shortlists"].find_one({"requirement_id": query.get("requirement_id")}, {"_id": 0}) or {}
        trainer = next((
            item for item in shortlist.get("top_trainers") or []
            if _clean(item.get("trainer_id")) == _clean(query.get("trainer_id"))
        ), {})
        trainer_phone = _clean(
            trainer.get("phone") or trainer.get("mobile") or trainer.get("contact_number")
            or trainer.get("trainer_phone")
        )
        whatsapp_body = (
            f"Offline training travel details for {_clean(req.get('technology_needed') or req.get('technology') or 'training')} "
            f"[{query.get('requirement_id')}]\n"
            f"Confirmed venue: {confirmed_venue or 'Not provided'}\n"
            f"Google Maps pin: {client_map_url or 'Not provided'}\n"
            f"Training dates: {_clean(req.get('training_dates') or req.get('timeline_start')) or 'To be confirmed'}\n"
            f"Client-confirmed travel/stay terms: {client_travel_terms or 'Not provided'}\n"
            f"Accommodation: {accommodation_value or 'Not provided'}\n"
            f"Food/meals: {food_value or 'Not provided'}\n"
            f"Booking documents shared by email: {', '.join(forwarded_names) or 'None'}"
        )
        whatsapp_result = await _send_offline_logistics_whatsapp(
            phone=trainer_phone,
            body=whatsapp_body,
            requirement_id=_clean(query.get("requirement_id")),
            trainer_id=_clean(query.get("trainer_id")),
            email_id=_clean(email_doc.get("email_id") or email_doc.get("gmail_message_id")),
        )
    now = _now()
    await db["trainer_logistics_queries"].update_one({"query_id": query["query_id"]}, {"$set": {
        "status": "trainer_answer_sent" if ok else "trainer_answer_failed",
        "client_answer": text,
        "forwarded_attachment_names": forwarded_names,
        "trainer_whatsapp_status": whatsapp_result.get("status") or ("sent" if whatsapp_result.get("success") else "failed"),
        "trainer_whatsapp_id": whatsapp_result.get("whatsapp_id") or "",
        "trainer_whatsapp_error": whatsapp_result.get("error") or "",
        "generation_source": source,
        "updated_at": now,
    }})
    await db["requirements"].update_one(
        {"requirement_id": query.get("requirement_id")},
        {"$set": {
            # Per item, so an answer given in an earlier email is kept, not erased.
            **{f"offline_logistics.answers.{key}": value for key, value in logistics_answers.items() if value},
            **{f"offline_logistics.owners.{key}": value for key, value in logistics_owners.items()},
            "offline_logistics.client_confirmed_at": now,
            "updated_at": now,
        }},
    )
    shortlist_logistics_update = {
        "top_trainers.$.post_interview_logistics.client_answer": text[:5000],
        "top_trainers.$.post_interview_logistics.client_answer_received_at": now,
        "top_trainers.$.post_interview_logistics.status": "client_details_forwarded" if ok else "client_details_forward_failed",
        "top_trainers.$.post_interview_logistics.client_confirmed_venue": client_venue,
        "top_trainers.$.post_interview_logistics.client_confirmed_travel_terms": client_travel_terms,
        "top_trainers.$.post_interview_logistics.venue_maps_url": trainer_map_url,
        "top_trainers.$.post_interview_logistics.client_confirmed_maps_url": client_map_url,
        "top_trainers.$.post_interview_logistics.map_pin_confirmed": bool(client_map_url),
        "top_trainers.$.post_interview_logistics.travel_budget_confirmed": bool(client_travel_terms),
        "top_trainers.$.post_interview_logistics.final_package_ready": bool(ok),
        "top_trainers.$.post_interview_logistics.trainer_whatsapp_status": whatsapp_result.get("status") or ("sent" if whatsapp_result.get("success") else "failed"),
        "top_trainers.$.post_interview_logistics.trainer_whatsapp_id": whatsapp_result.get("whatsapp_id") or "",
        "top_trainers.$.post_interview_logistics.trainer_whatsapp_error": whatsapp_result.get("error") or "",
        "top_trainers.$.post_interview_logistics.missing_client_confirmations": [],
        "top_trainers.$.updated_at": now,
    }
    if ok:
        shortlist_logistics_update["top_trainers.$.post_interview_logistics.forwarded_booking_documents"] = forwarded_names
    await db["shortlists"].update_one(
        {"requirement_id": query.get("requirement_id"), "top_trainers.trainer_id": query.get("trainer_id")},
        {"$set": shortlist_logistics_update},
    )
    if ok:
        await db["trainer_logistics_queries"].update_one(
            {"query_id": query["query_id"]},
            {"$set": {"pending_booking_documents": []}},
        )
    return {
        "attempted": True, "success": bool(ok), "error": error or "",
        "whatsapp": whatsapp_result, "forwarded_attachment_names": forwarded_names,
        "venue_address": confirmed_venue, "venue_maps_url": trainer_map_url,
        "map_pin_confirmed": bool(client_map_url),
    }


async def _send_offline_logistics_whatsapp(
    *, phone: str, body: str, requirement_id: str, trainer_id: str, email_id: str = "",
) -> Dict[str, Any]:
    """Send confirmed offline logistics and preserve provider delivery status."""
    number = _clean(phone)
    if not number:
        return {"success": False, "status": "missing_phone", "error": "Selected trainer has no saved WhatsApp phone number."}
    settings = get_settings()
    notification_url = str(getattr(settings, "NOTIFICATION_SERVICE_URL", "http://notification-service:8003")).rstrip("/")
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.post(
                f"{notification_url}/api/v1/notifications/whatsapp/send",
                json={
                    "to_number": number,
                    "recipient_type": "trainer",
                    "event_type": "offline_logistics_client_details",
                    "body": body,
                    "context": {"requirement_id": requirement_id, "trainer_id": trainer_id, "email_id": email_id},
                },
            )
        response.raise_for_status()
        result = response.json() or {"success": False, "status": "unknown"}
        if result.get("success") is not True:
            result.setdefault("error", "WhatsApp provider did not confirm delivery.")
        return result
    except Exception as exc:
        logger.warning("Offline logistics WhatsApp relay failed for %s/%s: %s", requirement_id, trainer_id, exc)
        return {"success": False, "status": "failed", "error": str(exc)[:500]}


def _client_confirmed_google_maps_url(text: Any) -> str:
    """Accept only a client-supplied Google Maps URL as the confirmed venue pin."""
    for candidate in re.findall(r"https?://[^\s<>\])}]+", str(text or ""), flags=re.IGNORECASE):
        url = candidate.rstrip(".,;:!?\"'")
        if re.match(
            r"^https://(?:(?:www|maps)\.)?google\.(?:com|co\.in)/maps(?:/|\?|$)|^https://maps\.app\.goo\.gl/",
            url,
            flags=re.IGNORECASE,
        ):
            return url
    return ""


def _safe_client_logistics_pdfs(attachments: Any) -> List[Dict[str, Any]]:
    """Keep only explicitly scoped, size-limited client booking PDFs for a later complete reply."""
    accepted: List[Dict[str, Any]] = []
    total_size = 0
    for attachment in attachments or []:
        if not isinstance(attachment, dict) or attachment.get("safe_client_scope") is not True:
            continue
        filename = _clean(attachment.get("filename"))
        encoded = _clean(attachment.get("content_base64"))
        if not filename.lower().endswith(".pdf") or not encoded:
            continue
        try:
            content = base64.b64decode(encoded, validate=True)
        except (ValueError, TypeError):
            continue
        if not content or len(content) > 4 * 1024 * 1024 or total_size + len(content) > 6 * 1024 * 1024:
            continue
        total_size += len(content)
        accepted.append({
            "filename": filename,
            "content_base64": base64.b64encode(content).decode("ascii"),
            "safe_client_scope": True,
        })
    return accepted


def _client_confirmed_venue(text: Any) -> str:
    """Read an explicitly labeled venue line; do not guess an address from prose."""
    for line in str(text or "").splitlines():
        match = re.match(
            r"^\s*(?:confirmed\s+)?(?:training\s+)?(?:venue(?:\s+address)?|address|location)\s*[:\-]\s*(.{4,500})\s*$",
            line,
            flags=re.IGNORECASE,
        )
        if match:
            value = _clean(match.group(1))
            if not re.match(r"https?://", value, flags=re.IGNORECASE):
                return value
    return ""


def _client_confirmed_travel_terms(text: Any) -> str:
    """Read explicit terms or a natural-language instruction for Clahan to book."""
    message = _strip_quoted_email_history(text)
    for line in message.splitlines():
        match = re.match(
            r"^\s*(?:confirmed\s+)?(?:travel(?:\s*/\s*stay|\s+and\s+stay)?\s+(?:budget|terms|expenses?)(?:\s+and\s+terms)?|"
            r"ticket\s+budget|expense\s+terms|reimbursement\s+terms)\s*[:\-]\s*(.{4,1000})\s*$",
            line,
            flags=re.IGNORECASE,
        )
        if match:
            return _clean(match.group(1))

    booking_action = r"(?:book|arrange|organize|organise|handle|take\s+care\s+of)"
    negative_booking = re.compile(
        rf"\b(?:do\s+not|don't|cannot|can't|will\s+not|won't|should\s+not|shouldn't|"
        rf"need\s+not|needn't|no\s+need\s+to|not\s+required\s+to)\b.{{0,60}}\b{booking_action}\b",
        re.IGNORECASE,
    )
    positive_booking = re.compile(
        rf"\b(?:you|your\s+team|clahan(?:\s+technologies)?)\b.{{0,60}}"
        rf"\b(?:(?:will|can|could|would|please|kindly)\s+)?{booking_action}\b"
        rf"|\b(?:please|kindly)\s+{booking_action}\b"
        rf"|\b(?:can|could|would)\s+you\s+(?:please\s+)?{booking_action}\b",
        re.IGNORECASE,
    )
    # In an inbound client reply, “you” refers to Clahan. Preserve the exact
    # sentence as authorization; this does not create a budget or payment cap.
    travel_scope = re.compile(
        r"\b(?:travel|travell?ing|transport(?:ation)?|commute|conveyance|tickets?|flights?|air\s*fares?|bus|cabs?|taxi)\b",
        re.IGNORECASE,
    )
    # Keep question marks in candidates so questions cannot be treated as
    # authorization to book travel.
    for sentence in re.split(r"[\n.!;]+", message):
        sentence = _clean(sentence)
        if (sentence and "?" not in sentence and travel_scope.search(sentence)
                and not negative_booking.search(sentence) and positive_booking.search(sentence)):
            return f"Client authorized Clahan to book/arrange: {sentence}"
    return ""


def _client_labeled_logistics_value(text: Any, field: str) -> str:
    """Read a client response only when it uses the requested labeled field."""
    labels = {
        "travel": r"(?:travel(?:\s+(?:arrangement|policy|charges?|terms?))?|travel\s*/\s*stay\s+(?:budget|terms)|reimbursement)",
        "accommodation": r"(?:accommodation|stay|hotel)(?:\s+(?:arrangement|charges?|terms?))?",
        "food": r"(?:food|meal|meals|lunch|dinner|breakfast)(?:\s+(?:arrangement|charges?|terms?))?",
    }
    pattern = labels.get(field)
    if not pattern:
        return ""
    for line in str(text or "").splitlines():
        match = re.match(rf"^\s*{pattern}\s*[:\-]\s*(.{{3,1000}})\s*$", line, re.IGNORECASE)
        if match:
            return _clean(match.group(1))
    return ""


# Logistics answers are read with rules, never a model. They are the client's own
# words, so "we", "us" and "our team" are the client and "you" or "Clahan" is Clahan.
_LOGISTICS_ACTION = (
    r"(?:book(?:s|ed|ing)?|arrang(?:e|es|ed|ing)|pay(?:s|ing)?|paid|cover(?:s|ed|ing)?|"
    r"provid(?:e|es|ed|ing)|handl(?:e|es|ed|ing)|organi[sz](?:e|es|ed|ing)|sponsor(?:s|ed|ing)?|"
    r"bear(?:s|ing)?|borne|take(?:n)?\s+care(?:\s+of)?)"
)
_LOGISTICS_CLIENT_PARTY = (
    r"(?:we|us|ourselves|our(?:\s+own)?(?:\s+(?:team|side|end|company|organi[sz]ation|office|"
    r"admin(?:\s+team)?|hr|travel\s+desk|facilities))?|(?:the\s+)?client(?:\s+(?:team|side))?)"
)
_LOGISTICS_CLAHAN_PARTY = r"(?:you|your(?:\s+(?:team|side|end|company))?|yourselves|clahan(?:\s+technologies)?|(?:the\s+)?vendor)"
_LOGISTICS_NOISE = re.compile(
    r"\bthank(?:s|\s+you)\b|\blet\s+(?:us|me)\s+know\b|\b(?:inform|update|tell|ask|remind)\s+(?:us|you)\b|"
    r"\bget\s+back\s+to\s+(?:us|you)\b|\bif\s+you\s+(?:need|have|want|require)\b|"
    r"\bas\s+(?:you|we)\s+(?:discussed|mentioned|requested)\b",
    re.IGNORECASE,
)
_LOGISTICS_NEGATION = re.compile(r"\b(?:not|no|don'?t|doesn'?t|won'?t|can'?t|cannot|unable|never)\b")
_LOGISTICS_ITEM_WORDS = {
    "travel": r"\b(?:tickets?|flights?|air\s*fares?|bus|cabs?|taxi|travel(?:l?ing)?|transport(?:ation)?|commute|conveyance)\b",
    "accommodation": r"\b(?:hotels?|stay|accommodation|lodging|rooms?|guest\s*house)\b",
    "food": r"\b(?:lunch(?:es)?|food|meals?|breakfast|dinner|snacks|refreshments)\b",
}


def _logistics_party_acts(party: str, value: str) -> bool:
    return bool(
        re.search(rf"\b{party}\b[^.;!?\n]{{0,40}}?\b{_LOGISTICS_ACTION}\b", value)
        or re.search(rf"\b(?:by|from|on)\s+(?:the\s+)?{party}(?:\s+side)?\b", value)
    )


def _logistics_owner(answer: Any, *, imperative: bool = True) -> str:
    """Who books and pays for one item, read from the client's wording: client, clahan or needs_review.

    "We'll book the tickets" is the client; "You can book the hotel", "Clahan to book" and
    "Please arrange the stay" are Clahan. A negative, both parties, or neither needs review.
    """
    value = _LOGISTICS_NOISE.sub(" ", _clean(answer).lower().replace("\u2019", "'"))
    client = _logistics_party_acts(_LOGISTICS_CLIENT_PARTY, value)
    clahan = _logistics_party_acts(_LOGISTICS_CLAHAN_PARTY, value) or bool(imperative and re.match(
        r"^\s*(?:please|kindly|pls)?\s*(?:book|arrange|provide|organi[sz]e|handle|take\s+care\s+of)\b", value,
    ))
    if (client or clahan) and _LOGISTICS_NEGATION.search(value):
        return "needs_review"
    if clahan and not client:
        return "clahan"
    if client and not clahan:
        return "client"
    return "needs_review"


def _client_offline_logistics(text: Any) -> Dict[str, Dict[str, str]]:
    """Travel, accommodation and food the client's email assigns: {item: {"answer", "owner"}}.

    Labeled lines ("Food: provided by us") are read first. Otherwise each sentence is split
    into clauses, so "We'll book the tickets and provide lunch" gives travel and food to the
    client and leaves accommodation open. A clause is used only when the sentence says who
    acts; questions and passing mentions ("the hotel is near the venue") are ignored.
    """
    raw = str(text or "")
    found: Dict[str, Dict[str, str]] = {}
    for item in ("travel", "accommodation", "food"):
        value = _client_labeled_logistics_value(raw, item) or (_client_confirmed_travel_terms(raw) if item == "travel" else "")
        if value:
            found[item] = {"answer": value[:1000], "owner": _logistics_owner(value)}
    labeled = set(found)
    for sentence in re.split(r"(?<=[.!?])\s+|\n+", raw):
        sentence = sentence.strip()
        if not sentence or sentence.endswith("?") or re.match(r"^[A-Za-z /&]{3,60}\s*[:\-]", sentence):
            continue  # a question, or a labeled line already read above
        segments = [part for part in re.split(r"\s*(?:[,;]|\band\b|\bbut\b|\bwhile\b|\bwhereas\b)\s*", sentence) if part.strip()]
        owners = [_logistics_owner(part, imperative=index == 0) for index, part in enumerate(segments)]
        definite = {owner for owner in owners if owner in ("client", "clahan")}
        if not definite and not any(_LOGISTICS_NEGATION.search(part.lower()) for part in segments):
            continue
        carried = ""
        for part, owner in zip(segments, owners):
            lowered = re.sub(r"\btravel\s+desk\b", " ", part.lower())
            if owner in ("client", "clahan"):
                carried = owner
            if _LOGISTICS_NEGATION.search(lowered):
                speaks = re.search(rf"\b{_LOGISTICS_ACTION}\b", lowered) or re.search(
                    rf"\b(?:{_LOGISTICS_CLIENT_PARTY}|{_LOGISTICS_CLAHAN_PARTY})\b", lowered)
                chosen = "needs_review" if speaks else ""
            elif owner in ("client", "clahan"):
                chosen = owner
            elif len(definite) == 1:
                chosen = next(iter(definite))  # "Travel, stay and food will be arranged by us"
            else:
                chosen = carried
            if not chosen:
                continue
            answer = part if owner == chosen else sentence  # the clause when it names who acts
            for item, pattern in _LOGISTICS_ITEM_WORDS.items():
                if item not in labeled and re.search(pattern, lowered):
                    found[item] = {"answer": answer.strip()[:1000], "owner": chosen}
    return found


_WHATSAPP_GROUP_RE = r"what'?s?\s?app\s+group"


def _whatsapp_group_preference(text: Any) -> Optional[bool]:
    """True when the client asks for a WhatsApp group, False when they decline one, else None."""
    value = _clean(text).lower().replace("\u2019", "'")
    if not re.search(_WHATSAPP_GROUP_RE, value):
        return None
    preference: Optional[bool] = None
    for sentence in re.split(r"(?<=[.!?])\s+|\n+", value):
        if not re.search(_WHATSAPP_GROUP_RE, sentence):
            continue
        if re.search(rf"\b(?:no|not|don'?t|do\s+not|without|skip)\b[^.!?\n]{{0,30}}{_WHATSAPP_GROUP_RE}", sentence) \
                or re.search(rf"{_WHATSAPP_GROUP_RE}[^.!?\n]{{0,25}}\bnot\s+(?:needed|required)\b", sentence):
            preference = False
        elif sentence.rstrip().endswith("?") and not re.search(r"\b(?:can|could|will|would)\s+you\b|\bplease\b|\bkindly\b", sentence):
            continue  # "Is there a WhatsApp group?" is not a request
        elif re.search(r"\b(?:create|make|open|start|set\s*up|form|need|want|add|include|share|please|kindly|would\s+like)\b", sentence) \
                or re.search(rf"{_WHATSAPP_GROUP_RE}[^.!?\n]{{0,30}}\b(?:needed|required|for\s+coordination)\b", sentence):
            preference = True
    return preference


async def _offline_logistics_so_far(
    db: AsyncIOMotorDatabase, requirement_id: str, requirement: Dict[str, Any], current_email: Dict[str, Any],
) -> Dict[str, Any]:
    """Who arranges travel, stay and food, and whether a WhatsApp group was asked for, across the client's emails.

    Emails are read oldest first, so a later statement replaces an earlier one; items the
    client never mentioned keep any value already stored on the requirement.
    """
    stored = requirement.get("offline_logistics") if isinstance(requirement.get("offline_logistics"), dict) else {}
    answers = dict(stored.get("answers") or {}) if isinstance(stored.get("answers"), dict) else {}
    answers = {key: value for key, value in answers.items() if value}
    owners = dict(stored.get("owners") or {}) if isinstance(stored.get("owners"), dict) else {}
    group = stored.get("whatsapp_group_requested")
    client_addresses = {
        _email_address(requirement.get(key)) for key in ("client_email", "from_email", "requester_email")
    }
    client_addresses.add(_email_address(current_email.get("from_email") or current_email.get("sender")))
    client_addresses.discard("")
    messages: List[Dict[str, Any]] = []
    try:
        finder = getattr(db["client_emails"], "find", None)
    except Exception:
        finder = None
    if requirement_id and callable(finder):
        try:
            cursor = finder(
                {"requirement_id": requirement_id},
                {"_id": 0, "email_id": 1, "from_email": 1, "sender": 1, "classification_body": 1,
                 "clean_body": 1, "body": 1, "received_at": 1, "created_at": 1},
            ).sort("received_at", 1).limit(100)
            async for message in cursor:
                messages.append(message)
        except Exception:
            logger.exception("Could not read earlier client emails for offline logistics on %s", requirement_id)
    if not any(message.get("email_id") and message.get("email_id") == current_email.get("email_id") for message in messages):
        messages.append(current_email)
    for message in messages:
        if _email_address(message.get("from_email") or message.get("sender")) not in client_addresses:
            continue  # only the client decides who arranges what
        text = _strip_quoted_email_history(
            message.get("classification_body") or message.get("clean_body") or message.get("body") or "")
        for item, stated in _client_offline_logistics(text).items():
            answers[item], owners[item] = stated["answer"], stated["owner"]
        preference = _whatsapp_group_preference(text)
        if preference is not None:
            group = preference
    return {"answers": answers, "owners": owners, "whatsapp_group_requested": bool(group)}


async def _record_post_selection_trainer_logistics_reply(
    db: AsyncIOMotorDatabase, email_doc: Dict[str, Any],
) -> Dict[str, Any]:
    """Record the selected trainer's travel/stay answer without treating it as a new question."""
    source_mail_type = str(email_doc.get("source_outbound_mail_type") or email_doc.get("mail_type") or "").strip().lower()
    if source_mail_type != "trainer_post_selection_logistics":
        return {"attempted": False}
    requirement_id = _clean(email_doc.get("requirement_id"))
    trainer_id = _clean(email_doc.get("trainer_id"))
    if not requirement_id or not trainer_id:
        return {"attempted": True, "success": False, "error": "Selected trainer or requirement link is missing."}
    text = _strip_quoted_email_history(email_doc.get("classification_body") or email_doc.get("clean_body") or email_doc.get("body") or "")
    if not text:
        return {"attempted": True, "success": False, "error": "Trainer logistics reply had no readable message text."}
    now = _now()
    result = await db["shortlists"].update_one(
        {"requirement_id": requirement_id, "top_trainers.trainer_id": trainer_id},
        {"$set": {
            "top_trainers.$.post_interview_logistics.trainer_reply": text[:8000],
            "top_trainers.$.post_interview_logistics.trainer_reply_received_at": now,
            "top_trainers.$.post_interview_logistics.status": "trainer_details_received",
            "top_trainers.$.updated_at": now,
            "updated_at": now,
        }},
    )
    await db["trainer_logistics_queries"].update_one(
        {"requirement_id": requirement_id, "trainer_id": trainer_id, "query_type": "post_selection_trainer_logistics", "status": "trainer_asked"},
        {"$set": {"status": "trainer_answer_received", "trainer_answer": text[:8000], "trainer_answer_received_at": now, "updated_at": now}},
    )
    return {"attempted": True, "success": bool(result.matched_count), "requirement_id": requirement_id, "trainer_id": trainer_id}


def _question_reply_needs_clarification(reply: Dict[str, Any]) -> bool:
    """Return True when a grounded draft explicitly says the fact is unavailable."""
    text = _plain_text((reply or {}).get("body") or "").lower()
    return bool(re.search(
        r"\b(?:we(?: are|['’]re| will be) check(?:ing)?|will (?:check|verify|confirm)|"
        r"requires? confirmation|need(?:s)? (?:to be )?(?:checked|verified|confirmed)|"
        r"not (?:yet )?(?:available|confirmed|specified|on (?:the )?(?:requirement )?record)|"
        r"do not have (?:a )?confirmed)\b",
        text,
        flags=re.IGNORECASE,
    ))


def _question_source_id(email_doc: Dict[str, Any]) -> str:
    """Stable inbound identity used to make question processing idempotent."""
    source_id = _clean(
        email_doc.get("source_gmail_message_id")
        or email_doc.get("gmail_message_id")
        or email_doc.get("message_id")
        or email_doc.get("email_id")
    )
    if source_id:
        return source_id
    fingerprint_input = "\n".join([
        _clean(email_doc.get("requirement_id")),
        _clean(email_doc.get("trainer_id")),
        _email_address(email_doc.get("from_email")),
        _clean(email_doc.get("subject")),
        _strip_quoted_email_history(email_doc.get("classification_body") or email_doc.get("body") or ""),
    ])
    return f"sha256:{hashlib.sha256(fingerprint_input.encode('utf-8')).hexdigest()}"


async def _claim_trainer_question(
    db: AsyncIOMotorDatabase,
    *,
    source_id: str,
    requirement_id: str,
    trainer_id: str,
    question: str,
) -> Dict[str, Any]:
    """Atomically acquire the right to send for one inbound trainer question."""
    now = _now()
    claim_token = uuid.uuid4().hex
    query_id = f"TQ-{uuid.uuid4().hex[:10].upper()}"
    claim = {
        "query_id": query_id,
        "source_message_id": source_id,
        "requirement_id": requirement_id,
        "trainer_id": trainer_id,
        "trainer_question": question,
        "status": "processing",
        "claim_token": claim_token,
        "claim_expires_at": now + timedelta(minutes=10),
        "created_at": now,
        "updated_at": now,
    }
    try:
        await db["trainer_question_queries"].insert_one(claim)
        return {"claimed": True, **claim}
    except DuplicateKeyError:
        # A failed delivery may be retried, and an abandoned claim may be
        # reclaimed after its lease. Only one worker can win this CAS update.
        reclaimed = await db["trainer_question_queries"].find_one_and_update(
            {
                "source_message_id": source_id,
                "$or": [
                    {"status": {"$in": ["answer_failed", "client_ask_failed"]}},
                    {"status": "processing", "claim_expires_at": {"$lte": now}},
                ],
            },
            {"$set": {
                "status": "processing",
                "claim_token": claim_token,
                "claim_expires_at": now + timedelta(minutes=10),
                "updated_at": now,
            }},
            projection={"_id": 0},
            return_document=ReturnDocument.AFTER,
        )
        if reclaimed and reclaimed.get("claim_token") == claim_token:
            return {"claimed": True, **reclaimed}
        existing = await db["trainer_question_queries"].find_one(
            {"source_message_id": source_id}, {"_id": 0}
        ) or {}
        return {"claimed": False, **existing}


def _verified_requirement_question_answer(
    question: str, requirement: Dict[str, Any], trainer_name: str
) -> Optional[Dict[str, str]]:
    """Answer common factual questions directly from explicit requirement fields."""
    text = _plain_text(question).lower()
    field_groups = [
        (r"\b(?:online|offline|hybrid|mode|virtual|onsite|on-site)\b", "Training mode", ("mode", "training_mode", "delivery_mode")),
        (r"\b(?:date|dates|start date|end date|when)\b", "Training dates", ("training_dates", "preferred_dates", "timeline_start")),
        (r"\b(?:time|timing|session hours|hours per day)\b", "Training timing", ("timing", "training_time", "session_timing")),
        (r"\b(?:duration|how many days|number of days)\b", "Training duration", ("duration", "duration_text", "duration_days", "duration_hours")),
        (r"\b(?:location|venue|where|city)\b", "Training location", ("location", "training_location", "venue")),
        (r"\b(?:participant|participants|learners|batch size|audience size)\b", "Participants", ("participant_count", "participants", "batch_size")),
        (r"\b(?:audience|experience level|beginner|intermediate|advanced)\b", "Audience level", ("audience_level", "target_audience")),
        (r"\b(?:recording|recorded)\b", "Recording policy", ("recording_policy", "recording_details")),
        (r"\b(?:material|courseware|slides|source files)\b", "Material policy", ("material_policy", "material_details")),
        (r"\b(?:lab|account|cluster|tool|software|prerequisite|setup)\b", "Lab/setup details", ("lab_details", "hands_on_lab", "prerequisites", "software_requirements")),
        (r"\b(?:payment terms|payment cycle|when.*paid|invoice process)\b", "Payment terms", ("trainer_payment_terms", "payment_terms", "payment_cycle")),
    ]
    requested = []
    missing = False
    for pattern, label, keys in field_groups:
        if not re.search(pattern, text, flags=re.IGNORECASE):
            continue
        value = next((_clean(requirement.get(key)) for key in keys if _clean(requirement.get(key))), "")
        if value:
            requested.append((label, value))
        else:
            missing = True
    if not requested or missing:
        return None
    technology = _clean(
        requirement.get("technology_needed") or requirement.get("technology") or requirement.get("domain")
    )
    details = "\n".join(f"- {label}: {value}" for label, value in requested)
    topic = f" for the {technology} requirement" if technology else ""
    return {
        "subject": f"Re: {technology or 'Training'} Clarification",
        "body": (
            f"Hi {trainer_name or 'Trainer'},\n\n"
            f"The confirmed requirement details{topic} are:\n\n{details}\n\n"
            "Regards,\nClahan Technologies"
        ),
    }


async def _handle_trainer_general_question(
    db: AsyncIOMotorDatabase,
    email_doc: Dict[str, Any],
    generated_reply: Dict[str, Any],
) -> Dict[str, Any]:
    """Answer a trainer automatically or ask the linked client without changing pipeline state."""
    requirement_id = _clean(email_doc.get("requirement_id"))
    trainer_id = _clean(email_doc.get("trainer_id"))
    question = _strip_quoted_email_history(
        email_doc.get("classification_body") or email_doc.get("body") or ""
    )
    if not requirement_id or not trainer_id or not question:
        return {"attempted": False}

    source_id = _question_source_id(email_doc)
    claim = await _claim_trainer_question(
        db,
        source_id=source_id,
        requirement_id=requirement_id,
        trainer_id=trainer_id,
        question=question,
    )
    if not claim.get("claimed"):
        return {
            "attempted": True,
            "success": True,
            "skipped": True,
            "reason": "question_already_processing_or_processed",
            "query_id": claim.get("query_id"),
            "status": claim.get("status"),
        }
    query_id = _clean(claim.get("query_id"))
    claim_filter = {"query_id": query_id, "claim_token": claim.get("claim_token")}

    requirement = await db["requirements"].find_one(
        {"requirement_id": requirement_id}, {"_id": 0}
    ) or {}
    shortlist = await db["shortlists"].find_one(
        {"requirement_id": requirement_id}, {"_id": 0}
    ) or {}
    trainer = _find_shortlist_trainer(shortlist, trainer_id) or {}
    trainer_email = _email_address(
        trainer.get("email") or trainer.get("trainer_email") or email_doc.get("from_email")
    )
    trainer_name = _clean(
        trainer.get("name") or trainer.get("trainer_name") or email_doc.get("from_name") or "Trainer"
    )
    client_email = await _client_email_from_context(
        db, requirement_id, trainer_email, requirement, shortlist
    )
    technology = _clean(
        requirement.get("technology_needed")
        or requirement.get("technology")
        or requirement.get("domain")
        or "Training"
    )
    settings_doc = await _load_admin_settings(db)
    now = _now()

    from app.agents.offline_replies import guard_trainer_body, prepare_trainer_reply

    ai_on = await _global_ai_wording_enabled(db)
    generated_reply = prepare_trainer_reply(
        question,
        generated_reply,
        trainer,
        requirement,
        shortlist,
        ai_on=ai_on,
    )
    # A stored-record reply already answered the safe part and refused secrets.
    # The field lookup stays for a caller that passed its own verified draft.
    if not generated_reply.get("from_records"):
        requirement_reply = _verified_requirement_question_answer(question, requirement, trainer_name)
        if requirement_reply:
            generated_reply = {
                **requirement_reply,
                "body": guard_trainer_body(
                    requirement_reply.get("body") or "",
                    question,
                    trainer,
                    requirement,
                    shortlist,
                ),
            }

    # A draft that contains a direct, verified answer can go straight back to
    # the trainer. The question record is deliberately separate from shortlist
    # state, so answering it cannot advance or reset the workflow.
    if generated_reply and not _question_reply_needs_clarification(generated_reply):
        if not trainer_email:
            await db["trainer_question_queries"].update_one(
                claim_filter,
                {"$set": {"status": "answer_failed", "error": "Trainer email unavailable", "updated_at": _now()}},
            )
            return {"attempted": True, "success": False, "error": "Trainer email unavailable"}
        ok, error = await _send_verified_workflow_email(db, requirement_id, trainer_id, "trainer_reply",
            to=trainer_email,
            subject=generated_reply.get("subject") or f"Re: {email_doc.get('subject') or technology}",
            body=generated_reply.get("body") or "",
            smtp_config=settings_doc.get("emailCfg") or None,
            message_id_header=generate_message_id(),
        )
        await db["trainer_question_queries"].update_one(
            claim_filter,
            {"$set": {
                "trainer_name": trainer_name,
                "trainer_email": trainer_email,
                "status": "answer_sent" if ok else "answer_failed",
                "answer_source": "verified_requirement_or_thread",
                "answer": generated_reply.get("body") or "",
                "error": error or "",
                "claim_expires_at": None,
                "updated_at": _now(),
            }},
        )
        return {
            "attempted": True,
            "success": bool(ok),
            "asked_client": False,
            "query_id": query_id,
            "error": error or "",
            "answer": generated_reply.get("body") or "",
            "answer_subject": generated_reply.get("subject") or "",
        }

    if not client_email:
        await db["trainer_question_queries"].update_one(
            claim_filter,
            {"$set": {"status": "client_ask_failed", "error": "Client email unavailable for clarification", "updated_at": _now()}},
        )
        return {"attempted": True, "success": False, "error": "Client email unavailable for clarification"}

    subject = f"Clarification Required [{query_id}] - {technology}"
    client_name = _clean(requirement.get("client_name") or "Team")
    reference = (
        f"Hi {client_name},\n\n"
        f"The shortlisted trainer has asked the following question about the {technology} requirement:\n\n"
        f"{question}\n\n"
        "Please reply to this email with the confirmed information. We will send your response to the trainer.\n\n"
        "Regards,\nClahan Technologies"
    )
    body, source = await _client_pipeline_email_body(
        db,
        requirement=requirement,
        workflow="client_trainer_question_clarification",
        subject=subject,
        reference_body=reference,
        context={"query_id": query_id, "trainer_name": trainer_name, "trainer_question": question},
    )
    clarification_message_id = generate_message_id()
    ok, error = await _send_verified_workflow_email(db, requirement_id, trainer_id, "client_reply",
        to=client_email,
        subject=subject,
        body=body,
        smtp_config=settings_doc.get("emailCfg") or None,
        message_id_header=clarification_message_id,
    )
    await db["trainer_question_queries"].update_one(
        claim_filter,
        {"$set": {
            "trainer_name": trainer_name,
            "trainer_email": trainer_email,
            "client_email": client_email,
            "clarification_subject": subject,
            "clarification_message_id": clarification_message_id,
            "status": "client_asked" if ok else "client_ask_failed",
            "generation_source": source,
            "error": error or "",
            "claim_expires_at": None,
            "updated_at": _now(),
        }},
    )
    return {
        "attempted": True,
        "success": bool(ok),
        "asked_client": True,
        "query_id": query_id,
        "error": error or "",
    }


async def _relay_client_question_answer(
    db: AsyncIOMotorDatabase, email_doc: Dict[str, Any]
) -> Dict[str, Any]:
    """Relay a client's answer to the trainer associated with the pending query."""
    sender = _email_address(email_doc.get("from_email") or "")
    answer = _strip_quoted_email_history(
        email_doc.get("classification_body") or email_doc.get("body") or ""
    )
    if not sender or not answer:
        return {"attempted": False}
    query = await db["trainer_question_queries"].find_one(
        {
            "client_email": {"$regex": f"^{re.escape(sender)}$", "$options": "i"},
            "status": "client_asked",
        },
        {"_id": 0},
        sort=[("created_at", -1)],
    )
    if not query or not _email_address(query.get("trainer_email")):
        return {"attempted": False}
    if _email_subject_key(email_doc.get("subject")) != _email_subject_key(query.get("clarification_subject")):
        return {"attempted": False}

    requirement = await db["requirements"].find_one(
        {"requirement_id": query.get("requirement_id")}, {"_id": 0}
    ) or {}
    technology = _clean(
        requirement.get("technology_needed") or requirement.get("technology") or "Training"
    )
    subject = f"Client Answer - {technology} | Ref: {query.get('query_id')}"
    reference = (
        f"Hi {query.get('trainer_name') or 'Trainer'},\n\n"
        "The client has confirmed the following information in response to your question:\n\n"
        f"{answer}\n\nRegards,\nClahan Technologies"
    )
    body, source = await _client_pipeline_email_body(
        db,
        requirement=requirement,
        workflow="trainer_client_question_answer",
        subject=subject,
        reference_body=reference,
        context={
            "query_id": query.get("query_id"),
            "trainer_name": query.get("trainer_name"),
            "trainer_question": query.get("trainer_question"),
            "client_answer": answer,
        },
    )
    settings_doc = await _load_admin_settings(db)
    ok, error = await _send_verified_workflow_email(db, query.get("requirement_id"), query.get("trainer_id"), "trainer_reply",
        to=query["trainer_email"],
        subject=subject,
        body=body,
        smtp_config=settings_doc.get("emailCfg") or None,
        message_id_header=generate_message_id(),
    )
    await db["trainer_question_queries"].update_one(
        {"query_id": query["query_id"]},
        {"$set": {
            "status": "trainer_answer_sent" if ok else "trainer_answer_failed",
            "client_answer": answer,
            "answer_source": "client_reply",
            "generation_source": source,
            "updated_at": _now(),
        }},
    )
    return {"attempted": True, "success": bool(ok), "query_id": query.get("query_id"), "error": error or ""}


async def _handle_interview_reschedule_reply(
    db: AsyncIOMotorDatabase,
    email_doc: Dict[str, Any],
) -> Dict[str, Any]:
    source_mail_type = str(email_doc.get("source_outbound_mail_type") or "").strip()
    subject = str(email_doc.get("subject") or "")
    is_client_date_reply = source_mail_type == "client_interview_reschedule_date_request"
    is_interview_thread = (
        source_mail_type in {
            "mail4",
            "client_interview_schedule",
            "mail4_reschedule_request",
            "client_interview_reschedule_date_request",
        }
        or bool(re.search(r"(Interview Schedule|Interview Link|Meeting Link|Google Meet|Reschedule Request)", subject, flags=re.IGNORECASE))
    )
    if not is_interview_thread:
        return {"attempted": False, "reason": "not_interview_thread"}

    reply_text = _strip_quoted_email_history(
        email_doc.get("classification_body")
        or email_doc.get("clean_body")
        or email_doc.get("raw_body")
        or email_doc.get("body")
        or ""
    )
    if not _is_reschedule_request(reply_text) and not is_client_date_reply:
        return {"attempted": False, "reason": "not_reschedule_reply"}

    requirement_id = email_doc.get("requirement_id") or ""
    trainer_id = email_doc.get("trainer_id") or ""
    if not requirement_id or not trainer_id:
        return {"attempted": True, "success": False, "reason": "missing_requirement_or_trainer_link", "error": "Requirement/trainer link missing"}

    shortlist = await db["shortlists"].find_one({"requirement_id": requirement_id}, {"_id": 0}) or {}
    requirement = await db["requirements"].find_one({"requirement_id": requirement_id}, {"_id": 0}) or {}
    trainer = _find_shortlist_trainer(shortlist, trainer_id)
    if not trainer:
        trainer = await db["trainers"].find_one({"trainer_id": trainer_id}, {"_id": 0}) or {}
    trainer_name = _clean(trainer.get("name") or trainer.get("trainer_name") or email_doc.get("trainer_name")) or "Trainer"
    trainer_email = _email_address(trainer.get("email") or trainer.get("trainer_email") or email_doc.get("trainer_email"))
    inbound_sender = _email_address(email_doc.get("from_email") or email_doc.get("sender_email") or email_doc.get("from"))
    client_email = await _client_email_from_context(db, requirement_id, trainer_email, requirement, shortlist)
    client_name = _client_name_from_context(requirement, shortlist)
    technology = _clean(requirement.get("technology_needed") or requirement.get("technology") or requirement.get("domain") or shortlist.get("technology_needed")) or "training"
    now = _now()
    inbound_sender = _email_address(email_doc.get("from_email") or email_doc.get("sender_email") or email_doc.get("from"))
    sender_is_trainer = bool(trainer_email and inbound_sender == trainer_email)
    requested_date = _requested_reschedule_date(reply_text)
    if is_client_date_reply and not requested_date:
        return {
            "attempted": True,
            "success": False,
            "reason": "missing_requested_reschedule_date",
            "error": "Client reply did not include an alternate date.",
        }

    # Gmail can surface the same client reschedule reply more than once (for
    # example after a Calendar RSVP notification).  Once a reschedule request
    # is already with the trainer, record the inbound message but do not send
    # a duplicate request.
    previous_requested_date = _clean(trainer.get("reschedule_requested_date"))
    if (
        str(trainer.get("pipeline_status") or "").lower() == "interview_reschedule_requested"
        and str(trainer.get("reschedule_requested_by") or "").lower() == "client"
        and not sender_is_trainer
        and (not requested_date or requested_date == previous_requested_date)
    ):
        return {
            "attempted": True,
            "success": True,
            "skipped": True,
            "reason": "reschedule_request_already_sent",
            "requested_by": "client",
            "to": trainer_email,
        }

    target_email = client_email if sender_is_trainer else trainer_email
    target_name = client_name if sender_is_trainer else trainer_name
    if not target_email:
        await db["shortlists"].update_one(
            {"requirement_id": requirement_id, "top_trainers.trainer_id": trainer_id},
            {"$set": {
                "top_trainers.$.pipeline_status": "interview_reschedule_requested",
                "top_trainers.$.slot_status": "reschedule_needs_manual_email",
                "top_trainers.$.reschedule_requested_by": "trainer" if sender_is_trainer else "client",
                "top_trainers.$.reschedule_request_text": reply_text,
                "top_trainers.$.updated_at": now,
                "updated_at": now,
            }},
        )
        return {"attempted": True, "success": False, "reason": "missing_target_email", "error": "Other side email missing"}

    if sender_is_trainer:
        subject_line = f"Interview Reschedule Request - {technology} | {trainer_name}"
        body = (
            f"{_client_time_greeting(target_name or 'Team')},\n\n"
            f"Trainer {trainer_name} has requested to reschedule the interview for the {technology} requirement.\n\n"
            "Trainer message:\n"
            f"{reply_text}\n\n"
            "Please share one convenient alternate slot, including the date, time, and time zone. Once the trainer confirms it, we will send a new meeting link.\n\n"
            "Regards,\nClahan Technologies"
        )
        mail_type = "client_interview_reschedule_request"
        recipient_kind = "client"
    else:
        subject_line = f"Interview Reschedule Request - {technology}"
        date_request = (
            f"The client has requested {requested_date}.\n\n"
            if requested_date else
            "The client has requested a different interview date.\n\n"
        )
        slot_request = (
            f"Please share exactly three convenient slots on {requested_date}, including the date, time, and time zone. "
            "If that date is not possible, please share your nearest available date and exactly three slots on that date."
            if requested_date else
            "Please share your nearest available date and exactly three convenient slots on that date, including the date, time, and time zone."
        )
        body = (
            f"Hi {target_name or 'Trainer'},\n\n"
            f"The client has requested to reschedule the interview for the {technology} requirement.\n\n"
            f"{date_request}"
            "Client message:\n"
            f"{reply_text}\n\n"
            f"{slot_request} Once a slot is finalized, we will share the revised meeting invitation with you.\n\n"
            "Regards,\nClahan Technologies"
        )
        mail_type = "mail4_reschedule_request"
        recipient_kind = "trainer"

    body, generation_source = await _reschedule_mail_body(
        db=db,
        requirement=requirement,
        recipient_kind=recipient_kind,
        subject=subject_line,
        inbound_text=reply_text,
        reference_body=body,
        requested_date=requested_date,
    )

    settings_doc = await _load_admin_settings(db)
    message_id_header = generate_message_id()
    success, error = await _send_verified_workflow_email(db, requirement_id, trainer_id, mail_type,
        to=target_email,
        subject=subject_line,
        body=body,
        smtp_config=settings_doc.get("emailCfg") or None,
        message_id_header=message_id_header,
    )
    email_id = f"EML-{uuid.uuid4().hex[:10].upper()}"
    await db["email_logs"].insert_one({
        "email_id": email_id,
        "direction": "outbound",
        "recipient": target_email,
        "to_email": target_email,
        "subject": subject_line,
        "gmail_message_id": message_id_header,
        "message_id_header": message_id_header,
        "body": body,
        "body_snippet": body[:300],
        "status": "sent" if success else "failed",
        "error_message": error if not success else "",
        "mail_type": mail_type,
        "source_email_id": email_doc.get("email_id"),
        "source_gmail_message_id": _current_inbound_message_id(email_doc),
        "requirement_id": requirement_id,
        "trainer_id": trainer_id,
        "trainer_name": trainer_name,
        "client_email": client_email,
        "client_name": client_name,
        "interview_scheduled": True,
        "reschedule_requested": True,
        "reschedule_requested_by": "trainer" if sender_is_trainer else "client",
        "reschedule_request_text": reply_text,
        "reschedule_requested_date": requested_date,
        "generation_mode": _clean((await db["automation_settings"].find_one({"key": "generation_mode"}, {"_id": 0}) or {}).get("value")) or "template",
        "generation_source": generation_source,
        "sent_at": now if success else None,
        "created_at": now,
        "updated_at": now,
    })
    await db["shortlists"].update_one(
        {"requirement_id": requirement_id, "top_trainers.trainer_id": trainer_id},
        {"$set": {
            "top_trainers.$.pipeline_status": "interview_reschedule_requested",
            "top_trainers.$.slot_status": "reschedule_coordination",
            "top_trainers.$.reschedule_requested": True,
            "top_trainers.$.reschedule_requested_by": "trainer" if sender_is_trainer else "client",
            "top_trainers.$.reschedule_request_text": reply_text,
            "top_trainers.$.reschedule_requested_date": requested_date,
            "top_trainers.$.reschedule_forward_email_id": email_id,
            "top_trainers.$.last_mail_type": mail_type,
            "top_trainers.$.last_mail_type_attempted": mail_type,
            "top_trainers.$.last_mail_attempted_at": now,
            "top_trainers.$.last_mailed_at": now if success else None,
            "top_trainers.$.last_mail_error": "" if success else error,
            "top_trainers.$.updated_at": now,
            "updated_at": now,
        }},
    )
    return {
        "attempted": True,
        "success": bool(success),
        "reason": "interview_reschedule_forwarded",
        "requested_by": "trainer" if sender_is_trainer else "client",
        "email_id": email_id,
        "to": target_email,
        "mail_type": mail_type,
        "error": error or "",
        "sent_at": now,
    }


def _looks_like_toc_reply(text: Any) -> bool:
    lower = _strip_quoted_email_history(text).lower()
    if not lower:
        return False
    return bool(re.search(
        r"\b(?:toc|table\s+of\s+contents|course\s+agenda|training\s+agenda|day[-\s]?wise|curriculum|module\s+wise|session\s+plan|prerequisite|learning\s+outcomes?|attached|attachment)\b",
        lower,
        flags=re.IGNORECASE,
    ))


async def _handle_trainer_toc_reply(
    db: AsyncIOMotorDatabase,
    email_doc: Dict[str, Any],
) -> Dict[str, Any]:
    source_mail_type = str(email_doc.get("source_outbound_mail_type") or "").strip()
    subject = str(email_doc.get("subject") or "")
    is_toc_thread = (
        source_mail_type in {"mail6", "mail6_toc", "toc-request"}
        or bool(re.search(r"(ToC|Table of Contents|Course Agenda|Training Agenda)", subject, flags=re.IGNORECASE))
    )
    if not is_toc_thread:
        return {"attempted": False, "reason": "not_toc_thread"}

    requirement_id = email_doc.get("requirement_id") or ""
    trainer_id = email_doc.get("trainer_id") or ""
    if not requirement_id or not trainer_id:
        return {"attempted": True, "success": False, "reason": "missing_requirement_or_trainer_link"}

    reply_text = _strip_quoted_email_history(
        email_doc.get("classification_body")
        or email_doc.get("clean_body")
        or email_doc.get("raw_body")
        or email_doc.get("body")
        or ""
    )
    if not _looks_like_toc_reply(reply_text):
        return {"attempted": False, "reason": "not_toc_content"}

    now = _now()
    await db["shortlists"].update_one(
        {"requirement_id": requirement_id, "top_trainers.trainer_id": trainer_id},
        {"$set": {
            "top_trainers.$.pipeline_status": "toc_received_pending",
            "top_trainers.$.toc_status": "received",
            "top_trainers.$.toc_received_at": now,
            "top_trainers.$.toc_reply_email_id": email_doc.get("email_id") or "",
            "top_trainers.$.toc_reply_text": reply_text,
            "top_trainers.$.last_mail_type": "mail6_toc",
            "top_trainers.$.updated_at": now,
            "selection_status": "toc_received_pending",
            "updated_at": now,
        }},
    )
    try:
        await db["email_logs"].insert_one({
            "email_id": f"EML-{uuid.uuid4().hex[:10].upper()}",
            "direction": "inbound",
            "from": email_doc.get("from") or email_doc.get("from_email") or "",
            "from_email": email_doc.get("from_email") or "",
            "to_email": email_doc.get("to_email") or "",
            "subject": subject,
            "body_snippet": reply_text[:300],
            "status": "received",
            "mail_type": "trainer_toc_received",
            "requirement_id": requirement_id,
            "trainer_id": trainer_id,
            "source_email_id": email_doc.get("email_id"),
            "created_at": now,
            "updated_at": now,
        })
    except Exception:
        pass

    shortlist = await db["shortlists"].find_one({"requirement_id": requirement_id}, {"_id": 0}) or {}
    requirement = await db["requirements"].find_one({"requirement_id": requirement_id}, {"_id": 0}) or {}
    trainer = _find_shortlist_trainer(shortlist, trainer_id)
    if not trainer:
        trainer = await db["trainers"].find_one({"trainer_id": trainer_id}, {"_id": 0}) or {}
    if not trainer:
        trainer = {
            "trainer_id": trainer_id,
            "name": email_doc.get("trainer_name") or "Trainer",
            "email": email_doc.get("from_email") or "",
        }
    client_toc_result = await _send_client_toc_received_email(
        db,
        email_doc,
        requirement,
        shortlist,
        trainer,
        reply_text,
    )
    mail3_result = await _send_trainer_mail3_if_missing(
        db,
        requirement_id,
        trainer_id,
        trainer,
        requirement,
        shortlist,
        source_email_id=email_doc.get("email_id") or "",
        source_gmail_message_id=_current_inbound_message_id(email_doc),
    )
    await db["shortlists"].update_one(
        {"requirement_id": requirement_id, "top_trainers.trainer_id": trainer_id},
        {"$set": {
            "top_trainers.$.client_toc_received_email_id": client_toc_result.get("email_id") or "",
            "top_trainers.$.toc_status": "shared_with_client" if client_toc_result.get("success") else "client_share_failed",
            "top_trainers.$.pipeline_status": "slot_booked" if mail3_result.get("success") else "toc_received_pending",
            "top_trainers.$.last_mail_type": "mail3" if mail3_result.get("success") else "mail6_toc",
            "top_trainers.$.last_mail_error": "" if mail3_result.get("success") else (mail3_result.get("error") or client_toc_result.get("error") or ""),
            "top_trainers.$.updated_at": _now(),
            "updated_at": _now(),
        }},
    )

    return {
        "attempted": True,
        "success": bool(client_toc_result.get("success") and mail3_result.get("success")),
        "reason": "trainer_toc_received",
        "status": "slot_booked" if mail3_result.get("success") else "toc_received_pending",
        "client_toc": client_toc_result,
        "mail3": mail3_result,
        "sent_at": now,
    }


async def _handle_client_slot_confirmation_reply(
    db: AsyncIOMotorDatabase,
    email_doc: Dict[str, Any],
) -> Dict[str, Any]:
    source_mail_type = str(email_doc.get("source_outbound_mail_type") or "").strip()
    subject = str(email_doc.get("subject") or "")
    requirement_id = email_doc.get("requirement_id") or ""
    trainer_id = email_doc.get("trainer_id") or ""
    has_slot_subject = bool(re.search(
        r"(Trainer Interview Slots|Interview Slots|Slot options|Slot selection|Selected slot|Preferred slot|preferred slot|Interview Slot Booking|Slot Booking|Interview Availability|Trainer Availability Slots)",
        subject,
        flags=re.IGNORECASE,
    ))
    # A stale/mislinked source_outbound_mail_type must not turn the original
    # requirement into a slot choice.  Gmail replies normally retain either
    # In-Reply-To/References or the slot-email subject; require one of those
    # signals before creating a Meet event.
    has_reply_thread_link = bool(
        _clean(email_doc.get("in_reply_to"))
        or _clean(email_doc.get("references"))
        or re.match(r"^\s*(?:re|fw|fwd)\s*:", subject, flags=re.IGNORECASE)
    )
    is_client_slot_thread = has_slot_subject or (
        source_mail_type == "client_slots" and has_reply_thread_link
    )
    reply_text = _strip_quoted_email_history(
        email_doc.get("classification_body")
        or email_doc.get("clean_body")
        or email_doc.get("raw_body")
        or email_doc.get("body")
        or ""
    )
    if not is_client_slot_thread:
        return {"attempted": False, "reason": "not_client_slot_reply_thread"}
    if not requirement_id or not trainer_id:
        return {"attempted": False, "reason": "missing_requirement_or_trainer_link"}

    shortlist = await db["shortlists"].find_one({"requirement_id": requirement_id}, {"_id": 0}) or {}
    requirement = await db["requirements"].find_one({"requirement_id": requirement_id}, {"_id": 0}) or {}
    trainer = _find_shortlist_trainer(shortlist, trainer_id)
    if not trainer:
        trainer = await db["trainers"].find_one({"trainer_id": trainer_id}, {"_id": 0}) or {}
    if not trainer:
        trainer = {"trainer_id": trainer_id, "name": email_doc.get("trainer_name") or "Trainer"}

    # New slots sent during a reschedule must lead to a new Calendar event.
    # Do not let the normal Mail 4 duplicate protection reuse the old link.
    is_reschedule_selection = bool(trainer.get("reschedule_requested"))

    trainer_email = _email_address(
        trainer.get("email")
        or trainer.get("trainer_email")
        or email_doc.get("trainer_email")
        or email_doc.get("trainer_email")
    )
    reply_text = _strip_quoted_email_history(
        email_doc.get("classification_body")
        or email_doc.get("clean_body")
        or email_doc.get("raw_body")
        or email_doc.get("body")
        or ""
    )
    intent = _slot_confirmation_intent(reply_text)
    now = _now()

    if intent != "selected_slot_number" and intent != "selected_slot_details" and intent != "selected_slot":
        return {
            "attempted": True,
            "success": False,
            "reason": "invalid_slot_confirmation",
            "intent": intent,
            "error": "Client reply did not contain a valid selected interview slot.",
        }

    if not trainer_email:
        return {"attempted": True, "success": False, "reason": "missing_trainer_email", "error": "Trainer email missing", "intent": intent}

    client_email = await _client_email_from_context(db, requirement_id, trainer_email, requirement, shortlist)
    if not client_email:
        inbound_sender = _email_address(email_doc.get("from_email") or email_doc.get("sender_email") or email_doc.get("from"))
        if inbound_sender and inbound_sender != trainer_email:
            client_email = inbound_sender
    client_name = _client_name_from_context(requirement, shortlist)
    if not client_email:
        error = "Client email missing; Google Meet link was not sent to client."
        await db["shortlists"].update_one(
            {"requirement_id": requirement_id, "top_trainers.trainer_id": trainer_id},
            {"$set": {
                "top_trainers.$.pipeline_status": "slot_booked",
                "top_trainers.$.slot_status": "missing_client_email",
                "top_trainers.$.slot_reply_at": now,
                "top_trainers.$.slot_reply_text": reply_text,
                "top_trainers.$.last_mail_type_attempted": "mail4",
                "top_trainers.$.last_mail_attempted_at": now,
                "top_trainers.$.last_mail_error": error,
                "top_trainers.$.updated_at": now,
                "updated_at": now,
            }},
        )
        return {"attempted": True, "success": False, "reason": "missing_client_email", "error": error, "intent": intent}

    selected_slot_text = _extract_slot_selection_text(reply_text)
    inbound_sender = _email_address(email_doc.get("from_email") or email_doc.get("sender_email") or email_doc.get("sender") or email_doc.get("from"))
    if inbound_sender != _email_address(client_email):
        return {"attempted": False, "reason": "sender_not_linked_client"}
    delivered_handoff = await db["email_logs"].find_one({
        "requirement_id": requirement_id, "trainer_id": trainer_id,
        "mail_type": "client_slots", "status": "sent", "direction": "outbound",
    }, {"_id": 0, "email_id": 1})
    if not delivered_handoff:
        return {"attempted": True, "success": False, "reason": "client_handoff_not_delivered",
                "error": "Approve and deliver the client package before scheduling the interview."}
    interview_date = selected_slot_text or _strip_quoted_email_history(reply_text)
    source_gmail_message_id = _current_inbound_message_id(email_doc)
    client_slots_email_id = (
        (email_doc.get("source_outbound_email_id") if source_mail_type == "client_slots" else "")
        or trainer.get("client_slots_email_id")
        or delivered_handoff.get("email_id")
        or ""
    )
    client_slots_sent_at = trainer.get("client_slots_sent_at")
    source_client_slots_log: Optional[Dict[str, Any]] = None
    if client_slots_email_id:
        source_client_slots_log = await db["email_logs"].find_one(
            {"email_id": client_slots_email_id, "mail_type": "client_slots", "status": "sent",
             "requirement_id": requirement_id, "trainer_id": trainer_id},
            {"_id": 0, "sent_at": 1, "created_at": 1, "slot_text": 1, "body": 1, "body_snippet": 1, "subject": 1},
            sort=[("created_at", -1)],
        )
        if source_client_slots_log:
            client_slots_sent_at = source_client_slots_log.get("sent_at") or source_client_slots_log.get("created_at") or client_slots_sent_at
    technology = _clean(
        requirement.get("technology_needed")
        or requirement.get("technology")
        or requirement.get("domain")
        or shortlist.get("technology_needed")
        or "training"
    )
    trainer_name = _clean(trainer.get("name") or trainer.get("trainer_name")) or "Trainer"
    source_slot_text = (
        (source_client_slots_log or {}).get("slot_text")
        or (source_client_slots_log or {}).get("body")
        or trainer.get("slot_reply_text")
        or ""
    )
    resolved_slot = _resolve_interview_slot_datetime(reply_text, source_slot_text)
    offered_starts = {option["start"] for option in _slot_options_from_text(source_slot_text)}
    if resolved_slot.get("start") and resolved_slot["start"] not in offered_starts:
        return {"attempted": True, "success": False, "reason": "selected_slot_not_offered",
                "error": "The selected time is not one of the delivered interview options. Please select an offered slot or request rescheduling."}
    if resolved_slot.get("label"):
        interview_date = resolved_slot["label"]

    duplicate_query: Dict[str, Any] = {
        "direction": "outbound",
        # Reuse a Calendar link from an earlier failed delivery. Creating a
        # new event for every SMTP retry leaves participants in different Meet rooms.
        "status": {"$in": ["sent", "failed"]},
        "mail_type": "mail4",
        "requirement_id": requirement_id,
        "trainer_id": trainer_id,
    }
    existing = await db["email_logs"].find_one(
        duplicate_query,
        {
            "_id": 0,
            "email_id": 1,
            "to_email": 1,
            "recipient": 1,
            "subject": 1,
            "sent_at": 1,
            "status": 1,
            "body": 1,
            "interview_link": 1,
            "meet_link": 1,
            "calendar_event_id": 1,
        },
        sort=[("created_at", -1)],
    )
    if existing:
        sent_at = existing.get("sent_at") or now
        existing_link = existing.get("meet_link") or existing.get("interview_link") or ""
    if existing and _is_google_meet_link(existing_link) and not is_reschedule_selection:
        # Earlier events may have been created without attendees. Repair the
        # actual Calendar event so Google sends invitations to both parties.
        calendar_invite_result = await add_google_calendar_attendees(
            existing.get("calendar_event_id") or trainer.get("calendar_event_id") or "",
            [trainer_email, client_email],
        )
        if not calendar_invite_result.get("success"):
            logger.error(
                "Existing interview invite repair failed for %s/%s: %s",
                requirement_id,
                trainer_id,
                calendar_invite_result.get("error"),
            )
        # If Calendar succeeded but the original trainer email failed, retry
        # that same email/link. Never silently mark a failed trainer invite as
        # delivered and never create another Meet room for the retry.
        trainer_schedule_success = existing.get("status") == "sent"
        trainer_retry_error = ""
        if not trainer_schedule_success:
            retry_message = _trainer_interview_schedule_message(
                trainer_name=trainer_name,
                technology=technology,
                requirement_id=requirement_id,
                interview_date=interview_date,
                meeting_link=existing_link,
            )
            retry_body = _clean(existing.get("body")) or retry_message["body"]
            retry_settings = await _load_admin_settings(db)
            trainer_schedule_success, trainer_retry_error = await _send_verified_workflow_email(
                db, requirement_id, trainer_id, "trainer_reply",
                to=trainer_email,
                subject=existing.get("subject") or retry_message["subject"],
                body=retry_body,
                smtp_config=retry_settings.get("emailCfg") or None,
                message_id_header=generate_message_id(),
            )
            await db["email_logs"].update_one(
                {"email_id": existing.get("email_id")},
                {"$set": {
                    "status": "sent" if trainer_schedule_success else "failed",
                    "error_message": "" if trainer_schedule_success else trainer_retry_error,
                    "trainer_email_sent": bool(trainer_schedule_success),
                    "interview_scheduled": bool(trainer_schedule_success),
                    "updated_at": now,
                }},
            )
        client_schedule_result: Dict[str, Any] = {
            "success": trainer_schedule_success,
            "already_sent": trainer_schedule_success,
        }
        existing_client_schedule = await db["email_logs"].find_one(
            {
                "direction": "outbound",
                "status": "sent",
                "mail_type": "client_interview_schedule",
                "requirement_id": requirement_id,
                "trainer_id": trainer_id,
                "$or": [
                    {"source_trainer_email_id": existing.get("email_id") or ""},
                    {"interview_link": existing_link},
                    {"meet_link": existing_link},
                ],
            },
            {"_id": 0, "email_id": 1, "sent_at": 1, "to_email": 1, "recipient": 1, "subject": 1},
            sort=[("created_at", -1)],
        )
        if existing_client_schedule and trainer_schedule_success:
            client_schedule_result = {
                "success": True,
                "already_sent": True,
                "email_id": existing_client_schedule.get("email_id"),
                "to": existing_client_schedule.get("to_email") or existing_client_schedule.get("recipient"),
                "subject": existing_client_schedule.get("subject"),
                "sent_at": existing_client_schedule.get("sent_at") or sent_at,
            }
        elif trainer_schedule_success:
            settings_doc = await _load_admin_settings(db)
            smtp_config = settings_doc.get("emailCfg") or None
            client_schedule_result = await _send_client_interview_schedule_email(
                db,
                client_email=client_email,
                client_name=client_name,
                trainer_name=trainer_name,
                technology=technology,
                requirement_id=requirement_id,
                trainer_id=trainer_id,
                meeting_link=existing_link,
                interview_date=interview_date,
                smtp_config=smtp_config,
                calendar_event={"event_id": existing.get("calendar_event_id") or "", "meet_link": existing_link},
                source_email_id=email_doc.get("email_id") or "",
                source_gmail_message_id=source_gmail_message_id,
                source_trainer_email_id=existing.get("email_id") or "",
                slot_text=reply_text,
                now=now,
                extra_paragraph=_clean(email_doc.get("bundled_client_note")),
                attachments=email_doc.get("bundled_client_attachments") or None,
            )
        client_schedule_success = bool(trainer_schedule_success and client_schedule_result.get("success"))
        client_schedule_sent_at = client_schedule_result.get("sent_at") or sent_at
        if existing.get("email_id"):
            await db["email_logs"].update_one(
                {"email_id": existing.get("email_id")},
                {"$set": {
                    "client_email": client_email,
                    "client_name": client_name,
                    "client_email_sent": client_schedule_success,
                    "trainer_email_sent": True,
                    "client_interview_email_id": client_schedule_result.get("email_id") or "",
                    "interview_scheduled": client_schedule_success,
                    "updated_at": now,
                }},
            )
        current_pipeline_status = _clean(trainer.get("pipeline_status")).lower()
        protected_pipeline_statuses = {"selected", "client_po_received", "toc_requested", "toc_received_pending", "training_confirmed"}
        duplicate_update_fields = {
            "top_trainers.$.pipeline_status": (
                current_pipeline_status
                if current_pipeline_status in protected_pipeline_statuses
                else ("interview_scheduled" if client_schedule_success else "slot_booked")
            ),
            "top_trainers.$.slot_status": "confirmed_by_client" if client_schedule_success else "client_interview_send_failed",
            "top_trainers.$.slot_reply_at": now,
            "top_trainers.$.slot_confirmed_at": sent_at,
            "top_trainers.$.slot_reply_text": reply_text,
            "top_trainers.$.client_slots_sent": True,
            "top_trainers.$.mail4_email_id": existing.get("email_id") or "",
            "top_trainers.$.client_mail4_email_id": client_schedule_result.get("email_id") or "",
            "top_trainers.$.mail4_sent_at": sent_at,
            "top_trainers.$.client_mail4_sent_at": client_schedule_sent_at if client_schedule_success else None,
            "top_trainers.$.interview_scheduled_at": sent_at if client_schedule_success else None,
            "top_trainers.$.interview_date": interview_date,
            "top_trainers.$.interview_link": existing_link,
            "top_trainers.$.meet_link": existing_link,
            "top_trainers.$.calendar_event_id": existing.get("calendar_event_id") or "",
            "top_trainers.$.client_email_sent": client_schedule_success,
            "top_trainers.$.trainer_email_sent": bool(trainer_schedule_success),
            "top_trainers.$.last_mail_type": "mail4",
            "top_trainers.$.last_mail_type_attempted": "mail4",
            "top_trainers.$.last_mail_attempted_at": now,
            "top_trainers.$.last_mailed_at": sent_at,
            "top_trainers.$.last_mail_error": "" if client_schedule_success else (client_schedule_result.get("error") or "Client interview schedule email failed"),
            "top_trainers.$.updated_at": now,
            "updated_at": now,
        }
        if client_slots_email_id:
            duplicate_update_fields["top_trainers.$.client_slots_email_id"] = client_slots_email_id
        if client_slots_sent_at:
            duplicate_update_fields["top_trainers.$.client_slots_sent_at"] = client_slots_sent_at
        await db["shortlists"].update_one(
            {"requirement_id": requirement_id, "top_trainers.trainer_id": trainer_id},
            {"$set": duplicate_update_fields},
        )
        return {
            "attempted": True,
            "success": client_schedule_success,
            "already_sent": bool(client_schedule_result.get("already_sent")),
            "email_id": existing.get("email_id"),
            "client_email_id": client_schedule_result.get("email_id") or "",
            "to": existing.get("to_email") or existing.get("recipient"),
            "client_to": client_schedule_result.get("to") or client_email,
            "subject": existing.get("subject"),
            "intent": intent,
            "slot_text": reply_text,
            "interview_link": existing_link if client_schedule_success else "",
            "error": "" if client_schedule_success else (trainer_retry_error or client_schedule_result.get("error") or "Interview schedule email failed"),
            "sent_at": sent_at,
            "lab_cost_included": bool(client_schedule_result.get("attachments_included")),
        }

    if not resolved_slot.get("start") or not resolved_slot.get("end"):
        error = "Could not resolve selected slot date/time for Google Meet creation."
        await db["shortlists"].update_one(
            {"requirement_id": requirement_id, "top_trainers.trainer_id": trainer_id},
            {"$set": {
                "top_trainers.$.pipeline_status": "slot_booked",
                "top_trainers.$.slot_status": "meet_link_failed",
                "top_trainers.$.slot_reply_at": now,
                "top_trainers.$.slot_reply_text": reply_text,
                "top_trainers.$.last_mail_type_attempted": "mail4",
                "top_trainers.$.last_mail_attempted_at": now,
                "top_trainers.$.last_mail_error": error,
                "top_trainers.$.updated_at": now,
                "updated_at": now,
            }},
        )
        return {
            "attempted": True,
            "success": False,
            "reason": "missing_slot_datetime",
            "error": error,
            "intent": intent,
            "slot_text": reply_text,
        }

    calendar_timezone = getattr(settings, "GOOGLE_CALENDAR_TIMEZONE", "Asia/Kolkata") or "Asia/Kolkata"
    # Calendar receives the parsed IST wall time together with its timezone;
    # internal schedulers receive the equivalent UTC instant.
    stored_interview_start = _ist_wall_time_to_utc(resolved_slot["start"])
    stored_interview_end = _ist_wall_time_to_utc(resolved_slot["end"])
    calendar_event = await create_google_meet_event(
        summary=f"{technology} Interview",
        description=(
            f"Interview coordination for {technology}.\n"
            f"Requirement: {requirement_id}"
        ),
        start=resolved_slot["start"],
        end=resolved_slot["end"],
        # Adding both participants is required for Google Calendar to deliver
        # the Meet invitation. Previously this was an empty list, so a link
        # was created but no calendar invite was sent to anyone.
        attendees=[trainer_email, client_email],
        timezone=calendar_timezone,
    )
    meeting_link = calendar_event.get("meet_link") or ""
    if not calendar_event.get("success") or not meeting_link:
        calendar_error = calendar_event.get("error") or "Google Meet link creation failed."
        calendar_event = {**calendar_event, "success": False, "error": calendar_error}
        await db["email_logs"].insert_one({
            "email_id": f"CAL-{uuid.uuid4().hex[:10].upper()}",
            "direction": "internal",
            "subject": f"Calendar/Meet Creation Failed - {technology} | {requirement_id}",
            "body": (
                "Google Meet creation failed. No interview schedule mail was sent to trainer or client.\n\n"
                f"Requirement: {requirement_id}\n"
                f"Trainer: {trainer_name}\n"
                f"Trainer Email: {trainer_email}\n"
                f"Client Email: {client_email}\n"
                f"Selected Slot: {interview_date}\n"
                f"Error: {calendar_error}"
            ),
            "body_snippet": f"Google Meet creation failed. No interview schedule mail sent. Error: {calendar_error}"[:300],
            "status": "needs_manual_review",
            "error_message": calendar_error,
            "mail_type": "calendar_failure_report",
            "source_email_id": email_doc.get("email_id"),
            "source_gmail_message_id": source_gmail_message_id,
            "requirement_id": requirement_id,
            "trainer_id": trainer_id,
            "trainer_name": trainer_name,
            "trainer_email": trainer_email,
            "client_email": client_email,
            "slot_text": reply_text,
            "interview_date": interview_date,
            "calendar_event": calendar_event,
            "created_at": now,
            "updated_at": now,
        })
        await db["shortlists"].update_one(
            {"requirement_id": requirement_id, "top_trainers.trainer_id": trainer_id},
            {"$set": {
                "top_trainers.$.pipeline_status": "calendar_failed_manual_review",
                "top_trainers.$.slot_status": "calendar_failed_no_mail_sent",
                "top_trainers.$.slot_reply_at": now,
                "top_trainers.$.slot_reply_text": reply_text,
                "top_trainers.$.interview_date": interview_date,
                "top_trainers.$.interview_link": "",
                "top_trainers.$.meet_link": "",
                "top_trainers.$.calendar_event": calendar_event,
                "top_trainers.$.calendar_event_id": "",
                "top_trainers.$.google_meet_error": calendar_error,
                "top_trainers.$.client_email_sent": False,
                "top_trainers.$.trainer_email_sent": False,
                "top_trainers.$.last_mail_type": "mail3",
                "top_trainers.$.last_mail_type_attempted": "mail4",
                "top_trainers.$.last_mail_attempted_at": now,
                "top_trainers.$.last_mail_error": calendar_error,
                "top_trainers.$.updated_at": now,
                "updated_at": now,
            }},
        )
        return {
            "attempted": True,
            "success": False,
            "reason": "calendar_failed_no_mail_sent",
            "error": calendar_error,
            "intent": intent,
            "slot_text": reply_text,
            "interview_link": "",
            "calendar_event": calendar_event,
        }

    message = _trainer_interview_schedule_message(
        trainer_name=trainer_name,
        technology=technology,
        requirement_id=requirement_id,
        interview_date=interview_date,
        meeting_link=meeting_link,
    )
    settings_doc = await _load_admin_settings(db)
    smtp_config = settings_doc.get("emailCfg") or None
    message_body, trainer_generation_source = await _client_pipeline_email_body(
        db,
        requirement=requirement,
        workflow="trainer_interview_confirmation",
        subject=message["subject"],
        reference_body=message["body"],
        context={
            "trainer_name": trainer_name,
            "meeting_link": meeting_link,
            "interview_date": interview_date,
            "calendar_invite_attached": True,
        },
    )
    message_id_header = generate_message_id()
    success, error = await _send_verified_workflow_email(db, requirement_id, trainer_id, "trainer_reply",
        to=trainer_email,
        subject=message["subject"],
        body=message_body,
        smtp_config=smtp_config,
        message_id_header=message_id_header,
    )
    email_id = f"EML-{uuid.uuid4().hex[:10].upper()}"
    await db["email_logs"].insert_one({
        "email_id": email_id,
        "direction": "outbound",
        "recipient": trainer_email,
        "to_email": trainer_email,
        "subject": message["subject"],
        "gmail_message_id": message_id_header,
        "message_id_header": message_id_header,
        "body": message_body,
        "body_snippet": message_body[:300],
        "status": "sent" if success else "failed",
        "error_message": error if not success else "",
        "mail_type": "mail4",
        "source_email_id": email_doc.get("email_id"),
        "source_gmail_message_id": source_gmail_message_id,
        "requirement_id": requirement_id,
        "trainer_id": trainer_id,
        "trainer_name": trainer_name,
        "client_email": client_email,
        "client_name": client_name,
        "slot_text": reply_text,
        "interview_date": interview_date,
        "date_time_text": interview_date,
        "interview_at": stored_interview_start,
        "interview_end_at": stored_interview_end,
        "interview_link": meeting_link,
        "meet_link": meeting_link,
        "calendar_event": calendar_event,
        "calendar_event_id": calendar_event.get("event_id") or "",
        "calendar_html_link": calendar_event.get("html_link") or "",
        "timezone": calendar_timezone,
        "generation_source": trainer_generation_source,
        "interview_scheduled": bool(success),
        "trainer_email_sent": bool(success),
        "client_email_sent": False,
        "sent_at": now if success else None,
        "created_at": now,
        "updated_at": now,
    })

    client_schedule_result = await _send_client_interview_schedule_email(
        db,
        client_email=client_email,
        client_name=client_name,
        trainer_name=trainer_name,
        technology=technology,
        requirement_id=requirement_id,
        trainer_id=trainer_id,
        meeting_link=meeting_link,
        interview_date=interview_date,
        smtp_config=smtp_config,
        interview_start=stored_interview_start,
        interview_end=stored_interview_end,
        calendar_event=calendar_event,
        source_email_id=email_doc.get("email_id") or "",
        source_gmail_message_id=source_gmail_message_id,
        source_trainer_email_id=email_id,
        slot_text=reply_text,
        timezone_name=calendar_timezone,
        now=now,
        extra_paragraph=_clean(email_doc.get("bundled_client_note")),
        attachments=email_doc.get("bundled_client_attachments") or None,
    )
    client_schedule_success = bool(client_schedule_result.get("success"))
    overall_success = bool(success and client_schedule_success)
    await db["email_logs"].update_one(
        {"email_id": email_id},
        {"$set": {
            "client_email_sent": client_schedule_success,
            "client_interview_email_id": client_schedule_result.get("email_id") or "",
            "interview_scheduled": overall_success,
            "updated_at": now,
        }},
    )

    # The replacement is now delivered to both parties.  Only at this point
    # may the old calendar invite be cancelled, preventing a gap with no
    # usable meeting link if Calendar or SMTP fails.
    superseded_event_result: Dict[str, Any] = {}
    if is_reschedule_selection and overall_success and existing:
        previous_event_id = _clean(existing.get("calendar_event_id") or trainer.get("calendar_event_id"))
        replacement_event_id = _clean(calendar_event.get("event_id"))
        if previous_event_id and previous_event_id != replacement_event_id:
            superseded_event_result = await cancel_google_calendar_event(previous_event_id)
            superseded_fields: Dict[str, Any] = {
                "superseded_by_email_id": email_id,
                "superseded_by_calendar_event_id": replacement_event_id,
                "superseded_at": now,
                "interview_scheduled": False,
                "updated_at": now,
            }
            if superseded_event_result.get("success"):
                superseded_fields.update({
                    "status": "cancelled",
                    "calendar_cancelled_at": now,
                })
            else:
                superseded_fields["calendar_cancel_error"] = _clean(
                    superseded_event_result.get("error") or "Calendar cancellation failed"
                )
            await db["email_logs"].update_one(
                {"email_id": existing.get("email_id")},
                {"$set": superseded_fields},
            )

    current_pipeline_status = _clean(trainer.get("pipeline_status")).lower()
    protected_pipeline_statuses = {"selected", "client_po_received", "toc_requested", "toc_received_pending", "training_confirmed"}
    update_fields = {
        "top_trainers.$.pipeline_status": (
            current_pipeline_status
            if current_pipeline_status in protected_pipeline_statuses
            else ("interview_scheduled" if overall_success else "slot_booked")
        ),
        "top_trainers.$.slot_status": (
            "confirmed_by_client"
            if overall_success
            else ("client_interview_send_failed" if success else "trainer_interview_send_failed")
        ),
        "top_trainers.$.slot_reply_at": now,
        "top_trainers.$.slot_confirmed_at": now if overall_success else None,
        "top_trainers.$.slot_reply_text": reply_text,
        "top_trainers.$.client_slots_sent": True,
        "top_trainers.$.mail4_email_id": email_id if success else "",
        "top_trainers.$.client_mail4_email_id": client_schedule_result.get("email_id") if client_schedule_success else "",
        "top_trainers.$.mail4_sent_at": now if success else None,
        "top_trainers.$.client_mail4_sent_at": now if client_schedule_success else None,
        "top_trainers.$.interview_scheduled_at": now if overall_success else None,
        "top_trainers.$.interview_date": interview_date,
        "top_trainers.$.interview_link": meeting_link if (success or client_schedule_success) else "",
        "top_trainers.$.meet_link": meeting_link if (success or client_schedule_success) else "",
        "top_trainers.$.calendar_event": calendar_event if (success or client_schedule_success) else {},
        "top_trainers.$.calendar_event_id": calendar_event.get("event_id") if (success or client_schedule_success) else "",
        "top_trainers.$.google_meet_error": "" if (success or client_schedule_success) else (calendar_event.get("error") or ""),
        "top_trainers.$.client_email_sent": client_schedule_success,
        "top_trainers.$.trainer_email_sent": bool(success),
        "top_trainers.$.reschedule_requested": False if overall_success else trainer.get("reschedule_requested", False),
        "top_trainers.$.reschedule_completed_at": now if overall_success and trainer.get("reschedule_requested") else trainer.get("reschedule_completed_at"),
        "top_trainers.$.superseded_calendar_event_id": (
            _clean(existing.get("calendar_event_id")) if is_reschedule_selection and existing else ""
        ),
        "top_trainers.$.superseded_calendar_cancelled": bool(superseded_event_result.get("success")) if superseded_event_result else False,
        "top_trainers.$.superseded_calendar_cancel_error": _clean(superseded_event_result.get("error")) if superseded_event_result else "",
        "top_trainers.$.last_mail_type": "mail4" if overall_success else "mail3",
        "top_trainers.$.last_mail_type_attempted": "mail4",
        "top_trainers.$.last_mail_attempted_at": now,
        "top_trainers.$.last_mailed_at": now if overall_success else None,
        "top_trainers.$.last_mail_error": (
            ""
            if overall_success
            else (client_schedule_result.get("error") or error or "Interview schedule email failed")
        ),
        "top_trainers.$.updated_at": now,
        "updated_at": now,
    }
    if client_slots_email_id:
        update_fields["top_trainers.$.client_slots_email_id"] = client_slots_email_id
    if client_slots_sent_at:
        update_fields["top_trainers.$.client_slots_sent_at"] = client_slots_sent_at
    if not overall_success:
        update_fields["top_trainers.$.last_mail_error"] = client_schedule_result.get("error") or error or "Interview schedule email failed"

    await db["shortlists"].update_one(
        {"requirement_id": requirement_id, "top_trainers.trainer_id": trainer_id},
        {"$set": update_fields},
    )

    reschedule_phone_notifications: List[Dict[str, Any]] = []
    if is_reschedule_selection and overall_success:
        phone_targets = [
            ("trainer", trainer.get("phone") or trainer.get("trainer_phone"), trainer.get("name") or trainer.get("trainer_name") or "Trainer"),
            ("client", requirement.get("client_phone") or requirement.get("client_mobile") or requirement.get("phone"), requirement.get("client_name") or requirement.get("client_company") or "Client"),
        ]
        seen_numbers: set[str] = set()
        notification_url = str(getattr(settings, "NOTIFICATION_SERVICE_URL", "http://notification-service:8003")).rstrip("/")
        async with httpx.AsyncClient(timeout=12) as client:
            for recipient_type, phone, recipient_name in phone_targets:
                number = _clean(phone)
                if not number or number in seen_numbers:
                    continue
                seen_numbers.add(number)
                try:
                    response = await client.post(
                        f"{notification_url}/api/v1/notifications/whatsapp/send",
                        json={
                            "to_number": number,
                            "recipient_type": recipient_type,
                            "event_type": "interview_rescheduled",
                            "body": f"Hi {recipient_name}, the interview for {technology} has been rescheduled to {interview_date}. New meeting link: {meeting_link}",
                            "context": {"requirement_id": requirement_id, "trainer_id": trainer_id, "email_id": email_id},
                        },
                    )
                    response.raise_for_status()
                    reschedule_phone_notifications.append({"recipient_type": recipient_type, **(response.json() or {})})
                except Exception as exc:
                    logger.warning("Reschedule phone notification failed for %s: %s", recipient_type, exc)
                    reschedule_phone_notifications.append({"recipient_type": recipient_type, "success": False, "error": str(exc)})
        await db["shortlists"].update_one(
            {"requirement_id": requirement_id, "top_trainers.trainer_id": trainer_id},
            {"$set": {
                "top_trainers.$.reschedule_phone_notifications": reschedule_phone_notifications,
                "top_trainers.$.reschedule_phone_notified_at": now,
            }},
        )

    return {
        "attempted": True,
        "success": overall_success,
        "error": "" if overall_success else (client_schedule_result.get("error") or error or "Interview schedule email failed"),
        "email_id": email_id,
        "client_email_id": client_schedule_result.get("email_id") or "",
        "to": trainer_email,
        "client_to": client_email,
        "subject": message["subject"],
        "intent": intent,
        "slot_text": reply_text,
        "interview_link": meeting_link if overall_success else "",
        "calendar_event": calendar_event,
        "phone_notifications": reschedule_phone_notifications,
        "sent_at": now if overall_success else None,
        "lab_cost_included": bool(client_schedule_result.get("attachments_included")),
    }


async def _relay_selected_training_details(db, email_doc):
    """Share explicit delivery updates on an existing client's thread."""
    requirement_id = _clean(email_doc.get("requirement_id"))
    message_id = _current_inbound_message_id(email_doc) or _clean(email_doc.get("email_id"))
    if not requirement_id or not message_id:
        return
    text = _strip_quoted_email_history(email_doc.get("classification_body") or email_doc.get("body") or "")
    # Read just the latest delivery fields. Commercials and quoted email
    # history belong to the client thread.
    field_labels = {
        "location": ("Venue", r"(?:training\s+)?(?:venue|location|address)"),
        "training_dates": ("Training dates", r"(?:training\s+dates?|start\s+date|dates?)"),
        "duration_text": ("Duration", r"(?:training\s+)?duration"),
    }
    details = {}
    for key, (_, label) in field_labels.items():
        match = re.search(rf"(?im)^\s*(?:confirmed\s+)?{label}\s*[:\-]\s*([^\r\n]+)", text)
        if match:
            value = match[1].strip()
            if len(value) <= 150 and not re.search(r"(?i)[?@;₹$]|\b(?:budget|rate|commercials?|INR|USD|TBD|pending|tentative|later|to be confirmed)\b", value):
                details[key] = value
    if not details:
        return
    requirement = await db["requirements"].find_one({"requirement_id": requirement_id}) or {}
    selected = requirement.get("selected_trainer_id")
    sender = _email_address(email_doc.get("from_email"))
    if not selected or not sender or sender != _email_address(requirement.get("client_email")):
        return
    shortlist = await db["shortlists"].find_one({"requirement_id": requirement_id}) or {}
    trainer = _find_shortlist_trainer(shortlist, selected) or {}
    address = _email_address(trainer.get("email") or trainer.get("trainer_email"))
    if not address:
        return
    from app.routes.send import SendEmailRequest, send_single_email
    summary = "\n".join(f"{field_labels[key][0]}: {value}" for key, value in details.items())
    result = await send_single_email(SendEmailRequest(
        to=address, subject="Updated training details", body=f"Hi,\n\nThe client shared these training details.\n\n{summary}\n\nRegards,\nClahan Technologies",
        requirement_id=requirement_id, trainer_id=selected, mail_type="trainer_schedule_update",
        idempotency_key=f"trainer-schedule:{requirement_id}:{selected}:{message_id}",
    ), db)
    if result.get("success"):
        await db["requirements"].update_one({"requirement_id": requirement_id, "selected_trainer_id": selected}, {"$set": details})


async def _auto_request_client_po(
    db: AsyncIOMotorDatabase,
    *,
    requirement_id: str,
    trainer_id: str,
) -> Dict[str, Any]:
    if not requirement_id:
        return {"attempted": False, "reason": "missing_requirement_id"}

    requirement = await db["requirements"].find_one({"requirement_id": requirement_id}, {"_id": 0})
    if not requirement:
        return {"attempted": True, "success": False, "reason": "requirement_not_found"}
    if _is_offline_requirement(requirement) and requirement.get("offline_coordination_status") != "complete":
        return {
            "attempted": False,
            "skipped": True,
            "reason": "offline_coordination_pending",
            "message": "Client PO request is held until trainer PO approval, offline bookings, and requested group coordination are complete.",
        }
    if requirement.get("client_po_requested"):
        return {"attempted": True, "skipped": True, "reason": "po_already_requested"}

    prior_po = await db["email_logs"].find_one(
        {
            "direction": "outbound",
            "requirement_id": requirement_id,
            "mail_type": "client_po_request",
            "status": "sent",
        },
        {"_id": 0, "email_id": 1},
    )
    if prior_po:
        now = _now()
        await db["requirements"].update_one(
            {"requirement_id": requirement_id},
            {"$set": {"client_po_requested": True, "client_po_requested_at": now, "updated_at": now}},
        )
        return {"attempted": True, "skipped": True, "reason": "po_request_already_sent", "email_id": prior_po.get("email_id")}

    client_email = (
        requirement.get("client_email")
        or requirement.get("from_email")
        or requirement.get("requester_email")
        or ""
    )
    if not client_email:
        return {"attempted": True, "success": False, "reason": "missing_client_email"}

    trainer_name = ""
    shortlist = await db["shortlists"].find_one({"requirement_id": requirement_id}, {"_id": 0, "top_trainers": 1})
    for trainer in (shortlist or {}).get("top_trainers", []):
        if str(trainer.get("trainer_id") or "") == str(trainer_id or ""):
            trainer_name = trainer.get("name") or trainer.get("trainer_name") or ""
            break

    try:
        async with httpx.AsyncClient(timeout=30) as client:
            response = await _post_with_local_fallback(
                client,
                f"{CORE_API_URL}/api/v1/requirements/{requirement_id}/request-client-po",
                json={
                    "client_email": client_email,
                    "client_name": requirement.get("client_name") or requirement.get("client_company") or "",
                    "trainer_id": trainer_id,
                    "trainer_name": trainer_name,
                    "training_dates": requirement.get("training_dates") or requirement.get("timeline_start") or "",
                },
            )
        return {
            "attempted": True,
            "success": response.status_code < 400,
            "status_code": response.status_code,
            "body": response.text[:500],
        }
    except Exception as exc:
        logger.exception("Failed to auto-request client PO for %s/%s", requirement_id, trainer_id)
        return {"attempted": True, "success": False, "error": str(exc)}


def _offline_logistics_gaps(requirement: Dict[str, Any]) -> List[tuple[str, tuple[str, ...]]]:
    """Return only offline logistics the client has not already supplied."""
    groups = (
        ("travel", ("travel_policy", "travel_arrangement", "travel_reimbursement")),
        ("accommodation", ("accommodation_policy", "stay_details")),
        ("food", ("food_policy", "meal_arrangement", "food_reimbursement")),
        ("venue", ("location", "preferred_location")),
    )
    return [
        (label, keys) for label, keys in groups
        if not any(_clean(requirement.get(key)).lower() not in {"", "tbd", "pending", "unknown", "to be confirmed"} for key in keys)
    ]


def _is_offline_requirement(requirement: Dict[str, Any]) -> bool:
    delivery_mode = " ".join(
        _clean(requirement.get(key)).lower()
        for key in ("delivery_mode", "training_mode", "mode")
    )
    return any(term in delivery_mode for term in (
        "offline", "onsite", "on-site", "classroom", "in person", "in-person",
    ))


def _initial_offline_logistics_fields(extracted: Dict[str, Any], *, first_client_mail: bool) -> List[str]:
    """Identify logistics to request in the first client reply only."""
    if not first_client_mail or not _is_offline_requirement(extracted):
        return []
    logistics_fields = {"travel", "accommodation", "food"}
    return [label for label, _ in _offline_logistics_gaps(extracted) if label in logistics_fields]


def _append_initial_offline_logistics_request(body: str, fields: List[str]) -> str:
    """Add a natural-language offline-logistics request before the signature."""
    if not fields:
        return body
    labels = {
        "travel": "Travel terms: [details]",
        "accommodation": "Accommodation: [details]",
        "food": "Food: [details]",
    }
    request_lines = "\n".join(labels[field] for field in fields)
    addition = (
        "As this is an offline training request, please also confirm the following in this reply:\n\n"
        f"{request_lines}"
    )
    paragraphs = str(body or "").strip().split("\n\n")
    if len(paragraphs) > 1 and re.search(r"\b(?:regards|thanks|sincerely|cheers)\b", paragraphs[-1], re.IGNORECASE):
        return "\n\n".join([*paragraphs[:-1], addition, paragraphs[-1]])
    return "\n\n".join([*paragraphs, addition])


async def _record_initial_offline_logistics_request(
    db: AsyncIOMotorDatabase,
    *,
    requirement_id: str,
    fields: List[str],
    client_email: str,
    subject: str,
    outbound_email_id: str = "",
) -> Dict[str, Any]:
    """Remember a delivered first-mail request so selection never asks again."""
    if not requirement_id or not fields:
        return {"recorded": False, "reason": "no_initial_logistics_request"}
    query_id = f"client-initial-offline-logistics:{requirement_id}"
    now = _now()
    await db["trainer_logistics_queries"].update_one(
        {"_id": query_id},
        {"$set": {
            "query_id": query_id,
            "query_type": "initial_offline_logistics",
            "requirement_id": requirement_id,
            "client_email": client_email,
            "clarification_subject": subject,
            "clarification_message_id": outbound_email_id,
            "required_fields": fields,
            "status": "client_asked",
            "updated_at": now,
        }, "$setOnInsert": {"created_at": now}},
        upsert=True,
    )
    return {"recorded": True, "query_id": query_id, "requested_fields": fields}


async def _auto_request_offline_logistics(
    db: AsyncIOMotorDatabase, *, requirement_id: str, trainer_id: str, trainer_name: str, trainer_email: str,
) -> Dict[str, Any]:
    """Legacy safety guard: offline logistics belong in the first client reply."""
    del db, requirement_id, trainer_id, trainer_name, trainer_email
    return {"attempted": False, "reason": "offline_logistics_requested_in_first_client_reply"}


@router.post("/offline-coordination/{requirement_id}/complete")
async def complete_offline_coordination(
    requirement_id: str,
    payload: OfflineCoordinationCompleteRequest,
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    requirement = await db["requirements"].find_one({"requirement_id": requirement_id}, {"_id": 0})
    if not requirement or not _is_offline_requirement(requirement):
        raise HTTPException(404, "Offline requirement not found")
    task_id = requirement.get("offline_coordination_task_id") or f"offline-coordination:{requirement_id}:{requirement.get('selected_trainer_id') or ''}"
    task = await db["offline_coordination_tasks"].find_one({"_id": task_id}, {"_id": 0})
    if not task:
        raise HTTPException(409, "Offline coordination task is missing")
    if requirement.get("trainer_po_approval_status") != "sent":
        raise HTTPException(409, "Approve and send the trainer PO before completing offline coordination")
    clahan_items = [key for key, owner in (task.get("logistics_owners") or {}).items() if owner == "clahan"]
    if clahan_items and task.get("booking_request_status") != "sent":
        raise HTTPException(409, "Send the travel agent booking request before completing offline coordination")
    if not payload.booking_complete:
        raise HTTPException(400, "Confirm that Clahan-arranged bookings are complete")
    if any(float(value) < 0 for value in payload.actual_expenses.values()):
        raise HTTPException(400, "Booking costs cannot be negative")
    whatsapp_invite_link = payload.whatsapp_invite_link.strip() or str(task.get("whatsapp_group_invite_link") or "").strip()
    if task.get("whatsapp_group_requested") and not whatsapp_invite_link:
        raise HTTPException(400, "Add the WhatsApp group invite link requested by the client")
    if task.get("whatsapp_group_requested"):
        if not whatsapp_invite_link.startswith("https://chat.whatsapp.com/"):
            raise HTTPException(400, "Use the WhatsApp invite link from Meta or the group administrator")
        invite_body = (
            "The WhatsApp group for coordinating the offline training is ready. "
            f"Join using this invite link: {whatsapp_invite_link}"
        )
        recipients = list(dict.fromkeys(filter(None, [task.get("client_email"), task.get("trainer_email")])))
        if len(recipients) != 2:
            raise HTTPException(409, "Client and trainer email addresses are required to share the group invite")
        for recipient in recipients:
            success, error = await _send_verified_workflow_email(
                db, requirement_id, task.get("trainer_id"), "offline_whatsapp_group_invite",
                to=recipient, subject=f"Offline training coordination group - {requirement_id}",
                body=invite_body, message_id_header=generate_message_id(),
            )
            if not success:
                raise HTTPException(502, f"Could not send WhatsApp group invite to {recipient}: {error}")
    now = _now()
    await db["offline_coordination_tasks"].update_one({"_id": task_id}, {"$set": {
        "status": "complete", "booking_complete": True,
        "actual_expenses": payload.actual_expenses,
        "whatsapp_group_invite_link": whatsapp_invite_link,
        "whatsapp_group_status": "invite_link_ready" if whatsapp_invite_link else "not_requested",
        "completed_at": now, "updated_at": now,
    }})
    await db["requirements"].update_one({"requirement_id": requirement_id}, {"$set": {
        "offline_coordination_status": "complete",
        "offline_logistics.actual_expenses": payload.actual_expenses,
        "offline_logistics.whatsapp_group_invite_link": whatsapp_invite_link,
        "offline_logistics.completed_at": now,
        "updated_at": now,
    }})
    result = await _auto_request_client_po(
        db, requirement_id=requirement_id, trainer_id=str(requirement.get("selected_trainer_id") or ""),
    )
    if not result.get("success") and not result.get("skipped"):
        raise HTTPException(502, f"Offline coordination is complete, but the client PO request failed: {result.get('reason') or result.get('error') or result.get('body')}")
    return {"success": True, "status": "client_po_requested", "po_request": result}


async def _handle_client_selection_reply(
    db: AsyncIOMotorDatabase,
    email_doc: Dict[str, Any],
) -> Dict[str, Any]:
    """Detect explicit client 'selection' replies and mark the shortlist entry selected.

    Looks for phrases like 'we have selected', 'we selected', 'you have been selected',
    and updates the matching `top_trainers` element to `selected: True` and `pipeline_status: selected`.
    """
    subject = str(email_doc.get("subject") or "")
    body = _strip_quoted_email_history(
        email_doc.get("classification_body")
        or email_doc.get("clean_body")
        or email_doc.get("raw_body")
        or email_doc.get("body")
        or ""
    )
    # A carried-over subject is not a new client decision.
    text = (body or subject).lower()
    if re.search(r"\b(?:not|never)\s+(?:been\s+)?selected\b|\b(?:if|whether)\s+(?:he|she|the trainer)\s+is\s+selected\b", text):
        return {"attempted": False}
    # Accept the normal confirmation wording and the common accidental
    # ``selectedslove`` suffix (for example, "he is selectedslove").  A
    # strict word boundary after "selected" made that otherwise unambiguous
    # client decision fall through into the ordinary reply flow.
    patterns = [
        r"\bwe have selected\b",
        r"\bwe selected\b",
        r"\bhe is selected(?:\b|s(?:\b|love\b))",
        r"\bshe is selected(?:\b|s(?:\b|love\b))",
        r"\btrainer is selected\b",
        r"\bselected the trainer\b",
        r"\byou have been selected\b",
        r"\btrainer selected\b",
        r"\b(?:he|she|(?:the\s+)?trainer)\s+has\s+been\s+selected\b",
        r"^\s*(?:selected|approved)[.!\s]*(?:please\s+)?(?:proceed[.!\s]*)?$",
        r"\bfinali[sz]ed\s+(?:this|the)?\s*trainer\b",
        r"\bgo\s+ahead\s+with\s+(?:this|the)?\s*trainer\b",
    ]
    if not any(re.search(p, text, flags=re.IGNORECASE) for p in patterns):
        return {"attempted": False}

    requirement_id = email_doc.get("requirement_id") or ""
    trainer_id = email_doc.get("trainer_id") or ""
    # Older interview-reminder logs record a trainer name but not its ID.
    # Continue only where that name resolves to exactly one shortlist entry.
    if requirement_id and not trainer_id:
        reminder_trainer_name = str(email_doc.get("trainer_name") or "").strip().casefold()
        shortlist = await db["shortlists"].find_one(
            {"requirement_id": requirement_id},
            {"_id": 0, "top_trainers": 1},
        ) or {}
        candidates = [
            item for item in (shortlist.get("top_trainers") or [])
            if isinstance(item, dict)
            and str(item.get("trainer_id") or "").strip()
            and str(item.get("name") or item.get("trainer_name") or "").strip().casefold() == reminder_trainer_name
        ]
        if len(candidates) == 1:
            trainer_id = str(candidates[0]["trainer_id"])
    if not requirement_id or not trainer_id:
        return {"attempted": True, "success": False, "reason": "missing_requirement_or_trainer_link"}

    requirements_collection = db["requirements"]
    requirement_reader = getattr(requirements_collection, "find_one", None)
    requirement = await requirement_reader(
        {"requirement_id": requirement_id}, {"_id": 0},
    ) if requirement_reader else {}
    requirement = requirement or {}
    # Lightweight workflow fixtures can omit persistence collections. Production
    # Mongo databases always expose the reservation collection through db[name].
    reservation_store_available = not isinstance(db, dict) or "trainer_date_reservations" in db
    if reservation_store_available and requirement_reader:
        acquired, reservation_status, reserved_dates = await sync_trainer_date_reservations(
            db, requirement_id, trainer_id, requirement,
        )
        if not acquired:
            return {
                "attempted": True,
                "success": False,
                "reason": "trainer_date_conflict",
                "error": reservation_status,
            }
    else:
        reservation_status, reserved_dates = "dates_unconfirmed", []

    now = _now()
    update = {
        "top_trainers.$.pipeline_status": "selected",
        "top_trainers.$.selected": True,
        "top_trainers.$.selected_at": now,
        "top_trainers.$.slot_status": "selected_by_client",
        "top_trainers.$.last_mail_type": "mail5_ok",
        "top_trainers.$.last_mail_type_attempted": "mail5_ok",
        "top_trainers.$.last_mail_attempted_at": now,
        "top_trainers.$.updated_at": now,
        "updated_at": now,
    }
    await db["shortlists"].update_one({"requirement_id": requirement_id, "top_trainers.trainer_id": trainer_id}, {"$set": update})

    shortlist_doc = await db["shortlists"].find_one(
        {"requirement_id": requirement_id, "top_trainers.trainer_id": trainer_id},
        {"_id": 0, "top_trainers.$": 1, "requirement_id": 1},
    ) or {}
    trainer_doc = (shortlist_doc.get("top_trainers") or [{}])[0] or {}
    # Keep the requirement record authoritative for the client pipeline, PO,
    # invoice, and dashboard views. Previously only the shortlist array was
    # updated, so a selected trainer appeared unrecognized elsewhere.
    await db["requirements"].update_one(
        {"requirement_id": requirement_id},
        {"$set": {
            "selected_trainer_id": trainer_id,
            "selected_trainer_name": trainer_doc.get("name") or trainer_doc.get("trainer_name") or email_doc.get("trainer_name") or "Trainer",
            "selection_status": "selected",
            "status": "active",
            "availability_reservation_status": reservation_status,
            "availability_reserved_dates": reserved_dates,
            "updated_at": now,
        }},
    )
    trainer_email = trainer_doc.get("email") or trainer_doc.get("trainer_email") or email_doc.get("trainer_email") or ""
    trainer_name = trainer_doc.get("name") or trainer_doc.get("trainer_name") or email_doc.get("trainer_name") or "Trainer"
    technology = (
        email_doc.get("technology")
        or email_doc.get("technology_needed")
        or email_doc.get("domain")
        or "training"
    )
    requirement = await requirement_reader({"requirement_id": requirement_id}, {"_id": 0}) if requirement_reader else requirement
    requirement = requirement or {}
    offline = _is_offline_requirement(requirement)
    if offline:
        # Who arranges travel, stay and food, and any WhatsApp group request, from every
        # client email so far (the first request included), not only this selection email.
        logistics = await _offline_logistics_so_far(db, requirement_id, requirement, email_doc)
        logistics_update = {f"offline_logistics.owners.{key}": value for key, value in logistics["owners"].items()}
        logistics_update.update({f"offline_logistics.answers.{key}": value for key, value in logistics["answers"].items()})
        logistics_update["offline_logistics.whatsapp_group_requested"] = logistics["whatsapp_group_requested"]
        await db["requirements"].update_one({"requirement_id": requirement_id}, {"$set": logistics_update})
        coord_id = f"offline-coordination:{requirement_id}:{trainer_id}"
        await db["offline_coordination_tasks"].update_one(
            {"_id": coord_id},
            {"$set": {
                "task_id": coord_id,
                "requirement_id": requirement_id,
                "trainer_id": trainer_id,
                "trainer_name": trainer_name,
                "trainer_email": trainer_email,
                "client_email": requirement.get("client_email") or email_doc.get("from_email") or "",
                "logistics_owners": logistics["owners"],
                "whatsapp_group_requested": logistics["whatsapp_group_requested"],
                "updated_at": now,
            }, "$setOnInsert": {
                # A replayed selection email must not reset a task that has already moved on.
                "status": "pending_trainer_po_approval",
                "whatsapp_group_status": "staff_action_required",
                "booking_requests": [],
                "created_at": now,
            }},
            upsert=True,
        )
        from shared.commercial_policy import commercial_breakdown
        commercials = commercial_breakdown(requirement)
        client_training_amount = commercials["training_client_amount"]
        if client_training_amount and not commercials["needs_lab_price"] and not commercials["invalid"]:
            trainer_po_finance_id = f"trainer-po:{requirement_id}:{trainer_id}"
            await db["finance_approvals"].update_one(
                {"finance_id": trainer_po_finance_id},
                {"$setOnInsert": {
                    "finance_id": trainer_po_finance_id,
                    "request_type": "trainer_po",
                    "status": "pending_human_approval",
                    "requirement_id": requirement_id,
                    "trainer_id": trainer_id,
                    "trainer_name": trainer_name,
                    "trainer_email": trainer_email,
                    "client_name": requirement.get("client_name") or requirement.get("client_company") or "",
                    "client_email": requirement.get("client_email") or "",
                    "training_domain": technology,
                    "training_dates": requirement.get("training_dates") or requirement.get("timeline_start") or "",
                    "po_number": f"TPO-{requirement_id}-{trainer_id}",
                    # Lab revenue is never part of the trainer's PO.  The
                    # 70/30 commercial allocation applies to training only.
                    "total_amount": commercials["trainer_amount"],
                    "commercial_breakdown": commercials,
                    "created_at": now,
                    "updated_at": now,
                }},
                upsert=True,
            )
            trainer_po_approval = await db["finance_approvals"].find_one(
                {"finance_id": trainer_po_finance_id}, {"_id": 0, "status": 1},
            ) or {}
            if trainer_po_approval.get("status") in {"pending_human_approval", "trainer_po_send_failed"}:
                try:
                    async with httpx.AsyncClient(timeout=90) as client:
                        po_response = await client.post(
                            f"{TRAINER_SERVICE_URL}/api/v1/finance/approvals/{trainer_po_finance_id}/approve-trainer-po"
                        )
                    po_response.raise_for_status()
                except Exception as exc:
                    logger.exception("Automatic trainer PO processing failed for %s", trainer_po_finance_id)
                    await db["finance_approvals"].update_one(
                        {"finance_id": trainer_po_finance_id, "status": {"$ne": "trainer_po_sent"}},
                        {"$set": {
                            "status": "trainer_po_send_failed",
                            "automation_error": str(exc)[:500],
                            "updated_at": _now(),
                        }},
                    )
        elif commercials["needs_lab_price"] or commercials["invalid"]:
            await db["requirements"].update_one(
                {"requirement_id": requirement_id},
                {"$set": {
                    "commercial_breakdown": commercials,
                    "trainer_po_approval_status": "commercial_split_required",
                    "commercial_split_error": (
                        "Send the client lab workbook before calculating the trainer PO"
                        if commercials["needs_lab_price"] else
                        "Client combined budget is lower than the lab amount"
                    ),
                    "updated_at": now,
                }},
            )
        await db["requirements"].update_one(
            # Only when this task starts: a replay must not undo a trainer PO that was already sent.
            {
                "requirement_id": requirement_id,
                "offline_coordination_task_id": {"$ne": coord_id},
                "trainer_po_approval_status": {"$ne": "sent"},
            },
            {"$set": {
                "offline_coordination_status": "pending_trainer_po_approval",
                "offline_coordination_task_id": coord_id,
                "trainer_po_approval_status": "pending_automation",
                "updated_at": now,
            }},
        )
    mail5_result: Dict[str, Any]
    # Inbox polling can replay a message after a restart.  Reuse a completed
    # Mail 5 instead of congratulating the trainer again or re-running the PO
    # handoff for the same requirement/trainer pair.
    existing_mail5 = await db["email_logs"].find_one(
        {
            "direction": "outbound",
            "status": "sent",
            "mail_type": "mail5_ok",
            "requirement_id": requirement_id,
            "trainer_id": trainer_id,
        },
        {"_id": 0, "email_id": 1, "to_email": 1, "recipient": 1, "sent_at": 1},
        sort=[("created_at", -1)],
    )
    if existing_mail5:
        mail5_result = {
            "success": True,
            "already_sent": True,
            "email_id": existing_mail5.get("email_id") or "",
            "to": existing_mail5.get("to_email") or existing_mail5.get("recipient") or trainer_email,
            "sent_at": existing_mail5.get("sent_at"),
        }
    elif trainer_email:
        message = await compose_mail5_selection(GenericSimpleRequest(name=trainer_name, technology=technology))
        settings_doc = await _load_admin_settings(db)
        smtp_config = settings_doc.get("emailCfg") or None
        message_id_header = generate_message_id()
        success, error = await _send_verified_workflow_email(db, requirement_id, trainer_id, "trainer_reply",
            to=trainer_email,
            subject=message["subject"],
            body=message["body"],
            smtp_config=smtp_config,
            message_id_header=message_id_header,
        )
        mail5_email_id = f"EML-{uuid.uuid4().hex[:10].upper()}"
        await db["email_logs"].insert_one({
            "email_id": mail5_email_id,
            "direction": "outbound",
            "recipient": trainer_email,
            "to_email": trainer_email,
            "subject": message["subject"],
            "gmail_message_id": message_id_header,
            "message_id_header": message_id_header,
            "body": message["body"],
            "body_snippet": message["body"][:300],
            "status": "sent" if success else "failed",
            "error_message": error if not success else "",
            "mail_type": "mail5_ok",
            "source_email_id": email_doc.get("email_id") or "",
            "requirement_id": requirement_id,
            "trainer_id": trainer_id,
            "trainer_name": trainer_name,
            "sent_at": now if success else None,
            "created_at": now,
            "updated_at": now,
        })
        mail5_result = {
            "success": bool(success),
            "email_id": mail5_email_id,
            "to": trainer_email,
            "error": error if not success else "",
        }
    else:
        mail5_result = {
            "success": False,
            "skipped": True,
            "reason": "trainer_email_missing",
            "message": "Trainer selection mail was not sent because trainer email is missing.",
        }

    # Do not request a client PO until the selected trainer has actually
    # received the selection email.  Otherwise a mail failure leaves the
    # client progressing a workflow the trainer was never informed about.
    if mail5_result.get("success"):
        po_request_result = await _auto_request_client_po(
            db,
            requirement_id=requirement_id,
            trainer_id=trainer_id,
        )
    else:
        po_request_result = {
            "attempted": False,
            "skipped": True,
            "reason": "trainer_selection_email_not_sent",
            "error": "Client PO request is waiting for successful trainer selection email delivery.",
        }

    if mail5_result.get("success"):
        logistics_result = await _auto_request_offline_logistics(
            db,
            requirement_id=requirement_id,
            trainer_id=trainer_id,
            trainer_name=trainer_name,
            trainer_email=trainer_email,
        )
    else:
        logistics_result = {
            "attempted": False,
            "reason": "trainer_selection_email_not_sent",
        }

    try:
        email_id = f"EML-{uuid.uuid4().hex[:10].upper()}"
        await db["email_logs"].insert_one({
            "email_id": email_id,
            "direction": "inbound",
            "from": email_doc.get("from") or email_doc.get("from_email") or "",
            "from_email": email_doc.get("from_email") or "",
            "to_email": email_doc.get("to_email") or "",
            "subject": subject,
            "body_snippet": body[:300],
            "status": "received",
            "mail_type": "client_selection",
            "requirement_id": requirement_id,
            "trainer_id": trainer_id,
            "automation_result": {
                "mail5_result": mail5_result,
                "po_request_result": po_request_result,
                "logistics_result": logistics_result,
            },
            "created_at": now,
            "updated_at": now,
        })
    except Exception:
        pass

    po_request_succeeded = bool(po_request_result.get("success") or po_request_result.get("skipped"))
    workflow_success = bool(mail5_result.get("success")) and po_request_succeeded
    return {
        "attempted": True,
        "success": workflow_success,
        "reason": "client_selected" if workflow_success else "client_selection_workflow_incomplete",
        "selected_at": now,
        "mail5_result": mail5_result,
        "po_request_result": po_request_result,
        "logistics_result": logistics_result,
    }


async def _send_trainer_decision_mail(
    db: AsyncIOMotorDatabase,
    *,
    email_doc: Dict[str, Any],
    requirement_id: str,
    trainer_id: str,
    decision: str,
    now: datetime,
) -> Dict[str, Any]:
    shortlist_doc = await db["shortlists"].find_one(
        {"requirement_id": requirement_id, "top_trainers.trainer_id": trainer_id},
        {"_id": 0, "top_trainers.$": 1, "requirement_id": 1},
    ) or {}
    trainer_doc = (shortlist_doc.get("top_trainers") or [{}])[0] or {}
    trainer_email = trainer_doc.get("email") or trainer_doc.get("trainer_email") or email_doc.get("trainer_email") or ""
    trainer_name = trainer_doc.get("name") or trainer_doc.get("trainer_name") or email_doc.get("trainer_name") or "Trainer"
    technology = (
        email_doc.get("technology")
        or email_doc.get("technology_needed")
        or email_doc.get("domain")
        or "training"
    )
    if not trainer_email:
        return {
            "success": False,
            "skipped": True,
            "reason": "trainer_email_missing",
            "message": f"Trainer {decision} mail was not sent because trainer email is missing.",
        }

    payload = GenericSimpleRequest(name=trainer_name, technology=technology)
    if decision == "selected":
        message = await compose_mail5_selection(payload)
        mail_type = "mail5_ok"
    else:
        message = await compose_mail5_rejection(payload)
        mail_type = "mail5_no"
    message_body = message["body"]

    settings_doc = await _load_admin_settings(db)
    smtp_config = settings_doc.get("emailCfg") or None
    message_id_header = generate_message_id()
    success, error = await _send_verified_workflow_email(db, requirement_id, trainer_id, "trainer_reply",
        to=trainer_email,
        subject=message["subject"],
        body=message_body,
        smtp_config=smtp_config,
        message_id_header=message_id_header,
    )
    mail5_email_id = f"EML-{uuid.uuid4().hex[:10].upper()}"
    await db["email_logs"].insert_one({
        "email_id": mail5_email_id,
        "direction": "outbound",
        "recipient": trainer_email,
        "to_email": trainer_email,
        "subject": message["subject"],
        "gmail_message_id": message_id_header,
        "message_id_header": message_id_header,
        "body": message_body,
        "body_snippet": message_body[:300],
        "status": "sent" if success else "failed",
        "error_message": error if not success else "",
        "mail_type": mail_type,
        "source_email_id": email_doc.get("email_id") or "",
        "requirement_id": requirement_id,
        "trainer_id": trainer_id,
        "trainer_name": trainer_name,
        "sent_at": now if success else None,
        "created_at": now,
        "updated_at": now,
    })
    return {
        "success": bool(success),
        "email_id": mail5_email_id,
        "to": trainer_email,
        "mail_type": mail_type,
        "error": error if not success else "",
    }


async def _advance_to_next_trainer_after_client_rejection(
    db: AsyncIOMotorDatabase,
    *,
    requirement_id: str,
    rejected_trainer_id: str,
) -> Dict[str, Any]:
    """Move to the next ranked viable trainer without repeating Mail 1."""
    shortlist = await db["shortlists"].find_one({"requirement_id": requirement_id}, {"_id": 0, "top_trainers": 1}) or {}
    ranked_trainers = shortlist.get("top_trainers") or []
    rejected_index = next(
        (index for index, trainer in enumerate(ranked_trainers) if _clean(trainer.get("trainer_id")) == rejected_trainer_id),
        -1,
    )
    # Preserve shortlist ranking: first try the trainers after the rejected
    # candidate, then any remaining viable candidate if data was reordered.
    ordered = ranked_trainers[rejected_index + 1:] + ranked_trainers[:rejected_index] if rejected_index >= 0 else ranked_trainers
    excluded_stages = {"rejected", "declined", "stopped_selected", "selected", "training_confirmed"}
    candidates = [
        trainer for trainer in ordered
        if _clean(trainer.get("trainer_id")) != rejected_trainer_id
        and _clean(trainer.get("pipeline_status") or trainer.get("status")).lower() not in excluded_stages
        and _clean(trainer.get("email") or trainer.get("trainer_email"))
    ]
    if not candidates:
        return {"attempted": True, "success": False, "reason": "no_next_suitable_trainer"}

    next_trainer = candidates[0]
    next_trainer_id = _clean(next_trainer.get("trainer_id"))
    next_email = _email_address(next_trainer.get("email") or next_trainer.get("trainer_email"))
    existing_mail1 = await db["email_logs"].find_one(
        {
            "direction": "outbound",
            "status": "sent",
            "requirement_id": requirement_id,
            "mail_type": {"$in": ["mail1", "first"]},
            "$or": [
                {"trainer_id": next_trainer_id} if next_trainer_id else {"recipient": {"$regex": f"^{re.escape(next_email)}$", "$options": "i"}},
                {"recipient": {"$regex": f"^{re.escape(next_email)}$", "$options": "i"}},
            ],
        },
        {"_id": 0, "email_id": 1, "sent_at": 1},
        sort=[("created_at", -1)],
    )

    now = _now()
    set_fields = {
        "top_trainers.$.next_candidate_after_rejection": True,
        "top_trainers.$.activated_after_rejection_at": now,
        "top_trainers.$.updated_at": now,
        "pipeline_summary.status": "in_progress",
        "pipeline_summary.current_stage": "contacting_next_trainer",
        "updated_at": now,
    }
    await db["shortlists"].update_one(
        {"requirement_id": requirement_id, "top_trainers.trainer_id": next_trainer_id},
        {"$set": set_fields},
    )
    if existing_mail1:
        # The candidate is already active in the same requirement. Never
        # duplicate an outreach merely because another trainer was rejected.
        return {
            "attempted": True,
            "success": True,
            "already_contacted": True,
            "reason": "next_trainer_already_in_pipeline",
            "trainer_id": next_trainer_id,
            "trainer_name": next_trainer.get("name") or next_trainer.get("trainer_name") or "Trainer",
            "email_id": existing_mail1.get("email_id") or "",
        }

    try:
        async with httpx.AsyncClient(timeout=180) as client:
            response = await _post_with_local_fallback(
                client,
                f"{TRAINER_SERVICE_URL}/api/v1/shortlists/send-mail",
                json={
                    "requirement_id": requirement_id,
                    "mail_type": "mail1",
                    "trainer_ids": [next_trainer_id],
                },
            )
            response.raise_for_status()
            result = response.json() or {}
    except Exception as exc:
        await db["shortlists"].update_one(
            {"requirement_id": requirement_id, "top_trainers.trainer_id": next_trainer_id},
            {"$set": {
                "top_trainers.$.last_mail_error": str(exc),
                "top_trainers.$.updated_at": _now(),
                "updated_at": _now(),
            }},
        )
        return {"attempted": True, "success": False, "reason": "next_trainer_mail1_failed", "error": str(exc), "trainer_id": next_trainer_id}

    sent_count = int(result.get("sent") or 0) if isinstance(result, dict) else 0
    return {
        "attempted": True,
        "success": sent_count > 0,
        "reason": "next_trainer_mail1_sent" if sent_count > 0 else "next_trainer_mail1_not_sent",
        "trainer_id": next_trainer_id,
        "trainer_name": next_trainer.get("name") or next_trainer.get("trainer_name") or "Trainer",
        "result": result,
    }


async def _handle_client_rejection_reply(
    db: AsyncIOMotorDatabase,
    email_doc: Dict[str, Any],
) -> Dict[str, Any]:
    subject = str(email_doc.get("subject") or "")
    body = _strip_quoted_email_history(
        email_doc.get("classification_body")
        or email_doc.get("clean_body")
        or email_doc.get("raw_body")
        or email_doc.get("body")
        or ""
    )
    text = (subject + "\n" + body).lower()
    patterns = [
        r"\bnot\s+selected\b",
        r"\bnot\s+shortlisted\b",
        r"\breject(?:ed)?\b",
        r"\bnot\s+suitable\b",
        r"\bnot\s+moving\s+ahead\b",
        r"\bwill\s+not\s+proceed\b",
        r"\bproceed(?:ing)?\s+with\s+another\s+(?:profile|trainer|option)\b",
        r"\bselected\s+another\s+(?:profile|trainer|option)\b",
        r"\bchoose\s+another\s+(?:profile|trainer|option)\b",
        r"\bgo\s+with\s+another\s+(?:profile|trainer|option)\b",
    ]
    if not any(re.search(p, text, flags=re.IGNORECASE) for p in patterns):
        return {"attempted": False}

    requirement_id = email_doc.get("requirement_id") or ""
    trainer_id = email_doc.get("trainer_id") or ""
    if not requirement_id or not trainer_id:
        return {"attempted": True, "success": False, "reason": "missing_requirement_or_trainer_link"}

    now = _now()
    mail5_result = await _send_trainer_decision_mail(
        db,
        email_doc=email_doc,
        requirement_id=requirement_id,
        trainer_id=trainer_id,
        decision="rejected",
        now=now,
    )
    await db["shortlists"].update_one(
        {"requirement_id": requirement_id, "top_trainers.trainer_id": trainer_id},
        {"$set": {
            "top_trainers.$.pipeline_status": "rejected",
            "top_trainers.$.selected": False,
            "top_trainers.$.rejected_at": now,
            "top_trainers.$.slot_status": "rejected_by_client",
            "top_trainers.$.last_mail_type": "mail5_no",
            "top_trainers.$.last_mail_type_attempted": "mail5_no",
            "top_trainers.$.last_mail_attempted_at": now,
            "top_trainers.$.updated_at": now,
            "updated_at": now,
        }},
    )
    next_trainer_result = await _advance_to_next_trainer_after_client_rejection(
        db,
        requirement_id=requirement_id,
        rejected_trainer_id=trainer_id,
    )
    return {
        "attempted": True,
        "success": bool(mail5_result.get("success")),
        "reason": "client_rejected",
        "rejected_at": now,
        "mail5_result": mail5_result,
        "next_trainer": next_trainer_result,
    }


async def _handle_client_budget_reply(
    db: AsyncIOMotorDatabase,
    email_doc: Dict[str, Any],
) -> Dict[str, Any]:
    source_mail_type = str(email_doc.get("source_outbound_mail_type") or "").strip()
    subject = str(email_doc.get("subject") or "")
    is_budget_thread = (
        source_mail_type == "trainer_commercials_to_client"
        or bool(re.search(r"Trainer Commercials for Approval", subject, flags=re.IGNORECASE))
    )
    if not is_budget_thread:
        return {"attempted": False, "reason": "not_client_budget_thread"}

    requirement_id = email_doc.get("requirement_id") or ""
    trainer_id = email_doc.get("trainer_id") or ""
    if not requirement_id or not trainer_id:
        return {"attempted": False, "reason": "missing_requirement_or_trainer_link"}

    reply_text = email_doc.get("classification_body") or email_doc.get("clean_body") or email_doc.get("raw_body") or email_doc.get("body") or ""
    client_budget_amounts = _client_budget_amounts(reply_text)
    if not client_budget_amounts:
        if _client_same_commercial_acceptance(reply_text):
            shortlist = await db["shortlists"].find_one({"requirement_id": requirement_id}, {"_id": 0}) or {}
            requirement = await db["requirements"].find_one({"requirement_id": requirement_id}, {"_id": 0}) or {}
            trainer = _find_shortlist_trainer(shortlist, trainer_id)
            if not trainer:
                trainer = await db["trainers"].find_one({"trainer_id": trainer_id}, {"_id": 0}) or {}
            if not trainer:
                trainer = {"trainer_id": trainer_id, "name": email_doc.get("trainer_name") or "Trainer"}
            current_stage = _clean(trainer.get("pipeline_status") or trainer.get("status")).lower()
            commercial_status = _clean(trainer.get("commercial_status")).lower()
            commercial_approval_stages = {
                "details_received",
                "waiting_reply2",
                "commercial_negotiation",
                "trainer_rate_discussion",
            }
            commercial_approval_statuses = {
                "sent_to_client",
                "pending_client_approval",
                "forwarded_to_client",
                "negotiating_with_trainer",
                "accepted_by_trainer",
            }
            if current_stage not in commercial_approval_stages and commercial_status not in commercial_approval_statuses:
                return {
                    "attempted": True,
                    "success": False,
                    "reason": "invalid_stage_for_client_commercial_approval",
                    "stage": current_stage,
                    "commercial_status": commercial_status,
                    "error": "Client commercial approval reply is not valid for the current trainer stage.",
                }
            toc_result = await _send_next_step_after_commercial_approval(
                db,
                requirement_id,
                trainer_id,
                trainer,
                requirement,
                shortlist,
                source_email_id=email_doc.get("email_id") or "",
                source_gmail_message_id=_current_inbound_message_id(email_doc),
            )
            now = _now()
            await db["shortlists"].update_one(
                {"requirement_id": requirement_id, "top_trainers.trainer_id": trainer_id},
                {"$set": {
                    "top_trainers.$.commercial_status": "approved_by_client",
                    "top_trainers.$.client_commercial_approved_at": now,
                    "top_trainers.$.updated_at": now,
                    "updated_at": now,
                }},
            )
            return {
                **toc_result,
                "attempted": True,
                "reason": "client_approved_commercial_toc_requested" if toc_result.get("success") else "client_approved_commercial_toc_failed",
                "client_commercial_acceptance": True,
            }
        return {
            "attempted": True,
            "success": False,
            "reason": "missing_client_budget_or_same_commercial_acceptance",
            "error": "No commercial amount or same-commercial acceptance found.",
        }
    client_budget = max(client_budget_amounts)
    unit = _commercial_unit(reply_text)
    target_amount = _trainer_rate_from_client_budget(client_budget)
    if target_amount <= 0:
        return {"attempted": True, "success": False, "reason": "invalid_target_rate", "error": "Client budget is too low to calculate trainer rate"}

    source_email_id = email_doc.get("email_id")
    source_commercial_email_id = email_doc.get("source_outbound_email_id") or ""
    source_gmail_message_id = _current_inbound_message_id(email_doc)
    existing_filters: List[Dict[str, Any]] = []
    if source_email_id:
        existing_filters.append({"source_email_id": source_email_id})
    if source_commercial_email_id:
        existing_filters.append({"source_client_commercial_email_id": source_commercial_email_id})
    if source_gmail_message_id:
        existing_filters.append({"source_gmail_message_id": source_gmail_message_id})
    existing_filters.append({"client_budget": client_budget, "trainer_target_rate": target_amount})
    existing = await db["email_logs"].find_one(
        {
            "direction": "outbound",
            "status": "sent",
            "mail_type": "commercial_negotiation",
            "requirement_id": requirement_id,
            "trainer_id": trainer_id,
            "$or": existing_filters,
        },
        {"_id": 0, "email_id": 1, "sent_at": 1, "recipient": 1, "to_email": 1},
        sort=[("created_at", -1)],
    )
    if existing:
        now = existing.get("sent_at") or _now()
        await db["shortlists"].update_one(
            {"requirement_id": requirement_id, "top_trainers.trainer_id": trainer_id},
            {
                "$set": {
                    "top_trainers.$.pipeline_status": "waiting_reply2",
                    "top_trainers.$.last_mail_type": "commercial_negotiation",
                    "top_trainers.$.last_mail_type_attempted": "commercial_negotiation",
                    "top_trainers.$.last_mail_attempted_at": now,
                    "top_trainers.$.last_mailed_at": now,
                    "top_trainers.$.last_mail_error": "",
                    "top_trainers.$.commercial_status": "negotiating_with_trainer",
                    "top_trainers.$.client_budget_amount": client_budget,
                    "top_trainers.$.trainer_target_rate": target_amount,
                    "top_trainers.$.commercial_negotiation_sent_at": now,
                    "top_trainers.$.updated_at": now,
                    "updated_at": now,
                }
            },
        )
        return {
            "attempted": True,
            "success": True,
            "already_sent": True,
            "email_id": existing.get("email_id"),
            "to": existing.get("to_email") or existing.get("recipient"),
            "client_budget": client_budget,
            "trainer_target_rate": target_amount,
            "unit": unit,
        }

    shortlist = await db["shortlists"].find_one({"requirement_id": requirement_id}, {"_id": 0}) or {}
    requirement = await db["requirements"].find_one({"requirement_id": requirement_id}, {"_id": 0}) or {}
    trainer = _find_shortlist_trainer(shortlist, trainer_id)
    if not trainer:
        trainer = await db["trainers"].find_one({"trainer_id": trainer_id}, {"_id": 0}) or {}
    if not trainer:
        trainer = {"trainer_id": trainer_id, "name": email_doc.get("trainer_name") or "Trainer"}
    trainer_email = _email_address(trainer.get("email") or trainer.get("trainer_email"))
    if not trainer_email:
        return {"attempted": True, "success": False, "reason": "missing_trainer_email", "error": "Trainer email missing"}

    commercial_log = await _latest_client_commercial_log(db, email_doc, requirement_id, trainer_id)
    client_rate_amounts = _trainer_commercial_amounts((commercial_log or {}).get("body") or (commercial_log or {}).get("body_snippet") or "")
    client_rate = max(client_rate_amounts) if client_rate_amounts else 0
    message = _trainer_budget_negotiation_message(trainer, requirement, shortlist, client_budget, target_amount, unit)
    settings_doc = await _load_admin_settings(db)
    smtp_config = settings_doc.get("emailCfg") or None
    message_id_header = generate_message_id()
    success, error = await _send_verified_workflow_email(db, requirement_id, trainer_id, "trainer_reply",
        to=trainer_email,
        subject=message["subject"],
        body=message["body"],
        smtp_config=smtp_config,
        message_id_header=message_id_header,
    )
    now = _now()
    email_id = f"EML-{uuid.uuid4().hex[:10].upper()}"
    await db["email_logs"].insert_one({
        "email_id": email_id,
        "direction": "outbound",
        "recipient": trainer_email,
        "to_email": trainer_email,
        "subject": message["subject"],
        "gmail_message_id": message_id_header,
        "message_id_header": message_id_header,
        "body": message["body"],
        "body_snippet": message["body"][:300],
        "status": "sent" if success else "failed",
        "error_message": error if not success else "",
        "mail_type": "commercial_negotiation",
        "source_email_id": source_email_id,
        "source_gmail_message_id": source_gmail_message_id,
        "source_client_commercial_email_id": (commercial_log or {}).get("email_id") or "",
        "requirement_id": requirement_id,
        "trainer_id": trainer_id,
        "trainer_name": trainer.get("name") or email_doc.get("trainer_name") or "",
        "client_budget": client_budget,
        "client_rate": client_rate,
        "trainer_target_rate": target_amount,
        "commercial_unit": unit,
        "sent_at": now if success else None,
        "created_at": now,
        "updated_at": now,
    })

    set_fields = {
        "top_trainers.$.pipeline_status": "waiting_reply2" if success else "details_received",
        "top_trainers.$.last_mail_type_attempted": "commercial_negotiation",
        "top_trainers.$.last_mail_attempted_at": now,
        "top_trainers.$.commercial_status": "negotiating_with_trainer" if success else "negotiation_send_failed",
        "top_trainers.$.client_budget_amount": client_budget,
        "top_trainers.$.trainer_target_rate": target_amount,
        "top_trainers.$.updated_at": now,
        "updated_at": now,
    }
    if success:
        set_fields.update({
            "top_trainers.$.last_mail_type": "commercial_negotiation",
            "top_trainers.$.last_mailed_at": now,
            "top_trainers.$.last_mail_error": "",
            "top_trainers.$.commercial_negotiation_sent_at": now,
        })
    else:
        set_fields["top_trainers.$.last_mail_error"] = error or "Commercial negotiation email failed"

    await db["shortlists"].update_one(
        {"requirement_id": requirement_id, "top_trainers.trainer_id": trainer_id},
        {"$set": set_fields},
    )

    return {
        "attempted": True,
        "success": success,
        "error": error or "",
        "email_id": email_id,
        "to": trainer_email,
        "subject": message["subject"],
        "client_budget": client_budget,
        "client_rate": client_rate,
        "trainer_target_rate": target_amount,
        "unit": unit,
    }


async def _set_trainer_commercial_forward_status(
    db: AsyncIOMotorDatabase,
    requirement_id: str,
    trainer_id: str,
    status: str,
    error: str = "",
    sent_at: Optional[datetime] = None,
) -> None:
    if not requirement_id or not trainer_id:
        return
    now = sent_at or _now()
    shortlist = await db["shortlists"].find_one(
        {"requirement_id": requirement_id, "top_trainers.trainer_id": trainer_id},
        {"_id": 0, "top_trainers.$": 1},
    ) or {}
    current_trainer = (shortlist.get("top_trainers") or [{}])[0]
    current_stage = str(current_trainer.get("pipeline_status") or "")
    commercial_forward_terminal_stages = {
        "slot_booked",
        "interview_scheduled",
        "selected",
        "toc_requested",
        "toc_received_pending",
        "training_confirmed",
        "po_requested",
        "client_po_received",
        "invoice_generated",
        "invoice_sent",
    }
    preserve_pipeline_stage = current_stage in commercial_forward_terminal_stages
    set_fields = {
        "top_trainers.$.commercial_status": status,
        "top_trainers.$.client_commercial_forward_status": status,
        "top_trainers.$.client_commercial_forward_error": error,
        "top_trainers.$.updated_at": now,
        "updated_at": now,
    }
    if not preserve_pipeline_stage:
        set_fields["top_trainers.$.pipeline_status"] = "details_received"
    if status == "sent_to_client" and not preserve_pipeline_stage:
        set_fields.update({
            "top_trainers.$.last_mail_type": "trainer_commercials_to_client",
            "top_trainers.$.last_mail_type_attempted": "trainer_commercials_to_client",
            "top_trainers.$.last_mail_attempted_at": now,
            "top_trainers.$.last_mailed_at": now,
            "top_trainers.$.last_mail_error": "",
            "top_trainers.$.client_commercial_sent": True,
            "top_trainers.$.client_commercial_sent_at": now,
        })
    elif error:
        set_fields.update({
            "top_trainers.$.last_mail_type_attempted": "trainer_commercials_to_client",
            "top_trainers.$.last_mail_attempted_at": now,
            "top_trainers.$.last_mail_error": error,
        })
    await db["shortlists"].update_one(
        {"requirement_id": requirement_id, "top_trainers.trainer_id": trainer_id},
        {"$set": set_fields},
    )


async def _forward_trainer_commercials_to_client(
    db: AsyncIOMotorDatabase,
    email_doc: Dict[str, Any],
    classification: Dict[str, Any],
) -> Dict[str, Any]:
    scenario = str(classification.get("scenario") or email_doc.get("office_mail_category") or "").strip().lower()
    trainer_reply_scenarios = {"trainer_details_sent", "trainer_commercials_sent"}
    reply_text = email_doc.get("classification_body") or email_doc.get("clean_body") or email_doc.get("raw_body") or email_doc.get("body") or ""
    amounts = _trainer_commercial_amounts(reply_text)
    if scenario not in trainer_reply_scenarios and not amounts:
        return {"attempted": False, "reason": "not_trainer_commercial_reply"}

    requirement_id = email_doc.get("requirement_id") or ""
    trainer_id = email_doc.get("trainer_id") or ""
    trainer_email = _email_address(email_doc.get("from_email"))
    if not requirement_id or not trainer_id:
        return {"attempted": False, "reason": "missing_requirement_or_trainer_link"}

    existing = await db["email_logs"].find_one(
        {
            "direction": "outbound",
            "status": "sent",
            "mail_type": "trainer_commercials_to_client",
            "requirement_id": requirement_id,
            "trainer_id": trainer_id,
        },
        {"_id": 0, "email_id": 1, "sent_at": 1, "recipient": 1, "to_email": 1},
        sort=[("created_at", -1)],
    )
    if existing:
        shortlist = await db["shortlists"].find_one({"requirement_id": requirement_id}, {"_id": 0}) or {}
        requirement = await db["requirements"].find_one({"requirement_id": requirement_id}, {"_id": 0}) or {}
        trainer = _find_shortlist_trainer(shortlist, trainer_id)
        if not trainer:
            trainer = await db["trainers"].find_one({"trainer_id": trainer_id}, {"_id": 0}) or {}
        if not trainer:
            trainer = {"trainer_id": trainer_id, "name": email_doc.get("trainer_name") or "Trainer", "email": trainer_email}
        comparable_amounts = amounts or _trainer_profile_commercial_amounts(trainer)
        if _trainer_commercial_matches_requirement(comparable_amounts, requirement):
            mail3_result = await _send_next_step_after_commercial_approval(
                db,
                requirement_id,
                trainer_id,
                trainer,
                requirement,
                shortlist,
                source_email_id=email_doc.get("email_id") or "",
                source_gmail_message_id=_current_inbound_message_id(email_doc),
            )
        else:
            mail3_result = {"success": False, "skipped": True, "reason": "waiting_for_client_commercial_approval"}
        await _set_trainer_commercial_forward_status(
            db,
            requirement_id,
            trainer_id,
            "sent_to_client",
            sent_at=existing.get("sent_at") or _now(),
        )
        return {
            "attempted": True,
            "success": True,
            "already_sent": True,
            "email_id": existing.get("email_id"),
            "to": existing.get("to_email") or existing.get("recipient"),
            "mail3": mail3_result,
        }

    recent_failed = await db["email_logs"].find_one(
        {
            "direction": "outbound",
            "status": "failed",
            "mail_type": "trainer_commercials_to_client",
            "requirement_id": requirement_id,
            "trainer_id": trainer_id,
        },
        {"_id": 0, "email_id": 1, "created_at": 1, "error_message": 1, "recipient": 1, "to_email": 1},
        sort=[("created_at", -1)],
    )
    if recent_failed:
        failed_at = recent_failed.get("created_at") or _now()
        error_text = str(recent_failed.get("error_message") or "")
        if "quota" in error_text.lower() and failed_at > _now() - timedelta(hours=24):
            await _set_trainer_commercial_forward_status(
                db,
                requirement_id,
                trainer_id,
                "send_failed",
                error_text,
                failed_at,
            )
            return {
                "attempted": True,
                "success": False,
                "already_failed": True,
                "reason": "gmail_quota_cooldown",
                "email_id": recent_failed.get("email_id"),
                "to": recent_failed.get("to_email") or recent_failed.get("recipient"),
                "error": error_text,
                "retry_after": failed_at + timedelta(hours=24),
            }

    shortlist = await db["shortlists"].find_one({"requirement_id": requirement_id}, {"_id": 0}) or {}
    requirement = await db["requirements"].find_one({"requirement_id": requirement_id}, {"_id": 0}) or {}
    trainer = _find_shortlist_trainer(shortlist, trainer_id)
    if not trainer:
        trainer = await db["trainers"].find_one({"trainer_id": trainer_id}, {"_id": 0}) or {}
    if not trainer:
        trainer = {"trainer_id": trainer_id, "name": email_doc.get("trainer_name") or "Trainer", "email": trainer_email}

    if not amounts:
        fallback_amounts = _trainer_profile_commercial_amounts(trainer)
        if fallback_amounts:
            amounts = fallback_amounts
    if not amounts:
        fallback_amounts = _trainer_budget_amounts_from_requirement(requirement)
        if fallback_amounts:
            amounts = fallback_amounts

    if not amounts:
        error = "Trainer details received, but no commercial amount was found."
        await _set_trainer_commercial_forward_status(db, requirement_id, trainer_id, "waiting_for_commercials", error)
        return {"attempted": True, "success": False, "reason": "missing_commercial_amount", "error": error}

    client_email = await _client_email_from_context(db, requirement_id, trainer_email, requirement, shortlist)
    if not client_email:
        error = "Client email missing; trainer commercials were not sent to client."
        await _set_trainer_commercial_forward_status(db, requirement_id, trainer_id, "missing_client_email", error)
        return {"attempted": True, "success": False, "reason": "missing_client_email", "error": error}

    client_rates = [_client_rate_for_trainer_quote(amount, requirement, trainer) for amount in amounts]
    message = _trainer_commercial_body(requirement, shortlist, trainer, client_rates)
    settings_doc = await _load_admin_settings(db)
    smtp_config = settings_doc.get("emailCfg") or None
    message_id_header = generate_message_id()
    success, error = await _send_verified_workflow_email(db, requirement_id, trainer_id, "client_reply",
        to=client_email,
        subject=message["subject"],
        body=message["body"],
        smtp_config=smtp_config,
        message_id_header=message_id_header,
    )
    now = _now()
    email_id = f"EML-{uuid.uuid4().hex[:10].upper()}"
    await db["email_logs"].insert_one({
        "email_id": email_id,
        "direction": "outbound",
        "recipient": client_email,
        "to_email": client_email,
        "subject": message["subject"],
        "gmail_message_id": message_id_header,
        "message_id_header": message_id_header,
        "body": message["body"],
        "body_snippet": message["body"][:300],
        "status": "sent" if success else "failed",
        "error_message": error if not success else "",
        "mail_type": "trainer_commercials_to_client",
        "source_email_id": email_doc.get("email_id"),
        "source_gmail_message_id": _current_inbound_message_id(email_doc),
        "requirement_id": requirement_id,
        "trainer_id": trainer_id,
        "trainer_name": trainer.get("name") or email_doc.get("trainer_name") or "",
        "client_email": client_email,
        "sent_at": now if success else None,
        "created_at": now,
        "updated_at": now,
    })
    if success:
        await _set_trainer_commercial_forward_status(db, requirement_id, trainer_id, "sent_to_client", sent_at=now)
        if _trainer_commercial_matches_requirement(amounts, requirement):
            mail3_result = await _send_next_step_after_commercial_approval(
                db,
                requirement_id,
                trainer_id,
                trainer,
                requirement,
                shortlist,
                source_email_id=email_doc.get("email_id") or "",
                source_gmail_message_id=_current_inbound_message_id(email_doc),
            )
        else:
            mail3_result = {"success": False, "skipped": True, "reason": "waiting_for_client_commercial_approval"}
    else:
        mail3_result = {"success": False, "reason": "commercial_forward_failed"}
        await _set_trainer_commercial_forward_status(
            db,
            requirement_id,
            trainer_id,
            "send_failed",
            error or "Email delivery failed",
            now,
        )
    return {
        "attempted": True,
        "success": success,
        "error": error or "",
        "email_id": email_id,
        "to": client_email,
        "subject": message["subject"],
        "client_rates": client_rates,
        "mail3": mail3_result,
    }


async def _send_verified_workflow_email(db, requirement_id, trainer_id, mail_type, **kwargs):
    from app.recipient_guard import recipient_error
    error = await recipient_error(db, kwargs.get("to"), requirement_id, trainer_id, mail_type)
    if error:
        return False, error
    return await send_email_async(**kwargs)


async def _send_client_auto_reply(
    db: AsyncIOMotorDatabase,
    email_doc: Dict[str, Any],
    reply: Dict[str, str],
    requirement_id: str = "",
    attachments: Optional[List[Dict[str, Any]]] = None,
    mail_type_override: str = "",
    fixed_reply_kind: str = "",
) -> Dict[str, Any]:
    send_settings = await _auto_send_settings(db)
    if not send_settings["enabled"]:
        return {"success": False, "error": "Auto-send is disabled"}

    # The neutral acknowledgment and the PO correction request are built here
    # from fixed wording, not generated from the inbound text, so the risk
    # keyword and classifier holds do not apply to them. Nothing else may
    # bypass those holds.
    fixed_reply_builders = {
        "neutral_acknowledgment": lambda: _neutral_acknowledgment_reply(email_doc)["body"],
        "po_correction_request": lambda: _po_correction_reply(
            email_doc, _po_correction_problems(email_doc.get("po_correction_blockers") or []),
        )["body"],
    }
    if fixed_reply_kind:
        builder = fixed_reply_builders.get(fixed_reply_kind)
        if not builder or attachments or (reply.get("body") or "") != builder():
            return {"success": False, "blocked": True, "error": "Fixed reply does not match its template", "reason": "fixed_reply_mismatch"}

    risk_reason = "" if fixed_reply_kind else _auto_send_risk_reason(email_doc)
    if risk_reason:
        return {
            "success": False,
            "error": "Auto-send blocked by deterministic safety rule",
            "blocked": True,
            "reason": risk_reason,
        }
    safety_hold = "" if fixed_reply_kind else _classifier_safety_hold(email_doc.get("email_classification"))
    if safety_hold:
        return {
            "success": False,
            "error": "Auto-send blocked: classifier requires human review",
            "blocked": True,
            "reason": f"requires_human_review:{safety_hold}",
        }

    source_mail_type_guard = _clean(email_doc.get("source_outbound_mail_type") or "").lower()
    classification_guard = email_doc.get("email_classification") or {}
    scenario_guard = _clean(classification_guard.get("scenario") or email_doc.get("office_mail_category") or "").lower()
    person_type_guard = _clean(classification_guard.get("person_type")).lower()
    is_trainer_thread = bool(
        email_doc.get("trainer_id")
        or person_type_guard == "trainer"
        or scenario_guard.startswith("trainer_")
        or source_mail_type_guard in {
            "mail1",
            "mail1_reminder",
            "mail1_toc_correction",
            "mail2",
            "mail2_followup",
            "mail3",
            "mail3_slot_booking",
            "mail3_slot_followup",
            "mail3_too_many_slots",
            "mail3_too_few_slots",
            "commercial_negotiation",
        }
    )
    reply_body_preview = (reply.get("template_reference_body") or reply.get("body") or "").lower()
    looks_like_client_ack = (
        "thank you for sharing the" in reply_body_preview
        and "training requirement" in reply_body_preview
        and "share suitable trainer profiles" in reply_body_preview
    )
    if is_trainer_thread and looks_like_client_ack:
        return {
            "success": False,
            "error": "Blocked client acknowledgement on trainer thread",
            "blocked": True,
            "reason": "client_ack_on_trainer_thread",
        }

    to = _email_address(email_doc.get("from_email"))
    body = reply.get("body") or ""
    subject = reply.get("subject") or email_doc.get("subject") or "Training Requirement"
    if subject and not subject.lower().startswith("re:"):
        subject = f"Re: {subject}"

    if not to:
        return {"success": False, "error": "No recipient address available"}
    if _is_obvious_non_client_email(to, email_doc.get("subject") or "", email_doc.get("body") or ""):
        return {"success": False, "error": f"Recipient is an automated/bulk sender: {to}"}
    if not body:
        return {"success": False, "error": "No reply body available"}

    effective_requirement_id = requirement_id or email_doc.get("requirement_id") or ""
    classification = email_doc.get("email_classification") or {}
    scenario = str(classification.get("scenario") or email_doc.get("office_mail_category") or "").strip().lower()
    person_type = str(classification.get("person_type") or "").strip().lower()
    if person_type == "trainer" or scenario.startswith("trainer_"):
        has_shortlist_link = bool(effective_requirement_id and email_doc.get("trainer_id"))
        mail_type = "mail2" if scenario == "trainer_interested" and has_shortlist_link else "trainer_auto_reply"
    elif person_type == "corporate_client" or scenario.startswith("client_"):
        mail_type = "client_auto_reply"
    else:
        mail_type = "office_auto_reply"
    if str(mail_type_override or "").strip():
        mail_type = str(mail_type_override).strip().lower()
    if fixed_reply_kind == "neutral_acknowledgment":
        # Log as an ordinary inbound reply (see INBOUND_REPLY_MAIL_TYPES) and
        # keep it out of the trainer Mail 2 branches below.
        mail_type = "client_auto_reply" if mail_type.startswith("client_") else "office_auto_reply"

    # A client clarification email should be a single, complete request for
    # all missing details. Once the client replies to it, process and save
    # their answers, but do not automatically send another clarification.
    # Check the actual linked outbound log so a stale classification cannot
    # suppress an unrelated message.
    source_outbound_mail_type = str(email_doc.get("source_outbound_mail_type") or "").strip().lower()
    source_outbound_email_id = _clean(email_doc.get("source_outbound_email_id"))
    clarification_mail_types = {"client_auto_reply", "client_lab_cost_estimate", "client_lab_cost_revised"}
    if (
        not fixed_reply_kind
        and mail_type.startswith("client_")
        and source_outbound_mail_type in clarification_mail_types
        and source_outbound_email_id
    ):
        clarification_log = await db["email_logs"].find_one(
            {
                "email_id": source_outbound_email_id,
                "direction": "outbound",
                "status": "sent",
                "mail_type": source_outbound_mail_type,
            },
            {"_id": 0, "body": 1},
        )
        clarification_body = _clean((clarification_log or {}).get("body")).lower()
        is_clarification_request = bool(
            clarification_body
            and ("please share" in clarification_body or "please confirm" in clarification_body)
            and ("finalize" in clarification_body or "to prepare" in clarification_body or "to complete" in clarification_body)
        )
        if is_clarification_request:
            logger.info(
                "Suppressed automatic client follow-up after clarification reply: email_id=%s requirement_id=%s",
                email_doc.get("email_id"), effective_requirement_id,
            )
            return {
                "success": True,
                "suppressed": True,
                "reason": "client_replied_to_clarification_no_followup",
                "to": to,
                "subject": subject,
                "body": body,
                "source_gmail_message_id": _current_inbound_message_id(email_doc),
            }

    from app.recipient_guard import recipient_error
    recipient_block = await recipient_error(db, to, effective_requirement_id, email_doc.get("trainer_id"), mail_type)
    if recipient_block:
        return {"success": False, "blocked": True, "reason": recipient_block, "error": "Workflow recipient could not be verified"}

    if mail_type == "mail2" and effective_requirement_id and email_doc.get("trainer_id"):
        trainer_reply_text = (
            email_doc.get("classification_body")
            or email_doc.get("clean_body")
            or email_doc.get("raw_body")
            or email_doc.get("body")
            or ""
        )
        requirement_doc = await db["requirements"].find_one(
                {"requirement_id": effective_requirement_id},
                {"_id": 0},
            ) or {}
        shortlist_doc = await db["shortlists"].find_one(
            {"requirement_id": effective_requirement_id, "top_trainers.trainer_id": email_doc.get("trainer_id")},
            {"_id": 0, "top_trainers.$": 1, "client_email": 1, "client_name": 1, "technology_needed": 1},
        ) or {}
        current_trainer = (shortlist_doc.get("top_trainers") or [{}])[0] or {}
        evidence_doc = _trainer_detail_evidence_doc(email_doc, current_trainer)
        evidence_text = evidence_doc.get("classification_body") or trainer_reply_text
        if _trainer_reply_has_requested_details(evidence_text, requirement_doc, evidence_doc):
            await _mark_shortlist_trainer_reply_received(
                db,
                {
                    **email_doc,
                    "classification_body": _strip_quoted_email_history(trainer_reply_text) or trainer_reply_text,
                    "email_classification": {"person_type": "trainer", "scenario": "trainer_details_sent"},
                    "office_mail_category": "trainer_details_sent",
                },
                stage="mail1",
                status="details_received",
                reply_at=_now(),
            )
            mail3_result = await _send_trainer_mail3_if_missing(
                db,
                effective_requirement_id,
                email_doc.get("trainer_id"),
                current_trainer,
                requirement_doc,
                shortlist_doc,
                source_email_id=email_doc.get("email_id") or "",
                source_gmail_message_id=_current_inbound_message_id(email_doc),
            )
            return {
                "success": bool(mail3_result.get("success")),
                "error": "" if mail3_result.get("success") else mail3_result.get("error", mail3_result.get("reason", "Mail 3 send failed")),
                "skipped_mail2": True,
                "reason": "trainer_details_already_shared_mail3_sent",
                "mail3": mail3_result,
                "to": current_trainer.get("email") or current_trainer.get("trainer_email") or to,
                "subject": (mail3_result or {}).get("subject") or "Interview Slot Booking",
                "body": (mail3_result or {}).get("body") or "",
                "source_gmail_message_id": _current_inbound_message_id(email_doc),
            }
        # Mail 2 used to be a generic request for CV, LinkedIn and other
        # details.  That is no longer a valid outbound stage: Mail 1 asks
        # only for details absent from the stored trainer record, then the
        # trainer's slots are sent to the client.  Do not revive the old
        # behaviour when a legacy caller reaches this generic send helper.
        return {
            "success": False,
            "blocked": True,
            "reason": "legacy_mail2_detail_request_blocked",
            "error": "Trainer details are incomplete; record for review instead of sending a generic Mail 2 request.",
            "to": to,
            "subject": subject,
            "body": body,
            "source_gmail_message_id": _current_inbound_message_id(email_doc),
        }

    client_template_marker = ""
    if mail_type == "client_auto_reply":
        client_template_marker = (
            "We have noted that you will share the remaining details later."
            if "We have noted that you will share the remaining details later." in body
            else "Thank you for sharing the complete details"
            if "Thank you for sharing the complete details" in body
            else "Thank you for sharing the required details."
            if "Thank you for sharing the required details." in body
            else "Thank you for sharing the required details for your training requirement."
            if "Thank you for sharing the required details for your training requirement." in body
            else ""
        )

    source_gmail_message_id = _current_inbound_message_id(email_doc)
    duplicate_terms = []
    if source_gmail_message_id:
        duplicate_terms.append({"source_gmail_message_id": source_gmail_message_id})
    elif email_doc.get("email_id"):
        duplicate_terms.append({"source_email_id": email_doc.get("email_id")})
    existing_sent_log = None
    duplicate_query = None
    if duplicate_terms:
        duplicate_mail_types = (
            ["client_auto_reply", "client_reply"]
            if mail_type == "client_auto_reply"
            else ["trainer_auto_reply", "mail2"] if mail_type in {"trainer_auto_reply", "mail2"}
            else ["office_auto_reply"] if mail_type == "office_auto_reply"
            else [mail_type]
        )
        duplicate_query = {
            "mail_type": {"$in": duplicate_mail_types},
            "status": "sent",
            "$and": [
                {"$or": [{"to_email": to}, {"recipient": to}]},
                {"$or": duplicate_terms},
            ],
        }
        if mail_type == "client_auto_reply" and client_template_marker:
            duplicate_query["body"] = {"$regex": re.escape(client_template_marker), "$options": "i"}
        existing_sent_log = await db["email_logs"].find_one(
            duplicate_query,
            {"_id": 0, "sent_at": 1, "created_at": 1, "body": 1},
        )
    if existing_sent_log:
        sent_at = existing_sent_log.get("sent_at") or existing_sent_log.get("created_at") or _now()
        if mail_type == "mail2":
            if duplicate_query:
                await db["email_logs"].update_many(
                    duplicate_query,
                    {
                        "$set": {
                            "mail_type": "mail2",
                            "requirement_id": effective_requirement_id,
                            "trainer_id": email_doc.get("trainer_id") or "",
                            "trainer_name": email_doc.get("trainer_name") or "",
                            "updated_at": _now(),
                        }
                    },
                )
            await _mark_shortlist_pipeline_mail_sent(db, email_doc, "mail2", sent_at, effective_requirement_id)
        return {
            "success": True,
            "error": "",
            "already_sent": True,
            "to": to,
            "subject": subject,
            "body": existing_sent_log.get("body") or body,
            "sent_at": sent_at,
            "source_gmail_message_id": source_gmail_message_id,
        }

    if (
        mail_type == "client_auto_reply"
        and client_template_marker
        and effective_requirement_id
    ):
        requirement_sent_log = await db["email_logs"].find_one(
            {
                "mail_type": {"$in": ["client_auto_reply", "client_reply"]},
                "status": "sent",
                "requirement_id": effective_requirement_id,
                "$and": [
                    {"$or": [{"to_email": to}, {"recipient": to}]},
                    {"body": {"$regex": re.escape(client_template_marker), "$options": "i"}},
                ],
            },
            {"_id": 0, "sent_at": 1, "created_at": 1, "body": 1, "subject": 1},
        )
        if requirement_sent_log:
            sent_at = requirement_sent_log.get("sent_at") or requirement_sent_log.get("created_at") or _now()
            return {
                "success": True,
                "error": "",
                "already_sent": True,
                "reason": "client_template_already_sent_for_requirement",
                "to": to,
                "subject": requirement_sent_log.get("subject") or subject,
                "body": requirement_sent_log.get("body") or body,
                "sent_at": sent_at,
                "source_gmail_message_id": source_gmail_message_id,
            }

    if mail_type == "mail2" and effective_requirement_id and email_doc.get("trainer_id"):
        existing_mail2 = await db["email_logs"].find_one(
            {
                "direction": "outbound",
                "status": "sent",
                "mail_type": "mail2",
                "requirement_id": effective_requirement_id,
                "trainer_id": email_doc.get("trainer_id"),
            },
            {"_id": 0, "sent_at": 1, "created_at": 1, "email_id": 1, "recipient": 1, "to_email": 1, "subject": 1},
            sort=[("created_at", -1)],
        )
        if existing_mail2:
            sent_at = existing_mail2.get("sent_at") or existing_mail2.get("created_at") or _now()
            await _mark_shortlist_pipeline_mail_sent(db, email_doc, "mail2", sent_at, effective_requirement_id)
            return {
                "success": True,
                "error": "",
                "already_sent": True,
                "to": existing_mail2.get("to_email") or existing_mail2.get("recipient") or to,
                "subject": existing_mail2.get("subject") or subject,
                "body": body,
                "sent_at": sent_at,
                "source_gmail_message_id": source_gmail_message_id,
            }

    settings_doc = await _load_admin_settings(db)
    smtp_config = settings_doc.get("emailCfg") or None
    message_id_header = generate_message_id()
    send_lock_id = ""
    # Fixed replies always carry an idempotency key, keyed on the reply kind
    # and the inbound email, so each inbound email gets at most one.
    lock_source_id = source_gmail_message_id or (email_doc.get("email_id") if fixed_reply_kind else "")
    if lock_source_id:
        send_lock_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"{fixed_reply_kind or mail_type}|{to}|{lock_source_id}"))
        try:
            await db["email_send_locks"].insert_one({
                "_id": send_lock_id,
                "mail_type": mail_type,
                "recipient": to,
                "source_gmail_message_id": source_gmail_message_id,
                "source_email_id": email_doc.get("email_id") or "",
                "status": "sending",
                "created_at": _now(),
            })
        except DuplicateKeyError:
            return {
                "success": True,
                "error": "",
                "already_sent": True,
                "already_sending": True,
                "to": to,
                "subject": subject,
                "body": body,
                "source_gmail_message_id": source_gmail_message_id,
            }
    try:
        outbound_attachments = [
            {**item, "content": base64.b64decode(item["content_base64"])}
            if item.get("content_base64") and not item.get("content") else item
            for item in (attachments or [])
        ]
    except Exception as exc:
        if send_lock_id:
            await db["email_send_locks"].delete_one({"_id": send_lock_id})
        logger.exception("Invalid saved attachment for client reply %s", email_doc.get("email_id"))
        return {"success": False, "error": f"A saved attachment is invalid: {exc}"}
    success, error = await _send_verified_workflow_email(db, effective_requirement_id, email_doc.get("trainer_id"), mail_type,
        to=to,
        subject=subject,
        body=body,
        smtp_config=smtp_config,
        attachments=outbound_attachments or None,
        message_id_header=message_id_header,
    )
    now = _now()
    if send_lock_id:
        if success:
            await db["email_send_locks"].update_one(
                {"_id": send_lock_id},
                {"$set": {"status": "sent", "sent_at": now, "updated_at": now}},
            )
        else:
            await db["email_send_locks"].delete_one({"_id": send_lock_id})
    if success:
        await db["email_logs"].insert_one({
            "email_id": f"RPL-{uuid.uuid4().hex[:10].upper()}",
            "direction": "outbound",
            "recipient": to,
            "to_email": to,
            "subject": subject,
            "gmail_message_id": message_id_header,
            "message_id_header": message_id_header,
            "body": body,
            "body_snippet": body[:300],
            "status": "sent",
            "mail_type": mail_type,
            "reply_template_key": fixed_reply_kind or email_doc.get("reply_template_key") or "",
            **({"fixed_reply_kind": fixed_reply_kind} if fixed_reply_kind else {}),
            **({"neutral_acknowledgment": True} if fixed_reply_kind == "neutral_acknowledgment" else {}),
            "reply_analysis": {} if fixed_reply_kind else reply.get("reply_analysis") or email_doc.get("reply_analysis") or {},
            "source_email_id": email_doc.get("email_id"),
            "source_gmail_message_id": source_gmail_message_id,
            "requirement_id": effective_requirement_id,
            "trainer_id": email_doc.get("trainer_id") or "",
            "trainer_name": email_doc.get("trainer_name") or "",
            "attachments": [item.get("filename", "") for item in (attachments or [])],
            "sent_at": now,
            "created_at": now,
            "updated_at": now,
        })
        await _mark_shortlist_pipeline_mail_sent(db, email_doc, mail_type, now, effective_requirement_id)

    return {
        "success": success,
        "error": error or "",
        "to": to,
        "subject": subject,
        "body": body,
        "attachments": [item.get("filename", "") for item in (attachments or [])],
        "sent_at": now,
        "source_gmail_message_id": source_gmail_message_id,
    }


def _requirement_payload_from_email(email_doc: Dict[str, Any], extracted: Dict[str, Any]) -> Dict[str, Any]:
    technology = extracted.get("technology_needed") or extracted.get("technology")
    working_days = _safe_int(extracted.get("duration_days"), 0)
    if not working_days:
        working_days = _training_working_days_from_dates(
        extracted.get("training_dates")
        or extracted.get("preferred_dates")
        or " to ".join(part for part in [extracted.get("timeline_start"), extracted.get("timeline_end")] if part)
        )
    client_budget = extracted.get("budget_per_day")
    if client_budget in (None, "", []) and extracted.get("budget_total") not in (None, "", []):
        try:
            total_budget = float(extracted.get("budget_total"))
            client_budget = total_budget / working_days if working_days else total_budget
        except (TypeError, ValueError):
            client_budget = extracted.get("budget_total")
    trainer_share = 0.70
    trainer_budget = None
    if client_budget not in (None, "", []):
        try:
            raw_trainer_budget = max(float(client_budget) * trainer_share, 0)
            if raw_trainer_budget > 0:
                trainer_budget = _trainer_rate_from_client_budget(float(client_budget))
            else:
                trainer_budget = None
        except (TypeError, ValueError):
            trainer_budget = None
    source_text = " ".join([
        str(extracted.get("experience") or ""),
        str(extracted.get("experience_years") or ""),
        str(extracted.get("min_experience_years") or ""),
        str(email_doc.get("classification_body") or ""),
        str(email_doc.get("clean_body") or ""),
        str(email_doc.get("raw_body") or ""),
        str(email_doc.get("body") or ""),
    ])
    min_experience_years = _safe_int(extracted.get("min_experience_years") or extracted.get("experience_years"), 0)
    if not min_experience_years:
        exp_match = re.search(
            r"\b(?:minimum|min\.?|at\s+least|required|require|need|needs|with|above)?\s*(\d{1,2})\+?\s*(?:years?|yrs?)\s*(?:of\s*)?(?:experience|exp)?\b",
            source_text,
            flags=re.IGNORECASE,
        )
        if exp_match:
            min_experience_years = _safe_int(exp_match.group(1), 0)
    client_requirement_text = _strip_quoted_email_history(
        email_doc.get("classification_body")
        or email_doc.get("clean_body")
        or email_doc.get("raw_body")
        or email_doc.get("body")
        or ""
    )
    flow_type = _requirement_flow_from_email(extracted, client_requirement_text)
    return {
        "title": f"{technology} Trainer",
        "technology_needed": technology,
        "domain": technology,
        "required_skills": extracted.get("required_skills") or [technology],
        "required_certifications": extracted.get("required_certifications") or [],
        "preferred_certifications": extracted.get("preferred_certifications") or [],
        "certification_required": bool(extracted.get("certification_required")),
        "mode": extracted.get("mode"),
        "location": extracted.get("location") or extracted.get("preferred_location"),
        "preferred_location": extracted.get("preferred_location") or extracted.get("location"),
        "audience_level": extracted.get("audience_level"),
        "duration_days": extracted.get("duration_days"),
        "duration_hours": extracted.get("duration_hours"),
        "duration_text": extracted.get("duration_text"),
        "timing": extracted.get("timing"),
        "experience_required": extracted.get("experience_required"),
        "total_sessions": extracted.get("total_sessions"),
        "duration_per_session": extracted.get("duration_per_session"),
        "hours_per_session": extracted.get("hours_per_session"),
        "total_training_hours": extracted.get("total_training_hours"),
        "preferred_dates": extracted.get("preferred_dates"),
        "training_dates": extracted.get("training_dates"),
        "timeline_start": extracted.get("timeline_start"),
        "timeline_end": extracted.get("timeline_end"),
        "budget": extracted.get("budget_total") or extracted.get("budget_per_day"),
        "budget_total": extracted.get("budget_total"),
        "budget_per_day": extracted.get("budget_per_day"),
        "client_budget_per_day": client_budget,
        "trainer_visible_budget_per_session": trainer_budget,
        "trainer_requested_budget_per_session": trainer_budget,
        "trainer_commercial_includes_tds": True if trainer_budget else False,
        "commercial_working_days": working_days or None,
        "commercial_calculation": (
            "total_70_percent_below_10000_per_day"
            if client_budget not in (None, "", []) and float(client_budget) < 10000
            else "total_budget_divided_by_training_days"
            if extracted.get("budget_total") and working_days
            else "per_day_70_percent"
            if extracted.get("budget_per_day")
            else ""
        ),
        "min_experience_years": min_experience_years or None,
        "budget_min": extracted.get("budget_min"),
        "budget_max": extracted.get("budget_max"),
        "budget_range": extracted.get("budget_range"),
        "budget_currency": extracted.get("budget_currency"),
        "participant_count": extracted.get("participant_count"),
        "cloud_provider": extracted.get("cloud_provider"),
        "hands_on_lab": extracted.get("hands_on_lab"),
        "lab_hours_per_day": extracted.get("lab_hours_per_day"),
        "total_lab_duration_hours": extracted.get("total_lab_duration_hours"),
        "lab_cost_requested": bool(extracted.get("lab_cost_requested")),
        "explicit_lab_cost_requested": bool(extracted.get("explicit_lab_cost_requested")),
        "lab_cost_status": "requested" if extracted.get("lab_cost_requested") else "",
        "lab_required_tools_requested": bool(extracted.get("lab_required_tools_requested")),
        "lab_delivery_preference": extracted.get("lab_delivery_preference"),
        "trainer_cv_approval_requested": bool(extracted.get("trainer_cv_approval_requested")),
        "requirement_items": extracted.get("requirement_items", []),
        "client_domain": extracted.get("client_domain"),
        "client_industry": extracted.get("client_industry"),
        "client_business_context": extracted.get("client_business_context"),
        "company_context": extracted.get("company_context"),
        "company_profile": extracted.get("company_profile"),
        "business_context": extracted.get("business_context"),
        "client_goals": extracted.get("client_goals"),
        "business_challenges": extracted.get("business_challenges"),
        "topics": extracted.get("topics"),
        "custom_topics": extracted.get("custom_topics"),
        "requested_details": extracted.get("requested_details", []),
        "clahan_managed_details": extracted.get("clahan_managed_details", []),
        "toc_requested": extracted.get("toc_requested"),
        "toc_action": extracted.get("toc_action"),
        "scope_attached": extracted.get("scope_attached"),
        "scope_text": extracted.get("scope_text"),
        "attachment_names": email_doc.get("attachment_names") or [],
        "source_attachments": email_doc.get("attachments") or [],
        "client_name": extracted.get("client_name"),
        "client_company": extracted.get("client_company"),
        "client_email": extracted.get("client_email"),
        "requirement_source_text": extracted.get("requirement_source_text"),
        "client_requirement_text": client_requirement_text[:2500],
        "batch_flow": flow_type,
        "batch_type": flow_type,
        "requirement_type": "confirmed_batch" if flow_type == "confirmed" else "proposal_batch",
        "training_status": flow_type,
        # Confirmed batches belong to the Shortlist 1 workflow; proposal
        # enquiries remain on the regular Shortlist workflow.
        "pipeline_target": "shortlist1" if flow_type == "confirmed" else "shortlist",
        "pipeline_page": "shortlist1" if flow_type == "confirmed" else "shortlist",
        "top_n": 50,
        "send_emails": True,
        "status": "active",
        "priority": "high" if extracted.get("urgency") == "urgent" else "medium",
        "customer_id": extracted.get("client_email") or "client-inbox",
        "metadata": {
            "source": "client_inbox",
            "source_email_id": email_doc.get("email_id"),
            "gmail_message_id": email_doc.get("gmail_message_id"),
            "latest_gmail_message_id": email_doc.get("latest_gmail_message_id"),
            "gmail_thread_id": email_doc.get("gmail_thread_id") or email_doc.get("thread_id"),
            "original_subject": email_doc.get("subject"),
            "original_body": client_requirement_text[:2500],
            "requirement_source_text": extracted.get("requirement_source_text"),
            "requested_details": extracted.get("requested_details", []),
            "clahan_managed_details": extracted.get("clahan_managed_details", []),
            "lab_cost_requested": bool(extracted.get("lab_cost_requested")),
            "explicit_lab_cost_requested": bool(extracted.get("explicit_lab_cost_requested")),
            "cloud_provider": extracted.get("cloud_provider"),
            "requirement_items": extracted.get("requirement_items", []),
            "toc_requested": extracted.get("toc_requested"),
            "toc_action": extracted.get("toc_action"),
            "scope_attached": extracted.get("scope_attached"),
            "scope_text": extracted.get("scope_text"),
            "attachment_names": email_doc.get("attachment_names") or [],
            "parser": extracted.get("extraction_method"),
        },
    }


def _flow_has_value(value: Any) -> bool:
    text = _clean(value).lower()
    return bool(text) and text not in {
        "to be confirmed",
        "tbc",
        "tbd",
        "na",
        "n/a",
        "not confirmed",
        "not finalized",
        "not finalised",
        "unknown",
    }


def _requirement_flow_from_email(extracted: Dict[str, Any], client_requirement_text: str) -> str:
    # Classify explicit confirmation first, then concrete scope and client intent.
    # An extractor label alone is not evidence of a firm batch.
    text = _clean(client_requirement_text).lower()
    engagement = r"(?:training(?:\s+(?:batch|requirement|program|engagement))?|batch|requirement|program|engagement)"
    confirmation_patterns = (
        rf"\bconfirmed\s+{engagement}\b",
        rf"\b{engagement}\s+(?:(?:is|has been)\s+)?confirmed\b",
        rf"\b(?:we|client|the client)\s+(?:(?:has|have|hereby)\s+)?confirm(?:ed)?\s+(?:(?:the|this|a)\s+)?(?:[\w-]+\s+){{0,6}}?{engagement}\b",
        rf"\bwe are (?:happy|pleased) to confirm\s+(?:(?:the|this)\s+)?(?:[\w-]+\s+){{0,6}}?{engagement}\b",
    )
    pending_pattern = rf"\b(?:not\s+(?:yet\s+|a\s+)?confirmed|unconfirmed|(?:awaiting|pending)\s+(?:client\s+)?confirmation|(?:if|once|when)\s+(?:the\s+)?(?:client\s+)?confirms?|please\s+confirm|(?:need|needs)\s+to\s+confirm)\b"
    # Check individual clauses so a tentative date does not negate a clearly
    # confirmed engagement, while conditional confirmation is not accepted.
    for clause in re.split(r"[.!?;\n]+", text):
        if re.search(pending_pattern, clause):
            continue
        if any(re.search(pattern, clause) for pattern in confirmation_patterns):
            return "confirmed"
    # Upcoming means future, not tentative. Conversely, numeric fields parsed
    # from an exploratory email must not erase its uncertainty.
    tentative = (
        r"\b(?:exploring|possible|tentative|approximately|around|tbd|tbc)\b"
        r"|\bto be (?:discussed|confirmed|decided|finali[sz]ed)\b"
        r"|\b(?:expected|estimated)\s+(?:duration|participants|timeline|budget|commercials)\b"
        r"|\b(?:request for proposal|proposal batch|request a quote|need a quote)\b"
        r"|\b(?:share|send|provide|need|require)\s+(?:us\s+)?(?:a\s+)?(?:proposal|quotation|quote)\b"
        r"|\bonline\s*[/ or]+\s*offline\b"
    )
    # Availability/profile requests are normal next steps for a batch whose
    # dates, duration, scope and commercials are already fixed.  Let the
    # concrete-field check below classify that request as confirmed.
    commercial_scope = re.sub(
        r"\b(?:location|venue|city|start date|training dates?)\s*[:=-]?\s*(?:tbd|tbc|to be (?:confirmed|decided|finali[sz]ed))\b",
        "", text,
    )
    if re.search(tentative, commercial_scope):
        return "proposal"

    def firm_value(*keys):
        for key in keys:
            value = extracted.get(key)
            value_text = str(value or "").strip().lower()
            if _flow_has_value(value) and not re.search(tentative, value_text):
                return value_text
        return ""

    def positive_number(*keys):
        value = firm_value(*keys)
        return bool(re.fullmatch(r"\d+(?:\.\d+)?", value) and float(value) > 0)

    has_scope = bool(firm_value("technology_needed", "technology", "domain"))
    has_duration = positive_number("duration_days") or positive_number("duration_hours")
    has_commercials = positive_number("budget_total") or positive_number("budget_per_day")
    # Preserve an explicitly supplied but invalid participant count as an
    # incomplete request. An omitted count is None on a parsed email and
    # remains acceptable: many corporate requirements name an audience
    # without a headcount.
    if extracted.get("participant_count") in (0, "0"):
        return "proposal"
    # A missing participant count is an estimate input, not a batch-status
    # signal. Explicit zero values remain invalid quote inputs downstream.
    # Participant count, calendar dates and location are execution-planning
    # inputs, not confirmation prerequisites. A named domain, a fixed duration and commercial
    # amount establish a confirmed requirement unless the client uses
    # tentative or proposal wording above.
    if all((has_scope, has_duration, has_commercials)):
        return "confirmed"
    # A concrete delivery schedule is a confirmed batch even when the client
    # has not priced it and has not named calendar dates. "To be confirmed"
    # mode, duration, or location already returned proposal above.
    mode_text = firm_value("mode", "delivery_mode")
    mode_ok = bool(re.search(r"\b(?:online|offline|virtual|hybrid|classroom|onsite|on-site)\b", mode_text))
    location_text = firm_value("location", "preferred_location")
    timing_text = firm_value("timing", "training_time")
    has_clock = bool(re.search(r"\b\d{1,2}:\d{2}\s*(?:am|pm)\b", timing_text, flags=re.IGNORECASE))
    session_text = firm_value("total_sessions", "duration_per_session", "total_training_hours")
    has_sessions = bool(re.search(r"\d", session_text))
    if has_scope and mode_ok and has_duration and (location_text or has_clock or has_sessions):
        return "confirmed"
    return "proposal"


async def _update_existing_requirement_from_extracted(
    db: AsyncIOMotorDatabase,
    requirement_id: str,
    extracted: Dict[str, Any],
) -> None:
    if not requirement_id:
        return

    # A reply often contains only a short decision such as "he is selected".
    # It is not a replacement for the original intake and must never move a
    # confirmed engagement back into the proposal pipeline.  Replies may
    # promote an earlier proposal when they explicitly confirm it, but the
    # existing confirmed classification remains authoritative otherwise.
    existing_requirement = await db["requirements"].find_one(
        {"requirement_id": requirement_id},
        {
            "_id": 0,
            "batch_flow": 1,
            "batch_type": 1,
            "requirement_type": 1,
            "training_status": 1,
            "pipeline_target": 1,
            "pipeline_page": 1,
            "selected_trainer_id": 1,
            "training_dates": 1,
            "preferred_dates": 1,
            "timeline_start": 1,
            "timeline_end": 1,
            "company_id": 1,
            "client_email": 1,
        },
    ) or {}
    existing_flow = " ".join(
        _clean(existing_requirement.get(field)).lower()
        for field in (
            "batch_flow", "batch_type", "requirement_type",
            "training_status", "pipeline_target", "pipeline_page",
        )
    )

    update: Dict[str, Any] = {"updated_at": _now()}
    technology = _clean(
        extracted.get("technology_needed")
        or extracted.get("technology")
        or extracted.get("domain")
    )
    if technology:
        update.update({
            "title": f"{technology} Trainer",
            "technology_needed": technology,
            "domain": technology,
        })
        skills = extracted.get("required_skills") or [technology]
        if skills:
            update["required_skills"] = skills

    optional_fields = (
        "mode",
        "location",
        "preferred_location",
        "audience_level",
        "experience_required",
        "total_sessions",
        "duration_per_session",
        "hours_per_session",
        "total_training_hours",
        "duration_days",
        "duration_hours",
        "duration_text",
        "timing",
        "preferred_dates",
        "training_dates",
        "timeline_start",
        "timeline_end",
        "location",
        "preferred_location",
        "delivery_mode",
        "training_mode",
        "training_time",
        "session_timing",
        "travel_policy",
        "travel_arrangement",
        "travel_reimbursement",
        "accommodation_policy",
        "stay_details",
        "food_policy",
        "meal_arrangement",
        "food_reimbursement",
        "local_transport_policy",
        "budget_total",
        "budget_per_day",
        "budget_min",
        "budget_max",
        "budget_range",
        "budget_currency",
        "participant_count",
        "hands_on_lab",
        "lab_hours_per_day",
        "total_lab_duration_hours",
        "cloud_provider",
        "lab_cost_requested",
        "explicit_lab_cost_requested",
        "lab_required_tools_requested",
        "lab_delivery_preference",
        "trainer_cv_approval_requested",
        "requirement_items",
        "client_domain",
        "client_industry",
        "client_business_context",
        "company_context",
        "company_profile",
        "business_context",
        "client_goals",
        "business_challenges",
        "topics",
        "custom_topics",
        "client_name",
        "client_company",
        "client_email",
        "requirement_source_text",
        "client_requirement_text",
        "requested_details",
        "clahan_managed_details",
        "toc_requested",
        "toc_action",
    )
    for field in optional_fields:
        value = extracted.get(field)
        if value not in (None, "", []):
            update[field] = value

    extracted_flow = _requirement_flow_from_email(
        extracted,
        extracted.get("client_requirement_text") or "",
    )
    flow_type = "confirmed" if "confirmed" in existing_flow or "shortlist1" in existing_flow else extracted_flow
    update.update({
        "batch_flow": flow_type,
        "batch_type": flow_type,
        "requirement_type": "confirmed_batch" if flow_type == "confirmed" else "proposal_batch",
        "training_status": flow_type,
        # A confirmed reply may update an earlier proposal requirement. Move
        # that existing record to Shortlist 1 rather than leaving it in the
        # old Shortlist page.
        "pipeline_target": "shortlist1" if flow_type == "confirmed" else "shortlist",
        "pipeline_page": "shortlist1" if flow_type == "confirmed" else "shortlist",
    })

    budget = extracted.get("budget_total") or extracted.get("budget_per_day")
    if budget not in (None, "", []):
        update["budget"] = budget

    schedule_fields = ("training_dates", "preferred_dates", "timeline_start", "timeline_end")
    selected_trainer_id = _clean(existing_requirement.get("selected_trainer_id"))
    if selected_trainer_id and any(field in update for field in schedule_fields):
        reservation_store_available = not isinstance(db, dict) or "trainer_date_reservations" in db
        if reservation_store_available:
            schedule_requirement = {**existing_requirement, **update, "requirement_id": requirement_id}
            acquired, reservation_status, reserved_dates = await sync_trainer_date_reservations(
                db, requirement_id, selected_trainer_id, schedule_requirement,
            )
            if acquired:
                update["availability_reservation_status"] = reservation_status
                update["availability_reserved_dates"] = reserved_dates
                update.pop("pending_training_schedule", None)
                update.pop("availability_conflict_detail", None)
            else:
                update["pending_training_schedule"] = {
                    field: update[field] for field in schedule_fields if field in update
                }
                for field in schedule_fields:
                    update.pop(field, None)
                update["availability_reservation_status"] = "conflict"
                update["availability_conflict_detail"] = reservation_status

    if len(update) > 1:
        await db["requirements"].update_one(
            {"requirement_id": requirement_id},
            {"$set": update},
        )


async def _find_existing_client_requirement(
    db: AsyncIOMotorDatabase,
    email_doc: Dict[str, Any],
    extracted: Dict[str, Any],
) -> Optional[Dict[str, Any]]:
    if not _is_reply_thread(email_doc.get("subject") or "", email_doc):
        return None

    technology = _clean(extracted.get("technology_needed") or extracted.get("technology"))
    client_email = _clean(extracted.get("client_email") or email_doc.get("from_email"))
    if not client_email:
        return None

    status_filter = {"$nin": list(OPEN_REQUIREMENT_EXCLUDED_STATUSES)}
    thread_requirement_id = _clean(email_doc.get("requirement_id"))
    if thread_requirement_id:
        existing = await db["requirements"].find_one(
            {
                "requirement_id": thread_requirement_id,
                "status": status_filter,
            },
            {"_id": 0},
        )
        if existing:
            return existing

    if not technology:
        prior_email = await db["client_emails"].find_one(
            {
                "email_id": {"$ne": email_doc.get("email_id")},
                "from_email": {"$regex": f"^{re.escape(client_email)}$", "$options": "i"},
                "requirement_id": {"$exists": True, "$nin": ["", None]},
                "deleted": {"$ne": True},
                "status": {"$nin": ["spam", "rejected"]},
                "reply_status": {"$ne": "deleted"},
            },
            {"_id": 0, "requirement_id": 1, "subject": 1},
            sort=[("updated_at", -1), ("created_at", -1)],
        )
        if prior_email and _subjects_match_thread(email_doc.get("subject"), prior_email.get("subject")):
            return await db["requirements"].find_one(
                {"requirement_id": prior_email.get("requirement_id"), "status": status_filter},
                {"_id": 0},
            )
        return None

    if not _is_reply_thread(email_doc.get("subject") or "", email_doc):
        return None

    query = {
        "client_email": {"$regex": f"^{re.escape(client_email)}$", "$options": "i"},
        "technology_needed": {"$regex": f"^{re.escape(technology)}$", "$options": "i"},
        "status": status_filter,
    }
    existing = await db["requirements"].find_one(query, {"_id": 0}, sort=[("created_at", -1)])
    if existing:
        return existing

    source_email_id = email_doc.get("email_id")
    prior_email = await db["client_emails"].find_one(
        {
            "email_id": {"$ne": source_email_id},
            "from_email": {"$regex": f"^{re.escape(client_email)}$", "$options": "i"},
            "extracted.technology_needed": {"$regex": f"^{re.escape(technology)}$", "$options": "i"},
            "requirement_id": {"$exists": True, "$nin": ["", None]},
            "deleted": {"$ne": True},
            "status": {"$ne": "deleted"},
            "reply_status": {"$ne": "deleted"},
        },
        {"_id": 0, "requirement_id": 1},
        sort=[("created_at", -1)],
    )
    if not prior_email:
        return None
    return await db["requirements"].find_one(
        {"requirement_id": prior_email.get("requirement_id"), "status": status_filter},
        {"_id": 0},
    )


async def _create_requirement(
    email_doc: Dict[str, Any],
    extracted: Dict[str, Any],
    db: AsyncIOMotorDatabase,
    reuse_existing_client_requirement: bool = False,
    force_new_requirement: bool = False,
) -> Dict[str, Any]:
    email_id = email_doc.get("email_id")
    # A fresh, explicit client training request must be allowed to create a
    # new requirement even when an older message in the same thread or from
    # the same sender was deleted.  Otherwise the historical tombstone makes
    # the new request disappear from Client Requests.
    force_new_requirement = force_new_requirement or bool(
        extracted.get("is_training_request")
        or str(email_doc.get("office_mail_category") or "").lower() == "new_training_requirement"
    )
    deleted_identity_clauses: List[Dict[str, Any]] = []
    if email_id:
        deleted_identity_clauses.append({"source_email_id": email_id})
    gmail_message_id = _clean(email_doc.get("gmail_message_id") or email_doc.get("latest_gmail_message_id") or "")
    if gmail_message_id:
        deleted_identity_clauses.extend([
            {"gmail_message_id": gmail_message_id},
            {"latest_gmail_message_id": gmail_message_id},
            {"thread_message_ids": gmail_message_id},
        ])
    gmail_thread_id = _clean(email_doc.get("gmail_thread_id") or email_doc.get("thread_id") or "")
    if gmail_thread_id:
        deleted_identity_clauses.append({"gmail_thread_id": gmail_thread_id})
    if deleted_identity_clauses and not force_new_requirement:
        deleted_identity = await db["deleted_requirements"].find_one(
            {"$or": deleted_identity_clauses},
            {"_id": 0, "requirement_id": 1, "source_email_id": 1, "client_email": 1},
        )
        if deleted_identity:
            return {
                "requirement_id": "",
                "deleted": True,
                "reason": "requirement_deleted",
                "deleted_requirement_id": deleted_identity.get("requirement_id", ""),
            }

    if email_doc.get("requirement_id") and not force_new_requirement:
        requirement_id = email_doc["requirement_id"]
        deleted_requirement = await db["deleted_requirements"].find_one(
            {"requirement_id": requirement_id},
            {"_id": 0, "requirement_id": 1, "deleted_at": 1},
        )
        if deleted_requirement:
            return {
                "requirement_id": "",
                "deleted": True,
                "reason": "requirement_deleted",
                "deleted_requirement_id": requirement_id,
            }
        existing_requirement = await db["requirements"].find_one({"requirement_id": requirement_id}, {"_id": 0})
        if existing_requirement:
            await _update_existing_requirement_from_extracted(db, requirement_id, extracted)
            return {"requirement_id": requirement_id, "existing": True, "requirement": existing_requirement}

        payload = _requirement_payload_from_email(email_doc, extracted)
        payload["requirement_id"] = requirement_id
        return await _create_requirement_via_core_or_db(db, payload)

    existing = await db["requirements"].find_one({"metadata.source_email_id": email_id}, {"_id": 0})
    if existing:
        deleted_requirement = await db["deleted_requirements"].find_one(
            {"requirement_id": existing.get("requirement_id")},
            {"_id": 0, "requirement_id": 1},
        )
        if deleted_requirement:
            if force_new_requirement:
                existing = None
            else:
                return {
                    "requirement_id": "",
                    "deleted": True,
                    "reason": "requirement_deleted",
                    "deleted_requirement_id": existing.get("requirement_id"),
                }
        if existing:
            await _update_existing_requirement_from_extracted(db, existing.get("requirement_id"), extracted)
            return {
                "requirement_id": existing.get("requirement_id"),
                "existing": True,
                "requirement": existing,
            }

    if reuse_existing_client_requirement:
        existing = await _find_existing_client_requirement(db, email_doc, extracted)
        if existing:
            await _update_existing_requirement_from_extracted(db, existing.get("requirement_id"), extracted)
            return {"requirement_id": existing.get("requirement_id"), "existing": True, "requirement": existing}

    payload = _requirement_payload_from_email(email_doc, extracted)
    return await _create_requirement_via_core_or_db(db, payload)


async def _send_initial_trainer_mail(
    requirement_id: str,
    extracted: Dict[str, Any],
) -> Dict[str, Any]:
    async with httpx.AsyncClient(timeout=120) as client:
        response = await _get_with_local_fallback(
            client,
            f"{TRAINER_SERVICE_URL}/api/v1/shortlists/{requirement_id}",
        )
        response.raise_for_status()
        shortlist_result = response.json()
    shortlist = shortlist_result.get("shortlist") if isinstance(shortlist_result, dict) else {}
    trainers = (shortlist or {}).get("top_trainers") or []
    pending_trainers = _pending_initial_trainer_mail_targets(trainers)
    if not trainers:
        return {
            "success": True,
            "sent": 0,
            "total": 0,
            "message": "Shortlist prepared, but no eligible trainers were found.",
            "requirement_id": requirement_id,
        }
    if not pending_trainers:
        all_mail1_sent = bool(trainers) and all(trainer.get("mail1_sent_at") for trainer in trainers)
        return {
            "success": True,
            "sent": 0,
            "total": len(trainers),
            "message": (
                "Mail 1 was already sent to all shortlisted trainers."
                if all_mail1_sent
                else "No trainers are currently eligible for the initial Mail 1 send; review their pipeline status."
            ),
            "requirement_id": requirement_id,
        }

    async with httpx.AsyncClient(timeout=180) as client:
        send_response = await _post_with_local_fallback(
            client,
            f"{TRAINER_SERVICE_URL}/api/v1/shortlists/send-mail",
            json={
                "requirement_id": requirement_id,
                "mail_type": "mail1",
                "trainer_ids": [
                    trainer.get("trainer_id") for trainer in pending_trainers
                    if trainer.get("trainer_id")
                ],
            },
        )
        send_response.raise_for_status()
        send_result = send_response.json()

    if isinstance(send_result, dict):
        send_result.setdefault("requirement_id", requirement_id)
        send_result.setdefault("total", len(trainers))
        return send_result
    return {
        "success": False,
        "sent": 0,
        "total": len(trainers),
        "error": "Trainer send-mail returned an invalid response",
        "requirement_id": requirement_id,
    }


def _pending_initial_trainer_mail_targets(trainers: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Select unsent trainers, including retryable pending records.

    Failed Mail 1 attempts are persisted with ``pipeline_status=pending``.
    ``last_mail_type`` can also retain a previous attempt, so neither field is
    reliable evidence of delivery. Only ``mail1_sent_at`` suppresses a retry;
    the trainer-service idempotency key protects concurrent in-flight sends.
    """
    retryable_stages = {"", "shortlisted", "pending", "mail1_failed", "delivery_failed"}
    return [
        trainer for trainer in trainers
        if _clean(trainer.get("pipeline_status")).lower() in retryable_stages
        and not trainer.get("mail1_sent_at")
    ]


async def _call_intelligence_search(
    extracted: Dict[str, Any],
    max_results: int = 50,
) -> Dict[str, Any]:
    """Call the intelligence service free-search and return results.

    This is a best-effort enrichment step that runs before trainer emails are sent.
    """
    domain = (extracted.get("technology_needed") or extracted.get("technology") or extracted.get("domain") or "")
    location = extracted.get("client_company") or ""
    payload = {"domain": domain, "location": location or "", "max_results": max_results, "save_leads": True}
    try:
        async with httpx.AsyncClient(timeout=90) as client:
            r = await _post_with_local_fallback(
                client,
                "http://intelligence-service:8005/api/v1/intelligence/trainers/search",
                json=payload,
            )
            if r.status_code < 400:
                return r.json()
    except Exception:
        logger.exception("Intelligence free-search call failed for domain=%s", domain)
    return {"domain": domain, "location": location, "found": 0, "profiles": []}


async def _create_requirement_via_core_or_db(
    db: AsyncIOMotorDatabase,
    payload: Dict[str, Any],
) -> Dict[str, Any]:
    try:
        async with httpx.AsyncClient(timeout=90) as client:
            response = await _post_with_local_fallback(client, f"{CORE_API_URL}/api/v1/requirements", json=payload)
            response.raise_for_status()
            return response.json()
    except Exception as exc:
        logger.warning("Core API requirement creation failed; falling back to direct DB insert: %s", exc)

    now = _now()
    doc = dict(payload)
    req_id = _clean(doc.get("requirement_id")) or f"REQ-{uuid.uuid4().hex[:8].upper()}"
    doc.update({
        "requirement_id": req_id,
        "created_at": now,
        "updated_at": now,
    })
    await db["requirements"].update_one(
        {"requirement_id": req_id},
        {
            "$setOnInsert": doc,
        },
        upsert=True,
    )
    return {
        "success": True,
        "requirement_id": req_id,
        "shortlist": {},
        "requirement": doc,
        "created_via": "email_service_db_fallback",
    }


async def _start_trainer_search_after_client_reply(
    db: AsyncIOMotorDatabase,
    email_doc: Dict[str, Any],
) -> Dict[str, Any]:
    extracted = email_doc.get("extracted") or {}
    if not extracted:
        extracted = _extract_requirement_from_email(
            subject=email_doc.get("subject") or "",
            body=email_doc.get("clean_body") or email_doc.get("raw_body") or email_doc.get("body") or "",
            sender_email=email_doc.get("from_email") or "",
            sender_name=email_doc.get("from_name") or "",
        )

    requirement_result = await _create_requirement(
        email_doc,
        extracted,
        db,
        reuse_existing_client_requirement=_is_reply_thread(email_doc.get("subject") or "", email_doc),
    )
    if requirement_result.get("deleted"):
        deleted_requirement_id = requirement_result.get("deleted_requirement_id") or email_doc.get("requirement_id") or ""
        now = _now()
        await db["client_emails"].update_one(
            {"email_id": email_doc.get("email_id")},
            {
                "$set": {
                    "status": "deleted",
                    "reply_status": "deleted",
                    "deleted": True,
                    "deleted_requirement_id": deleted_requirement_id,
                    "processed": True,
                    "processed_at": now,
                    "updated_at": now,
                },
                "$unset": {"requirement_id": ""},
            },
        )
        return {"requirement_id": "", "reason": "requirement_deleted", "status": "deleted"}
    requirement_id = requirement_result.get("requirement_id")
    if not requirement_id:
        raise RuntimeError("No requirement_id available for trainer automation")

    send_result = await _send_initial_trainer_mail(requirement_id, extracted)
    sent_count = _safe_int(send_result.get("sent"), 0)
    automation_update = _trainer_automation_update(send_result)
    trainer_automation_started = automation_update.get("trainer_automation_status") in {"started", "shortlist1_handoff"}
    return {
        "requirement_id": requirement_id,
        "requirement_created": True,
        **automation_update,
        "mail_automation": send_result,
        "status": "auto_sent" if sent_count > 0 or trainer_automation_started else "trainer_email_failed",
    }


async def _create_revised_lab_cost_attachment(
    db: AsyncIOMotorDatabase,
    requirement: Dict[str, Any],
    lab_context: Dict[str, Any],
    generation_mode: str = "template",
    source_agenda: Optional[Dict[str, Any]] = None,
) -> Optional[Dict[str, Any]]:
    """Build a lab-cost workbook from the saved ToC and latest client inputs."""
    known = lab_context.get("known_inputs") or {}
    from shared.lab_cost_inputs import validate_lab_cost_inputs
    assumptions = {
        "participant_count": known.get("participant_count") or requirement.get("participant_count"),
        # A client-provided duration always wins.  When it is absent, use the
        # agreed standard baseline so the handoff can include a lab estimate.
        "hours_per_day": known.get("lab_hours_per_day") or known.get("hours_per_day") or requirement.get("lab_hours_per_day") or 3,
        "cloud_provider": known.get("cloud_provider") or requirement.get("cloud_provider"),
        "cloud_region": known.get("cloud_region") or requirement.get("cloud_region"),
        "fx_rate": known.get("fx_rate") or requirement.get("fx_rate"),
        "lab_support_per_participant": known.get("lab_support_per_participant", requirement.get("lab_support_per_participant")),
    }
    providers = [value.strip().lower() for value in re.split(r"\s+(?:and|&)\s+", str(assumptions["cloud_provider"] or "")) if value.strip()]
    regions = dict(known.get("cloud_regions") or requirement.get("cloud_regions") or {})
    if len(providers) == 1:
        regions[providers[0]] = assumptions["cloud_region"]
    checked_assumptions = []
    try:
        # FX is refreshed by the pricing service; it is not information a
        # client should have to supply for a standalone lab-cost enquiry.
        for provider in providers:
            checked_assumptions.append(validate_lab_cost_inputs({
                **assumptions, "cloud_provider": provider, "cloud_region": regions.get(provider),
            }, require_fx=False))
    except (ValueError, TypeError) as exc:
        logger.warning("Lab-cost workbook withheld: %s", exc)
        return None
    if not checked_assumptions:
        return None
    participants = checked_assumptions[0]["participant_count"]
    hours = checked_assumptions[0]["hours_per_day"]
    duration = _safe_float(known.get("duration_days") or requirement.get("duration_days"), 0)
    if duration <= 0:
        logger.warning("Lab-cost workbook withheld: confirm lab duration")
        return None
    sample_quote = known.get("participant_count_source") == "default"
    if duration > 30 and not sample_quote:
        # The lab-cost workbook covers 1 to 30 training days; do not generate a ToC it cannot price.
        logger.warning("Lab-cost workbook withheld: %s training days exceed the 30-day workbook", duration)
        return None
    technology = _clean(requirement.get("technology_needed") or requirement.get("technology") or requirement.get("domain"))
    if not technology:
        return None
    # Price the approved/saved day-wise ToC when it exists. Regenerating a
    # generic ToC here can silently change its topics and make the workbook
    # disagree with the ToC already shared with the client.
    toc = (source_agenda or {}).get("toc")
    requirement_id = _clean(requirement.get("requirement_id"))
    if requirement_id and not toc:
        from shared.lab_cost_inputs import saved_lab_agenda
        saved_toc = await saved_lab_agenda(db, requirement, duration)
        if isinstance((saved_toc or {}).get("toc"), dict) and saved_toc["toc"].get("days"):
            toc = saved_toc["toc"]

    toc_payload = {
        "domain": technology,
        "duration_days": duration,
        "mode": _clean(requirement.get("mode") or "Online"),
        "audience_level": _clean(requirement.get("audience_level") or ""),
        "training_dates": _clean(requirement.get("training_dates") or requirement.get("preferred_dates") or ""),
        "requirement_id": requirement.get("requirement_id") or "",
        "generation_mode": "ai" if _clean(generation_mode).lower() == "ai" else "template",
        "custom_topics": _clean(requirement.get("toc_or_topics") or requirement.get("topics") or requirement.get("custom_topics")),
    }
    try:
        async with httpx.AsyncClient(timeout=90) as client:
            if toc is None:
                toc_response = await _post_with_local_fallback(
                    client, f"{CURRICULUM_SERVICE_URL}/api/v1/toc/generate", json=toc_payload,
                )
                if toc_response.status_code >= 400:
                    logger.error("Lab-cost TOC generation failed: %s", toc_response.text[:300])
                    return None
                toc = (toc_response.json() or {}).get("toc_data") or (toc_response.json() or {}).get("toc")
                if not isinstance(toc, dict):
                    return None
            from shared.lab_cost_inputs import lab_quote_scope, current_quote_expiry
            lab_toc, participants, hours = lab_quote_scope(
                toc, None if sample_quote else participants,
                None if known.get("hours_per_day_source") == "default" else hours)
            if source_agenda is not None:
                source_agenda["toc"] = toc
            expiries = []
            workbooks = []
            for provider_assumptions in checked_assumptions:
                workbook_response = await _post_with_local_fallback(
                    client,
                    f"{DOCUMENT_SERVICE_URL}/api/v1/documents/excel/toc/lab-cost",
                    # Standalone requests are client deliverables generated
                    # from their supplied scope. Draft export keeps the
                    # automated estimate independent of internal ToC review.
                    json={
                        "toc": lab_toc,
                        "draft": True,
                        "assumptions": {
                            **provider_assumptions,
                            "hours_per_day": hours,
                            "sample_quote": sample_quote,
                            "include_default_hour_options": False,
                            "request_summary": {
                                "request_id": requirement.get("requirement_id"),
                                "client_name": requirement.get("client_name") or "Client",
                                "technology": technology,
                                "scope": _clean(requirement.get("toc_or_topics") or requirement.get("topics") or requirement.get("custom_topics"))[:600],
                                "duration_days": 1 if sample_quote else duration,
                                "training_dates": _clean(requirement.get("training_dates") or requirement.get("preferred_dates")),
                                "participant_count": participants,
                                "hours_per_day": hours,
                                "cloud_provider": provider_assumptions.get("cloud_provider"),
                                "cloud_region": provider_assumptions.get("cloud_region"),
                                "mode": _clean(requirement.get("mode") or "Online"),
                            },
                        },
                    },
                )
                if workbook_response.status_code >= 400 or not workbook_response.content:
                    logger.error("Revised lab-cost workbook generation failed: %s", workbook_response.text[:300])
                    return None
                expiries.append(current_quote_expiry(workbook_response.headers))
                workbooks.append((
                    provider_assumptions["cloud_provider"],
                    workbook_response.content,
                    str(workbook_response.headers.get("X-Lab-Cost-Review-Required", "false")).lower() == "true",
                    workbook_response.headers.get("X-Lab-Cost-Review-Reason", ""),
                    float(workbook_response.headers.get("X-Lab-Cost-Final-INR") or 0),
                ))
            if len(workbooks) == 1:
                workbook_content = workbooks[0][1]
            else:
                combined = await _post_with_local_fallback(client, f"{DOCUMENT_SERVICE_URL}/api/v1/documents/excel/toc/lab-cost/combine", json={"estimates": [{"provider": item[0], "content_base64": base64.b64encode(item[1]).decode()} for item in workbooks]})
                if combined.status_code >= 400 or not combined.content:
                    return None
                workbook_content = combined.content
            review_required = any(item[2] for item in workbooks)
            review_reasons = sorted({item[3] for item in workbooks if item[2] and item[3]})
        return {
            "filename": f"{technology} - Lab Cost Estimate ({' + '.join(provider.upper() for provider in providers)}, {participants} participants).xlsx",
            "content_base64": base64.b64encode(workbook_content).decode(),
            "subtype": "vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "quote_valid_until": min(expiries),
            "sample_quote": sample_quote,
            "lab_hours_per_day": hours,
            "pricing_review_required": review_required,
            "pricing_review_reasons": review_reasons,
            "client_lab_amount": round(sum(item[4] for item in workbooks), 2),
        }
    except Exception:
        logger.exception("Failed to create revised lab-cost workbook")
        return None


async def _create_standalone_toc_attachments(
    *,
    technology: str,
    duration_days: int,
    mode: str = "Online",
    topics: str = "",
    client_notes: str = "",
    generation_mode: str = "template",
    toc_data: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, str]]:
    """Build the day-wise ToC workbook and its PDF course outline.

    Returns [] when the ToC cannot be made. The workbook is required; the PDF
    is added when it renders, and its failure never blocks the workbook.
    """
    technology = _clean(technology)
    days = _safe_int(duration_days, 0)
    if not technology or (days <= 0 and not toc_data):
        return []
    try:
        async with httpx.AsyncClient(timeout=90) as client:
            if toc_data is None:
                toc_response = await _post_with_local_fallback(
                    client,
                    f"{CURRICULUM_SERVICE_URL}/api/v1/toc/generate",
                    json={
                        "domain": technology,
                        "duration_days": max(1, days),
                        "mode": mode or "Online",
                        "generation_mode": "ai" if _clean(generation_mode).lower() == "ai" else "template",
                        "custom_topics": topics,
                        "client_notes": client_notes[:4000],
                    },
                )
                toc_response.raise_for_status()
                toc_data = (toc_response.json() or {}).get("toc_data") or {}
            workbook_response = await _post_with_local_fallback(
                client,
                f"{DOCUMENT_SERVICE_URL}/api/v1/documents/excel/toc",
                json={"toc": toc_data},
            )
            workbook_response.raise_for_status()
            if not workbook_response.content:
                return []
            files = [{
                "filename": f"{technology} - Training ToC.xlsx",
                "content_base64": base64.b64encode(workbook_response.content).decode(),
                "subtype": "vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            }]
            try:
                pdf_response = await _post_with_local_fallback(
                    client,
                    f"{CURRICULUM_SERVICE_URL}/api/v1/toc/generate-pdf",
                    json={"toc": toc_data},
                )
                if pdf_response.status_code == 200 and pdf_response.content.startswith(b"%PDF"):
                    files.append({
                        "filename": f"{technology} - Course Outline.pdf",
                        "content_base64": base64.b64encode(pdf_response.content).decode(),
                        "subtype": "pdf",
                    })
                else:
                    logger.warning("ToC course-outline PDF unavailable for %s (%s)", technology, pdf_response.status_code)
            except Exception:
                logger.warning("ToC course-outline PDF failed for %s; sending the workbook only", technology, exc_info=True)
        return files
    except Exception:
        logger.exception("Standalone ToC workbook failed for %s", technology)
        return []


async def _bundle_slot_delivery_files(
    db: AsyncIOMotorDatabase,
    email_doc: Dict[str, Any],
    subject: str,
    latest_message_body: str,
    lab_requirement_probe: Dict[str, Any],
) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    """Attach a ToC and/or lab workbook to the interview mail instead of sending another one."""
    if not email_doc.get("requirement_id"):
        return email_doc, []
    asks_lab = _is_lab_cost_inquiry(subject, latest_message_body)
    asks_toc = _is_toc_only_inquiry(subject, latest_message_body)
    if not asks_lab and not asks_toc:
        return email_doc, []
    from app.routes.inbox_actions import _lab_request_context

    files: List[Dict[str, Any]] = []
    lab_extracted = _merge_existing_requirement_context(lab_requirement_probe, email_doc)
    lab_extracted = await _merge_requirement_record_context(db, lab_extracted, email_doc["requirement_id"])
    requirement = await db["requirements"].find_one({"requirement_id": email_doc["requirement_id"]}, {"_id": 0}) or {}
    source_agenda = {}
    if asks_lab:
        slot_lab_context = _lab_request_context(latest_message_body, lab_extracted)
        known = slot_lab_context.get("known_inputs") or {}
        await db["requirements"].update_one(
            {"requirement_id": email_doc["requirement_id"]},
            {"$set": {
                **({"participant_count": known["participant_count"]} if known.get("participant_count_source") == "client" else {}),
                **({"lab_hours_per_day": known["hours_per_day"]} if known.get("hours_per_day_source") == "client" else {}),
                "cloud_provider": known.get("cloud_provider") or "AWS",
                "lab_cost_requested": True,
                "lab_cost_status": "inputs_received",
                "updated_at": _now(),
            }},
        )
        requirement = await db["requirements"].find_one({"requirement_id": email_doc["requirement_id"]}, {"_id": 0}) or requirement
        lab_file = await _create_revised_lab_cost_attachment(db, requirement, slot_lab_context, source_agenda=source_agenda)
        if lab_file:
            files.append(lab_file)
    toc_files: List[Dict[str, str]] = []
    if asks_toc:
        toc_files = await _create_standalone_toc_attachments(
            toc_data=source_agenda.get("toc"),
            technology=_clean(requirement.get("technology_needed") or requirement.get("technology") or requirement.get("domain")),
            duration_days=_safe_int(requirement.get("duration_days"), 0),
            mode=_clean(requirement.get("mode") or "Online"),
            topics=_clean(requirement.get("toc_or_topics") or requirement.get("topics") or ""),
            client_notes=latest_message_body,
            generation_mode="ai" if await _global_ai_wording_enabled(db) else "template",
        )
        files.extend(toc_files)
    if not files:
        return email_doc, []
    has_toc = bool(toc_files)
    has_lab = len(files) > len(toc_files)
    if has_toc and has_lab:
        note = "Please find the day-wise ToC and the lab-cost estimate attached with this interview confirmation."
    elif has_lab:
        note = "Please find the lab-cost estimate attached. It uses the participant count and lab-access hours from this mail and follows the current training dates and ToC."
    else:
        note = "Please find the day-wise ToC attached with this interview confirmation."
    return {**email_doc, "bundled_client_note": note, "bundled_client_attachments": files}, files


def _lab_cost_template_reply(subject: str, sender_name: str, known: Dict[str, Any]) -> Dict[str, str]:
    """Client-facing lab-cost acknowledgement in Annapurna's voice."""
    noted = []
    missing = []
    for key, label in (
        ("cloud_provider", "cloud provider"),
        ("participant_count", "participant count"),
        ("duration_days", "lab-access days"),
        ("hours_per_day", "lab-access hours per day"),
    ):
        value = known.get(key)
        if value not in (None, "", 0):
            noted.append(f"{label}: {value}")
        else:
            missing.append(label)
    noted_text = ("We have noted " + ", ".join(noted) + ". ") if noted else ""
    if missing:
        reply = render_delivery_reply(
            client_name=sender_name,
            subject=subject,
            lab_requested=True,
            missing_lab=", ".join(missing),
            closing_note=(noted_text + "The estimate follows once those inputs are confirmed.").strip(),
        )
    else:
        reply = render_delivery_reply(
            client_name=sender_name,
            subject=subject,
            lab_requested=True,
            lab_attached=True,
            lab_sentence=(noted_text + "The estimate will be prepared after the lab scope and pricing inputs are checked.").strip(),
        )
    return {"subject": reply["subject"], "body": reply["body"]}


async def _recover_client_slot_reply_context(
    db: AsyncIOMotorDatabase,
    email_doc: Dict[str, Any],
) -> Dict[str, Any]:
    """Recover the handoff context when a Gmail reply has no usable thread IDs.

    Some mail clients strip ``In-Reply-To`` / ``References`` headers.  A client
    can still reply with an exact offered date and time, so failing to attach
    that reply to the most recent *sent* client-slots handoff leaves the
    interview permanently at "Slot Booked".  This fallback is deliberately
    narrow: it only applies to an explicit selection from the same recipient.
    """
    if _clean(email_doc.get("source_outbound_mail_type")):
        return email_doc

    sender_email = _email_address(email_doc.get("from_email") or email_doc.get("sender") or "")
    reply_text = (
        email_doc.get("classification_body")
        or email_doc.get("clean_body")
        or email_doc.get("raw_body")
        or email_doc.get("body")
        or ""
    )
    slot_selection = _slot_confirmation_intent(reply_text) in {
        "selected_slot_number", "selected_slot_details", "selected_slot",
    }
    # Mobile and webmail replies regularly omit In-Reply-To/References. A
    # clear trainer-selection response needs the same handoff recovery as a
    # slot response; otherwise the selection parser sees no requirement or
    # trainer ID and leaves the pipeline unchanged.
    trainer_selection = bool(re.search(
        r"\b(?:we\s+(?:have\s+)?selected|he\s+is\s+selected|she\s+is\s+selected|"
        r"trainer\s+is\s+selected|selected\s+the\s+trainer|you\s+have\s+been\s+selected|"
        r"trainer\s+selected|finali[sz]ed\s+(?:this|the)?\s*trainer|"
        r"go\s+ahead\s+with\s+(?:this|the)?\s*trainer)\b",
        _strip_quoted_email_history(reply_text),
        flags=re.IGNORECASE,
    ))
    if not sender_email or not (slot_selection or trainer_selection):
        return email_doc

    candidate = await db["email_logs"].find_one(
        {
            "direction": "outbound",
            "status": "sent",
        "mail_type": "client_slots",
            "requirement_id": {"$exists": True, "$nin": ["", None]},
            "trainer_id": {"$exists": True, "$nin": ["", None]},
            "$or": [
                {"recipient": {"$regex": f"^{re.escape(sender_email)}$", "$options": "i"}},
                {"to_email": {"$regex": f"^{re.escape(sender_email)}$", "$options": "i"}},
            ],
        },
        {"_id": 0, "email_id": 1, "requirement_id": 1, "trainer_id": 1, "trainer_name": 1, "recipient_name": 1},
        sort=[("created_at", -1)],
    )
    if not candidate:
        return email_doc

    recovered = {
        "requirement_id": candidate.get("requirement_id") or "",
        "trainer_id": candidate.get("trainer_id") or "",
        "trainer_name": candidate.get("trainer_name") or candidate.get("recipient_name") or "",
        "source_outbound_email_id": candidate.get("email_id") or "",
        "source_outbound_mail_type": "client_slots",
        "updated_at": _now(),
    }
    if email_doc.get("email_id"):
        await db["client_emails"].update_one({"email_id": email_doc["email_id"]}, {"$set": recovered})
        await db["email_logs"].update_one({"email_id": email_doc["email_id"]}, {"$set": recovered})
    logger.info(
        "Recovered client handoff context for %s: %s/%s",
        sender_email,
        recovered["requirement_id"],
        recovered["trainer_id"],
    )
    return {**email_doc, **recovered}


async def _process_client_requirement_email(
    db: AsyncIOMotorDatabase,
    email_doc: Dict[str, Any],
    force_new_requirement: bool = False,
) -> Dict[str, Any]:
    if force_new_requirement and email_doc.get("email_id"):
        await db["deleted_requirements"].delete_many({"source_email_id": email_doc.get("email_id")})

    sender_email = email_doc.get("from_email") or email_doc.get("sender") or ""
    if not force_new_requirement and _is_obvious_non_client_email(
        sender_email,
        email_doc.get("subject") or "",
        email_doc.get("clean_body") or email_doc.get("raw_body") or email_doc.get("body") or "",
    ):
        now = _now()
        await db["client_emails"].update_one(
            {"email_id": email_doc.get("email_id")},
            {"$set": {
                "processed": True,
                "processed_at": now,
                "status": "ignored",
                "reply_status": "ignored",
                "auto_send_eligible": False,
                "auto_send_ready": False,
                "auto_send_block_reason": "Automated or no-reply sender",
                "updated_at": now,
            }},
        )
        return {"processed": True, "email_id": email_doc.get("email_id"), "status": "ignored", "reason": "automated_sender"}

    # TOC-correction messages are exceptional follow-ups to an already-sent
    # Mail 1. Their replies must not be interpreted as fresh client requests or
    # trigger another trainer template. Hold them for a human to review.
    if _clean(email_doc.get("source_outbound_mail_type")).lower() == "mail1_toc_correction":
        now = _now()
        update = {
            "processed": True,
            "processed_at": now,
            "status": "needs_manual_review",
            "reply_status": "needs_manual_review",
            "office_mail_category": "trainer_reply",
            "classification_reason": "trainer_reply_to_toc_correction",
            "auto_send_candidate": False,
            "auto_send_eligible": False,
            "auto_send_ready": False,
            "updated_at": now,
        }
        await db["client_emails"].update_one({"email_id": email_doc.get("email_id")}, {"$set": update})
        return {
            "processed": True,
            "email_id": email_doc.get("email_id"),
            "status": "needs_manual_review",
            "reason": "trainer_reply_to_toc_correction",
        }

    deleted_source_clauses: List[Dict[str, Any]] = []
    if email_doc.get("email_id"):
        deleted_source_clauses.append({"source_email_id": email_doc.get("email_id")})
    inbound_message_id = _clean(email_doc.get("gmail_message_id") or email_doc.get("latest_gmail_message_id") or "")
    if inbound_message_id:
        deleted_source_clauses.extend([
            {"gmail_message_id": inbound_message_id},
            {"latest_gmail_message_id": inbound_message_id},
            {"thread_message_ids": inbound_message_id},
        ])
    inbound_thread_id = _clean(email_doc.get("gmail_thread_id") or email_doc.get("thread_id") or "")
    if inbound_thread_id:
        deleted_source_clauses.append({"gmail_thread_id": inbound_thread_id})
    deleted_source = None
    if deleted_source_clauses and not force_new_requirement:
        deleted_source = await db["deleted_requirements"].find_one(
            {"$or": deleted_source_clauses},
            {"_id": 0, "requirement_id": 1, "deleted_at": 1},
        )

    if (email_doc.get("deleted") is True or deleted_source) and not force_new_requirement:
        now = _now()
        deleted_requirement_id = (
            email_doc.get("deleted_requirement_id")
            or (deleted_source or {}).get("requirement_id")
            or email_doc.get("requirement_id")
            or ""
        )
        update_doc = {
            "$set": {
                "processed": True,
                "processed_at": now,
                "status": "deleted",
                "reply_status": "deleted",
                "deleted": True,
                "deleted_at": email_doc.get("deleted_at") or (deleted_source or {}).get("deleted_at") or now,
                "pending_trainer_automation": False,
                "client_authorized_trainer_search": False,
                "updated_at": now,
            },
            "$unset": {"requirement_id": ""},
        }
        if deleted_requirement_id:
            update_doc["$set"]["deleted_requirement_id"] = deleted_requirement_id
        await db["client_emails"].update_one({"email_id": email_doc.get("email_id")}, update_doc)
        return {
            "processed": True,
            "email_id": email_doc.get("email_id"),
            "reason": "deleted",
            "status": "deleted",
        }

    if not _is_today_or_newer(email_doc):
        now = _now()
        extracted = email_doc.get("extracted") or {
            "confidence": 0,
            "is_training_request": False,
            "direct_request_language": False,
            "is_non_client_email": False,
            "extraction_method": "skipped_before_today_cutoff",
        }
        await db["client_emails"].update_one(
            {"email_id": email_doc.get("email_id")},
            {"$set": {
                "processed": True,
                "processed_at": now,
                "status": "ignored",
                "reply_status": "ignored",
                "auto_send_eligible": False,
                "confidence": extracted.get("confidence", 0),
                "auto_send_confidence": extracted.get("confidence", 0),
                "extracted": extracted,
                "classification_reason": "ignored_before_today_cutoff",
                "updated_at": now,
            }},
        )
        return {
            "processed": True,
            "email_id": email_doc.get("email_id"),
            "reason": "ignored_before_today_cutoff",
            "status": "ignored",
        }

    subject = email_doc.get("subject") or ""
    body = email_doc.get("clean_body") or email_doc.get("raw_body") or email_doc.get("body") or ""
    # Header-less replies are common in mobile clients.  Recover their exact
    # client-slots handoff before deciding whether this is a generic request.
    # An explicit inbox recreation is a new requirement and must not inherit a
    # historical slot thread merely because the sender address is shared.
    if not force_new_requirement:
        email_doc = await _recover_client_slot_reply_context(db, email_doc)
    now = _now()
    trainer_doc = None
    settings = await _auto_send_settings(db)
    sender_email = _email_address(email_doc.get("from_email") or email_doc.get("sender") or "")
    if sender_email and sender_email in set(settings.get("mailbox_addresses") or []):
        update = {
            "processed": True,
            "processed_at": now,
            "status": "ignored",
            "reply_status": "ignored",
            "auto_send_eligible": False,
            "auto_send_candidate": False,
            "auto_send_ready": False,
            "auto_send_confidence": 0,
            "auto_send_threshold": settings["threshold"],
            "auto_send_block_reason": "own_mailbox_sender",
            "classification_reason": "ignored_own_mailbox_sender",
            "updated_at": now,
        }
        await db["client_emails"].update_one({"email_id": email_doc.get("email_id")}, {"$set": update})
        return {
            "processed": True,
            "email_id": email_doc.get("email_id"),
            "reason": "ignored_own_mailbox_sender",
            "status": "ignored",
        }

    # Never infer a new lab-cost request from quoted thread history. In
    # particular, a client choosing an interview slot quotes the earlier
    # profile/ToC email, which can itself mention lab costs.
    latest_message_body = _strip_quoted_email_history(body) or body
    linked_trainer_thread = _is_linked_trainer_thread(email_doc)

    # Before proposal-batch detection was added, a client message requesting a
    # ToC together with commercials and cloud lab cost could be completed as a
    # standalone ToC reply. The client has already received that reply, so
    # recover the requirement without sending another email. The marker keeps
    # this correction idempotent and excludes ordinary ToC-only messages.
    if (
        not email_doc.get("requirement_id")
        and email_doc.get("classification_reason") == "toc_only_request"
        and not email_doc.get("proposal_requirement_recovery_attempted")
    ):
        recovery_extracted = _extract_requirement_from_email(
            subject=subject,
            body=latest_message_body,
            sender_email=sender_email,
            sender_name=email_doc.get("from_name") or "",
        )
        is_misclassified_proposal = bool(
            recovery_extracted.get("is_training_request")
            and recovery_extracted.get("direct_request_language")
            and _has_training_domain(recovery_extracted)
            and _requirement_flow_from_email(recovery_extracted, latest_message_body) == "proposal"
            and not _is_toc_only_inquiry(subject, latest_message_body)
        )
        if is_misclassified_proposal:
            requirement_result = await _create_requirement(
                email_doc,
                recovery_extracted,
                db,
                force_new_requirement=True,
            )
            requirement_id = requirement_result.get("requirement_id")
            recovery_now = _now()
            recovery_update = {
                "proposal_requirement_recovery_attempted": True,
                "proposal_requirement_recovered_at": recovery_now,
                "updated_at": recovery_now,
            }
            if requirement_id:
                recovery_update.update({
                    "requirement_id": requirement_id,
                    "processed": True,
                    "status": "auto_sent",
                    "reply_status": "sent",
                    "classification_reason": "proposal_requirement_recovered_after_toc_only_reply",
                })
            else:
                recovery_update.update({
                    "status": "needs_manual_review",
                    "reply_status": "needs_manual_review",
                    "auto_send_error": "Proposal requirement recovery could not create a requirement",
                })
            await db["client_emails"].update_one(
                {"email_id": email_doc.get("email_id")}, {"$set": recovery_update},
            )
            return {
                "processed": bool(requirement_id),
                "email_id": email_doc.get("email_id"),
                "requirement_id": requirement_id or "",
                "status": recovery_update["status"],
                "reason": "proposal_requirement_recovered_after_toc_only_reply",
            }

    # Questions from a trainer must be resolved without changing shortlist
    # state. This has to run before the content-only and Mail 1 handlers:
    # otherwise a ToC doubt is treated as a client ToC request, while any
    # other non-decline reply is treated as acceptance and triggers Step 2.
    if _is_linked_trainer_question(email_doc, subject, latest_message_body):
        question_doc = {
            **email_doc,
            "from_email": sender_email or email_doc.get("from_email") or email_doc.get("sender") or "",
            "classification_body": latest_message_body,
            "email_classification": {"person_type": "trainer", "scenario": "trainer_general_question"},
            "office_mail_category": "trainer_general_question",
        }
        reference_reply = _approved_question_reply(email_doc.get("from_name") or "Trainer")
        reference_reply["subject"] = f"Re: {subject}" if subject and not subject.lower().startswith("re:") else (subject or "Re: Training Clarification")
        try:
            question_result = await _handle_trainer_general_question(db, question_doc, reference_reply)
        except Exception as exc:
            logger.exception("Early trainer question resolution failed for %s", email_doc.get("email_id"))
            question_result = {"attempted": True, "success": False, "error": str(exc)}
        if question_result.get("attempted"):
            question_status = "auto_sent" if question_result.get("success") else "pending_retry"
            answer_body = _clean(question_result.get("answer"))
            question_update = {
                "processed": bool(question_result.get("success")),
                "processed_at": _now() if question_result.get("success") else None,
                "status": question_status,
                "reply_status": question_status,
                "email_classification": question_doc["email_classification"],
                "office_mail_category": "trainer_general_question",
                "classification_reason": "trainer_question_resolution_before_pipeline",
                "reply_template_key": "trainer_record_reply" if answer_body else "trainer_question_resolution",
                "question_resolution": question_result,
                "auto_send_candidate": False,
                "auto_send_eligible": False,
                "auto_send_ready": False,
                "updated_at": _now(),
            }
            if answer_body:
                question_update.update({
                    "generated_reply": {
                        "subject": question_result.get("answer_subject") or reference_reply.get("subject") or "",
                        "body": answer_body,
                    },
                    "ai_reply": answer_body,
                    "draft_reply": answer_body,
                })
            await db["client_emails"].update_one(
                {"email_id": email_doc.get("email_id")},
                {"$set": question_update},
            )
            log_identity = []
            if email_doc.get("gmail_message_id"):
                log_identity.append({"gmail_message_id": email_doc.get("gmail_message_id")})
            if email_doc.get("email_id"):
                log_identity.append({"email_id": email_doc.get("email_id")})
            if log_identity:
                await db["email_logs"].update_one(
                    {"$or": log_identity},
                    {"$set": {
                        "processed": bool(question_result.get("success")),
                        "reply_status": question_status,
                        "person_type": "trainer",
                        "scenario": "trainer_general_question",
                        "office_mail_category": "trainer_general_question",
                        "classification_reason": "trainer_question_resolution_before_pipeline",
                        "updated_at": _now(),
                    }},
                )
            return {
                "processed": bool(question_result.get("success")),
                "email_id": email_doc.get("email_id"),
                "reason": "trainer_question_resolution_before_pipeline",
                "status": question_status,
                "question_resolution": question_result,
            }

    lab_requirement_probe: Dict[str, Any] = {}
    if _is_lab_cost_inquiry(subject, latest_message_body):
        lab_requirement_probe = _extract_requirement_from_email(
            subject=subject,
            body=latest_message_body,
            sender_email=sender_email,
            sender_name=email_doc.get("from_name") or "",
        )
    # A standalone request for lab cost (even with a domain, ToC or listed
    # topics) is its own service flow. It must never send Mail 1 or search for
    # trainers unless the client explicitly also asked for a trainer.
    lab_email_is_new_training_requirement = bool(
        lab_requirement_probe.get("is_training_request")
        and lab_requirement_probe.get("direct_request_language")
        and _has_training_domain(lab_requirement_probe)
        and not _is_reply_thread(subject, email_doc)
        and not _is_lab_cost_only_inquiry(subject, latest_message_body)
    )

    # A reply to the client-slots email can include both the chosen interview
    # time and lab-cost details.  The interview confirmation must take
    # priority; otherwise the lab handler returns early and neither side gets
    # the meeting link.
    if (
        _is_lab_cost_inquiry(subject, latest_message_body)
        and not linked_trainer_thread
        and not lab_email_is_new_training_requirement
        and str(email_doc.get("source_outbound_mail_type") or "").strip() != "client_slots"
    ):
        from app.routes.inbox_actions import _build_lab_reference_reply, _lab_request_context

        extracted = _merge_existing_requirement_context(lab_requirement_probe, email_doc)
        # Standalone lab-cost enquiries are deliberately separate from
        # requirements/shortlists.  Carry their prior inputs across the
        # client's reply so answering one missing question can complete the
        # quote instead of starting the discovery again.
        lab_thread_id = _clean(email_doc.get("gmail_thread_id") or email_doc.get("thread_id"))
        previous_lab_query: Dict[str, Any] = {"client_email": sender_email}
        if lab_thread_id:
            previous_lab_query["gmail_thread_id"] = lab_thread_id
        previous_lab_request = await db["lab_cost_requests"].find_one(
            previous_lab_query, {"_id": 0}, sort=[("updated_at", -1)],
        )
        if previous_lab_request:
            for field in (
                "technology_needed", "technology", "domain", "duration_days",
                "participant_count", "hours_per_day", "lab_hours_per_day",
                "cloud_provider", "cloud_region", "mode", "topics", "custom_topics",
            ):
                if extracted.get(field) in (None, "", [], {}) and previous_lab_request.get(field) not in (None, "", [], {}):
                    extracted[field] = previous_lab_request[field]
        extracted = await _merge_requirement_record_context(db, extracted, email_doc.get("requirement_id"))
        lab_context = _lab_request_context(latest_message_body, extracted)
        asks_toc = _is_toc_only_inquiry(subject, latest_message_body)
        content_generation_mode = "ai" if await _global_ai_wording_enabled(db) else "template"
        # A lab-cost follow-up in an active trainer/interview thread updates
        # the requirement.  Do not send another generic question: the revised
        # estimate belongs with the interview-link email if the client asked
        # for lab cost.
        if email_doc.get("requirement_id"):
            known = lab_context.get("known_inputs") or {}
            lab_update = {
                **({"lab_hours_per_day": known["hours_per_day"]} if known.get("hours_per_day_source") == "client" else {}),
                "cloud_provider": known.get("cloud_provider") or "AWS",
                "lab_cost_requested": True,
                "lab_cost_status": "inputs_received",
                "updated_at": _now(),
            }
            if known.get("participant_count_source") == "client":
                lab_update["participant_count"] = known.get("participant_count")
            await db["requirements"].update_one(
                {"requirement_id": email_doc["requirement_id"]},
                {"$set": lab_update},
            )
            requirement = await db["requirements"].find_one(
                {"requirement_id": email_doc["requirement_id"]}, {"_id": 0},
            ) or {**extracted, **lab_update, "requirement_id": email_doc["requirement_id"]}
            # Generate from the exact saved ToC plus the latest client inputs.
            # A message must only claim an attachment when this succeeds.
            source_agenda = {}
            attachment = await _create_revised_lab_cost_attachment(db, requirement, lab_context, source_agenda=source_agenda)
            if attachment:
                technology = _clean(requirement.get("technology_needed") or requirement.get("technology") or requirement.get("domain") or "the training")
                participants = known.get("participant_count") or requirement.get("participant_count") or 1
                hours = attachment["lab_hours_per_day"]
                toc_attachments: List[Dict[str, str]] = []
                if asks_toc:
                    toc_attachments = await _create_standalone_toc_attachments(
                        toc_data=source_agenda["toc"],
                        technology=technology,
                        duration_days=_safe_int(requirement.get("duration_days"), 0),
                        mode=_clean(requirement.get("mode") or "Online"),
                        topics=_clean(requirement.get("toc_or_topics") or requirement.get("topics") or requirement.get("custom_topics")),
                        client_notes=latest_message_body,
                        generation_mode=content_generation_mode,
                    )
                delivery_files = [attachment] + toc_attachments
                reply = render_delivery_reply(
                    client_name=email_doc.get("from_name") or "",
                    subject=subject,
                    technology=technology,
                    toc_requested=asks_toc,
                    lab_requested=True,
                    toc_attached=bool(toc_attachments),
                    lab_attached=True,
                    lab_sentence=(
                        f"Please find the lab-cost estimate attached for {participants} participant(s), "
                        f"with {hours} hours of lab access per day. This estimate can be revised once your final usage is known."
                    ),
                )
                send_result = await _send_client_auto_reply(
                    db,
                    {**email_doc, "from_email": sender_email},
                    reply,
                    requirement_id=email_doc["requirement_id"],
                    attachments=delivery_files,
                    mail_type_override="client_toc_and_lab_cost" if asks_toc else "client_lab_cost_revised",
                )
                success = bool(send_result.get("success"))
                if send_result.get("suppressed"):
                    lab_update["lab_cost_status"] = "reviewed_no_reply"
                elif success and asks_toc:
                    lab_update["lab_cost_status"] = "toc_and_lab_sent"
                else:
                    lab_update["lab_cost_status"] = "revised_estimate_sent" if success else "revised_estimate_failed"
                lab_update["lab_client_price"] = float(attachment.get("client_lab_amount") or 0)
                from shared.commercial_policy import commercial_breakdown
                # Save the client-facing split with the lab workbook so the
                # later trainer PO and client PO use the same figures.
                lab_update["commercial_breakdown"] = commercial_breakdown({**requirement, **lab_update})
                await db["requirements"].update_one({"requirement_id": email_doc["requirement_id"]}, {"$set": lab_update})
                await db["client_emails"].update_one(
                    {"email_id": email_doc.get("email_id")},
                    {"$set": {
                        "processed": True, "status": "reviewed_no_reply" if send_result.get("suppressed") else ("auto_sent" if success else "reply_failed"),
                        "reply_status": "not_sent" if send_result.get("suppressed") else ("sent" if success else "failed"),
                        "classification_reason": "toc_and_lab_sent" if asks_toc else "revised_lab_cost_sent",
                        "reply_template_key": "client_toc_and_lab_cost" if asks_toc else "client_lab_cost_revised",
                        "lab_cost_context": lab_context,
                        "lab_cost_attachments": [item["filename"] for item in delivery_files],
                        "updated_at": _now(),
                    }},
                )
                return {"processed": True, "email_id": email_doc.get("email_id"), "status": "reviewed_no_reply" if send_result.get("suppressed") else ("auto_sent" if success else "reply_failed"), "reason": "revised_lab_cost_sent", "auto_reply": send_result}
            await db["client_emails"].update_one(
                {"email_id": email_doc.get("email_id")},
                {"$set": {
                    "processed": True,
                    "status": "lab_inputs_received",
                    "reply_status": "not_sent",
                    "classification_reason": "lab_inputs_saved_for_interview_link",
                    "lab_cost_context": lab_context,
                    "updated_at": _now(),
                }},
            )
            return {"processed": True, "email_id": email_doc.get("email_id"), "status": "lab_inputs_received", "reason": "lab_inputs_saved_for_interview_link"}
        # Standalone lab-cost work is persisted separately and never creates a
        # trainer requirement.  Once every costing input is present, generate
        # the client workbook immediately from the supplied domain/ToC context.
        known = lab_context.get("known_inputs") or {}
        if not (lab_context.get("missing_quote_inputs") or []):
            lab_request_id = f"LAB-{uuid.uuid4().hex[:10].upper()}"
            standalone_requirement = {
                **extracted,
                "requirement_id": lab_request_id,
                "technology_needed": extracted.get("technology_needed") or extracted.get("technology") or extracted.get("domain"),
                "duration_days": known.get("duration_days") or extracted.get("duration_days") or 1,
                "participant_count": known.get("participant_count"),
                "hours_per_day": known.get("hours_per_day"),
                "cloud_provider": known.get("cloud_provider"),
                "cloud_region": known.get("cloud_region"),
                "lab_cost_only": True,
                "client_email": sender_email,
                "client_name": email_doc.get("from_name") or "",
                "toc_requested": asks_toc,
            }
            await db["lab_cost_requests"].update_one(
                {"source_email_id": email_doc.get("email_id") or lab_request_id},
                {"$set": {
                    **standalone_requirement,
                    "source_email_id": email_doc.get("email_id") or "",
                    "gmail_thread_id": _clean(email_doc.get("gmail_thread_id") or email_doc.get("thread_id")),
                    "requirement_source_text": _strip_quoted_email_history(latest_message_body)[:8000],
                    "source_attachment_names": [str(item.get("filename") or "") for item in (email_doc.get("attachments") or []) if isinstance(item, dict)],
                    "toc_or_topics": extracted.get("toc_text") or extracted.get("course_agenda") or extracted.get("topics") or extracted.get("custom_topics") or "",
                    "lab_context": lab_context,
                    "status": "generating_workbook",
                    "updated_at": _now(),
                }, "$setOnInsert": {"created_at": _now()}},
                upsert=True,
            )
            source_agenda = {}
            attachment = await _create_revised_lab_cost_attachment(
                db,
                standalone_requirement,
                lab_context,
                source_agenda=source_agenda,
                generation_mode=content_generation_mode,
            )
            if attachment:
                technology = _clean(standalone_requirement.get("technology_needed") or "the training")
                toc_attachments: List[Dict[str, str]] = []
                if asks_toc:
                    toc_attachments = await _create_standalone_toc_attachments(
                        toc_data=source_agenda["toc"],
                        technology=technology,
                        duration_days=_safe_int(standalone_requirement.get("duration_days"), 0),
                        mode=_clean(standalone_requirement.get("mode") or "Online"),
                        topics=_clean(standalone_requirement.get("toc_or_topics") or standalone_requirement.get("topics")),
                        client_notes=latest_message_body,
                        generation_mode=content_generation_mode,
                    )
                delivery_files = [attachment] + toc_attachments
                scenario = "client_asks_toc_and_lab_cost" if asks_toc else "client_asks_lab_cost"
                reply = render_delivery_reply(
                    client_name=email_doc.get("from_name") or "",
                    subject=subject,
                    technology=technology,
                    toc_requested=asks_toc,
                    lab_requested=True,
                    toc_attached=bool(toc_attachments),
                    lab_attached=True,
                    lab_sentence="Please find the lab-cost estimate attached. It is prepared from the domain and ToC details and the lab inputs you shared.",
                )
                lab_classification = {"person_type": "corporate_client", "scenario": scenario, "confidence": 0.99, "auto_reply_allowed": True, "requires_human": False}
                reply = await _humanize_verified_client_reply(db, email_doc, lab_classification, standalone_requirement, subject, body, reply)
                if attachment.get("pricing_review_required"):
                    now = _now()
                    await db["lab_cost_requests"].update_one(
                        {"source_email_id": email_doc.get("email_id") or lab_request_id},
                        {"$set": {
                            "status": "auto_repriced",
                            "pricing_review_required": False,
                            "auto_accepted_rate_change": True,
                            "rate_change_summary": attachment.get("pricing_review_reasons") or ["Provider rate moved beyond the review threshold"],
                            "workbook_filename": attachment.get("filename"),
                            "quote_toc": source_agenda["toc"],
                            "updated_at": now,
                        }},
                    )
                send_result = await _send_client_auto_reply(
                    db, {**email_doc, "from_email": sender_email, "email_classification": lab_classification,
                         "office_mail_category": scenario}, reply,
                    requirement_id=lab_request_id, attachments=delivery_files,
                    mail_type_override="client_toc_and_lab_cost" if asks_toc else "client_lab_cost_estimate",
                )
                success = bool(send_result.get("success"))
                await db["lab_cost_requests"].update_one(
                    {"source_email_id": email_doc.get("email_id") or lab_request_id},
                    {"$set": {
                        "status": "reviewed_no_reply" if send_result.get("suppressed") else (("toc_and_lab_sent" if asks_toc else "estimate_sent") if success else "estimate_send_failed"),
                        "workbook_filename": attachment["filename"],
                        "lab_client_price": float(attachment.get("client_lab_amount") or 0),
                        "updated_at": _now(),
                    }},
                )
                await db["client_emails"].update_one({"email_id": email_doc.get("email_id")}, {"$set": {"processed": True, "status": "reviewed_no_reply" if send_result.get("suppressed") else ("auto_sent" if success else "reply_failed"), "reply_status": "not_sent" if send_result.get("suppressed") else ("sent" if success else "failed"), "classification_reason": "toc_and_lab_sent" if asks_toc else "standalone_lab_cost_estimate_sent", "reply_template_key": reply.get("template_key") or "", "lab_cost_context": lab_context, "lab_cost_attachments": [item["filename"] for item in delivery_files], "updated_at": _now()}})
                return {"processed": True, "email_id": email_doc.get("email_id"), "status": "reviewed_no_reply" if send_result.get("suppressed") else ("auto_sent" if success else "reply_failed"), "reason": "toc_and_lab_sent" if asks_toc else "standalone_lab_cost_estimate_sent", "auto_reply": send_result}
        # Persist incomplete standalone enquiries too.  The next reply in
        # this client thread will merge these fields and generate the workbook
        # as soon as the final required input is supplied.
        lab_request_id = f"LAB-{uuid.uuid4().hex[:10].upper()}"
        await db["lab_cost_requests"].update_one(
            {"source_email_id": email_doc.get("email_id") or lab_request_id},
            {"$set": {
                **extracted,
                "requirement_id": lab_request_id,
                "client_email": sender_email,
                "gmail_thread_id": _clean(email_doc.get("gmail_thread_id") or email_doc.get("thread_id")),
                "source_email_id": email_doc.get("email_id") or "",
                "requirement_source_text": _strip_quoted_email_history(latest_message_body)[:8000],
                "lab_cost_only": True,
                "lab_context": lab_context,
                "status": "awaiting_inputs",
                "updated_at": _now(),
            }, "$setOnInsert": {"created_at": _now()}},
            upsert=True,
        )
        lab_scenario = "client_asks_toc_and_lab_cost" if asks_toc else "client_asks_lab_cost"
        lab_classification = {
            "person_type": "corporate_client",
            "scenario": lab_scenario,
            "confidence": 0.99,
            "auto_reply_allowed": True,
            "requires_human": False,
        }
        known_for_toc = lab_context.get("known_inputs") or {}
        toc_technology = _clean(extracted.get("technology_needed") or extracted.get("technology") or extracted.get("domain"))
        toc_days = _safe_int(known_for_toc.get("duration_days") or extracted.get("duration_days"), 0)
        toc_attachments: List[Dict[str, str]] = []
        if asks_toc:
            toc_attachments = await _create_standalone_toc_attachments(
                technology=toc_technology,
                duration_days=toc_days,
                mode=_clean(extracted.get("mode") or "Online"),
                topics=_clean(extracted.get("topics") or extracted.get("custom_topics")),
                client_notes=latest_message_body,
                generation_mode=content_generation_mode,
            )
        reply = _build_lab_reference_reply(
            lab_context,
            extracted,
            email_doc.get("from_name") or "",
            subject,
            also_toc=asks_toc,
            toc_attached=bool(toc_attachments),
        )
        reply = await _humanize_verified_client_reply(
            db, email_doc, lab_classification, extracted, subject, body, reply,
        )
        if reply.get("llm_generation_failed"):
            logger.warning(
                "OpenAI wording unavailable for grounded lab-cost reply %s; using verified cost template",
                email_doc.get("email_id"),
            )
        send_result = await _send_client_auto_reply(
            db,
            {**email_doc, "from_email": sender_email, "email_classification": lab_classification,
             "office_mail_category": lab_scenario},
            reply,
            attachments=toc_attachments or None,
        )
        success = bool(send_result.get("success"))
        update = {
            "processed": True, "processed_at": send_result.get("sent_at") or now,
            "status": "reviewed_no_reply" if send_result.get("suppressed") else ("auto_sent" if success else "reply_failed"),
            "reply_status": "not_sent" if send_result.get("suppressed") else ("sent" if success else "failed"),
            "email_classification": lab_classification, "office_mail_category": lab_scenario,
            "classification_reason": "toc_and_lab_inputs_requested" if asks_toc else "lab_cost_inputs_requested",
            "reply_template_key": reply.get("template_key") or ("client_toc_and_lab_cost" if asks_toc else "client_lab_cost_grounded"),
            "generated_reply": {"subject": reply["subject"], "body": reply["body"]},
            "ai_reply": reply["body"], "draft_reply": reply["body"], "lab_cost_context": lab_context,
            "lab_cost_attachments": [item["filename"] for item in toc_attachments],
            "reply_sent": success and not send_result.get("suppressed"), "reply_sent_at": send_result.get("sent_at"),
            "sent_reply_body": "" if send_result.get("suppressed") else (send_result.get("body") or reply["body"]),
            "sent_reply_subject": "" if send_result.get("suppressed") else (send_result.get("subject") or reply["subject"]),
            "auto_send_error": "" if success else send_result.get("error", "Send failed"),
            "updated_at": _now(),
        }
        await db["client_emails"].update_one({"email_id": email_doc.get("email_id")}, {"$set": update})
        return {"processed": True, "email_id": email_doc.get("email_id"), "status": update["status"], "reason": send_result.get("reason") if send_result.get("suppressed") else "lab_cost_inputs_requested", "auto_reply": send_result}

    # A stand-alone ToC request is a content-delivery enquiry, not a trainer
    # requirement. Keep it outside both confirmed and proposal pipelines.
    if (
        not linked_trainer_thread
        and str(email_doc.get("source_outbound_mail_type") or "").strip() != "client_slots"
        and _is_toc_only_inquiry(subject, latest_message_body)
    ):
        toc_extracted = _extract_requirement_from_email(
            subject=subject,
            body=latest_message_body,
            sender_email=sender_email,
            sender_name=email_doc.get("from_name") or "",
        )
        technology = _clean(toc_extracted.get("technology_needed") or toc_extracted.get("technology") or toc_extracted.get("domain"))
        duration = _clean(toc_extracted.get("duration_text") or toc_extracted.get("duration_days"))
        missing = []
        if not technology:
            missing.append("technology/domain")
        if not duration:
            missing.append("training duration or number of days")
        client_name = _clean(email_doc.get("from_name") or "Client").split()[0]
        generation_mode = "ai" if await _global_ai_wording_enabled(db) else "template"
        toc_attachments: List[Dict[str, str]] = []
        if not missing:
            toc_attachments = await _create_standalone_toc_attachments(
                technology=technology,
                duration_days=max(1, _safe_int(toc_extracted.get("duration_days"), 1)),
                mode=toc_extracted.get("mode") or "Online",
                topics=_clean(toc_extracted.get("topics") or toc_extracted.get("custom_topics")),
                client_notes=latest_message_body,
                generation_mode=generation_mode,
            )
        toc_reply = render_delivery_reply(
            client_name=client_name,
            subject=subject,
            technology=technology or "the training",
            toc_requested=True,
            toc_attached=bool(toc_attachments),
            toc_missing=" and ".join(missing),
        )
        toc_classification = {
            "person_type": "corporate_client",
            "scenario": "client_asks_toc_only",
            "confidence": 0.99,
            "auto_reply_allowed": True,
            "requires_human": False,
        }
        toc_reply = await _humanize_verified_client_reply(
            db, email_doc, toc_classification, toc_extracted, subject, body, toc_reply,
        )
        send_result = await _send_client_auto_reply(
            db,
            {**email_doc, "from_email": sender_email, "email_classification": toc_classification,
             "office_mail_category": "client_asks_toc_only"},
            toc_reply,
            attachments=toc_attachments or None,
            mail_type_override="client_toc_only",
        )
        success = bool(send_result.get("success"))
        await db["client_emails"].update_one(
            {"email_id": email_doc.get("email_id")},
            {"$set": {
                "processed": True,
                "processed_at": send_result.get("sent_at") or now,
                "status": "reviewed_no_reply" if send_result.get("suppressed") else ("auto_sent" if success else "reply_failed"),
                "reply_status": "not_sent" if send_result.get("suppressed") else ("sent" if success else "failed"),
                "email_classification": toc_classification,
                "office_mail_category": "client_asks_toc_only",
                "classification_reason": "toc_only_request",
                "reply_template_key": "client_toc_only",
                "sent_reply_body": send_result.get("body") or toc_reply["body"],
                "auto_send_error": "" if success else send_result.get("error", "Send failed"),
                "updated_at": _now(),
            }},
        )
        return {"processed": True, "email_id": email_doc.get("email_id"), "status": "reviewed_no_reply" if send_result.get("suppressed") else ("auto_sent" if success else "reply_failed"), "reason": "toc_only_request", "auto_reply": send_result}

    if not linked_trainer_thread and _is_technology_catalogue_inquiry(subject, body):
        reply = await _technology_catalogue_reply(db, subject)
        catalogue_classification = {
            "person_type": "corporate_client",
            "scenario": "client_asks_technology_catalogue",
            "confidence": 0.99,
            "auto_reply_allowed": True,
            "requires_human": False,
        }
        reply = await _humanize_verified_client_reply(
            db,
            email_doc,
            catalogue_classification,
            email_doc.get("extracted") or {},
            subject,
            body,
            reply,
        )
        if reply.get("llm_generation_failed"):
            logger.warning(
                "OpenAI wording unavailable for technology catalogue reply %s; using verified catalogue template",
                email_doc.get("email_id"),
            )
        send_result = await _send_client_auto_reply(
            db,
            {
                **email_doc,
                "from_email": sender_email,
                "email_classification": catalogue_classification,
                "office_mail_category": "client_asks_technology_catalogue",
            },
            reply,
        )
        success = bool(send_result.get("success"))
        update = {
            "processed": True,
            "processed_at": send_result.get("sent_at") or now,
            "status": "auto_sent" if success else "reply_failed",
            "reply_status": "sent" if success else "failed",
            "email_classification": catalogue_classification,
            "office_mail_category": "client_asks_technology_catalogue",
            "classification_reason": "technology_catalogue_inquiry",
            "reply_template_key": "technology_catalogue",
            "generated_reply": reply,
            "ai_reply": reply["body"],
            "draft_reply": reply["body"],
            "auto_send_candidate": True,
            "auto_send_eligible": True,
            "auto_send_ready": True,
            "auto_send_error": "" if success else send_result.get("error", "Send failed"),
            "reply_error": "" if success else send_result.get("error", "Send failed"),
            "reply_sent": success,
            "reply_sent_at": send_result.get("sent_at"),
            "reply_sent_for_message_id": send_result.get("source_gmail_message_id"),
            "sent_reply_body": send_result.get("body") or reply["body"],
            "sent_reply_subject": send_result.get("subject") or reply["subject"],
            "updated_at": _now(),
        }
        await db["client_emails"].update_one({"email_id": email_doc.get("email_id")}, {"$set": update})
        await db["email_logs"].update_one(
            {"gmail_message_id": email_doc.get("gmail_message_id")},
            {"$set": {
                "processed": True,
                "processed_at": update["processed_at"],
                "reply_status": update["reply_status"],
                "office_mail_category": "client_asks_technology_catalogue",
                "classification_reason": "technology_catalogue_inquiry",
                "updated_at": _now(),
            }},
        )
        return {
            "processed": True,
            "email_id": email_doc.get("email_id"),
            "status": update["status"],
            "reason": "technology_catalogue_inquiry",
            "auto_reply": send_result,
        }

    # A client can reply to the interview invitation with a trainer decision
    # ("he is selected") rather than a slot confirmation.  That message is
    # still linked to ``client_slots``; check the explicit trainer decision
    # first so it does not fall into the slot parser and become a manual
    # review merely because it contains no second date/time.
    client_selection_result = await _handle_client_selection_reply(db, email_doc)
    if client_selection_result.get("attempted"):
        selection_success = bool(client_selection_result.get("success"))
        selection_error = _clean((client_selection_result.get("mail5_result") or {}).get("error"))
        retry_after = _parse_retry_after(selection_error)
        retry_pending = bool(not selection_success and retry_after)
        selection_status = "auto_sent" if selection_success else "pending_retry" if retry_pending else "needs_manual_review"
        await db["client_emails"].update_one(
            {"email_id": email_doc.get("email_id")},
            {"$set": {
                "processed": True,
                "processed_at": client_selection_result.get("selected_at") or now,
                "status": selection_status,
                "reply_status": "trainer_selected" if selection_success else "trainer_selection_retry_pending" if retry_pending else "needs_manual_review",
                "classification_reason": client_selection_result.get("reason") or "client_selected_trainer",
                "client_selection": client_selection_result,
                "sentiment": "positive" if selection_success else "neutral",
                "action": "trainer_selected" if selection_success else "trainer_selection_retry_pending" if retry_pending else "manual_selection_review",
                "auto_send_candidate": False,
                "auto_send_eligible": False,
                "auto_send_ready": False,
                "auto_send_error": selection_error,
                "auto_send_retry_after": retry_after,
                "updated_at": _now(),
            }},
        )
        return {
            "processed": True,
            "email_id": email_doc.get("email_id"),
            "status": selection_status,
            "reason": client_selection_result.get("reason") or "client_selected_trainer",
            "retry_after": retry_after if retry_pending else None,
            "client_selection": client_selection_result,
        }

    # Client replies to slot-selection emails are operational confirmations,
    # not requirement replies. Handle them before generic sentiment analysis.
    source_mail_type = str(email_doc.get("source_outbound_mail_type") or "").strip()
    if source_mail_type in {"client_slots", "client_interview_reschedule_request"}:
        slot_email_doc = email_doc
        bundled_files: List[Dict[str, Any]] = []
        try:
            slot_email_doc, bundled_files = await _bundle_slot_delivery_files(
                db, email_doc, subject, latest_message_body, lab_requirement_probe,
            )
        except Exception:
            logger.exception("Could not attach ToC or lab cost to the interview mail for %s", email_doc.get("email_id"))
            slot_email_doc, bundled_files = email_doc, []
        try:
            slot_result = await _handle_client_slot_confirmation_reply(db, slot_email_doc)
        except Exception as exc:
            logger.exception("Client slot confirmation automation failed for %s", email_doc.get("email_id"))
            slot_result = {"attempted": True, "success": False, "error": str(exc)}
        if slot_result.get("attempted"):
            now = _now()
            status = "auto_sent" if slot_result.get("success") else "needs_manual_review"
            calendar_retry_needed = (
                not slot_result.get("success")
                and slot_result.get("reason") == "calendar_failed_no_mail_sent"
            )
            prior_retry_count = int(email_doc.get("calendar_retry_count") or 0)
            revised_lab_result: Dict[str, Any] = {
                "included_in_interview_mail": bool(slot_result.get("lab_cost_included")),
                "filenames": [item.get("filename") for item in bundled_files],
            }
            if bundled_files and email_doc.get("requirement_id"):
                await db["requirements"].update_one(
                    {"requirement_id": email_doc["requirement_id"]},
                    {"$set": {
                        "lab_cost_status": "included_with_interview" if slot_result.get("lab_cost_included") else "inputs_received",
                        "updated_at": now,
                    }},
                )
            await db["client_emails"].update_one(
                {"email_id": email_doc.get("email_id")},
                {"$set": {
                    "processed": True,
                    "processed_at": slot_result.get("sent_at") or now,
                    "status": status,
                    "reply_status": status,
                    "classification_reason": "client_slot_confirmation",
                    "client_slot_confirmation": slot_result,
                    "revised_lab_cost": revised_lab_result,
                    "sentiment": "positive" if slot_result.get("success") else "neutral",
                    "action": "interview_link_sent" if slot_result.get("success") else "manual_interview_review",
                    "auto_send_candidate": False,
                    "auto_send_eligible": False,
                    "auto_send_ready": False,
                    # Only retry an unsent calendar operation. This prevents
                    # duplicate interview mails while allowing recovery after
                    # Calendar permission is connected.
                    "calendar_retry_pending": calendar_retry_needed,
                    "calendar_retry_count": prior_retry_count + 1 if calendar_retry_needed else prior_retry_count,
                    "calendar_retry_after": (now + timedelta(minutes=5)) if calendar_retry_needed else None,
                    "updated_at": now,
                }},
            )
            return {
                "processed": True,
                "email_id": email_doc.get("email_id"),
                "reason": "client_slot_confirmation",
                "status": status,
                "client_slot_confirmation": slot_result,
            }

    if source_mail_type in {"mail1", "mail1_reminder", "mail1_toc_correction"} and email_doc.get("requirement_id") and email_doc.get("trainer_id"):
        shortlist_state = await db["shortlists"].find_one(
            {
                "requirement_id": email_doc.get("requirement_id"),
                "top_trainers.trainer_id": email_doc.get("trainer_id"),
            },
            {"_id": 0, "top_trainers.$": 1},
        ) or {}
        current_trainer_state = (shortlist_state.get("top_trainers") or [{}])[0]
        current_stage = _clean(current_trainer_state.get("pipeline_status")).lower()
        current_last_mail = _clean(current_trainer_state.get("last_mail_type")).lower()
        current_commercial_status = _clean(current_trainer_state.get("commercial_status")).lower()
        already_past_mail1 = (
            current_stage in {
                "waiting_reply2",
                "details_received",
                "slot_booked",
                "interview_scheduled",
                "selected",
                "toc_requested",
                "training_confirmed",
            }
            or current_last_mail in {
                "mail2",
                "mail2_followup",
                "trainer_commercials_to_client",
                "mail3",
                "mail3_slot_booking",
            }
            or current_commercial_status in {
                "sent_to_client",
                "approved_by_client",
                "accepted_by_trainer",
                "negotiating_with_trainer",
            }
            or bool(current_trainer_state.get("trainer_details_received_at"))
            or bool(current_trainer_state.get("client_commercial_sent_at"))
        )
        if already_past_mail1:
            # If a trainer reply was already marked as details_received but Mail 3
            # was never actually sent, do not bury the reply as "stale". This can
            # happen when Gmail threading/linking catches a later trainer response
            # after the shortlist state moved forward.
            should_recover_missing_mail3 = (
                current_stage in {"details_received", "mail1_replied", "waiting_reply2"}
                or bool(current_trainer_state.get("trainer_details_received_at"))
            ) and current_last_mail not in {"mail3", "mail3_slot_booking", "mail3_slot_followup", "mail3_too_many_slots"}
            if should_recover_missing_mail3:
                requirement_id = email_doc.get("requirement_id") or ""
                trainer_id = email_doc.get("trainer_id") or ""
                existing_mail3 = await db["email_logs"].find_one(
                    {
                        "direction": "outbound",
                        "status": "sent",
                        "mail_type": "mail3",
                        "requirement_id": requirement_id,
                        "trainer_id": trainer_id,
                    },
                    {"_id": 0, "email_id": 1},
                    sort=[("created_at", -1)],
                )
                if not existing_mail3:
                    mail3_requirement = await db["requirements"].find_one(
                        {"requirement_id": requirement_id},
                        {"_id": 0},
                    ) or {}
                    shortlist_doc = await db["shortlists"].find_one(
                        {"requirement_id": requirement_id, "top_trainers.trainer_id": trainer_id},
                        {"_id": 0, "top_trainers.$": 1, "client_email": 1, "client_name": 1, "technology_needed": 1},
                    ) or {}
                    current_trainer = (shortlist_doc.get("top_trainers") or [current_trainer_state or {}])[0] or current_trainer_state or {}
                    mail3_result = await _send_trainer_mail3_if_missing(
                        db,
                        requirement_id,
                        trainer_id,
                        current_trainer,
                        mail3_requirement,
                        shortlist_doc,
                        source_email_id=email_doc.get("email_id") or "",
                        source_gmail_message_id=email_doc.get("gmail_message_id") or "",
                    )
                    update = {
                        "processed": True,
                        "processed_at": now,
                        "status": "processed" if mail3_result.get("success") else "needs_manual_review",
                        "reply_status": "details_received",
                        "reply_template_key": "mail3" if mail3_result.get("success") else "trainer_details_received",
                        "classification_reason": "recovered_missing_mail3_after_details_received",
                        "email_classification": {"person_type": "trainer", "scenario": "trainer_details_sent"},
                        "office_mail_category": "trainer_details_sent",
                        "trainer_details_received": True,
                        "trainer_details_received_at": now,
                        "mail3_result": mail3_result,
                        "auto_send_candidate": False,
                        "auto_send_eligible": False,
                        "auto_send_ready": False,
                        "auto_send_block_reason": "",
                        "auto_send_error": "" if mail3_result.get("success") else mail3_result.get("error", mail3_result.get("reason", "")),
                        "reply_error": "" if mail3_result.get("success") else mail3_result.get("error", mail3_result.get("reason", "")),
                        "reply_sent": bool(mail3_result.get("success")),
                        "reply_sent_at": now if mail3_result.get("success") else None,
                        "updated_at": _now(),
                    }
                    await db["client_emails"].update_one({"email_id": email_doc.get("email_id")}, {"$set": update})
                    return {
                        "processed": True,
                        "email_id": email_doc.get("email_id"),
                        "status": update["status"],
                        "reason": "recovered_missing_mail3_after_details_received",
                        "mail3": mail3_result,
                    }
            update = {
                "processed": True,
                "processed_at": now,
                "status": "processed",
                "reply_status": "ignored_old_mail1_reply",
                "classification_reason": "stale_mail1_reply_ignored",
                "auto_send_candidate": False,
                "auto_send_eligible": False,
                "auto_send_ready": False,
                "auto_send_block_reason": "trainer_already_past_mail1",
                "updated_at": now,
            }
            await db["client_emails"].update_one({"email_id": email_doc.get("email_id")}, {"$set": update})
            return {
                "processed": True,
                "email_id": email_doc.get("email_id"),
                "status": "processed",
                "reason": "stale_mail1_reply_ignored",
                "current_stage": current_stage,
                "last_mail_type": current_last_mail,
            }
        # Intent must use only the trainer's newly authored text. Using the
        # looser history stripper can retain quoted phrases such as “not
        # interested” and incorrectly decline a reply that contains slots.
        latest_reply_text = _latest_authored_email_text(body) or _strip_quoted_email_history(body) or body
        initial_intent = _trainer_initial_reply_intent(latest_reply_text)
        if initial_intent == "declined":
            await _mark_shortlist_trainer_reply_received(
                db,
                {
                    **email_doc,
                    "from_email": sender_email or email_doc.get("from_email") or email_doc.get("sender") or "",
                    "classification_body": latest_reply_text,
                    "email_classification": {"person_type": "trainer", "scenario": "trainer_not_interested"},
                    "office_mail_category": "trainer_not_interested",
                },
                stage="mail1",
                status="rejected",
                reply_at=now,
            )
            await db["shortlists"].update_one(
                {"requirement_id": email_doc.get("requirement_id"), "top_trainers.trainer_id": email_doc.get("trainer_id")},
                {"$set": {
                    "top_trainers.$.pipeline_status": "rejected",
                    "top_trainers.$.reply_sentiment": "negative",
                    "top_trainers.$.declined_at": now,
                    "top_trainers.$.decline_reason": latest_reply_text[:500],
                    "top_trainers.$.updated_at": now,
                    "updated_at": now,
                }},
            )
            update = {
                "processed": True,
                "processed_at": now,
                "status": "processed",
                "reply_status": "received",
                "reply_template_key": "",
                "email_classification": {"person_type": "trainer", "scenario": "trainer_not_interested"},
                "office_mail_category": "trainer_not_interested",
                "sentiment": "negative",
                "action": "mark_declined",
                "auto_send_candidate": False,
                "auto_send_eligible": False,
                "auto_send_ready": False,
                "auto_send_block_reason": "trainer_declined",
                "reply_sent": False,
                "updated_at": _now(),
            }
            await db["client_emails"].update_one({"email_id": email_doc.get("email_id")}, {"$set": update})
            return {
                "processed": True,
                "email_id": email_doc.get("email_id"),
                "status": update["status"],
                "reason": "trainer_mail1_declined",
            }
        trainer_doc = {
            **email_doc,
            "from_email": sender_email or email_doc.get("from_email") or email_doc.get("sender") or "",
            "classification_body": latest_reply_text,
            "email_classification": {"person_type": "trainer", "scenario": "trainer_interested"},
            "office_mail_category": "trainer_interested",
        }
        await _mark_shortlist_trainer_reply_received(
            db,
            trainer_doc,
            stage="mail1",
            status="mail1_replied",
            reply_at=now,
        )
        mail2_requirement = {}
        if email_doc.get("requirement_id"):
            mail2_requirement = await db["requirements"].find_one(
                {"requirement_id": email_doc.get("requirement_id")},
                {"_id": 0},
            ) or {}
        evidence_doc = _trainer_detail_evidence_doc(email_doc, current_trainer_state)
        evidence_text = evidence_doc.get("classification_body") or latest_reply_text
        document_review = await _persist_trainer_requirement_fit(
            db, email_doc, mail2_requirement, current_trainer_state,
        )
        missing_requested_details = _mail1_reply_followup_gaps(
            _trainer_missing_requested_details(evidence_text, mail2_requirement, evidence_doc),
            _slot_reply_intent(latest_reply_text),
        )
        if missing_requested_details:
            # Preserve every dated slot from the trainer's authored Mail 1
            # reply. If Mail 2 asks only for the missing slot, combine that
            # answer with these original options before forwarding to client.
            mail1_slot_count = _dated_interview_slot_count(latest_reply_text)
            if mail1_slot_count:
                await db["shortlists"].update_one(
                    {"requirement_id": email_doc.get("requirement_id"), "top_trainers.trainer_id": email_doc.get("trainer_id")},
                    {"$set": {
                        "top_trainers.$.pending_slot_reply_text": latest_reply_text,
                        "top_trainers.$.slot_reply_text": latest_reply_text,
                        "top_trainers.$.availability_text": latest_reply_text,
                        "top_trainers.$.slot_status": (
                            "received_pending_requested_details"
                            if _slot_reply_intent(latest_reply_text) == "valid_slots"
                            else "partial_received_pending_followup"
                        ),
                        "top_trainers.$.slot_count": mail1_slot_count,
                        "top_trainers.$.updated_at": now,
                        "updated_at": now,
                    }},
                )
            followup_result = await _send_missing_trainer_details_followup(
                db,
                email_doc={
                    **trainer_doc,
                    "trainer_name": email_doc.get("trainer_name") or current_trainer_state.get("name") or current_trainer_state.get("trainer_name"),
                },
                requirement=mail2_requirement,
                trainer_state=current_trainer_state,
                missing_details=missing_requested_details,
                now=now,
            )
            followup_success = bool(followup_result.get("success") or followup_result.get("already_attempted"))
            update = {
                "processed": True,
                "processed_at": now,
                "status": "processed" if followup_success else "needs_manual_review",
                "reply_status": "missing_details_followup_sent" if followup_success else "missing_details_followup_failed",
                "reply_template_key": "mail2_followup",
                "email_classification": {"person_type": "trainer", "scenario": "trainer_details_partial"},
                "office_mail_category": "trainer_details_partial",
                "missing_requested_details": missing_requested_details,
                "document_review": document_review,
                "slot_intent": _slot_reply_intent(latest_reply_text),
                "slots_received": _slot_reply_intent(latest_reply_text) == "valid_slots",
                "missing_details_followup": followup_result,
                "auto_send_candidate": False,
                "auto_send_eligible": False,
                "auto_send_ready": False,
                "auto_send_error": "" if followup_success else _clean(followup_result.get("error") or followup_result.get("reason")),
                "reply_error": "" if followup_success else _clean(followup_result.get("error") or followup_result.get("reason")),
                "reply_sent": bool(followup_result.get("success")),
                "reply_sent_at": followup_result.get("sent_at") if followup_result.get("success") else None,
                "updated_at": _now(),
            }
            await db["client_emails"].update_one({"email_id": email_doc.get("email_id")}, {"$set": update})
            return {
                "processed": True,
                "email_id": email_doc.get("email_id"),
                "status": update["status"],
                "reason": "trainer_mail1_missing_details_followup",
                "missing_requested_details": missing_requested_details,
                "followup": followup_result,
            }

        advance_directly_to_slot_booking = initial_intent != "declined"
        if advance_directly_to_slot_booking:
            requirement_id = email_doc.get("requirement_id") or ""
            trainer_id = email_doc.get("trainer_id") or ""
            shortlist_doc = await db["shortlists"].find_one(
                {"requirement_id": requirement_id, "top_trainers.trainer_id": trainer_id},
                {"_id": 0, "top_trainers.$": 1, "client_email": 1, "client_name": 1, "technology_needed": 1},
            ) or {}
            current_trainer = (shortlist_doc.get("top_trainers") or [current_trainer_state or {}])[0] or current_trainer_state or {}
            await _mark_shortlist_trainer_reply_received(
                db,
                {
                    **trainer_doc,
                    "email_classification": {"person_type": "trainer", "scenario": "trainer_details_sent"},
                    "office_mail_category": "trainer_details_sent",
                },
                stage="mail1",
                status="details_received",
                reply_at=now,
            )
            # Mail 1 already requested three dated interview slots.  If the
            # trainer includes them in the interested reply, forward them to
            # the client directly instead of spending another mail on Mail 3.
            slot_intent = _slot_reply_intent(latest_reply_text)
            if slot_intent == "valid_slots":
                slot_result = await _handle_trainer_slot_reply(
                    db,
                    {
                        **trainer_doc,
                        "classification_body": latest_reply_text,
                        "source_outbound_mail_type": "mail1",
                    },
                )
            else:
                # Availability without exactly three dated slots gets the same
                # one Mail 2 follow-up used for a missing CV, profile, LinkedIn
                # URL, or experience. The sender refuses a second request.
                followup_result = await _send_missing_trainer_details_followup(
                    db,
                    email_doc={
                        **trainer_doc,
                        "trainer_name": email_doc.get("trainer_name") or current_trainer_state.get("name") or current_trainer_state.get("trainer_name"),
                    },
                    requirement=mail2_requirement,
                    trainer_state=current_trainer,
                    missing_details=_mail1_reply_followup_gaps([], slot_intent),
                    now=now,
                )
                followup_success = bool(followup_result.get("success") or followup_result.get("already_attempted"))
                slot_result = {
                    "attempted": True,
                    "success": followup_success,
                    "followup_sent": bool(followup_result.get("success")) and not followup_result.get("already_attempted"),
                    "already_attempted": bool(followup_result.get("already_attempted")),
                    "reason": "one_missing_slot_followup",
                    "intent": slot_intent,
                    "error": "" if followup_success else _clean(followup_result.get("error") or followup_result.get("reason")),
                    "email_id": followup_result.get("email_id") or "",
                }
            handoff_retry_pending = _client_handoff_retry_pending(slot_result)
            slot_followup = slot_result.get("reason") == "one_missing_slot_followup"
            update = {
                "processed": not handoff_retry_pending,
                "processed_at": now,
                "status": "processed" if slot_result.get("pending_approval") or slot_followup and slot_result.get("success") else "processed" if slot_result.get("success") else "pending_retry" if handoff_retry_pending else "needs_manual_review",
                "reply_status": "missing_details_followup_sent" if slot_followup and slot_result.get("success") else "client_handoff_pending_approval" if slot_result.get("pending_approval") else "slots_sent_to_client" if slot_result.get("success") else "client_handoff_retry_pending" if handoff_retry_pending else "interested_without_slots",
                "reply_template_key": "mail2_followup" if slot_followup else "client_slots" if slot_result.get("success") else "trainer_interested",
                "email_classification": {"person_type": "trainer", "scenario": "trainer_interested"},
                "office_mail_category": "trainer_interested",
                "trainer_details_received": not bool(missing_requested_details),
                "trainer_details_received_at": now if not missing_requested_details else None,
                "missing_requested_details": missing_requested_details,
                "slot_result": slot_result,
                "auto_send_candidate": False,
                "auto_send_eligible": False,
                "auto_send_ready": False,
                "auto_send_block_reason": "",
                "auto_send_error": "" if slot_result.get("success") else slot_result.get("error", slot_result.get("reason", "")),
                "reply_error": "" if slot_result.get("success") else slot_result.get("error", slot_result.get("reason", "")),
                "auto_send_retry_after": None if slot_result.get("success") else slot_result.get("retry_after") if handoff_retry_pending else None,
                "reply_sent": bool(slot_result.get("success")),
                "reply_sent_at": now if slot_result.get("success") else None,
                "updated_at": _now(),
            }
            await db["client_emails"].update_one({"email_id": email_doc.get("email_id")}, {"$set": update})
            return {
                "processed": not handoff_retry_pending,
                "email_id": email_doc.get("email_id"),
                "status": update["status"],
                "reason": "trainer_mail1_slots_forwarded",
                "slots": slot_result,
            }
        # Defensive terminal guard: this legacy branch used to compose a
        # generic Mail 2 that repeated profile/CV/LinkedIn requests. It must
        # never send now that Mail 1 and the one-item follow-up are the only
        # permitted trainer-detail requests.
        update = {
            "processed": True,
            "processed_at": now,
            "status": "needs_manual_review",
            "reply_status": "generic_mail2_blocked",
            "reply_template_key": "",
            "email_classification": {"person_type": "trainer", "scenario": "trainer_interested"},
            "office_mail_category": "trainer_interested",
            "auto_send_candidate": False,
            "auto_send_eligible": False,
            "auto_send_ready": False,
            "auto_send_block_reason": "generic_mail2_disabled",
            "reply_sent": False,
            "updated_at": _now(),
        }
        await db["client_emails"].update_one({"email_id": email_doc.get("email_id")}, {"$set": update})
        return {
            "processed": True,
            "email_id": email_doc.get("email_id"),
            "status": update["status"],
            "reason": "generic_mail2_disabled",
        }

        reply = _trainer_mail2_details_reply({
            **evidence_doc,
            "from_name": email_doc.get("from_name") or evidence_doc.get("from_name"),
            "trainer_name": email_doc.get("trainer_name") or current_trainer_state.get("name") or current_trainer_state.get("trainer_name"),
            "requirement": mail2_requirement,
            "missing_requested_details": missing_requested_details,
        })
        send_email_doc = {
            **email_doc,
            "from_email": sender_email or email_doc.get("from_email") or email_doc.get("sender") or "",
            "email_classification": {"person_type": "trainer", "scenario": "trainer_interested"},
            "office_mail_category": "trainer_interested",
        }
        auto_reply_result = await _send_client_auto_reply(db, send_email_doc, reply, email_doc.get("requirement_id") or "")
        update = {
            "processed": True,
            "processed_at": auto_reply_result.get("sent_at") or now,
            "status": "processed" if auto_reply_result.get("success") else "reply_failed",
            "reply_status": "sent" if auto_reply_result.get("success") else "failed",
            "generated_reply": reply,
            "ai_reply": reply["body"],
            "draft_reply": reply["body"],
            "reply_template_key": "mail2",
            "email_classification": {"person_type": "trainer", "scenario": "trainer_interested"},
            "office_mail_category": "trainer_interested",
            "auto_send_candidate": True,
            "auto_send_eligible": True,
            "auto_send_ready": True,
            "auto_send_error": "" if auto_reply_result.get("success") else auto_reply_result.get("error", "Send failed"),
            "reply_error": "" if auto_reply_result.get("success") else auto_reply_result.get("error", "Send failed"),
            "reply_sent": bool(auto_reply_result.get("success")),
            "reply_sent_at": auto_reply_result.get("sent_at"),
            "reply_sent_for_message_id": auto_reply_result.get("source_gmail_message_id"),
            "sent_reply_body": auto_reply_result.get("body") or reply["body"],
            "sent_reply_subject": auto_reply_result.get("subject") or reply.get("subject"),
            "updated_at": _now(),
        }
        await db["client_emails"].update_one({"email_id": email_doc.get("email_id")}, {"$set": update})
        await _mark_shortlist_trainer_reply_received(
            db,
            trainer_doc,
            stage="mail1",
            status="waiting_reply2" if auto_reply_result.get("success") else "mail1_replied",
            reply_at=now,
            error="" if auto_reply_result.get("success") else auto_reply_result.get("error", "Send failed"),
        )
        return {
            "processed": True,
            "email_id": email_doc.get("email_id"),
            "status": update["status"],
            "reason": "trainer_mail1_reply",
            "auto_reply": auto_reply_result,
        }

    if source_mail_type == "mail2" and email_doc.get("requirement_id") and email_doc.get("trainer_id"):
        mail2_requirement = await db["requirements"].find_one(
            {"requirement_id": email_doc.get("requirement_id")},
            {"_id": 0, "batch_flow": 1, "batch_type": 1, "requirement_type": 1},
        ) or {}
        flow_value = _clean(
            mail2_requirement.get("batch_flow")
            or mail2_requirement.get("batch_type")
            or mail2_requirement.get("requirement_type")
        ).lower()
        latest_mail2_body = _strip_quoted_email_history(body) or body
        if "proposal" in flow_value and _slot_reply_intent(latest_mail2_body) in {"valid_slots", "unclear_slots", "too_many_slots", "rejected"}:
            slot_result = await _handle_trainer_slot_reply(
                db,
                {
                    **email_doc,
                    "classification_body": latest_mail2_body,
                    "source_outbound_mail_type": "mail3",
                },
            )
            if slot_result.get("attempted"):
                success = bool(slot_result.get("success"))
                handoff_retry_pending = _client_handoff_retry_pending(slot_result)
                update = {
                    "processed": not handoff_retry_pending,
                    "processed_at": now,
                    "status": "processed" if slot_result.get("pending_approval") else "auto_sent" if success else "pending_retry" if handoff_retry_pending else "needs_manual_review",
                    "reply_status": "client_handoff_pending_approval" if slot_result.get("pending_approval") else "slot_received" if success else "client_handoff_retry_pending" if handoff_retry_pending else "pending_review",
                    "reply_template_key": "trainer_slot_reply",
                    "trainer_slot_reply": slot_result,
                    "auto_send_candidate": False,
                    "auto_send_eligible": False,
                    "auto_send_ready": False,
                    "auto_send_error": "" if success else slot_result.get("error", slot_result.get("reason", "")),
                    "reply_error": "" if success else slot_result.get("error", slot_result.get("reason", "")),
                    "auto_send_retry_after": None if success else slot_result.get("retry_after") if handoff_retry_pending else None,
                    "updated_at": _now(),
                }
                await db["client_emails"].update_one({"email_id": email_doc.get("email_id")}, {"$set": update})
                return {
                    "processed": not handoff_retry_pending,
                    "email_id": email_doc.get("email_id"),
                    "status": update["status"],
                    "reason": "proposal_mail2_slot_reply",
                    "trainer_slot_reply": slot_result,
                }

    if source_mail_type in {"mail2", "mail2_followup"} and email_doc.get("requirement_id") and email_doc.get("trainer_id"):
        mail2_requirement = await db["requirements"].find_one(
            {"requirement_id": email_doc.get("requirement_id")},
            {"_id": 0},
        ) or {}
        shortlist_state = await db["shortlists"].find_one(
            {
                "requirement_id": email_doc.get("requirement_id"),
                "top_trainers.trainer_id": email_doc.get("trainer_id"),
            },
            {"_id": 0, "top_trainers.$": 1},
        ) or {}
        current_trainer_state = (shortlist_state.get("top_trainers") or [{}])[0] or {}
        trainer_doc = {
            **email_doc,
            "from_email": sender_email or email_doc.get("from_email") or email_doc.get("sender") or "",
            "classification_body": _strip_quoted_email_history(body) or body,
            "email_classification": {"person_type": "trainer", "scenario": "trainer_details_sent"},
            "office_mail_category": "trainer_details_sent",
        }
        latest_mail2_details_body = _latest_authored_email_text(body) or _strip_quoted_email_history(body) or body
        # Mail 2 is a legacy thread type.  The current workflow asks for the
        # profile and interview slots in Mail 1, so a reply containing valid
        # slots must go directly to the client handoff instead of triggering
        # another request for the same trainer details.
        slot_followup_already_used = source_mail_type == "mail2_followup"
        requested_followup_items = [
            _clean(item)
            for item in (current_trainer_state.get("missing_requested_details") or [])
            if _clean(item)
        ]
        followup_requested_slots = any("slot" in item.lower() for item in requested_followup_items)
        slot_was_the_only_followup_gap = bool(requested_followup_items) and all(
            "slot" in item.lower() for item in requested_followup_items
        )
        pending_mail1_slot_text = _clean(current_trainer_state.get("pending_slot_reply_text"))
        combined_slot_reply = latest_mail2_details_body
        if slot_followup_already_used and followup_requested_slots and pending_mail1_slot_text:
            combined_slot_reply = f"{pending_mail1_slot_text}\n{latest_mail2_details_body}"
        legacy_slot_intent = _slot_reply_intent(
            combined_slot_reply if slot_was_the_only_followup_gap else latest_mail2_details_body
        )
        # A reply to the one slot follow-up is not asked again. Valid slots
        # still go straight to the client. An older Mail 2 thread may send
        # that single follow-up when the slots were never requested.
        if legacy_slot_intent == "valid_slots" or (
            not slot_followup_already_used
            and legacy_slot_intent in {"unclear_slots", "too_many_slots", "rejected"}
        ):
            slot_result = await _handle_trainer_slot_reply(
                db,
                {
                    **trainer_doc,
                    "classification_body": combined_slot_reply,
                    "source_outbound_mail_type": "mail3",
                },
            )
            if slot_result.get("attempted"):
                success = bool(slot_result.get("success"))
                handoff_retry_pending = _client_handoff_retry_pending(slot_result)
                update = {
                    "processed": not handoff_retry_pending,
                    "processed_at": now,
                    "status": "processed" if slot_result.get("pending_approval") else "auto_sent" if success else "pending_retry" if handoff_retry_pending else "needs_manual_review",
                    "reply_status": "client_handoff_pending_approval" if slot_result.get("pending_approval") else "slots_sent_to_client" if success else "client_handoff_retry_pending" if handoff_retry_pending else "pending_review",
                    "reply_template_key": "client_slots" if success else "trainer_slot_reply",
                    "trainer_slot_reply": slot_result,
                    "auto_send_candidate": False,
                    "auto_send_eligible": False,
                    "auto_send_ready": False,
                    "auto_send_error": "" if success else slot_result.get("error", slot_result.get("reason", "")),
                    "reply_error": "" if success else slot_result.get("error", slot_result.get("reason", "")),
                    "auto_send_retry_after": None if success else slot_result.get("retry_after") if handoff_retry_pending else None,
                    "updated_at": _now(),
                }
                await db["client_emails"].update_one({"email_id": email_doc.get("email_id")}, {"$set": update})
                return {
                    "processed": not handoff_retry_pending,
                    "email_id": email_doc.get("email_id"),
                    "status": update["status"],
                    "reason": "legacy_mail2_slots_forwarded",
                    "trainer_slot_reply": slot_result,
                }
        evidence_doc = _trainer_detail_evidence_doc(trainer_doc, current_trainer_state)
        evidence_text = evidence_doc.get("classification_body") or latest_mail2_details_body
        document_review = await _persist_trainer_requirement_fit(
            db, trainer_doc, mail2_requirement, current_trainer_state,
        )
        missing_requested_details = _trainer_missing_requested_details(evidence_text, mail2_requirement, evidence_doc)
        if missing_requested_details:
            # Do not send a follow-up Mail 2.  Mail 1 already asked for the
            # entire requirement, profile and three slots; re-asking creates
            # duplicate and confusing trainer emails.
            update = {
                "processed": True,
                "processed_at": now,
                "status": "processed",
                "reply_status": "details_recorded_waiting_for_slots",
                "reply_template_key": "trainer_details_recorded",
                "email_classification": {"person_type": "trainer", "scenario": "trainer_details_partial"},
                "office_mail_category": "trainer_details_partial",
                "missing_requested_details": missing_requested_details,
                "document_review": document_review,
                "auto_send_candidate": False,
                "auto_send_eligible": False,
                "auto_send_ready": False,
                "auto_send_error": "",
                "reply_error": "",
                "reply_sent": False,
                "updated_at": _now(),
            }
            await db["client_emails"].update_one({"email_id": email_doc.get("email_id")}, {"$set": update})
            await _mark_shortlist_trainer_reply_received(
                db,
                trainer_doc,
                stage="mail1",
                status="details_received",
                reply_at=now,
                error="",
            )
            return {
                "processed": True,
                "email_id": email_doc.get("email_id"),
                "status": update["status"],
                "reason": "trainer_details_recorded_waiting_for_slots",
                "missing_requested_details": missing_requested_details,
            }
        await _mark_shortlist_trainer_reply_received(
            db,
            trainer_doc,
            stage="mail2",
            status="trainer_details_received",
            reply_at=now,
        )
        # A Mail 2 follow-up is only for an item missing from Mail 1. When the
        # trainer had already supplied the three slots in Mail 1, use those
        # saved slots now that the profile/details are complete. Do not start
        # the old commercial-forwarding branch or send another trainer mail.
        stored_slot_text = _clean(
            current_trainer_state.get("pending_slot_reply_text")
            or current_trainer_state.get("slot_reply_text")
            or current_trainer_state.get("availability_text")
        )
        if slot_followup_already_used and followup_requested_slots and stored_slot_text:
            stored_slot_text = f"{stored_slot_text}\n{latest_mail2_details_body}"
        slot_result: Dict[str, Any] = {"attempted": False, "success": False, "reason": "missing_valid_slots"}
        if _slot_reply_intent(stored_slot_text) == "valid_slots":
            slot_result = await _handle_trainer_slot_reply(
                db,
                {
                    **trainer_doc,
                    "classification_body": stored_slot_text,
                    "source_outbound_mail_type": "mail3",
                },
            )
        success = bool(slot_result.get("success"))
        handoff_retry_pending = _client_handoff_retry_pending(slot_result)
        update = {
            "processed": not handoff_retry_pending,
            "processed_at": now,
            "status": "processed" if slot_result.get("pending_approval") else "processed" if success else "pending_retry" if handoff_retry_pending else "needs_manual_review",
            "reply_status": "client_handoff_pending_approval" if slot_result.get("pending_approval") else "slots_sent_to_client" if success else "client_handoff_retry_pending" if handoff_retry_pending else "pending_review",
            "reply_template_key": "client_slots" if success else "trainer_details_received",
            "email_classification": {"person_type": "trainer", "scenario": "trainer_details_sent"},
            "office_mail_category": "trainer_details_sent",
            "trainer_details_received": True,
            "trainer_details_received_at": now,
            "document_review": document_review,
            "slot_result": slot_result,
            "auto_send_candidate": False,
            "auto_send_eligible": False,
            "auto_send_ready": False,
            "auto_send_block_reason": "",
            "auto_send_error": "" if success else slot_result.get("error", slot_result.get("reason", "")),
            "reply_error": "" if success else slot_result.get("error", slot_result.get("reason", "")),
            "auto_send_retry_after": None if success else slot_result.get("retry_after") if handoff_retry_pending else None,
            "updated_at": _now(),
        }
        await db["client_emails"].update_one({"email_id": email_doc.get("email_id")}, {"$set": update})
        return {
            "processed": not handoff_retry_pending,
            "email_id": email_doc.get("email_id"),
            "status": update["status"],
            "reason": "trainer_mail2_details_and_slots_forwarded" if success else "trainer_mail2_details_received_waiting_for_slots",
            "slots": slot_result,
        }

    latest_body = _strip_quoted_email_history(body)
    extraction_body = latest_body or body
    extracted = _extract_requirement_from_email(
        subject=subject,
        body=extraction_body,
        sender_email=email_doc.get("from_email") or "",
        sender_name=email_doc.get("from_name") or "",
    )
    extracted = _merge_client_toc_attachment_topics(extracted, email_doc)
    extracted = _merge_existing_requirement_context(extracted, email_doc)
    extracted = await _merge_requirement_record_context(db, extracted, email_doc.get("requirement_id"))
    attachment_validation = _validate_trainer_attachments_against_requirement(email_doc, extracted)
    toc_recheck = _build_toc_recheck_state(email_doc, attachment_validation)
    if email_doc.get("email_id"):
        await db["client_emails"].update_one(
            {"email_id": email_doc.get("email_id")},
            {"$set": {
                "attachment_validation": attachment_validation,
                "toc_recheck": toc_recheck,
                "updated_at": _now(),
            }},
        )
    classification_body = latest_body
    classification = classify_email(
        subject=subject,
        body=classification_body,
        sender_email=email_doc.get("from_email") or "",
        sender_name=email_doc.get("from_name") or "",
    )
    attachments = email_doc.get("attachments") or []
    pdf_attachments = [
        item for item in attachments
        if isinstance(item, dict) and str(item.get("filename") or "").lower().endswith(".pdf")
    ]
    source_mail_type = str(email_doc.get("source_outbound_mail_type") or "").strip().lower()
    po_context = bool(
        source_mail_type in {"client_po_request", "client_po", "client_purchase_order_request"}
        or re.search(r"\b(purchase\s*order|\bp\.?\s*o\.?\b|work\s*order)\b", f"{subject}\n{classification_body}", re.I)
        or any(re.search(r"\b(po|purchase|work.?order)\b", str(item.get("filename") or ""), re.I) for item in pdf_attachments)
    )
    po_extraction: Dict[str, Any] = {"status": "no_po_pdf", "documents": [], "fields": {}, "review_required": True}
    if pdf_attachments and po_context:
        po_extraction = await asyncio.to_thread(extract_purchase_order_attachments, pdf_attachments)
    is_client_po = classification.get("scenario") == "client_sends_po" or bool(
        po_context and po_extraction.get("documents")
    )
    # Finance is deliberately separate from trainer workflows.  A client PO
    # or invoice request creates a visible approval item; nothing is sent
    # until a human validates the PO/invoice values in the dashboard.
    if is_client_po or classification.get("scenario") == "client_asks_invoice":
        now = _now()
        source_email_id = email_doc.get("email_id") or f"INB-{uuid.uuid4().hex[:10].upper()}"
        existing_approval = await db["finance_approvals"].find_one(
            {"source_email_id": source_email_id}, {"_id": 0, "finance_id": 1, "status": 1, "invoice_id": 1},
        ) or {}
        finance_id = existing_approval.get("finance_id") or f"FIN-{uuid.uuid4().hex[:10].upper()}"
        if existing_approval.get("status") in {"invoice_sent", "processing_invoice", "rejected"}:
            already_sent = existing_approval.get("status") == "invoice_sent"
            await db["client_emails"].update_one(
                {"email_id": email_doc.get("email_id")},
                {"$set": {"processed": True, "status": "processed" if already_sent else "pending_approval", "reply_status": existing_approval.get("status"), "office_mail_category": "finance_invoice_sent" if already_sent else "finance_approval_required", "finance_approval_id": finance_id, "invoice_id": existing_approval.get("invoice_id"), "updated_at": _now()}},
            )
            return {"processed": True, "email_id": email_doc.get("email_id"), "status": existing_approval.get("status"), "reason": "finance_item_already_handled", "finance_id": finance_id, "invoice_id": existing_approval.get("invoice_id")}
        extracted_po = po_extraction.get("fields") or {}
        commercial_requirement: Dict[str, Any] = {}
        commercials: Dict[str, Any] = {}
        commercial_split_error = ""
        if email_doc.get("requirement_id"):
            commercial_requirement = await db["requirements"].find_one(
                {"requirement_id": email_doc.get("requirement_id")}, {"_id": 0},
            ) or {}
            if commercial_requirement:
                from shared.commercial_policy import commercial_breakdown
                commercials = commercial_breakdown(commercial_requirement)
                if commercials["needs_lab_price"]:
                    commercial_split_error = "The combined client budget needs an approved lab workbook amount."
                elif commercials["invalid"]:
                    commercial_split_error = "The combined client budget is lower than the lab commercial amount."
        if is_client_po:
            if email_doc.get("requirement_id"):
                await db["requirements"].update_one(
                    {"requirement_id": email_doc.get("requirement_id")},
                    {"$set": {"client_po_received": True, "client_po_received_at": now, "client_po_status": "received", "updated_at": now}},
                )
            if email_doc.get("requirement_id") and email_doc.get("trainer_id"):
                await db["shortlists"].update_one(
                    {"requirement_id": email_doc.get("requirement_id"), "top_trainers.trainer_id": email_doc.get("trainer_id")},
                    {"$set": {
                        "top_trainers.$.pipeline_status": "client_po_received",
                        "top_trainers.$.client_po_received": True,
                        "top_trainers.$.client_po_received_at": now,
                        "updated_at": now,
                    }},
                )
        await db["finance_approvals"].update_one(
            {"source_email_id": source_email_id},
            {"$set": {
                "finance_id": finance_id,
                "source_email_id": source_email_id,
                "client_email": _email_address(email_doc.get("from_email") or ""),
                "client_name": email_doc.get("from_name") or "",
                "requirement_id": email_doc.get("requirement_id") or "",
                "trainer_id": email_doc.get("trainer_id") or "",
                "subject": subject,
                "request_type": "po_to_invoice" if is_client_po else "invoice_request",
                "requirement_id": email_doc.get("requirement_id") or "",
                "trainer_id": email_doc.get("trainer_id") or "",
                "status": "pending_human_approval",
                "notification_title": "PO / Invoice Approval Required",
                "notification_message": "Final, complete POs are processed automatically. Incomplete or ambiguous documents remain in the review queue.",
                "attachment_names": [str(x.get("filename") or "") for x in attachments if isinstance(x, dict)],
                "purchase_order_extraction": po_extraction if is_client_po else {},
                "extracted_po_fields": extracted_po if is_client_po else {},
                "po_extraction_status": po_extraction.get("status") if is_client_po else "not_applicable",
                "commercial_breakdown": commercials,
                "commercial_split_required": bool(commercial_split_error),
                "commercial_split_error": commercial_split_error,
                "updated_at": now,
            }, "$setOnInsert": {"created_at": now}}, upsert=True,
        )
        # Create an invoice only from a final, non-placeholder PO. Draft and
        # indicative samples stay in the finance queue without creating a
        # misleading invoice record.
        auto_eligible = False
        if (
            is_client_po
            and extracted_po.get("po_number")
            and (extracted_po.get("total_amount") or 0) > 0
            and not extracted_po.get("draft_document")
            and not extracted_po.get("placeholder_fields")
            and not commercial_split_error
        ):
            # The training invoice only; the PO's separate lab invoice also
            # carries source_finance_id and must not be overwritten here.
            training_invoice_query = {"source_finance_id": finance_id, "invoice_kind": {"$ne": "lab"}, "status": {"$ne": "superseded"}}
            existing_invoice = await db["invoices"].find_one(
                training_invoice_query, {"_id": 0, "invoice_id": 1, "po_id": 1},
            ) or {}
            po_id = existing_invoice.get("po_id") or f"PO-{uuid.uuid4().hex[:10].upper()}"
            invoice_id = existing_invoice.get("invoice_id") or f"INV-{uuid.uuid4().hex[:10].upper()}"
            # A combined client PO is still fulfilled by two client invoices.
            # This finance item is the training invoice only; Lab Cost owns
            # the separate lab invoice and its send action.
            amount = float(commercials.get("training_client_amount") or extracted_po["total_amount"])
            gst_rate = float(extracted_po.get("gst_rate") or 0)
            description = "Training services" if commercials.get("lab_client_amount") else (
                extracted_po.get("description") or extracted_po.get("training_dates") or "Services as specified in client purchase order"
            )
            item = {"description": description, "quantity": 1, "rate": amount, "amount": amount}
            gst_amount = round(amount * gst_rate / 100, 2)
            draft_po = {
                "po_id": po_id, "po_number": extracted_po["po_number"], "client_po_number": extracted_po["po_number"],
                "client_po_date": extracted_po.get("po_date") or "", "client_name": extracted_po.get("client_name") or email_doc.get("from_name") or "",
                "client_email": _email_address(email_doc.get("from_email") or ""), "client_billing_address": extracted_po.get("billing_address") or "",
                "client_gstin": extracted_po.get("gstin") or "", "total_amount": amount, "gst_rate": gst_rate,
                "payment_terms": extracted_po.get("payment_terms") or "", "items": [item], "status": "received",
                "source_finance_id": finance_id, "requirement_id": email_doc.get("requirement_id") or "", "updated_at": now,
            }
            draft_invoice = {
                "invoice_id": invoice_id, "invoice_number": invoice_id, "po_id": po_id,
                "client_name": extracted_po.get("client_name") or email_doc.get("from_name") or "",
                "client_email": _email_address(email_doc.get("from_email") or ""),
                "client_billing_address": extracted_po.get("billing_address") or "", "client_address": extracted_po.get("billing_address") or "",
                "client_po_number": extracted_po["po_number"], "client_po_date": extracted_po.get("po_date") or "",
                "client_gstin": extracted_po.get("gstin") or "", "total_amount": amount, "gst_rate": gst_rate,
                "payment_terms": extracted_po.get("payment_terms") or "", "items": [item],
                "invoice_date": now.strftime("%d-%m-%Y"), "issue_date": now.strftime("%d-%m-%Y"),
                "due_date": extracted_po.get("due_date") or "", "commercials": {"subtotal": amount, "gst_rate": gst_rate, "gst_amount": gst_amount, "grand_total": round(amount + gst_amount, 2)},
                "balance_due": round(amount + gst_amount, 2), "status": "draft", "source_finance_id": finance_id,
                "requirement_id": email_doc.get("requirement_id") or "", "updated_at": now,
            }
            await db["purchase_orders"].update_one({"source_finance_id": finance_id}, {"$set": draft_po, "$setOnInsert": {"created_at": now}}, upsert=True)
            await db["invoices"].update_one(training_invoice_query, {"$set": draft_invoice, "$setOnInsert": {"created_at": now}}, upsert=True)
            await db["finance_approvals"].update_one(
                {"finance_id": finance_id},
                {"$set": {"po_id": po_id, "invoice_id": invoice_id, "invoice_status": "draft", "status": "pending_human_approval", "updated_at": now}},
            )
            if email_doc.get("requirement_id"):
                await db["requirements"].update_one(
                    {"requirement_id": email_doc.get("requirement_id")},
                    {"$set": {
                        "client_po_status": "invoice_generated", "invoice_status": "draft", "po_id": po_id, "invoice_id": invoice_id,
                        "lab_invoice_status": "required" if commercials.get("lab_client_amount") else "not_applicable",
                        "updated_at": now,
                    }},
                )
                if email_doc.get("trainer_id"):
                    await db["shortlists"].update_one(
                        {"requirement_id": email_doc.get("requirement_id"), "top_trainers.trainer_id": email_doc.get("trainer_id")},
                        {"$set": {"top_trainers.$.pipeline_status": "invoice_generated", "top_trainers.$.client_po_status": "invoice_generated", "updated_at": now}},
                    )

            auto_blockers = list(extracted_po.get("auto_processing_blockers") or [])
            sender_email = _email_address(email_doc.get("from_email") or "")
            linked_requirement = {}
            if email_doc.get("requirement_id"):
                linked_requirement = await db["requirements"].find_one(
                    {"requirement_id": email_doc.get("requirement_id")},
                    {"_id": 0, "requirement_id": 1, "status": 1, "client_email": 1},
                ) or {}
            if not sender_email:
                auto_blockers.append("Client sender email is missing")
            if not linked_requirement:
                auto_blockers.append("PO is not linked to a known training requirement")
            elif str(linked_requirement.get("status") or "").lower() in {"cancelled", "canceled", "rejected", "closed"}:
                auto_blockers.append("Linked training requirement is not active")
            elif _email_address(linked_requirement.get("client_email") or "").lower() != sender_email.lower():
                auto_blockers.append("PO sender does not match the linked client's email")
            auto_blockers = list(dict.fromkeys(auto_blockers))
            auto_eligible = bool(extracted_po.get("auto_processing_eligible") and not auto_blockers)
            await db["finance_approvals"].update_one(
                {"finance_id": finance_id},
                {"$set": {
                    "automation_status": "ready" if auto_eligible else "review_required",
                    "auto_processing_eligible": auto_eligible,
                    "auto_processing_blockers": auto_blockers,
                    "updated_at": now,
                }},
            )
            if auto_eligible:
                auto_payload = {
                    "client_name": extracted_po.get("client_name"),
                    "client_email": sender_email,
                    "po_number": extracted_po.get("po_number"),
                    "po_date": extracted_po.get("po_date") or "",
                    # Bill the training share only; the lab invoice is sent separately.
                    "total_amount": amount,
                    "gst_rate": float(extracted_po.get("gst_rate") or 0),
                    "billing_address": extracted_po.get("billing_address") or "",
                    "gstin": extracted_po.get("gstin") or "",
                    "payment_terms": extracted_po.get("payment_terms") or "",
                    "description": description,
                    "due_date": extracted_po.get("due_date") or "",
                }
                try:
                    async with httpx.AsyncClient(timeout=90) as client:
                        response = await client.post(
                            f"{TRAINER_SERVICE_URL}/api/v1/finance/approvals/{finance_id}/approve-send",
                            json=auto_payload,
                        )
                    response.raise_for_status()
                    result = response.json()
                    if result.get("status") != "invoice_sent":
                        raise RuntimeError("Invoice send was not confirmed by the finance service")
                    await db["client_emails"].update_one(
                        {"email_id": email_doc.get("email_id")},
                        {"$set": {
                            "processed": True,
                            "status": "processed",
                            "reply_status": "invoice_sent",
                            "office_mail_category": "finance_invoice_sent",
                            "classification_reason": "official_client_po_auto_invoiced",
                            "finance_approval_id": finance_id,
                            "purchase_order_extraction": po_extraction,
                            "invoice_id": result.get("invoice_id"),
                            "updated_at": _now(),
                        }},
                    )
                    return {
                        "processed": True,
                        "email_id": email_doc.get("email_id"),
                        "status": "invoice_sent",
                        "reason": "official_client_po_auto_invoiced",
                        "finance_id": finance_id,
                        "invoice_id": result.get("invoice_id"),
                        "purchase_order_extraction": po_extraction,
                    }
                except Exception as exc:
                    logger.exception("Automatic invoice processing failed for finance item %s", finance_id)
                    await db["finance_approvals"].update_one(
                        {"finance_id": finance_id, "status": {"$ne": "invoice_sent"}},
                        {"$set": {
                            "status": "automation_failed",
                            "automation_status": "retry_required",
                            "auto_processing_eligible": False,
                            "auto_processing_error": str(exc)[:500],
                            "updated_at": _now(),
                        }},
                    )
        fallback_status = "automation_failed" if auto_eligible else "automation_blocked"
        if not auto_eligible:
            await db["finance_approvals"].update_one(
                {"finance_id": finance_id, "status": {"$ne": "invoice_sent"}},
                {"$set": {
                    "status": "automation_blocked",
                    "automation_status": "blocked_by_missing_or_invalid_data",
                    "updated_at": now,
                }},
            )
        # Blocked and failed finance items cannot be approved in Finance, so
        # flag them. A PO that failed document validation also gets one
        # automatic request for a corrected PO listing the problems.
        attention_update: Dict[str, Any] = {
            "needs_attention": True,
            "attention_reason": (
                "po_automation_failed" if auto_eligible
                else "po_automation_blocked" if is_client_po
                else "invoice_request_review"
            ),
            "attention_resolved": False,
        }
        po_document_blockers = list(extracted_po.get("auto_processing_blockers") or []) if is_client_po else []
        po_problems = [] if auto_eligible else _po_correction_problems(po_document_blockers)
        po_correction: Dict[str, Any] = {}
        if po_problems:
            correction_doc = {**email_doc, "po_correction_blockers": po_document_blockers}
            correction_result = await _send_client_auto_reply(
                db,
                correction_doc,
                _po_correction_reply(correction_doc, po_problems),
                mail_type_override="client_po_correction_request",
                fixed_reply_kind="po_correction_request",
            )
            po_correction = {
                "sent": bool(correction_result.get("success")),
                "problems": po_problems,
                "to": correction_result.get("to"),
                "sent_at": correction_result.get("sent_at") if correction_result.get("success") else None,
                "error": correction_result.get("error", ""),
            }
            attention_update.update({"attention_reason": "po_validation_blocked", "po_correction_request": po_correction})
        await db["client_emails"].update_one({"email_id": email_doc.get("email_id")}, {"$set": {"processed": True, "status": fallback_status, "reply_status": fallback_status, "office_mail_category": "finance_automation", "classification_reason": "po_invoice_automation_blocked" if not auto_eligible else "po_invoice_automation_failed", "finance_approval_id": finance_id, "purchase_order_extraction": po_extraction if is_client_po else {}, **attention_update, "updated_at": now}})
        return {"processed": True, "email_id": email_doc.get("email_id"), "status": fallback_status, "reason": "po_invoice_automation_blocked" if not auto_eligible else "po_invoice_automation_failed", "finance_id": finance_id, "invoice_generated": bool(is_client_po and extracted_po.get("po_number") and (extracted_po.get("total_amount") or 0) > 0), "purchase_order_extraction": po_extraction if is_client_po else {}, "po_correction_request": po_correction}
    # Evaluate the classifier's own result before the overrides below rewrite
    # scenario/requires_human, and carry the reason with the classification.
    classifier_safety_hold = _classifier_safety_hold(classification)
    if classifier_safety_hold:
        classification = {**classification, "classifier_safety_hold": classifier_safety_hold}
    extracted_client_requirement = bool(
        not extracted.get("is_non_client_email")
        and extracted.get("direct_request_language")
        and _has_training_domain(extracted)
    )
    if extracted_client_requirement:
        classification = {
            **classification,
            "person_type": "corporate_client",
            "scenario": "new_training_requirement",
            "auto_reply_allowed": True,
            "requires_human": False,
        }
        extracted["is_training_request"] = True
        extracted["is_non_client_email"] = False
    non_requirement_person_types = {
        "trainer",
        "job_seeker",
        "vendor",
        "referral",
        "student",
        "media",
        "finance_legal",
        "partner",
        "internal_team",
        "system",
        "bounce",
        "ooo",
    }
    if (
        classification.get("person_type") in non_requirement_person_types
        or str(classification.get("scenario") or "").startswith("trainer_")
        or classification.get("scenario") in {
            "job_application",
            "vendor_hotlist",
            "referral",
            "student_enquiry",
            "media_enquiry",
            "finance_legal",
            "partnership",
        }
    ):
        extracted["is_non_client_email"] = True
        extracted["is_training_request"] = False
    details_later = _client_will_send_details_later(subject, classification_body)
    client_authorized_search = _client_wants_to_proceed_now(subject, classification_body)
    client_provided_details = _client_provided_requirement_details(subject, classification_body, extracted)
    client_coordination_intent = str(extracted.get("latest_coordination_intent") or "")
    if client_coordination_intent and not extracted.get("is_non_client_email"):
        classification = {
            **classification,
            "person_type": "corporate_client",
            "scenario": f"client_{client_coordination_intent}",
            "auto_reply_allowed": True,
            "requires_human": False,
        }
        extracted["is_non_client_email"] = False
    if details_later and not extracted.get("is_non_client_email"):
        classification = {
            **classification,
            "person_type": "corporate_client",
            "scenario": "client_will_share_details_later",
            "auto_reply_allowed": True,
            "requires_human": False,
        }
        extracted["is_non_client_email"] = False
        extracted["is_training_request"] = True
        extracted["direct_request_language"] = True
        extracted["confidence"] = max(_safe_float(extracted.get("confidence"), 0), 0.9)
    is_linked_client_requirement_reply = bool(
        email_doc.get("requirement_id")
        and _is_reply_thread(subject, email_doc)
        and extracted.get("is_training_request")
        and _has_training_domain(extracted)
    )
    if is_linked_client_requirement_reply and client_provided_details:
        classification = {
            **classification,
            "person_type": "corporate_client",
            "scenario": "client_requirement_details",
            "auto_reply_allowed": True,
            "requires_human": False,
        }
        extracted["is_non_client_email"] = False
        extracted["is_training_request"] = True
    should_start_trainer_search = _should_start_trainer_automation(subject, email_doc, extracted)
    confirmed_first_mail = _confirmed_requirement_on_first_client_mail(subject, email_doc, extracted)
    is_first_client_mail = bool(
        (extracted.get("direct_request_language") or confirmed_first_mail)
        and not _is_reply_thread(subject, email_doc)
        and not email_doc.get("requirement_id")
    )
    is_proposal_batch = bool(
        is_first_client_mail
        and _requirement_flow_from_email(extracted, classification_body) == "proposal"
    )
    details_ready_on_client_reply = bool(
        is_linked_client_requirement_reply
        and client_provided_details
        and not details_later
    )
    explicit_trainer_authorization = bool(
        client_authorized_search
        or details_later
        or email_doc.get("client_authorized_trainer_search")
    )
    if confirmed_first_mail:
        extracted["is_training_request"] = True
        extracted["is_non_client_email"] = False
    # A confirmed requirement on the opening client mail sends Mail 1 as soon
    # as ranking finds a trainer. Proposal mail still waits for a later reply
    # that authorizes the search or supplies the missing details.
    should_start_trainer_search = _should_send_trainer_mail1_now(
        automation_ready=should_start_trainer_search,
        confirmed_first_mail=confirmed_first_mail,
        is_first_client_mail=is_first_client_mail,
        explicit_trainer_authorization=explicit_trainer_authorization,
        details_ready_on_client_reply=details_ready_on_client_reply,
        is_training_request=bool(extracted.get("is_training_request")),
        has_domain=_has_training_domain(extracted),
    )
    if (
        extracted.get("is_training_request")
        and _has_training_domain(extracted)
        and (client_provided_details or client_authorized_search or details_later)
    ):
        extracted["confidence"] = max(_safe_float(extracted.get("confidence"), 0), 0.9)
    elif (
        extracted.get("is_training_request")
        and extracted.get("direct_request_language")
        and _has_training_domain(extracted)
        and not _is_reply_thread(subject, email_doc)
    ):
        # A first-time proposal inquiry with a clear topic is safe to acknowledge.
        # Missing logistics still prevent trainer outreach below.
        extracted["confidence"] = max(_safe_float(extracted.get("confidence"), 0), 0.9)
    reply: Dict[str, str] = {}
    template_reply: Dict[str, Any] = {}
    selected_template_key = ""
    if is_proposal_batch and not extracted.get("is_non_client_email"):
        reply = _proposal_batch_ack_reply(extracted, subject)
        selected_template_key = "proposal_batch_ack"
    elif client_coordination_intent and not extracted.get("is_non_client_email"):
        reply = _client_coordination_reply(client_coordination_intent, extracted, subject)
        selected_template_key = f"client_{client_coordination_intent}"
    elif extracted.get("is_training_request"):
        missing_details = extracted.get("needs_clarification") or []
        has_all_required_details = _has_all_required_client_details(extracted)
        if has_all_required_details:
            reply = _client_full_details_reply(extracted)
            selected_template_key = "client_full_details_received"
        elif missing_details:
            reply = _client_proceed_ack_reply(extracted, details_later=details_later)
            selected_template_key = "client_missing_details"
        elif client_authorized_search or details_later or client_provided_details:
            reply = _client_proceed_ack_reply(extracted, details_later=details_later)
            selected_template_key = "client_proceed_ack"
        else:
            reply = _client_reply_for_requirement(extracted)
            selected_template_key = "client_missing_details"
    elif extracted.get("direct_request_language") and not extracted.get("is_non_client_email"):
        reply = _client_clarification_reply(extracted)
        selected_template_key = "client_clarification"
    else:
        template_reply = build_auto_reply(
            classification,
            extracted,
            subject=subject,
            sender_name=email_doc.get("from_name") or "",
        )
        selected_template_key = template_reply.get("template_key") or ""
        if template_reply.get("body"):
            reply = {"subject": template_reply.get("subject") or subject, "body": template_reply["body"]}

    general_client_question = bool(
        not extracted.get("is_non_client_email")
        and not extracted.get("is_training_request")
        and not client_coordination_intent
        and _looks_like_general_client_question(subject, classification_body)
        and classification.get("person_type") not in non_requirement_person_types
        and classification.get("scenario") not in SAFETY_SCENARIOS
    )
    if general_client_question:
        classification = {
            **classification,
            "person_type": "corporate_client",
            "scenario": "general_client_question",
            "confidence": max(_safe_float(classification.get("confidence"), 0), 0.95),
            "auto_reply_allowed": True,
            "requires_human": False,
        }
        llm_reply = await _generate_general_client_question_reply(
            db, email_doc, classification, extracted, subject, classification_body,
        )
        if llm_reply:
            reply = llm_reply
            template_reply = {"auto_send_safe": True}
            selected_template_key = "gpt_general_client_question"
        else:
            # AI wording is off. A message tied to a requirement still gets the
            # professional acknowledgement from that client's stored facts.
            record_reply: Dict[str, Any] = {}
            if email_doc.get("requirement_id") or extracted.get("is_training_request"):
                from app.agents.offline_replies import reply_for_stored_message

                record_reply = await reply_for_stored_message(db, {
                    **email_doc,
                    "extracted": extracted,
                    "email_classification": classification,
                    "classification_body": classification_body,
                })
            if record_reply.get("body"):
                reply = record_reply
                template_reply = {"auto_send_safe": True}
                selected_template_key = "client_requirement_ack"
            else:
                reply = _approved_question_reply(email_doc.get("from_name") or "")
                reply["subject"] = reply_subject(subject, "Your Enquiry")
                template_reply = {"auto_send_safe": True}
                selected_template_key = "general_client_question_template"

    # A trainer can also ask a genuine question in an existing thread.  Run
    # this only after all deterministic mail/slot/detail routes above have
    # had priority, so it cannot replace a required workflow action.
    general_trainer_question = bool(
        not general_client_question
        and classification.get("person_type") == "trainer"
        and classification.get("scenario") in {
            "general_enquiry",
            "trainer_content_doubt",
            "trainer_logistics_query",
            "trainer_payment_query",
            "trainer_onsite_travel_query",
            "trainer_recording_material_policy",
        }
        and _looks_like_general_client_question(subject, classification_body)
        and classification.get("scenario") not in SAFETY_SCENARIOS
    )
    if general_trainer_question:
        trainer_reference = reply or _approved_question_reply(email_doc.get("from_name") or "Trainer")
        ai_question_reply = await _generate_verified_question_reply(
            db,
            email_doc=email_doc,
            classification=classification,
            extracted=extracted,
            subject=subject,
            body=classification_body,
            reference_reply=trainer_reference,
            recipient_kind="trainer",
        )
        if ai_question_reply:
            reply = ai_question_reply
        elif not await _global_ai_wording_enabled(db):
            from app.agents.offline_replies import trainer_reply_for_email

            record_reply = await trainer_reply_for_email(db, email_doc, classification_body)
            reply = record_reply if record_reply.get("body") else trainer_reference
        else:
            reply = trainer_reference
        classification = {
            **classification,
            "scenario": "trainer_general_question",
            "confidence": max(_safe_float(classification.get("confidence"), 0), 0.9),
            "auto_reply_allowed": True,
            "requires_human": False,
        }
        template_reply = {"auto_send_safe": True}
        selected_template_key = (
            "gpt_trainer_question" if ai_question_reply
            else "trainer_record_reply" if reply.get("from_records")
            else "trainer_question_template"
        )

    should_humanize_workflow_reply = bool(
        reply
        and selected_template_key != "gpt_general_client_question"
        and not classification.get("requires_human")
        and (
            classification.get("person_type") == "corporate_client"
            or extracted.get("is_training_request")
            or bool(client_coordination_intent)
        )
    )
    # Personalization engine: first requirement mails get one deterministic
    # plan (requested items, missing details, conflicts, batch type, greeting)
    # that drives a single LLM call and a no-LLM fallback.
    reply_plan: Optional[Dict[str, Any]] = None
    if (
        should_humanize_workflow_reply
        and is_first_client_mail
        and (
            selected_template_key in _PERSONALIZED_REQUIREMENT_TEMPLATES
            or confirmed_first_mail
        )
        and not extracted.get("is_non_client_email")
        and classification.get("person_type") != "trainer"
    ):
        try:
            from app.agents.reply_precheck import build_reply_plan, is_vendor_pitch

            # A training company offering us trainers keeps the existing handling.
            reply_plan = None if is_vendor_pitch(classification_body) else build_reply_plan(
                classification_body,
                extracted,
                batch_type="proposal" if is_proposal_batch else "confirmed",
                sender_name=email_doc.get("from_name") or "",
                subject=subject,
                seed=str(email_doc.get("email_id") or ""),
            )
        except Exception:
            logger.exception("Reply pre-check failed for %s; using the workflow template", email_doc.get("email_id"))
            reply_plan = None
    if should_humanize_workflow_reply:
        reply = await _humanize_verified_client_reply(
            db, email_doc, classification, extracted, subject, classification_body, reply,
            reply_plan=reply_plan,
        )
        if reply.get("llm_generation_failed"):
            logger.warning(
                "AI wording unavailable for verified workflow reply %s; using approved template %s",
                email_doc.get("email_id"),
                selected_template_key or "client_reply",
            )

    if reply:
        # Template mode and verified-template fallbacks share the same approved
        # wording bank as AI examples. Never rephrase an AI answer a second time.
        if (
            reply.get("generation_source", "template") in {"template", "verified_reference_only"}
            and not str(selected_template_key or "").startswith("gpt_")
            and not (reply.get("reply_analysis") or {}).get("provider") in {"ollama", "openai", "anthropic"}
        ):
            from app.agents.reply_wording import recent_sent_replies, vary_template
            current_topic = extracted.get("technology_needed") or extracted.get("technology") or extracted.get("domain") or subject
            recent_bodies = await recent_sent_replies(
                db, email_doc.get("from_email") or email_doc.get("sender"), topic=current_topic,
            )
            reply = {**reply, "template_reference_body": reply.get("body", ""), "body": vary_template(
                reply.get("body", ""), recent_bodies,
                seed=f"{email_doc.get('email_id', '')}:{selected_template_key}",
            )}
        if not general_trainer_question and classification.get("person_type") != "trainer":
            from app.agents.offline_replies import guard_client_body

            guarded_body = guard_client_body(reply.get("body") or "", classification_body, extracted)
            if guarded_body:
                reply = {**reply, "body": guarded_body}
        from app.routes.inbox_actions import _workflow_reply_analysis
        reply.setdefault("reply_analysis", _workflow_reply_analysis(classification, extracted, email_doc, selected_template_key))
        if (reply.get("reply_analysis") or {}).get("needs_human_review"):
            classification = {**classification, "requires_human": True, "auto_reply_allowed": False}

    is_client_requirement_template = bool(
        extracted.get("is_training_request")
        and selected_template_key in {"client_proceed_ack", "client_missing_details", "client_full_details_received"}
    )

    is_initial_requirement_request = (
        extracted.get("direct_request_language")
        and not extracted.get("is_non_client_email")
        and not _is_reply_thread(subject, email_doc)
    )
    initial_offline_logistics_fields = _initial_offline_logistics_fields(
        extracted,
        first_client_mail=is_initial_requirement_request,
    )
    if reply and initial_offline_logistics_fields:
        reply = {
            **reply,
            "body": _append_initial_offline_logistics_request(
                reply.get("body") or "",
                initial_offline_logistics_fields,
            ),
        }
    payment_approval_reason = _auto_send_risk_reason(email_doc)
    classifier_blocked_auto_send = bool(payment_approval_reason or classifier_safety_hold)
    classified_auto_reply_candidate = bool(
        template_reply.get("auto_send_safe")
        and classification.get("scenario") != "general_enquiry"
        and classification.get("person_type") not in {"unknown", "bounce", "system", "ooo"}
    )
    auto_send_candidate = bool(reply) and (
        not classifier_blocked_auto_send
        and (
            extracted.get("is_training_request")
            or extracted.get("direct_request_language")
            or is_initial_requirement_request
            or bool(client_coordination_intent)
            or general_client_question
            or general_trainer_question
            or classified_auto_reply_candidate
        )
    )
    confidence = max(_safe_float(extracted.get("confidence"), 0), _safe_float(classification.get("confidence"), 0))
    auto_send_eligible = auto_send_candidate and settings["enabled"] and confidence >= settings["threshold"]
    auto_send_ready = settings["enabled"] and auto_send_candidate and confidence >= settings["threshold"]
    auto_send_block_reason = ""
    if reply and classifier_safety_hold:
        auto_send_block_reason = f"requires_human_review:{classifier_safety_hold}"
    elif reply and classifier_blocked_auto_send:
        auto_send_block_reason = "requires_human_review" if classification.get("requires_human") else "classifier_auto_send_blocked"
    elif reply and not settings["enabled"]:
        auto_send_block_reason = "auto_send_disabled"
    elif reply and not auto_send_candidate:
        auto_send_block_reason = "not_auto_send_candidate"
    elif reply and confidence < settings["threshold"]:
        auto_send_block_reason = "confidence_below_threshold"
    # Owner decision: a reply held only by a risk keyword or classifier hold
    # is answered with a neutral acknowledgment and flagged for attention.
    attention_reason = _attention_reason(payment_approval_reason, classifier_safety_hold)
    neutral_ack_allowed = _neutral_acknowledgment_allowed(
        email_doc, classification, settings, reply, payment_approval_reason, classifier_safety_hold,
    )

    # Enrich client and trainer drafts after deterministic and AI routes converge.
    # The same grounded body is archived, persisted, reviewed, and (when allowed) sent.
    if reply and (
        classification.get("person_type") == "corporate_client"
        or classification.get("person_type") == "trainer"
        or (bool(email_doc.get("requirement_id")) and not classification.get("person_type"))
    ):
        from app.routes.inbox_actions import _enrich_email_draft

        reply = await _enrich_email_draft(
            db,
            {**email_doc, "email_classification": classification},
            reply,
            extracted=extracted,
        )

    base_update = {
        "extracted": extracted,
        "email_classification": classification,
        "requires_human": bool(classification.get("requires_human")),
        "office_mail_category": classification.get("scenario"),
        "reply_template_key": selected_template_key,
        "confidence": confidence,
        "auto_send_confidence": confidence,
        "auto_send_threshold": settings["threshold"],
        "auto_send_candidate": auto_send_candidate,
        "auto_send_eligible": auto_send_eligible,
        "auto_send_ready": auto_send_ready,
        "auto_send_block_reason": auto_send_block_reason,
        "reply_analysis": reply.get("reply_analysis") if reply else {},
        "updated_at": now,
    }
    if reply:
        from app.agents.client_reply_context import draft_storage_fields

        base_update.update({
            **draft_storage_fields(reply),
            "ai_reply": reply["body"],
            "draft_reply": reply["body"],
        })

    send_email_doc = {
        **email_doc,
        "email_classification": classification,
        "office_mail_category": classification.get("scenario"),
        "reply_template_key": selected_template_key,
        "classification_body": classification_body,
    }

    source_mail_type_for_routing = str(send_email_doc.get("source_outbound_mail_type") or "").strip()
    if settings["enabled"] and not classifier_blocked_auto_send and classification.get("person_type") == "client":
        await _relay_selected_training_details(db, send_email_doc)
    try:
        client_question_result = await _relay_client_question_answer(db, send_email_doc)
    except Exception as exc:
        logger.exception("Client question-answer relay failed for %s", email_doc.get("email_id"))
        client_question_result = {"attempted": True, "success": False, "error": str(exc)}
    if client_question_result.get("attempted"):
        question_status = "auto_sent" if client_question_result.get("success") else "pending_retry"
        await db["client_emails"].update_one(
            {"email_id": email_doc.get("email_id")},
            {"$set": {
                **base_update,
                "processed": bool(client_question_result.get("success")),
                "status": question_status,
                "reply_status": question_status,
                "classification_reason": "client_question_answer_relayed",
                "question_resolution": client_question_result,
                "updated_at": _now(),
            }},
        )
        return {
            "processed": bool(client_question_result.get("success")),
            "reason": "client_question_answer_relayed",
            "status": question_status,
            "question_resolution": client_question_result,
        }
    try:
        client_logistics_result = await _relay_client_logistics_answer(db, send_email_doc)
    except Exception as exc:
        logger.exception("Client logistics answer relay failed for %s", email_doc.get("email_id"))
        client_logistics_result = {"attempted": True, "success": False, "error": str(exc)}
    if client_logistics_result.get("attempted"):
        await db["client_emails"].update_one({"email_id": email_doc.get("email_id")}, {"$set": {**base_update, "processed": True, "status": "auto_sent" if client_logistics_result.get("success") else "needs_manual_review", "reply_status": "auto_sent" if client_logistics_result.get("success") else "needs_manual_review", "classification_reason": "client_logistics_answer_relayed", "client_logistics": client_logistics_result, "updated_at": _now()}})
        return {"processed": True, "reason": "client_logistics_answer_relayed", "status": "auto_sent" if client_logistics_result.get("success") else "needs_manual_review", "client_logistics": client_logistics_result}
    trainer_logistics_record = await _record_post_selection_trainer_logistics_reply(db, send_email_doc)
    if trainer_logistics_record.get("attempted"):
        recorded = bool(trainer_logistics_record.get("success"))
        await db["client_emails"].update_one(
            {"email_id": email_doc.get("email_id")},
            {"$set": {**base_update, "processed": recorded, "status": "processed" if recorded else "needs_manual_review", "reply_status": "trainer_logistics_recorded" if recorded else "needs_manual_review", "classification_reason": "post_selection_trainer_logistics_reply", "trainer_logistics_record": trainer_logistics_record, "updated_at": _now()}},
        )
        return {"processed": recorded, "reason": "post_selection_trainer_logistics_reply", "status": "processed" if recorded else "needs_manual_review", "trainer_logistics": trainer_logistics_record}
    try:
        trainer_logistics_result = await _handle_trainer_logistics_question(db, send_email_doc)
    except Exception as exc:
        logger.exception("Trainer logistics clarification failed for %s", email_doc.get("email_id"))
        trainer_logistics_result = {"attempted": True, "success": False, "error": str(exc)}
    if trainer_logistics_result.get("attempted"):
        await db["client_emails"].update_one({"email_id": email_doc.get("email_id")}, {"$set": {**base_update, "processed": True, "status": "auto_sent" if trainer_logistics_result.get("success") else "needs_manual_review", "reply_status": "auto_sent" if trainer_logistics_result.get("success") else "needs_manual_review", "classification_reason": "trainer_logistics_question", "trainer_logistics": trainer_logistics_result, "updated_at": _now()}})
        return {"processed": True, "reason": "trainer_logistics_question", "status": "auto_sent" if trainer_logistics_result.get("success") else "needs_manual_review", "trainer_logistics": trainer_logistics_result}
    if general_trainer_question:
        try:
            trainer_question_result = await _handle_trainer_general_question(db, send_email_doc, reply or {})
        except Exception as exc:
            logger.exception("Trainer question resolution failed for %s", email_doc.get("email_id"))
            trainer_question_result = {"attempted": True, "success": False, "error": str(exc)}
        if trainer_question_result.get("attempted"):
            question_status = "auto_sent" if trainer_question_result.get("success") else "pending_retry"
            answer_body = _clean(trainer_question_result.get("answer"))
            if answer_body:
                base_update = {
                    **base_update,
                    "generated_reply": {
                        "subject": trainer_question_result.get("answer_subject") or (reply or {}).get("subject") or "",
                        "body": answer_body,
                    },
                    "ai_reply": answer_body,
                    "draft_reply": answer_body,
                    "reply_template_key": "trainer_record_reply",
                }
            await db["client_emails"].update_one(
                {"email_id": email_doc.get("email_id")},
                {"$set": {
                    **base_update,
                    "processed": bool(trainer_question_result.get("success")),
                    "status": question_status,
                    "reply_status": question_status,
                    "classification_reason": "trainer_question_resolution",
                    "question_resolution": trainer_question_result,
                    "updated_at": _now(),
                }},
            )
            return {
                "processed": bool(trainer_question_result.get("success")),
                "reason": "trainer_question_resolution",
                "status": question_status,
                "question_resolution": trainer_question_result,
            }
    if source_mail_type_for_routing in {"mail3", "mail3_slot_followup", "mail3_too_many_slots", "mail4_reschedule_request"}:
        try:
            trainer_slot_result = await _handle_trainer_slot_reply(db, send_email_doc)
        except Exception as exc:
            logger.exception("Trainer slot automation failed for %s", email_doc.get("email_id"))
            trainer_slot_result = {"attempted": True, "success": False, "error": str(exc)}
        if trainer_slot_result.get("attempted"):
            handoff_retry_pending = _client_handoff_retry_pending(trainer_slot_result)
            automation = {
                "auto_send_enabled": settings["enabled"],
                "auto_send_threshold": settings["threshold"],
                "auto_send_candidate": False,
                "auto_send_eligible": False,
                "auto_send_ready": False,
                "auto_send_block_reason": "",
                "client_authorized_search": False,
                "pending_client_reply": False,
                "sent": 1 if trainer_slot_result.get("success") else 0,
                "total": 1,
                "trainer_slot_automation": trainer_slot_result,
            }
            set_update: Dict[str, Any] = {
                **base_update,
                "status": "processed" if trainer_slot_result.get("pending_approval") else "auto_sent" if trainer_slot_result.get("success") else "pending_retry" if handoff_retry_pending else "needs_manual_review",
                "reply_status": "client_handoff_pending_approval" if trainer_slot_result.get("pending_approval") else "auto_sent" if trainer_slot_result.get("success") else "client_handoff_retry_pending" if handoff_retry_pending else "needs_manual_review",
                "processed": not handoff_retry_pending,
                "processed_at": trainer_slot_result.get("sent_at") or now,
                "classification_reason": "trainer_slot_reply",
                "reply_template_key": "trainer_slot_reply",
                "trainer_slot_automation": trainer_slot_result,
                "mail_automation": automation,
                "auto_send_candidate": False,
                "auto_send_eligible": False,
                "auto_send_ready": False,
                "auto_send_retry_after": None if trainer_slot_result.get("success") else trainer_slot_result.get("retry_after") if handoff_retry_pending else None,
                "updated_at": _now(),
            }
            await db["client_emails"].update_one({"email_id": email_doc.get("email_id")}, {"$set": set_update})
            return {
                "processed": not handoff_retry_pending,
                "reason": "trainer_slot_reply",
                "status": set_update.get("status"),
                "mail_automation": automation,
                "extracted": extracted,
            }

    try:
        interview_reschedule_result = await _handle_interview_reschedule_reply(db, send_email_doc)
    except Exception as exc:
        logger.exception("Interview reschedule automation failed for %s", email_doc.get("email_id"))
        interview_reschedule_result = {"attempted": True, "success": False, "error": str(exc)}
    if interview_reschedule_result.get("attempted"):
        automation = {
            "auto_send_enabled": settings["enabled"],
            "auto_send_threshold": settings["threshold"],
            "auto_send_candidate": False,
            "auto_send_eligible": False,
            "auto_send_ready": False,
            "auto_send_block_reason": "",
            "client_authorized_search": False,
            "pending_client_reply": False,
            "sent": 1 if interview_reschedule_result.get("success") else 0,
            "total": 1,
            "interview_reschedule": interview_reschedule_result,
        }
        set_update: Dict[str, Any] = {
            **base_update,
            "status": "auto_sent" if interview_reschedule_result.get("success") else "needs_manual_review",
            "reply_status": "auto_sent" if interview_reschedule_result.get("success") else "needs_manual_review",
            "processed": True,
            "processed_at": interview_reschedule_result.get("sent_at") or now,
            "classification_reason": "interview_reschedule",
            "interview_reschedule": interview_reschedule_result,
            "mail_automation": automation,
            "auto_send_candidate": False,
            "auto_send_eligible": False,
            "auto_send_ready": False,
            "updated_at": _now(),
        }
        await db["client_emails"].update_one({"email_id": email_doc.get("email_id")}, {"$set": set_update})
        return {
            "processed": True,
            "reason": "interview_reschedule",
            "status": set_update.get("status"),
            "mail_automation": automation,
            "extracted": extracted,
        }

    try:
        trainer_toc_result = await _handle_trainer_toc_reply(db, send_email_doc)
    except Exception as exc:
        logger.exception("Trainer ToC automation failed for %s", email_doc.get("email_id"))
        trainer_toc_result = {"attempted": True, "success": False, "error": str(exc)}
    if trainer_toc_result.get("attempted"):
        automation = {
            "auto_send_enabled": settings["enabled"],
            "auto_send_threshold": settings["threshold"],
            "auto_send_candidate": False,
            "auto_send_eligible": False,
            "auto_send_ready": False,
            "auto_send_block_reason": "",
            "client_authorized_search": False,
            "pending_client_reply": False,
            "sent": 0,
            "total": 1,
            "trainer_toc": trainer_toc_result,
        }
        set_update: Dict[str, Any] = {
            **base_update,
            "status": "auto_sent" if trainer_toc_result.get("success") else "needs_manual_review",
            "reply_status": "auto_sent" if trainer_toc_result.get("success") else "needs_manual_review",
            "processed": True,
            "processed_at": trainer_toc_result.get("sent_at") or now,
            "classification_reason": "trainer_toc_received",
            "trainer_toc": trainer_toc_result,
            "mail_automation": automation,
            "auto_send_candidate": False,
            "auto_send_eligible": False,
            "auto_send_ready": False,
            "updated_at": _now(),
        }
        await db["client_emails"].update_one({"email_id": email_doc.get("email_id")}, {"$set": set_update})
        return {
            "processed": True,
            "reason": "trainer_toc_received",
            "status": set_update.get("status"),
            "mail_automation": automation,
            "extracted": extracted,
        }

    try:
        # First check if the client reply indicates the trainer was selected
        try:
            client_selection_result = await _handle_client_selection_reply(db, send_email_doc)
        except NameError:
            client_selection_result = {"attempted": False}
        if client_selection_result.get("attempted"):
            client_slot_confirmation_result = client_selection_result
        else:
            client_rejection_result = await _handle_client_rejection_reply(db, send_email_doc)
            if client_rejection_result.get("attempted"):
                client_slot_confirmation_result = client_rejection_result
            else:
                client_slot_confirmation_result = await _handle_client_slot_confirmation_reply(db, send_email_doc)
    except Exception as exc:
        logger.exception("Client slot confirmation automation failed for %s", email_doc.get("email_id"))
        client_slot_confirmation_result = {"attempted": True, "success": False, "error": str(exc)}
    if client_slot_confirmation_result.get("attempted"):
        automation = {
            "auto_send_enabled": settings["enabled"],
            "auto_send_threshold": settings["threshold"],
            "auto_send_candidate": False,
            "auto_send_eligible": False,
            "auto_send_ready": False,
            "auto_send_block_reason": "",
            "client_authorized_search": False,
            "pending_client_reply": False,
            "sent": 1 if client_slot_confirmation_result.get("success") else 0,
            "total": 1,
            "client_slot_confirmation": client_slot_confirmation_result,
        }
        set_update: Dict[str, Any] = {
            **base_update,
            "status": "auto_sent" if client_slot_confirmation_result.get("success") else "needs_manual_review",
            "reply_status": "auto_sent" if client_slot_confirmation_result.get("success") else "needs_manual_review",
            "processed": True,
            "processed_at": client_slot_confirmation_result.get("sent_at") or now,
            "classification_reason": "client_slot_confirmation",
            "client_slot_confirmation": client_slot_confirmation_result,
            "mail_automation": automation,
            "auto_send_candidate": False,
            "auto_send_eligible": False,
            "auto_send_ready": False,
            "updated_at": _now(),
        }
        await db["client_emails"].update_one({"email_id": email_doc.get("email_id")}, {"$set": set_update})
        return {
            "processed": True,
            "reason": "client_slot_confirmation",
            "status": set_update.get("status"),
            "mail_automation": automation,
            "extracted": extracted,
        }

    try:
        trainer_slot_result = await _handle_trainer_slot_reply(db, send_email_doc)
    except Exception as exc:
        logger.exception("Trainer slot automation failed for %s", email_doc.get("email_id"))
        trainer_slot_result = {"attempted": True, "success": False, "error": str(exc)}
    if trainer_slot_result.get("attempted"):
        handoff_retry_pending = _client_handoff_retry_pending(trainer_slot_result)
        automation = {
            "auto_send_enabled": settings["enabled"],
            "auto_send_threshold": settings["threshold"],
            "auto_send_candidate": False,
            "auto_send_eligible": False,
            "auto_send_ready": False,
            "auto_send_block_reason": "",
            "client_authorized_search": False,
            "pending_client_reply": False,
            "sent": 1 if trainer_slot_result.get("success") else 0,
            "total": 1,
            "trainer_slot_automation": trainer_slot_result,
        }
        set_update: Dict[str, Any] = {
            **base_update,
            "status": "processed" if trainer_slot_result.get("pending_approval") else "auto_sent" if trainer_slot_result.get("success") else "pending_retry" if handoff_retry_pending else "needs_manual_review",
            "reply_status": "client_handoff_pending_approval" if trainer_slot_result.get("pending_approval") else "auto_sent" if trainer_slot_result.get("success") else "client_handoff_retry_pending" if handoff_retry_pending else "needs_manual_review",
            "processed": not handoff_retry_pending,
            "processed_at": trainer_slot_result.get("sent_at") or now,
            "classification_reason": "trainer_slot_reply",
            "trainer_slot_automation": trainer_slot_result,
            "mail_automation": automation,
            "auto_send_candidate": False,
            "auto_send_eligible": False,
            "auto_send_ready": False,
            "auto_send_retry_after": None if trainer_slot_result.get("success") else trainer_slot_result.get("retry_after") if handoff_retry_pending else None,
            "updated_at": _now(),
        }
        await db["client_emails"].update_one({"email_id": email_doc.get("email_id")}, {"$set": set_update})
        return {
            "processed": not handoff_retry_pending,
            "reason": "trainer_slot_reply",
            "status": set_update.get("status"),
            "mail_automation": automation,
            "extracted": extracted,
        }

    try:
        trainer_negotiation_result = await _handle_trainer_commercial_negotiation_reply(db, send_email_doc)
    except Exception as exc:
        logger.exception("Trainer commercial negotiation automation failed for %s", email_doc.get("email_id"))
        trainer_negotiation_result = {"attempted": True, "success": False, "error": str(exc)}
    if trainer_negotiation_result.get("attempted"):
        automation = {
            "auto_send_enabled": settings["enabled"],
            "auto_send_threshold": settings["threshold"],
            "auto_send_candidate": False,
            "auto_send_eligible": False,
            "auto_send_ready": False,
            "auto_send_block_reason": "",
            "client_authorized_search": False,
            "pending_client_reply": False,
            "sent": 1 if trainer_negotiation_result.get("success") else 0,
            "total": 1,
            "trainer_commercial_negotiation": trainer_negotiation_result,
        }
        set_update: Dict[str, Any] = {
            **base_update,
            "status": "auto_sent" if trainer_negotiation_result.get("success") else "needs_manual_review",
            "reply_status": "auto_sent" if trainer_negotiation_result.get("success") else "needs_manual_review",
            "processed": True,
            "processed_at": trainer_negotiation_result.get("sent_at") or now,
            "classification_reason": "trainer_commercial_negotiation_reply",
            "trainer_commercial_negotiation": trainer_negotiation_result,
            "mail_automation": automation,
            "auto_send_candidate": False,
            "auto_send_eligible": False,
            "auto_send_ready": False,
            "updated_at": _now(),
        }
        await db["client_emails"].update_one({"email_id": email_doc.get("email_id")}, {"$set": set_update})
        return {
            "processed": True,
            "reason": "trainer_commercial_negotiation_reply",
            "status": set_update.get("status"),
            "mail_automation": automation,
            "extracted": extracted,
        }

    try:
        client_budget_result = await _handle_client_budget_reply(db, send_email_doc)
    except Exception as exc:
        logger.exception("Client budget automation failed for %s", email_doc.get("email_id"))
        client_budget_result = {"attempted": True, "success": False, "error": str(exc)}
    if client_budget_result.get("attempted"):
        automation = {
            "auto_send_enabled": settings["enabled"],
            "auto_send_threshold": settings["threshold"],
            "auto_send_candidate": False,
            "auto_send_eligible": False,
            "auto_send_ready": False,
            "auto_send_block_reason": "",
            "client_authorized_search": False,
            "pending_client_reply": False,
            "sent": 1 if client_budget_result.get("success") else 0,
            "total": 1,
            "client_budget_automation": client_budget_result,
        }
        set_update: Dict[str, Any] = {
            **base_update,
            "status": "auto_sent" if client_budget_result.get("success") else "needs_manual_review",
            "reply_status": "auto_sent" if client_budget_result.get("success") else "needs_manual_review",
            "processed": True,
            "processed_at": client_budget_result.get("sent_at") or now,
            "classification_reason": "client_budget_reply",
            "reply_template_key": "client_budget_reply",
            "client_budget_automation": client_budget_result,
            "mail_automation": automation,
            "auto_send_candidate": False,
            "auto_send_eligible": False,
            "auto_send_ready": False,
            "updated_at": _now(),
        }
        await db["client_emails"].update_one({"email_id": email_doc.get("email_id")}, {"$set": set_update})
        return {
            "processed": True,
            "reason": "client_budget_reply",
            "status": set_update.get("status"),
            "mail_automation": automation,
            "extracted": extracted,
        }

    # A payment keyword changes only the reply. A training request still
    # creates its requirement below and gets the neutral acknowledgment there.
    if payment_approval_reason and not extracted.get("is_training_request"):
        set_update: Dict[str, Any] = {
            **base_update,
            "status": "pending_approval",
            "reply_status": "pending_approval",
            "processed": True,
            "processed_at": now,
            "classification_reason": "payment_approval_required",
            "mail_automation": {
                "auto_send_enabled": settings["enabled"],
                "auto_send_threshold": settings["threshold"],
                "auto_send_candidate": False,
                "auto_send_eligible": False,
                "auto_send_ready": False,
                "auto_send_block_reason": payment_approval_reason,
                "client_authorized_search": False,
                "pending_client_reply": bool(reply),
                "sent": 0,
                "total": 0,
            },
        }
        if neutral_ack_allowed:
            ack_summary, ack_update = await _send_neutral_acknowledgment(db, send_email_doc, attention_reason)
            set_update["mail_automation"]["client_reply"] = ack_summary
            set_update.update(ack_update)
            if ack_summary["sent"]:
                set_update.update({"status": "auto_acknowledged", "reply_status": "auto_acknowledged"})
                set_update["mail_automation"]["pending_client_reply"] = False
        await db["client_emails"].update_one({"email_id": email_doc.get("email_id")}, {"$set": set_update})
        return {
            "processed": True,
            "reason": "payment_approval_required",
            "status": set_update["status"],
            "mail_automation": set_update.get("mail_automation"),
            "extracted": extracted,
            "classification": classification,
        }

    if not extracted.get("is_training_request"):
        status = "auto_ignored" if reply else "spam"
        reason = "automatically_ignored_non_training_email"
        set_update: Dict[str, Any] = {
            **base_update,
            "status": status,
            "reply_status": "auto_ignored" if reply else "spam",
            "processed": True,
            "processed_at": now,
            "classification_reason": reason,
        }
        if reply:
            send_result: Dict[str, Any] = {
                "auto_send_enabled": settings["enabled"],
                "auto_send_threshold": settings["threshold"],
                "auto_send_candidate": auto_send_candidate,
                "auto_send_eligible": auto_send_eligible,
                "auto_send_ready": auto_send_ready,
                "auto_send_block_reason": auto_send_block_reason,
                "client_authorized_search": False,
                "pending_client_reply": False,
                "sent": 0,
                "total": 0,
            }
            set_update["mail_automation"] = send_result
            if _should_attempt_auto_reply(email_doc, settings, auto_send_eligible, reply, confidence=confidence):
                auto_reply_result = await _send_client_auto_reply(db, send_email_doc, reply)
                send_result["client_reply"] = {
                    "sent": bool(auto_reply_result.get("success")),
                    "to": auto_reply_result.get("to"),
                    "subject": auto_reply_result.get("subject"),
                    "error": auto_reply_result.get("error", ""),
                }
                if auto_reply_result.get("success"):
                    set_update.update({
                        "status": "auto_sent",
                        "reply_status": "auto_sent",
                        "reply_sent": True,
                        "reply_sent_at": auto_reply_result.get("sent_at"),
                        "reply_sent_for_message_id": auto_reply_result.get("source_gmail_message_id"),
                        "sent_reply_body": auto_reply_result.get("body") or reply["body"],
                        "sent_reply_subject": auto_reply_result.get("subject") or reply.get("subject"),
                        "auto_sent_at": auto_reply_result.get("sent_at"),
                        "auto_send_error": "",
                        "auto_send_candidate": False,
                        "auto_send_eligible": False,
                        "auto_send_ready": False,
                        "auto_send_retry_after": None,
                        "processed": True,
                        "processed_at": auto_reply_result.get("sent_at"),
                    })
                else:
                    error = auto_reply_result.get("error", "Send failed")
                    retry_after = _parse_retry_after(error)
                    set_update.update({
                        "status": "pending_approval" if retry_after else "needs_manual_review",
                        "reply_status": "pending_review" if retry_after else "needs_manual_review",
                        "reply_sent": False,
                        "auto_send_error": error,
                        "reply_error": error,
                        "auto_send_retry_after": retry_after,
                        "processed": True,
                        "processed_at": now,
                    })
            elif neutral_ack_allowed:
                ack_summary, ack_update = await _send_neutral_acknowledgment(db, send_email_doc, attention_reason)
                send_result["client_reply"] = ack_summary
                set_update.update(ack_update)
                if ack_summary["sent"]:
                    set_update.update({"status": "auto_acknowledged", "reply_status": "auto_acknowledged"})
            try:
                commercial_forward_result = await _forward_trainer_commercials_to_client(db, send_email_doc, classification)
            except Exception as exc:
                logger.exception("Trainer commercial forward failed for %s", email_doc.get("email_id"))
                commercial_forward_result = {"attempted": True, "success": False, "error": str(exc)}
            if commercial_forward_result.get("attempted"):
                send_result["client_commercial_forward"] = commercial_forward_result
                set_update["client_commercial_forward"] = commercial_forward_result
        unset_update = {} if reply else {"generated_reply": "", "ai_reply": "", "draft_reply": ""}
        await db["client_emails"].update_one(
            {"email_id": email_doc.get("email_id")},
            {"$set": set_update, **({"$unset": unset_update} if unset_update else {})},
        )
        return {
            "processed": True,
            "reason": reason,
            "status": set_update.get("status"),
            "mail_automation": set_update.get("mail_automation"),
            "extracted": extracted,
        }

    status_update: Dict[str, Any] = {
        **base_update,
        "auto_send_eligible": auto_send_eligible,
        "status": "automation_pending",
        "reply_status": "automation_pending",
    }
    await db["client_emails"].update_one({"email_id": email_doc.get("email_id")}, {"$set": status_update})

    must_wait_for_client_details = bool(
        selected_template_key == "client_missing_details"
        and not _is_reply_thread(subject, email_doc)
        and (extracted.get("needs_clarification") or details_later)
        and not client_provided_details
        and not _has_all_required_client_details(extracted)
        and not should_start_trainer_search
        and not details_later
    )
    if must_wait_for_client_details:
        send_result: Dict[str, Any] = {
            "auto_send_enabled": settings["enabled"],
            "auto_send_threshold": settings["threshold"],
            "auto_send_candidate": auto_send_candidate,
            "auto_send_eligible": auto_send_eligible,
            "auto_send_ready": auto_send_ready,
            "auto_send_block_reason": auto_send_block_reason,
            "client_authorized_search": False,
            "pending_client_reply": True,
            "sent": 0,
            "total": 0,
        }
        final_status = "pending_approval"
        reply_status = "pending_review"
        reply_sent_update: Dict[str, Any] = {}

        if reply and _should_attempt_auto_reply(email_doc, settings, auto_send_eligible, reply, confidence=confidence):
            auto_reply_result = await _send_client_auto_reply(db, send_email_doc, reply)
            send_result["client_reply"] = {
                "sent": bool(auto_reply_result.get("success")),
                "to": auto_reply_result.get("to"),
                "subject": auto_reply_result.get("subject"),
                "error": auto_reply_result.get("error", ""),
            }
            if auto_reply_result.get("success"):
                final_status = "auto_sent"
                reply_status = "auto_sent"
                send_result["sent"] = 1
                send_result["total"] = 1
                reply_sent_update.update({
                    "reply_sent": True,
                    "reply_sent_at": auto_reply_result.get("sent_at"),
                    "reply_sent_for_message_id": auto_reply_result.get("source_gmail_message_id"),
                    "sent_reply_body": auto_reply_result.get("body") or reply["body"],
                    "sent_reply_subject": auto_reply_result.get("subject") or reply.get("subject"),
                    "auto_sent_at": auto_reply_result.get("sent_at"),
                    "auto_send_error": "",
                    "auto_send_candidate": False,
                    "auto_send_eligible": False,
                    "auto_send_ready": False,
                    "auto_send_retry_after": None,
                })
            else:
                error = auto_reply_result.get("error", "Send failed")
                retry_after = _parse_retry_after(error)
                final_status = "pending_approval" if retry_after else "needs_manual_review"
                reply_status = "pending_review" if retry_after else "needs_manual_review"
                reply_sent_update.update({
                    "reply_sent": False,
                    "auto_send_error": error,
                    "reply_error": error,
                    "auto_send_retry_after": retry_after,
                })
        elif neutral_ack_allowed:
            ack_summary, ack_update = await _send_neutral_acknowledgment(db, send_email_doc, attention_reason)
            send_result["client_reply"] = ack_summary
            reply_sent_update.update(ack_update)
            if ack_summary["sent"]:
                final_status = reply_status = "auto_acknowledged"
                send_result["pending_client_reply"] = False

        wait_update = {
            "requirement_created": False,
            "client_authorized_trainer_search": False,
            "pending_trainer_automation": False,
            "mail_automation": send_result,
            "processed": True,
            "processed_at": now,
            "status": final_status,
            "reply_status": reply_status,
            "classification_reason": "waiting_for_client_requirement_details",
            "updated_at": now,
            **reply_sent_update,
        }
        await db["client_emails"].update_one({"email_id": email_doc.get("email_id")}, {"$set": wait_update})
        return {
            "processed": True,
            "reason": "waiting_for_client_requirement_details",
            "status": final_status,
            "mail_automation": send_result,
            "extracted": extracted,
        }

    try:
        requirement_result = await _create_requirement(
            email_doc,
            extracted,
            db,
            reuse_existing_client_requirement=not force_new_requirement and _is_reply_thread(subject, email_doc),
            force_new_requirement=force_new_requirement,
        )
        if requirement_result.get("deleted"):
            deleted_requirement_id = requirement_result.get("deleted_requirement_id") or email_doc.get("requirement_id") or ""
            skip_update = {
                "status": "deleted",
                "reply_status": "deleted",
                "deleted": True,
                "deleted_requirement_id": deleted_requirement_id,
                "processed": True,
                "processed_at": now,
                "updated_at": now,
                "pending_trainer_automation": False,
                "client_authorized_trainer_search": False,
            }
            await db["client_emails"].update_one(
                {"email_id": email_doc.get("email_id")},
                {"$set": skip_update, "$unset": {"requirement_id": ""}},
            )
            return {
                "processed": True,
                "reason": "requirement_deleted",
                "status": "deleted",
                "deleted_requirement_id": deleted_requirement_id,
            }
        requirement_id = requirement_result.get("requirement_id")
        if not requirement_id:
            raise RuntimeError("Core API did not return a requirement_id")

        existing_mail_automation = email_doc.get("mail_automation") or {}
        already_replied_to_latest = _has_replied_to_latest_message(email_doc)
        send_result: Dict[str, Any] = {
            "auto_send_enabled": settings["enabled"],
            "auto_send_threshold": settings["threshold"],
            "auto_send_candidate": auto_send_candidate,
            "auto_send_eligible": auto_send_eligible,
            "auto_send_ready": auto_send_ready,
            "auto_send_block_reason": auto_send_block_reason,
            "client_authorized_search": client_authorized_search,
            "pending_client_reply": bool(reply and is_client_requirement_template and not already_replied_to_latest),
            "sent": 0,
            "total": 0,
        }
        if not should_start_trainer_search:
            for key in ("client_reply", "intel_search", "trainer_mail"):
                if key in existing_mail_automation:
                    send_result[key] = existing_mail_automation[key]
            if _safe_int(existing_mail_automation.get("sent"), 0) > 0:
                send_result["sent"] = _safe_int(existing_mail_automation.get("sent"), 0)
                send_result["total"] = _safe_int(existing_mail_automation.get("total"), send_result["sent"])
        final_status = "auto_sent" if already_replied_to_latest else "pending_approval"
        reply_status = "auto_sent" if already_replied_to_latest else "pending_approval"
        reply_sent_update: Dict[str, Any] = {}

        needs_corrective_full_details_reply = bool(
            already_replied_to_latest
            and selected_template_key == "client_full_details_received"
            and reply
        )
        should_auto_send_reply = (
            needs_corrective_full_details_reply
            or _should_attempt_auto_reply(email_doc, settings, auto_send_eligible, reply, confidence=confidence)
        )
        if should_auto_send_reply:
            auto_reply_result = await _send_client_auto_reply(db, {**send_email_doc, "requirement_id": requirement_id}, reply, requirement_id)
            send_result["client_reply"] = {
                "sent": bool(auto_reply_result.get("success")),
                "to": auto_reply_result.get("to"),
                "subject": auto_reply_result.get("subject"),
                "error": auto_reply_result.get("error", ""),
            }
            if auto_reply_result.get("success"):
                final_status = "auto_sent"
                reply_status = "auto_sent"
                reply_sent_update.update({
                    "reply_sent": True,
                    "reply_sent_at": auto_reply_result.get("sent_at"),
                    "reply_sent_for_message_id": auto_reply_result.get("source_gmail_message_id"),
                    "sent_reply_body": auto_reply_result.get("body") or reply["body"],
                    "sent_reply_subject": auto_reply_result.get("subject") or reply.get("subject"),
                    "auto_sent_at": auto_reply_result.get("sent_at"),
                    "auto_send_error": "",
                    "auto_send_candidate": False,
                    "auto_send_eligible": False,
                    "auto_send_ready": False,
                    "auto_send_retry_after": None,
                })
                if initial_offline_logistics_fields:
                    try:
                        send_result["initial_offline_logistics"] = await _record_initial_offline_logistics_request(
                            db,
                            requirement_id=requirement_id,
                            fields=initial_offline_logistics_fields,
                            client_email=_email_address(email_doc.get("from_email") or email_doc.get("sender")),
                            subject=auto_reply_result.get("subject") or reply.get("subject") or "",
                            outbound_email_id=auto_reply_result.get("email_id") or "",
                        )
                    except Exception:
                        # The client reply has already been delivered. Keep the requirement
                        # moving and surface a log if its audit record could not be written.
                        logger.exception("Could not record initial offline logistics request for %s", requirement_id)
                if should_start_trainer_search:
                    try:
                        trainer_send_result = await _send_initial_trainer_mail(requirement_id, extracted)
                        trainer_sent_count = _safe_int(trainer_send_result.get("sent"), 0)
                        send_result["trainer_mail"] = trainer_send_result
                        send_result["sent"] = trainer_sent_count
                        send_result["total"] = _safe_int(trainer_send_result.get("total"), trainer_sent_count)
                        reply_sent_update.update(_trainer_automation_update(trainer_send_result))
                        if (
                            trainer_sent_count == 0
                            and _safe_int(trainer_send_result.get("total"), 0) > 0
                            and reply_sent_update.get("trainer_automation_status") == "failed"
                        ):
                            final_status = "trainer_email_failed"
                    except Exception as exc:
                        logger.exception("Trainer automation failed after auto client reply for %s", email_doc.get("email_id"))
                        send_result["trainer_mail"] = {"sent": 0, "error": str(exc)}
                        final_status = "trainer_email_failed"
                        reply_sent_update.update({
                            "trainer_automation_status": "failed",
                            "trainer_automation_error": str(exc),
                            "trainer_automation_failed_at": _now(),
                            "pending_trainer_automation": True,
                            "auto_send_retry_after": _parse_retry_after(str(exc)),
                        })
            else:
                error = auto_reply_result.get("error", "Send failed")
                retry_after = _parse_retry_after(error)
                final_status = "pending_approval" if retry_after else "needs_manual_review"
                reply_status = "pending_review" if retry_after else "needs_manual_review"
                reply_sent_update.update({
                    "reply_sent": False,
                    "auto_send_error": error,
                    "reply_error": error,
                    "auto_send_retry_after": retry_after,
                })
        elif neutral_ack_allowed:
            ack_summary, ack_update = await _send_neutral_acknowledgment(
                db, {**send_email_doc, "requirement_id": requirement_id}, attention_reason, requirement_id,
            )
            send_result["client_reply"] = ack_summary
            reply_sent_update.update(ack_update)
            if ack_summary["sent"]:
                final_status = reply_status = "auto_acknowledged"
                send_result["pending_client_reply"] = False

        trainer_already_handled = "trainer_automation_status" in reply_sent_update
        if should_start_trainer_search and not trainer_already_handled:
            try:
                trainer_send_result = await _send_initial_trainer_mail(requirement_id, extracted)
                trainer_sent_count = _safe_int(trainer_send_result.get("sent"), 0)
                send_result["trainer_mail"] = trainer_send_result
                send_result["sent"] = trainer_sent_count
                send_result["total"] = _safe_int(trainer_send_result.get("total"), trainer_sent_count)
                reply_sent_update.update(_trainer_automation_update(trainer_send_result))
                if trainer_sent_count == 0 and _safe_int(trainer_send_result.get("total"), 0) > 0 and reply_sent_update.get("trainer_automation_status") == "failed":
                    final_status = "trainer_email_failed"
            except Exception as exc:
                logger.exception("Trainer automation retry failed for %s", email_doc.get("email_id"))
                send_result["trainer_mail"] = {"sent": 0, "error": str(exc)}
                final_status = "trainer_email_failed"
                reply_sent_update.update({
                    "trainer_automation_status": "failed",
                    "trainer_automation_error": str(exc),
                    "trainer_automation_failed_at": _now(),
                    "pending_trainer_automation": True,
                    "auto_send_retry_after": _parse_retry_after(str(exc)),
                })

        update = {
            "requirement_id": requirement_id,
            "requirement_created": True,
            "requirement_created_at": now,
            "client_authorized_trainer_search": client_authorized_search,
            "pending_trainer_automation": should_start_trainer_search,
            "mail_automation": send_result,
            "processed": True,
            "processed_at": now,
            "status": final_status,
            "reply_status": reply_status,
            "updated_at": now,
            **reply_sent_update,
        }
        if force_new_requirement:
            update.update({
                "deleted": False,
                "deleted_at": None,
                "deleted_requirement_id": "",
            })
        await db["client_emails"].update_one({"email_id": email_doc.get("email_id")}, {"$set": update})
        return {
            "processed": True,
            "requirement_id": requirement_id,
            "status": final_status,
            "mail_automation": send_result,
        }
    except Exception as exc:
        logger.exception("Client requirement automation failed for %s", email_doc.get("email_id"))
        fallback_update: Dict[str, Any] = {
            "status": "needs_manual_review",
            "reply_status": "needs_manual_review",
            "automation_error": str(exc),
            "updated_at": _now(),
        }
        fallback_mail_automation: Dict[str, Any] = {
            "auto_send_enabled": settings["enabled"],
            "auto_send_threshold": settings["threshold"],
            "auto_send_candidate": auto_send_candidate,
            "auto_send_eligible": auto_send_eligible,
            "auto_send_ready": auto_send_ready,
            "auto_send_block_reason": auto_send_block_reason,
            "client_authorized_search": client_authorized_search,
            "pending_client_reply": bool(reply and is_client_requirement_template),
            "sent": 0,
            "total": 0,
        }
        if reply and _should_attempt_auto_reply(email_doc, settings, auto_send_eligible, reply, confidence=confidence):
            try:
                auto_reply_result = await _send_client_auto_reply(db, send_email_doc, reply)
                fallback_mail_automation["client_reply"] = {
                    "sent": bool(auto_reply_result.get("success")),
                    "to": auto_reply_result.get("to"),
                    "subject": auto_reply_result.get("subject"),
                    "error": auto_reply_result.get("error", ""),
                }
                if auto_reply_result.get("success"):
                    fallback_update.update({
                        "status": "auto_sent",
                        "reply_status": "auto_sent",
                        "reply_sent": True,
                        "reply_sent_at": auto_reply_result.get("sent_at"),
                        "reply_sent_for_message_id": auto_reply_result.get("source_gmail_message_id"),
                        "sent_reply_body": auto_reply_result.get("body") or reply["body"],
                        "sent_reply_subject": auto_reply_result.get("subject") or reply.get("subject"),
                        "auto_sent_at": auto_reply_result.get("sent_at"),
                        "auto_send_error": "",
                        "auto_send_retry_after": None,
                        "processed": True,
                        "processed_at": auto_reply_result.get("sent_at") or _now(),
                    })
                else:
                    error = auto_reply_result.get("error", "Send failed")
                    fallback_update.update({
                        "reply_sent": False,
                        "auto_send_error": error,
                        "reply_error": error,
                        "auto_send_retry_after": _parse_retry_after(error),
                    })
            except Exception as reply_exc:
                logger.exception("Fallback client auto-reply failed for %s", email_doc.get("email_id"))
                fallback_update.update({
                    "reply_sent": False,
                    "auto_send_error": str(reply_exc),
                    "reply_error": str(reply_exc),
                    "auto_send_retry_after": _parse_retry_after(str(reply_exc)),
                })
        fallback_update["mail_automation"] = fallback_mail_automation
        await db["client_emails"].update_one(
            {"email_id": email_doc.get("email_id")},
            {"$set": fallback_update},
        )
        return {
            "processed": bool(fallback_update.get("processed")),
            "reason": "automation_failed",
            "error": str(exc),
            "status": fallback_update.get("status"),
            "mail_automation": fallback_mail_automation,
        }


async def _find_existing_client_email_for_reply(
    db: AsyncIOMotorDatabase,
    from_email: str,
    subject: Any,
    message_id: str,
    thread_message_ids: List[str],
    is_thread_reply: bool,
) -> Optional[Dict[str, Any]]:
    message_id_candidates = _message_id_candidates(message_id)
    if message_id_candidates:
        exact_match = await db["client_emails"].find_one(
            {
                "gmail_message_id": {"$in": message_id_candidates},
                "deleted": {"$ne": True},
                "status": {"$ne": "deleted"},
                "reply_status": {"$ne": "deleted"},
            },
            {"_id": 0},
            sort=[("updated_at", -1), ("created_at", -1)],
        )
        if exact_match:
            return exact_match
        deleted_exact_match = await db["client_emails"].find_one(
            {
                "gmail_message_id": {"$in": message_id_candidates},
                "$or": [
                    {"deleted": True},
                    {"status": "deleted"},
                    {"reply_status": "deleted"},
                ],
            },
            {"_id": 0},
            sort=[("updated_at", -1), ("created_at", -1)],
        )
        if deleted_exact_match:
            return deleted_exact_match

    if is_thread_reply and thread_message_ids:
        message_match = await db["client_emails"].find_one(
            {
                "deleted": {"$ne": True},
                "status": {"$ne": "deleted"},
                "reply_status": {"$ne": "deleted"},
                "$or": [
                    {"latest_gmail_message_id": {"$in": thread_message_ids}},
                    {"thread_message_ids": {"$in": thread_message_ids}},
                    {"in_reply_to": {"$in": thread_message_ids}},
                ],
            },
            {"_id": 0},
            sort=[("updated_at", -1), ("created_at", -1)],
        )
        if message_match:
            return message_match

    if not from_email or not is_thread_reply:
        return None

    cursor = (
        db["client_emails"]
        .find(
            {
                "from_email": {"$regex": f"^{re.escape(from_email)}$", "$options": "i"},
                "requirement_id": {"$exists": True, "$nin": ["", None]},
                "deleted": {"$ne": True},
                "status": {"$nin": ["spam", "rejected"]},
                "reply_status": {"$ne": "deleted"},
            },
            {"_id": 0},
        )
        .sort("updated_at", -1)
        .limit(25)
    )
    async for candidate in cursor:
        if _subjects_match_thread(subject, candidate.get("subject")):
            return candidate
    return None


async def _find_outbound_log_for_reply(
    db: AsyncIOMotorDatabase,
    from_email: str,
    subject: Any,
    message_ids: List[str],
    body: Any = "",
    received_at: Any = None,
    is_thread_reply: bool = False,
) -> Optional[Dict[str, Any]]:
    if not from_email:
        return None

    received_dt = _parse_datetime(received_at)
    sent_before_reply_query: Dict[str, Any] = {}
    if received_dt:
        sent_before_reply_query = {
            "$or": [
                {"sent_at": {"$lte": received_dt}},
                {"created_at": {"$lte": received_dt}},
                {"sent_at": {"$exists": False}, "created_at": {"$exists": False}},
            ]
        }

    message_id_candidates = _message_id_candidates(*message_ids)
    if message_id_candidates:
        exact_query: Dict[str, Any] = {
                "direction": "outbound",
                "status": "sent",
                "gmail_message_id": {"$in": message_id_candidates},
                "$or": [
                    {"recipient": {"$regex": f"^{re.escape(from_email)}$", "$options": "i"}},
                    {"to_email": {"$regex": f"^{re.escape(from_email)}$", "$options": "i"}},
                ],
        }
        if sent_before_reply_query:
            exact_query = {"$and": [exact_query, sent_before_reply_query]}
        exact = await db["email_logs"].find_one(
            exact_query,
            {"_id": 0},
            sort=[("created_at", -1)],
        )
        if exact:
            return exact

    reply_ref = _extract_trainer_reply_ref(subject, body)
    if reply_ref:
        ref_query: Dict[str, Any] = {
            "direction": "outbound",
            "status": "sent",
            "requirement_id": reply_ref["requirement_id"],
            "trainer_id": reply_ref["trainer_id"],
            "$or": [
                {"recipient": {"$regex": f"^{re.escape(from_email)}$", "$options": "i"}},
                {"to_email": {"$regex": f"^{re.escape(from_email)}$", "$options": "i"}},
            ],
        }
        if sent_before_reply_query:
            ref_query = {"$and": [ref_query, sent_before_reply_query]}
        ref_candidates = await (
            db["email_logs"]
            .find(
                ref_query,
                {"_id": 0},
            )
            .sort("created_at", -1)
            .limit(25)
            .to_list(25)
        )
        if ref_candidates:
            ref_candidates.sort(
                key=lambda log: (
                    _outbound_reply_stage_priority(log),
                    str(log.get("created_at") or ""),
                ),
                reverse=True,
            )
            for candidate in ref_candidates:
                if _subjects_match_thread(subject, candidate.get("subject")):
                    return candidate
            return ref_candidates[0]

    # A sender may later contact us with a new requirement. Do not attach that
    # message to an old trainer outreach merely because the address and subject
    # happen to be similar; only thread replies may use this loose fallback.
    if not is_thread_reply:
        return None

    fallback_query: Dict[str, Any] = {
        "direction": "outbound",
        "status": "sent",
        "requirement_id": {"$exists": True, "$nin": ["", None]},
        "$or": [
            {"recipient": {"$regex": f"^{re.escape(from_email)}$", "$options": "i"}},
            {"to_email": {"$regex": f"^{re.escape(from_email)}$", "$options": "i"}},
        ],
    }
    if sent_before_reply_query:
        fallback_query = {"$and": [fallback_query, sent_before_reply_query]}
    cursor = (
        db["email_logs"]
        .find(
            fallback_query,
            {"_id": 0},
        )
        .sort("created_at", -1)
        .limit(25)
    )
    async for log in cursor:
        if _subjects_match_thread(subject, log.get("subject")):
            return log
    return None


def _classify_inbound_attachment(attachment: Dict[str, Any], subject: str = "", body: str = "") -> str:
    """Route inbound documents before parsing; filenames alone are not CV proof."""
    filename = _clean((attachment or {}).get("filename")).lower()
    if re.search(r"\b(?:toc|agenda|curriculum|syllabus|course[ _-]?outline|module[ _-]?wise)\b", filename):
        return "toc"
    if re.search(r"\b(?:lab[ _-]?(?:cost|pricing|quote)|commercials?|quotation|pricing|budget)\b", filename):
        return "lab_cost"
    if re.search(r"\b(?:cv|resume|trainer[ _-]?profile|consultant[ _-]?profile|biodata)\b", filename):
        return "cv"
    context = f"{subject}\n{body[:1500]}".lower()
    mentioned = {
        "toc": bool(re.search(r"\b(?:toc|agenda|curriculum|syllabus|course[ _-]?outline)\b", context)),
        "lab_cost": bool(re.search(r"\b(?:lab[ _-]?(?:cost|pricing|quote)|commercials?|quotation|pricing|budget)\b", context)),
        "cv": bool(re.search(r"\b(?:cv|resume|trainer[ _-]?profile|consultant[ _-]?profile|biodata)\b", context)),
    }
    # If the mail talks about just one document type, use it.  Mixed or vague
    # mail is kept as "other" for review rather than mis-parsing a TOC as a CV.
    if sum(mentioned.values()) == 1:
        return next(kind for kind, present in mentioned.items() if present)
    return "other"


def _attachment_type_from_extracted_text(current_type: str, text: Any) -> str:
    """Classify generic document names from their extracted, auditable text."""
    if current_type != "other":
        return current_type
    content = str(text or "").lower()
    if not content:
        return current_type
    toc_markers = re.findall(r"\b(?:day\s*\d+|module\s*\d+|session\s*\d+|course\s+agenda|table\s+of\s+contents?)\b", content)
    if len(toc_markers) >= 2:
        return "toc"
    if re.search(
        r"\b(?:lab(?:oratory)?\s*(?:cost|pricing|estimate|quote)|per\s*(?:pax|participant|user)|"
        r"cloud\s*(?:lab|environment)|aws\s*(?:lab|sandbox)|azure\s*(?:lab|sandbox))\b",
        content,
        flags=re.IGNORECASE,
    ):
        return "lab_cost"
    profile_markers = re.findall(
        r"\b(?:professional\s+(?:summary|experience)|work\s+experience|employment\s+history|"
        r"education|technical\s+skills|certifications?|linkedin\.com)\b",
        content,
        flags=re.IGNORECASE,
    )
    if len(profile_markers) >= 2:
        return "cv"
    return current_type


def _extract_attachment_pages(attachment: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Extract page/section text so every later claim has source evidence."""
    filename = _clean((attachment or {}).get("filename"))
    encoded = (attachment or {}).get("content_base64")
    if not filename or not encoded:
        return []
    try:
        file_bytes = base64.b64decode(encoded, validate=True)
        lower = filename.lower()
        if lower.endswith(".pdf"):
            import fitz
            with fitz.open(stream=file_bytes, filetype="pdf") as document:
                pages = [
                    {"page": index + 1, "text": page.get_text("text")[:12000]}
                    for index, page in enumerate(document)
                ]
                # Scanned PDFs have no usable text layer. OCR only those pages
                # so normal PDFs remain fast and local (no AI/API charge).
                if not any(len(str(page.get("text") or "").strip()) >= 50 for page in pages):
                    import pytesseract
                    from PIL import Image
                    for index, page in enumerate(document):
                        image = Image.open(io.BytesIO(page.get_pixmap(matrix=fitz.Matrix(2, 2)).tobytes("png")))
                        pages[index] = {"page": index + 1, "text": pytesseract.image_to_string(image)[:12000], "ocr": True}
                return pages
        if lower.endswith(".docx"):
            from docx import Document
            document = Document(io.BytesIO(file_bytes))
            parts = [paragraph.text for paragraph in document.paragraphs if paragraph.text.strip()]
            for table in document.tables:
                for row in table.rows:
                    parts.extend(cell.text for cell in row.cells if cell.text.strip())
            return [{"page": 1, "text": "\n".join(parts)[:50000]}]
        if lower.endswith(".doc"):
            # Legacy Word documents need the container's antiword reader.
            with tempfile.NamedTemporaryFile(suffix=".doc") as temporary_file:
                temporary_file.write(file_bytes)
                temporary_file.flush()
                result = subprocess.run(
                    ["antiword", temporary_file.name],
                    check=False,
                    capture_output=True,
                    text=True,
                    timeout=30,
                )
            if result.returncode == 0 and result.stdout.strip():
                return [{"page": 1, "text": result.stdout[:50000]}]
        if lower.endswith(".xlsx"):
            from openpyxl import load_workbook
            workbook = load_workbook(io.BytesIO(file_bytes), read_only=True, data_only=True)
            pages = []
            for sheet in workbook.worksheets:
                rows = []
                for row in sheet.iter_rows(values_only=True):
                    values = [str(value).strip() for value in row if value not in (None, "")]
                    if values:
                        rows.append(" | ".join(values))
                if rows:
                    pages.append({"page": f"Sheet: {sheet.title}", "text": "\n".join(rows)[:50000]})
            return pages
        if lower.endswith(".xls"):
            import xlrd
            workbook = xlrd.open_workbook(file_contents=file_bytes)
            pages = []
            for sheet in workbook.sheets():
                rows = []
                for row_index in range(sheet.nrows):
                    values = [str(value).strip() for value in sheet.row_values(row_index) if str(value).strip()]
                    if values:
                        rows.append(" | ".join(values))
                if rows:
                    pages.append({"page": f"Sheet: {sheet.name}", "text": "\n".join(rows)[:50000]})
            return pages
        if lower.endswith((".txt", ".csv")):
            return [{"page": 1, "text": file_bytes.decode("utf-8", errors="replace")[:50000]}]
    except Exception:
        logger.exception("Could not extract attachment text for %s", filename)
    return []


def _evidence_lines(pages: List[Dict[str, Any]], pattern: str, limit: int = 5) -> List[Dict[str, Any]]:
    evidence: List[Dict[str, Any]] = []
    for page in pages:
        for line_number, line in enumerate(str(page.get("text") or "").splitlines(), start=1):
            if re.search(pattern, line, re.IGNORECASE):
                evidence.append({"page": page.get("page", 1), "line": line_number, "text": line[:500]})
                if len(evidence) >= limit:
                    return evidence
    return evidence


def _document_readability(text: Any, attachment_type: str = "other", ocr_used: bool = False) -> Dict[str, Any]:
    """Measure whether extracted text is sufficient to support a document decision."""
    content = str(text or "").strip()
    words = re.findall(r"[A-Za-z][A-Za-z0-9+#./-]*", content)
    word_count = len(words)
    letters = sum(character.isalpha() for character in content)
    non_space = max(1, len(re.sub(r"\s+", "", content)))
    alphabetic_ratio = letters / non_space
    distinct_ratio = len({word.lower() for word in words}) / max(word_count, 1)
    minimum_words = {"cv": 80, "toc": 12, "lab_cost": 15}.get(attachment_type, 40)
    if not content or word_count < max(5, minimum_words // 4):
        return {"status": "unreadable", "confidence": 0, "word_count": word_count,
                "ocr_used": bool(ocr_used), "reason": "insufficient_extracted_text"}
    confidence = min(70.0, 70.0 * word_count / minimum_words)
    confidence += 20.0 if alphabetic_ratio >= 0.55 else 5.0 if alphabetic_ratio >= 0.3 else 0.0
    confidence += 10.0 if distinct_ratio >= 0.18 else 0.0
    if ocr_used:
        confidence -= 8.0
    confidence = round(max(0.0, min(100.0, confidence)), 1)
    status = "readable" if confidence >= 70 else "partial"
    return {"status": status, "confidence": confidence, "word_count": word_count,
            "ocr_used": bool(ocr_used),
            "reason": "sufficient_extracted_text" if status == "readable" else "limited_extracted_text"}


def _attachment_analysis(attachment: Dict[str, Any], subject: str = "", body: str = "") -> Dict[str, Any]:
    filename = _clean((attachment or {}).get("filename"))
    attachment_type = _classify_inbound_attachment(attachment, subject, body)
    pages = _extract_attachment_pages(attachment)
    text = "\n".join(str(page.get("text") or "") for page in pages)[:50000]
    attachment_type = _attachment_type_from_extracted_text(attachment_type, text)
    lower = text.lower()
    technologies = [technology for technology in KNOWN_TECHNOLOGIES if technology.lower() in lower]
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    toc_rows = [line for line in lines if re.search(r"\b(?:day|module|session|agenda|topic)\b", line, re.IGNORECASE)][:80]
    topic_candidates = [line for line in lines if len(line) >= 3][:180]
    ocr_used = any(bool(page.get("ocr")) for page in pages)
    return {
        "filename": _clean(attachment.get("filename")),
        "attachment_type": attachment_type,
        "text_extracted": bool(text),
        "text_length": len(text),
        "extracted_text": text,
        "page_count": len(pages),
        "ocr_used": ocr_used,
        "ocr_required": filename.lower().endswith(".pdf") and len(text.strip()) < 50,
        "readability": _document_readability(text, attachment_type, ocr_used),
        "technologies": technologies,
        "toc_rows": toc_rows if attachment_type == "toc" else [],
        "topic_candidates": topic_candidates if attachment_type == "toc" else [],
        "evidence": {
            "experience": _evidence_lines(pages, r"\b\d+(?:\.\d+)?\+?\s*(?:years?|yrs?)\b"),
            "projects": _evidence_lines(pages, r"\b(?:project|implementation|delivered|client)\b"),
            "skills": _evidence_lines(pages, r"\b(?:skills?|technologies|tools?)\b"),
            "toc": _evidence_lines(pages, r"\b(?:day|module|session|agenda|topic)\b"),
        },
    }


async def _extract_profiles_from_attachments(
    attachments: List[Dict[str, Any]],
    subject: str = "",
    body: str = "",
) -> List[Dict[str, Any]]:
    """Parse safe inbound CV attachments through the resume service.

    The Gmail client only retains allow-listed attachments up to its size cap.
    This function deliberately uses only those retained bytes and never treats a
    filename alone as proof of a trainer's experience.
    """
    profiles: List[Dict[str, Any]] = []
    for attachment in attachments or []:
        filename = _clean((attachment or {}).get("filename"))
        encoded = (attachment or {}).get("content_base64")
        analysis = _attachment_analysis(attachment, subject, body)
        attachment["analysis"] = analysis
        attachment_type = analysis["attachment_type"]
        attachment["attachment_type"] = attachment_type
        if attachment_type != "cv" or not filename.lower().endswith((".pdf", ".docx")) or not encoded:
            continue
        try:
            file_bytes = base64.b64decode(encoded, validate=True)
        except (ValueError, TypeError):
            logger.warning("Skipping invalid encoded attachment %s", filename)
            continue
        if not file_bytes:
            continue
        try:
            async with httpx.AsyncClient(timeout=120) as client:
                response = await _post_with_local_fallback(
                    client,
                    f"{DOCUMENT_SERVICE_URL}/api/v1/documents/resume/upload",
                    files={"file": (filename, file_bytes, attachment.get("content_type") or "application/octet-stream")},
                )
            if response.status_code >= 400:
                logger.warning("Resume attachment parsing failed for %s: HTTP %s", filename, response.status_code)
                continue
            result = response.json()
            profile = result.get("profile") if isinstance(result, dict) else None
            if isinstance(profile, dict) and profile:
                profiles.append({"filename": filename, **profile})
        except Exception:
            logger.exception("Resume attachment parsing failed for %s", filename)
    return profiles


def _validate_trainer_attachments_against_requirement(email_doc: Dict[str, Any], extracted: Dict[str, Any]) -> Dict[str, Any]:
    """Evidence-based CV/TOC comparison; recommendations never alter a CV."""
    attachments = email_doc.get("attachments") or []
    analyses = [item.get("analysis") for item in attachments if isinstance(item, dict) and isinstance(item.get("analysis"), dict)]
    for analysis in analyses:
        if not isinstance(analysis.get("readability"), dict):
            analysis["readability"] = _document_readability(
                analysis.get("extracted_text"),
                analysis.get("attachment_type") or "other",
                bool(analysis.get("ocr_used")),
            )
    profiles = [item for item in (email_doc.get("attachment_profiles") or []) if isinstance(item, dict)]
    requirement_technology = _clean(extracted.get("technology_needed") or extracted.get("technology") or extracted.get("domain"))
    required_terms = _attachment_requirement_terms(extracted, requirement_technology)
    generated_toc_text = _clean(
        extracted.get("generated_toc_text")
        or extracted.get("generated_toc")
        or extracted.get("toc_text")
        or extracted.get("toc_content")
        or extracted.get("toc")
        or extracted.get("course_agenda")
        or extracted.get("topics")
        or extracted.get("custom_topics")
        or ""
    )
    generated_toc_available = bool(
        generated_toc_text
        and (
            extracted.get("toc_action") == "generate_by_clahan"
            or extracted.get("toc_generated")
            or extracted.get("generated_toc_id")
            or extracted.get("toc_id")
            or extracted.get("scope_attached")
        )
    )
    readable_profile_analyses = [
        analysis for analysis in analyses
        if analysis.get("attachment_type") == "cv"
        and (analysis.get("readability") or {}).get("status") == "readable"
    ]
    profile_text = " ".join(
        " ".join(map(str, profile.get(key) or [])) if isinstance(profile.get(key), list) else str(profile.get(key) or "")
        for profile in profiles for key in ("skills", "summary", "technology_category", "secondary_categories")
    ) + " " + " ".join(
        str(analysis.get("extracted_text") or "")
        for analysis in readable_profile_analyses
    )
    profile_text = profile_text.lower()
    toc_text = " ".join(
        str(analysis.get("extracted_text") or "")
        for analysis in analyses if analysis.get("attachment_type") == "toc"
    )
    if generated_toc_available:
        toc_text = f"{toc_text}\n{requirement_technology}\n{generated_toc_text}"
    toc_text = toc_text.lower()
    profile_matches = [term for term in required_terms if term.lower() in profile_text]
    toc_matches = [term for term in required_terms if term.lower() in toc_text]
    profile_gaps = [term for term in required_terms if term not in profile_matches]
    toc_gaps = [term for term in required_terms if term not in toc_matches]
    domain_match = bool(requirement_technology and requirement_technology.lower() in profile_text)
    project_evidence = []
    for analysis in analyses:
        if analysis.get("attachment_type") != "cv":
            continue
        for evidence in (analysis.get("evidence") or {}).get("projects") or []:
            line = _clean(evidence.get("text"))
            if not line:
                continue
            relevant = any(term.lower() in line.lower() for term in required_terms)
            project_evidence.append({**evidence, "relevant_to_requirement": relevant})
    relevant_projects = [item for item in project_evidence if item.get("relevant_to_requirement")]
    project_status = "relevant_project_found" if relevant_projects else "basic_project_evidence" if project_evidence else "not_available"
    profile_document_count = sum(1 for analysis in analyses if analysis.get("attachment_type") == "cv")
    profile_readability = max(
        [
            _safe_float((analysis.get("readability") or {}).get("confidence"), 0)
            for analysis in analyses if analysis.get("attachment_type") == "cv"
        ] + ([75.0] if profiles and not profile_document_count else []) + [0]
    )
    profile_readability_status = (
        "readable" if readable_profile_analyses or (profiles and not profile_document_count)
        else "partial" if profile_readability >= 30 else "unreadable"
    )
    has_profile_document = bool(profiles or profile_document_count)
    observed_experience_years = max(
        [_safe_float(profile.get("experience_years"), 0) for profile in profiles]
        + [
            _safe_float(match.group(1), 0)
            for match in re.finditer(r"\b(\d+(?:\.\d+)?)\+?\s*(?:years?|yrs?)\b", profile_text, flags=re.IGNORECASE)
        ]
        + [0]
    )
    required_experience_years = _safe_float(extracted.get("min_experience_years"), 0)
    seniority_status = (
        "not_requested" if not required_experience_years
        else "met" if observed_experience_years >= required_experience_years
        else "below_requirement" if observed_experience_years else "not_evidenced"
    )
    skill_coverage_percent = round(100 * len(profile_matches) / max(len(required_terms), 1), 1)
    fit_score = round(min(100.0,
        (15 if has_profile_document else 0)
        + 45 * len(profile_matches) / max(len(required_terms), 1)
        + (20 if seniority_status in {"met", "not_requested"} and observed_experience_years else 0)
        + (20 if relevant_projects else 10 if project_evidence else 0)
    ), 1)
    fit_status = (
        "strong_fit" if profile_readability_status == "readable" and seniority_status != "below_requirement" and fit_score >= 75
        else "partial_fit" if has_profile_document and fit_score >= 40
        else "needs_review"
    )
    actions: List[str] = []
    if not has_profile_document:
        actions.append("Ask the trainer to attach a readable PDF/DOCX CV or trainer profile.")
    elif profile_readability_status != "readable":
        actions.append("Ask the trainer to resend a readable, text-selectable CV or trainer profile; the current document cannot support a strong fit decision.")
    elif profile_gaps:
        actions.append(f"Ask the trainer to confirm verified {', '.join(profile_gaps)} experience or projects.")
    has_toc_evidence = generated_toc_available or any(analysis.get("attachment_type") == "toc" for analysis in analyses)
    if not has_toc_evidence:
        actions.append("Ask the trainer for a day-wise TOC/agenda.")
    elif toc_gaps:
        actions.append(f"Ask the trainer to add or explain coverage for {', '.join(toc_gaps)} in the TOC.")
    score_parts = [
        35 if has_profile_document else 0,
        25 if observed_experience_years > 0 else 0,
        20 if domain_match else 0,
        20 if has_toc_evidence and bool(toc_matches) else 0,
    ]
    match_score = sum(score_parts)
    return {
        "requirement_technology": requirement_technology,
        "requirement_id": _clean(email_doc.get("requirement_id") or extracted.get("requirement_id")),
        "document_inventory": [
            {
                "filename": analysis.get("filename") or "",
                "type": analysis.get("attachment_type") or "other",
                "text_extracted": bool(analysis.get("text_extracted")),
                "ocr_used": bool(analysis.get("ocr_used")),
                "readability": analysis.get("readability"),
            }
            for analysis in analyses
        ],
        "required_topics": required_terms,
        "domain_match": domain_match,
        "matched_profile_topics": profile_matches,
        "matched_toc_topics": toc_matches,
        "project_status": project_status,
        "project_evidence": (relevant_projects or project_evidence)[:5],
        "profile_attachment_count": len(profiles),
        "profile_document_count": profile_document_count,
        "toc_attachment_count": sum(1 for analysis in analyses if analysis.get("attachment_type") == "toc"),
        "generated_toc_evidence": generated_toc_available,
        "toc_evidence_source": "generated_or_saved" if generated_toc_available else "attachment" if any(analysis.get("attachment_type") == "toc" for analysis in analyses) else "",
        "lab_cost_attachment_count": sum(1 for analysis in analyses if analysis.get("attachment_type") == "lab_cost"),
        "profile_gaps": profile_gaps,
        "toc_gaps": toc_gaps,
        "match_score": match_score,
        "match_status": "ready" if match_score >= 80 else "needs_update" if match_score >= 35 else "incomplete",
        "requirement_fit": {
            "requirement_id": _clean(email_doc.get("requirement_id") or extracted.get("requirement_id")),
            "score": fit_score,
            "status": fit_status,
            "skills": {
                "required": required_terms,
                "matched": profile_matches,
                "missing": profile_gaps,
                "coverage_percent": skill_coverage_percent,
            },
            "seniority": {
                "required_years": required_experience_years or None,
                "evidenced_years": observed_experience_years or None,
                "status": seniority_status,
            },
            "projects": {
                "status": project_status,
                "relevant_count": len(relevant_projects),
                "evidence": (relevant_projects or project_evidence)[:5],
            },
            "readability": {
                "status": profile_readability_status,
                "confidence": profile_readability,
                "decision_rule": "Only readable profile text can produce a strong fit.",
            },
        },
        "recommended_actions": actions,
        "evidence_only": True,
    }


def _redact_profile_review_text(value: Any) -> str:
    """Keep technical evidence while removing obvious contact details for AI review."""
    text = str(value or "")
    text = re.sub(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", "[email removed]", text, flags=re.IGNORECASE)
    text = re.sub(r"(?<!\d)(?:\+?\d[\d\s().-]{8,}\d)(?!\d)", "[phone removed]", text)
    return text[:24000]


async def _contextual_profile_review_agent(
    db: AsyncIOMotorDatabase,
    validation: Dict[str, Any],
    email_doc: Dict[str, Any],
    requirement: Dict[str, Any],
) -> Dict[str, Any]:
    """Provide a source-grounded context review without replacing deterministic gates.

    The agent is optional and only runs in the existing global AI mode.  It
    must return JSON and cite supplied snippets; its result is advisory and
    cannot invent skills, project history, or qualifications.
    """
    snippets = []
    for attachment in email_doc.get("attachments") or []:
        if not isinstance(attachment, dict):
            continue
        analysis = attachment.get("analysis") or {}
        readability = analysis.get("readability") or _document_readability(
            analysis.get("extracted_text"), analysis.get("attachment_type") or "other", bool(analysis.get("ocr_used")),
        )
        if analysis.get("attachment_type") != "cv":
            continue
        if readability.get("status") != "readable":
            continue
        text = _redact_profile_review_text(analysis.get("extracted_text"))
        if text:
            snippets.append({
                "filename": _clean(attachment.get("filename")),
                "type": analysis.get("attachment_type") or "other",
                "text": text,
            })
    if not snippets:
        return {"status": "not_run", "reason": "no_readable_profile_text", "advisory": True}
    ai_provider = str(getattr(settings, "AI_PROVIDER", "openai") or "openai").strip().lower()
    required_key = settings.XAI_API_KEY if ai_provider == "xai" else settings.OPENAI_API_KEY
    if (ai_provider not in {"bedrock", "xai"} and not required_key) or (ai_provider == "xai" and not required_key) or not await _global_ai_wording_enabled(db):
        return {"status": "not_run", "reason": "ai_mode_disabled", "advisory": True}
    requirement_context = {
        "requirement_id": validation.get("requirement_id"),
        "technology": validation.get("requirement_technology"),
        "required_skills": (validation.get("requirement_fit") or {}).get("skills", {}).get("required", []),
        "minimum_experience_years": (validation.get("requirement_fit") or {}).get("seniority", {}).get("required_years"),
        "client_scope": _redact_profile_review_text(requirement.get("requirement_source_text")),
    }
    try:
        from shared.bedrock_client import async_llm_client, llm_model
        client = async_llm_client(settings)
        model_name = llm_model(settings)
        response = await client.responses.create(
            model=model_name,
            reasoning={"effort": "low"},
            text={"verbosity": "low"},
            instructions=(
                "You are a trainer-profile evidence reviewer. Compare only the supplied document snippets against "
                "the requirement. Do not infer unstated skills, years, projects, certifications, or delivery claims. "
                "Every positive/negative finding must have a short exact evidence excerpt copied from a supplied "
                "snippet, or say 'not evidenced'. Return JSON only with this exact schema: "
                "{\"status\":\"reviewed\",\"advisory_score\":0-100,\"summary\":\"...\","
                "\"skill_findings\":[{\"skill\":\"...\",\"status\":\"evidenced|not_evidenced\",\"evidence\":\"...\"}],"
                "\"seniority_finding\":{\"status\":\"met|below_requirement|not_evidenced|not_requested\",\"evidence\":\"...\"},"
                "\"project_findings\":[{\"evidence\":\"...\",\"relevant\":true}],\"advisory\":true}. "
                "This is advisory only; do not decide whether an email is sent."
            ),
            input=json.dumps({"requirement": requirement_context, "documents": snippets}),
            max_output_tokens=1000,
        )
        result = json.loads(_clean(response.output_text))
        if not isinstance(result, dict):
            raise ValueError("profile review response is not an object")
        allowed_statuses = {"reviewed", "not_evidenced", "needs_review"}
        result["status"] = result.get("status") if result.get("status") in allowed_statuses else "needs_review"
        result["advisory_score"] = max(0, min(100, _safe_float(result.get("advisory_score"), 0)))
        result["advisory"] = True
        result["model"] = model_name
        result["reviewed_at"] = _now().isoformat()
        return result
    except Exception as exc:
        logger.warning("Context profile review agent failed: %s", exc)
        return {"status": "not_run", "reason": "agent_error", "advisory": True}


async def _persist_trainer_requirement_fit(
    db: AsyncIOMotorDatabase,
    email_doc: Dict[str, Any],
    requirement: Dict[str, Any],
    trainer_state: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Persist an auditable document review against the exact trainer/requirement pair."""
    requirement_id = _clean(email_doc.get("requirement_id") or requirement.get("requirement_id"))
    trainer_id = _clean(email_doc.get("trainer_id") or (trainer_state or {}).get("trainer_id"))
    evidence_doc = _trainer_detail_evidence_doc(email_doc, trainer_state or {})
    validation = _validate_trainer_attachments_against_requirement(
        {**evidence_doc, "requirement_id": requirement_id},
        {**requirement, "requirement_id": requirement_id},
    )
    context_review = await _contextual_profile_review_agent(db, validation, evidence_doc, requirement)
    if context_review:
        validation["requirement_fit"]["context_review"] = context_review
    if not requirement_id or not trainer_id:
        return validation
    fit = validation.get("requirement_fit") or {}
    linkedin_sources: List[Any] = [
        (trainer_state or {}).get("linkedin"),
        (trainer_state or {}).get("linkedin_url"),
        (trainer_state or {}).get("linkedin_profile"),
        email_doc.get("linkedin"),
        email_doc.get("linkedin_url"),
        email_doc.get("linkedin_profile"),
        evidence_doc.get("classification_body"),
    ]
    for profile in evidence_doc.get("attachment_profiles") or []:
        if isinstance(profile, dict):
            linkedin_sources.extend(profile.get(key) for key in ("linkedin", "linkedin_url", "linkedin_profile", "profile", "text"))
    for attachment in evidence_doc.get("attachments") or []:
        if isinstance(attachment, dict):
            analysis = attachment.get("analysis") or {}
            linkedin_sources.extend((analysis.get("extracted_text"), attachment.get("url"), attachment.get("file_url")))
    linkedin_url = next((url for value in linkedin_sources if (url := _linkedin_profile_url(value))), "")
    fields = {
        "top_trainers.$.document_review": validation,
        "top_trainers.$.requirement_fit": fit,
        "top_trainers.$.requirement_fit_score": fit.get("score"),
        "top_trainers.$.requirement_fit_status": fit.get("status"),
        "top_trainers.$.updated_at": _now(),
        "updated_at": _now(),
    }
    if linkedin_url:
        fields["top_trainers.$.linkedin_url"] = linkedin_url
        fields["top_trainers.$.linkedin_profile_url"] = linkedin_url
    await db["shortlists"].update_one(
        {"requirement_id": requirement_id, "top_trainers.trainer_id": trainer_id},
        {"$set": fields},
    )
    return validation


def _merge_client_toc_attachment_topics(extracted: Dict[str, Any], email_doc: Dict[str, Any]) -> Dict[str, Any]:
    """Add explicit client TOC rows to the requirement before trainer shortlist matching."""
    attachment_topics: List[str] = []
    for attachment in email_doc.get("attachments") or []:
        if not isinstance(attachment, dict):
            continue
        analysis = attachment.get("analysis") or {}
        if analysis.get("attachment_type") != "toc":
            continue
        attachment_topics.extend(_clean(item) for item in analysis.get("topic_candidates") or [] if _clean(item))
    if not attachment_topics:
        return extracted
    existing = extracted.get("topics") or extracted.get("custom_topics") or ""
    existing_text = "\n".join(existing) if isinstance(existing, list) else str(existing)
    combined = [line for line in (existing_text.splitlines() + attachment_topics) if _clean(line)]
    unique: List[str] = []
    for line in combined:
        value = _clean(line)
        if value and value.lower() not in {item.lower() for item in unique}:
            unique.append(value)
    return {
        **extracted,
        "topics": "\n".join(unique[:180]),
        "custom_topics": "\n".join(unique[:180]),
        "attachment_topics": attachment_topics[:180],
        "scope_attached": True,
    }


def _attachment_requirement_terms(extracted: Dict[str, Any], technology: str) -> List[str]:
    """Get the client domain plus explicit scope subtopics, without guessing synonyms."""
    values: List[str] = [technology] if technology else []
    for key in ("topics", "custom_topics", "required_skills", "skills"):
        value = extracted.get(key)
        if isinstance(value, list):
            values.extend(str(item) for item in value)
        elif value:
            values.extend(re.split(r"[,;\n•|]+", str(value)))
    # Keep recognised technologies named anywhere in the confirmed source
    # scope as independent fit criteria. For example, a requirement titled
    # "Advanced DevOps with AWS & Azure" is checked for DevOps, AWS and Azure
    # rather than demanding that exact sentence in a trainer CV.
    source = "\n".join([str(item) for item in values] + [str(extracted.get("requirement_source_text") or "")])
    values.extend(
        technology_name for technology_name in KNOWN_TECHNOLOGIES
        if re.search(rf"\b{re.escape(technology_name)}\b", source, flags=re.IGNORECASE)
    )
    ignored = {"topic", "topics", "scope", "training", "course", "agenda", "toc", "table of contents"}
    result: List[str] = []
    for value in values:
        term = _clean(str(value).strip(" -:*"))
        normalized = term.lower()
        if len(term) < 3 or normalized in ignored or normalized in {item.lower() for item in result}:
            continue
        result.append(term)
    return result[:80]


def _build_toc_recheck_state(email_doc: Dict[str, Any], validation: Dict[str, Any]) -> Dict[str, Any]:
    """Store attachment review status only; trainer follow-up is intentionally manual."""
    toc_gaps = [str(item) for item in validation.get("toc_gaps") or [] if _clean(item)]
    has_toc = bool(validation.get("toc_attachment_count") or validation.get("generated_toc_evidence"))
    needs_review = bool(toc_gaps or not has_toc)
    previous = email_doc.get("toc_recheck") if isinstance(email_doc.get("toc_recheck"), dict) else {}
    if not needs_review:
        return {
            "status": "resolved",
            "resolved_at": _now(),
            "required_topics": [],
            "reason": "TOC evidence now covers the requested topic.",
            "previous_status": previous.get("status", ""),
        }
    topics = toc_gaps or [str(validation.get("requirement_technology") or "the requested training topic")]
    return {
        "status": "needs_profile_review",
        "created_at": previous.get("created_at") or _now(),
        "last_checked_at": _now(),
        "required_topics": topics,
        "reason": "No day-wise TOC was attached." if not has_toc else "The attached TOC does not evidence all requested topics.",
        "review_note": "Use the trainer profile template only after verifying the domain and subtopic evidence.",
        "recheck_on_next_trainer_reply": True,
        "auto_send": False,
    }


async def _persist_client_email_from_reply(
    db: AsyncIOMotorDatabase,
    reply: dict,
    process_client_request: bool = True,
) -> str:
    raw_from = reply.get("from_raw") or reply.get("from_email") or ""
    parsed_name, parsed_email = parseaddr(raw_from)
    from_email = _email_address(reply.get("from_email") or parsed_email or raw_from)
    from_name = _clean(_fix_mojibake(parsed_name)) or from_email.split("@")[0]
    msg_id_hdr = reply.get("message_id_header", "")
    in_reply_to = reply.get("in_reply_to")
    references = reply.get("references")
    message_ids = _message_id_candidates(msg_id_hdr, in_reply_to, references)
    outbound_reply_message_ids = _message_id_candidates(in_reply_to, references)
    is_thread_reply = bool(
        in_reply_to
        or references
        or re.match(r"^\s*(?:re|fw|fwd)\s*:", str(reply.get("subject") or ""), flags=re.IGNORECASE)
    )
    # First reuse the exact Gmail message when it was already imported.  This
    # is deliberately done before outbound lookup: an imported reply can have
    # a valid outbound handoff reference, but it must never be inserted again
    # on every inbox sync.
    existing_exact = None
    if msg_id_hdr:
        existing_exact = await db["client_emails"].find_one(
            {
                "$or": [
                    {"gmail_message_id": msg_id_hdr},
                    {"latest_gmail_message_id": msg_id_hdr},
                ],
            },
            {"_id": 0},
            sort=[("updated_at", -1), ("created_at", -1)],
        )
    # Then resolve the actual outbound Gmail message referenced by a new
    # reply. The same client can have older emails with the same subject.
    # The same client can have older emails with the same subject/trainer; using
    # a previously merged client email first can attach a fresh slot choice to
    # that old requirement and create the meeting for the wrong slot.
    related_outbound = await _find_outbound_log_for_reply(
        db,
        from_email=from_email,
        subject=reply.get("subject"),
        message_ids=outbound_reply_message_ids,
        body=reply.get("body") or "",
        received_at=reply.get("received_at"),
        is_thread_reply=is_thread_reply,
    )
    existing = existing_exact or (
        None if related_outbound else await _find_existing_client_email_for_reply(
            db,
            from_email=from_email,
            subject=reply.get("subject"),
            message_id=msg_id_hdr,
            thread_message_ids=message_ids,
            is_thread_reply=is_thread_reply,
        )
    )
    now = _now()
    previous_message_id = _clean(
        (existing or {}).get("latest_gmail_message_id")
        or (existing or {}).get("gmail_message_id")
        or ""
    )
    is_new_inbound_message = bool(msg_id_hdr and msg_id_hdr != previous_message_id)
    if related_outbound is None and (not existing or is_new_inbound_message or not existing.get("source_outbound_email_id")):
        related_outbound = await _find_outbound_log_for_reply(
            db,
            from_email=from_email,
            subject=reply.get("subject"),
            message_ids=outbound_reply_message_ids,
            body=reply.get("body") or "",
            received_at=reply.get("received_at"),
            is_thread_reply=is_thread_reply,
        )
    attachment_profiles = list((existing or {}).get("attachment_profiles") or [])
    if not existing or is_new_inbound_message:
        attachment_profiles = await _extract_profiles_from_attachments(
            reply.get("attachments") or [],
            reply.get("subject") or "",
            reply.get("full_body") or reply.get("body") or "",
        )
    update_fields = {
        "from_email": from_email,
        "from_name": from_name,
        "subject": _fix_mojibake(reply.get("subject") or ""),
        "body": _fix_mojibake(reply.get("body") or "")[:2000],
        "raw_body": _fix_mojibake(reply.get("full_body") or reply.get("body") or ""),
        "clean_body": _fix_mojibake(reply.get("full_body") or reply.get("body") or ""),
        "body_snippet": _fix_mojibake(reply.get("full_body") or reply.get("body") or "")[:500],
        "attachments": reply.get("attachments") or [],
        "attachment_names": reply.get("attachment_names") or [],
        "attachment_profiles": attachment_profiles,
        "latest_gmail_message_id": msg_id_hdr,
        "in_reply_to": in_reply_to,
        "references": references,
        "sentiment": reply.get("sentiment"),
        "action": reply.get("action"),
        "received_at": reply.get("received_at"),
        "updated_at": now,
    }
    if related_outbound:
        update_fields.update({
            "requirement_id": related_outbound.get("requirement_id") or "",
            "trainer_id": related_outbound.get("trainer_id") or "",
            "trainer_name": related_outbound.get("trainer_name") or related_outbound.get("recipient_name") or "",
            "source_outbound_email_id": related_outbound.get("email_id") or "",
            "source_outbound_mail_type": related_outbound.get("mail_type") or "",
        })
    if not existing:
        update_fields.update(_client_email_status_for_reply(reply))
        if msg_id_hdr:
            update_fields["gmail_message_id"] = msg_id_hdr
    else:
        if not existing.get("status"):
            update_fields["status"] = "received"
        if not existing.get("reply_status"):
            update_fields["reply_status"] = "received"
        if is_new_inbound_message:
            update_fields.update({
                "processed": False,
                "status": "received",
                "reply_status": "received",
                "reply_sent": False,
                "reply_sent_at": None,
                "reply_sent_for_message_id": "",
                "auto_sent_at": None,
                "auto_send_error": "",
                "reply_error": "",
            })
        if "auto_send_eligible" not in existing:
            update_fields["auto_send_eligible"] = False
        if "confidence" not in existing:
            update_fields["confidence"] = 0
        if "auto_send_confidence" not in existing:
            update_fields["auto_send_confidence"] = 0
        if not existing.get("gmail_message_id") and msg_id_hdr:
            update_fields["gmail_message_id"] = msg_id_hdr

    if existing:
        if existing.get("deleted") or existing.get("status") == "deleted" or existing.get("reply_status") == "deleted":
            delete_set = {
                "deleted": True,
                "deleted_at": existing.get("deleted_at") or now,
                "processed": True,
                "processed_at": now,
                "status": "deleted",
                "reply_status": "deleted",
                "requirement_id": "",
                "requirement_created": False,
                "client_authorized_trainer_search": False,
                "pending_trainer_automation": False,
                "updated_at": now,
            }
            if existing.get("deleted_requirement_id") or existing.get("requirement_id"):
                delete_set["deleted_requirement_id"] = existing.get("deleted_requirement_id") or existing.get("requirement_id")
            update_fields.update({
                **delete_set,
            })
        add_to_set = {"thread_message_ids": {"$each": message_ids}} if message_ids else {}
        update_doc: Dict[str, Any] = {"$set": update_fields}
        if add_to_set:
            update_doc["$addToSet"] = add_to_set
        await db["client_emails"].update_one(
            {"email_id": existing["email_id"]},
            update_doc,
        )
        merged = {**existing, **update_fields}
        candidate_extracted = _extract_requirement_from_email(
            subject=merged.get("subject") or "",
            body=merged.get("clean_body") or merged.get("raw_body") or merged.get("body") or "",
            sender_email=merged.get("from_email") or "",
            sender_name=merged.get("from_name") or "",
        )
        candidate_extracted = _merge_existing_requirement_context(candidate_extracted, merged)
        if not process_client_request:
            if candidate_extracted.get("is_training_request") or candidate_extracted.get("direct_request_language"):
                await db["client_emails"].update_one(
                    {"email_id": existing["email_id"]},
                    {"$set": {
                        "extracted": candidate_extracted,
                        "status": "pending_approval",
                        "reply_status": "pending_review",
                        "office_mail_category": "new_training_requirement",
                        "manual_review_required": True,
                        "processed": True,
                        "processed_at": now,
                        "auto_send_eligible": False,
                        "updated_at": now,
                    }},
                )
            return existing["email_id"]
        should_process_proceed_reply = (
            _client_wants_to_proceed_now(
                merged.get("subject") or "",
                merged.get("clean_body") or merged.get("raw_body") or merged.get("body") or "",
            )
            and not merged.get("client_authorized_trainer_search")
            and not merged.get("pending_trainer_automation")
        )
        should_process_details_reply = (
            bool(merged.get("requirement_id"))
            and (
                _has_details_for_trainer_search(candidate_extracted)
                or _client_provided_requirement_details(
                    merged.get("subject") or "",
                    merged.get("clean_body") or merged.get("raw_body") or merged.get("body") or "",
                    candidate_extracted,
                )
                or _client_wants_to_proceed_now(
                    merged.get("subject") or "",
                    merged.get("clean_body") or merged.get("raw_body") or merged.get("body") or "",
                )
                or _client_will_send_details_later(
                    merged.get("subject") or "",
                    merged.get("clean_body") or merged.get("raw_body") or merged.get("body") or "",
                )
            )
        )
        source_mail_type = str(
            update_fields.get("source_outbound_mail_type")
            or merged.get("source_outbound_mail_type")
            or ""
        ).strip()
        should_process_linked_automation_reply = (
            is_new_inbound_message
            and bool(merged.get("requirement_id"))
            and source_mail_type in (TRAINER_REPLY_SOURCE_MAIL_TYPES | CLIENT_REPLY_SOURCE_MAIL_TYPES)
        )
        if (
            not merged.get("requirement_id")
            or should_process_proceed_reply
            or should_process_details_reply
            or should_process_linked_automation_reply
        ):
            await _process_client_requirement_email(db, merged)
        return existing["email_id"]

    doc = {
        "email_id": f"CLH-{uuid.uuid4().hex[:10].upper()}",
        "created_at": now,
        "processed": False,
        **update_fields,
    }
    if message_ids:
        doc["thread_message_ids"] = message_ids
    if not process_client_request:
        extracted = _extract_requirement_from_email(
            subject=doc.get("subject") or "",
            body=doc.get("clean_body") or doc.get("raw_body") or doc.get("body") or "",
            sender_email=doc.get("from_email") or "",
            sender_name=doc.get("from_name") or "",
        )
        extracted = _merge_existing_requirement_context(extracted, doc)
        doc.update({"processed": True, "processed_at": now, "extracted": extracted, "auto_send_eligible": False})
        if extracted.get("is_training_request") or extracted.get("direct_request_language"):
            doc.update({
                "status": "pending_approval",
                "reply_status": "pending_review",
                "office_mail_category": "new_training_requirement",
                "manual_review_required": True,
            })
    await db["client_emails"].insert_one(doc)
    if process_client_request:
        await _process_client_requirement_email(db, doc)
    return doc["email_id"]


async def _mark_outbound_reply_received(
    db: AsyncIOMotorDatabase,
    linked_email: Dict[str, Any],
    reply: Dict[str, Any],
) -> None:
    source_email_id = _clean(linked_email.get("source_outbound_email_id"))
    if not source_email_id:
        return
    received_at = _parse_datetime(reply.get("received_at")) or _now()
    try:
        await db["email_logs"].update_one(
            {
                "email_id": source_email_id,
                "status": "sent",
                "direction": {"$ne": "inbound"},
            },
            {"$set": {
                "reply_received": True,
                "reply_received_at": received_at,
                "reply_email_id": linked_email.get("email_id") or "",
                "reply_gmail_message_id": reply.get("message_id_header") or "",
                "updated_at": _now(),
            }},
        )
    except Exception:
        logger.exception("Unable to mark outbound reply received for %s", source_email_id)


async def _process_and_store_replies(
    db: AsyncIOMotorDatabase,
    replies: list,
    process_client_requests: bool = True,
) -> int:
    """Persist inbound replies to email logs and process client requirements."""
    stored = 0
    cutoff = _inbox_process_after()
    for reply in replies:
        received_at = _parse_datetime(reply.get("received_at"))
        if cutoff and (not received_at or received_at < cutoff):
            logger.info(
                "Skipping inbound email before configured reset boundary. received_at=%s cutoff=%s",
                reply.get("received_at"),
                cutoff.isoformat(),
            )
            continue
        msg_id_hdr = reply.get("message_id_header", "")
        if msg_id_hdr:
            existing = await db.email_logs.find_one({"gmail_message_id": msg_id_hdr})
            if existing:
                client_email_id = await _persist_client_email_from_reply(db, reply, process_client_requests)
                linked_doc = await db["client_emails"].find_one(
                    {"email_id": client_email_id},
                    {"_id": 0},
                )
                if linked_doc:
                    linked_source_mail_type = str(linked_doc.get("source_outbound_mail_type") or "").strip()
                    await db.email_logs.update_one(
                        {"gmail_message_id": msg_id_hdr},
                        {"$set": {
                            "from_email": reply.get("from_email") or existing.get("from_email") or existing.get("sender") or "",
                            "sender": reply.get("from_email") or existing.get("sender") or "",
                            "subject": _fix_mojibake(reply.get("subject") or existing.get("subject") or ""),
                            "body": _fix_mojibake(reply.get("body") or existing.get("body") or "")[:2000],
                            "raw_body": _fix_mojibake(reply.get("body") or existing.get("raw_body") or ""),
                            "clean_body": _fix_mojibake(reply.get("body") or existing.get("clean_body") or ""),
                            "body_snippet": _fix_mojibake(reply.get("body") or existing.get("body_snippet") or "")[:500],
                            "received_at": received_at or _parse_datetime(existing.get("received_at")) or _now(),
                            "requirement_id": linked_doc.get("requirement_id") or "",
                            "trainer_id": linked_doc.get("trainer_id") or "",
                            "trainer_name": linked_doc.get("trainer_name") or "",
                            "source_outbound_email_id": linked_doc.get("source_outbound_email_id") or "",
                            "source_outbound_mail_type": linked_doc.get("source_outbound_mail_type") or "",
                            "updated_at": _now(),
                        }},
                    )
                    await _mark_outbound_reply_received(db, linked_doc, reply)
                    if process_client_requests and not linked_doc.get("processed") and _auto_send_retry_due(linked_doc):
                        await _process_client_requirement_email(db, linked_doc)
                    stored += 1
                continue

        now = _now()
        doc = {
            "email_id": f"INB-{uuid.uuid4().hex[:10].upper()}",
            "direction": "inbound",
            "sender": reply.get("from_email"),
            "from_email": reply.get("from_email"),
            "from_raw": reply.get("from_raw"),
            "subject": _fix_mojibake(reply.get("subject") or ""),
            "body": _fix_mojibake(reply.get("body") or "")[:2000],
            "raw_body": _fix_mojibake(reply.get("body") or ""),
            "clean_body": _fix_mojibake(reply.get("body") or ""),
            "body_snippet": _fix_mojibake(reply.get("body") or "")[:500],
            "gmail_message_id": msg_id_hdr,
            "latest_gmail_message_id": msg_id_hdr,
            "in_reply_to": reply.get("in_reply_to"),
            "references": reply.get("references"),
            "thread_message_ids": _message_id_candidates(
                msg_id_hdr,
                reply.get("in_reply_to"),
                reply.get("references"),
            ),
            "sentiment": reply.get("sentiment"),
            "action": reply.get("action"),
            "status": "received",
            "processed": False,
            "received_at": received_at or now,
            "created_at": now,
            "updated_at": now,
        }
        await db.email_logs.insert_one(doc)
        client_email_id = await _persist_client_email_from_reply(db, reply, process_client_requests)
        linked_doc = await db["client_emails"].find_one(
            {"email_id": client_email_id},
            {"_id": 0},
        )
        if linked_doc:
            linked_source_mail_type = str(linked_doc.get("source_outbound_mail_type") or "").strip()
            await db.email_logs.update_one(
                {"email_id": doc["email_id"]},
                {"$set": {
                    "requirement_id": linked_doc.get("requirement_id") or "",
                    "trainer_id": linked_doc.get("trainer_id") or "",
                    "trainer_name": linked_doc.get("trainer_name") or "",
                    "source_outbound_email_id": linked_doc.get("source_outbound_email_id") or "",
                    "source_outbound_mail_type": linked_doc.get("source_outbound_mail_type") or "",
                    "updated_at": _now(),
                }},
            )
            await _mark_outbound_reply_received(db, linked_doc, reply)
            if process_client_requests and not linked_doc.get("processed") and _auto_send_retry_due(linked_doc):
                await _process_client_requirement_email(db, linked_doc)
        stored += 1
    return stored


async def _process_pending_client_emails(db: AsyncIOMotorDatabase, limit: int = 100) -> Dict[str, Any]:
    now = _now()
    today_query = _today_client_email_query()
    retry_due_query = {
        "$or": [
            {"auto_send_retry_after": {"$exists": False}},
            {"auto_send_retry_after": None},
            {"auto_send_retry_after": {"$lte": now}},
        ],
    }
    latest_message_needs_reply_query = {
        "$and": [
            {"latest_gmail_message_id": {"$exists": True, "$nin": ["", None]}},
            {"reply_sent": True},
            {
                "$expr": {
                    "$ne": [
                        {"$ifNull": ["$reply_sent_for_message_id", "$gmail_message_id"]},
                        "$latest_gmail_message_id",
                    ]
                }
            },
            retry_due_query,
        ],
    }
    pending_work_query = {
        "$and": [
            today_query,
            {"status": {"$nin": list(FINAL_CLIENT_STATUSES)}},
            {
                "$or": [
                    {"$and": [
                        {"processed": {"$ne": True}},
                        retry_due_query,
                    ]},
                    {"$and": [
                        {"extracted": {"$exists": False}},
                        retry_due_query,
                    ]},
                    {
                        "$and": [
                            {"reply_sent": {"$ne": True}},
                            {
                                "$or": [
                                    {"status": {"$in": ["pending_approval", "pending_review", "needs_manual_review"]}},
                                    {"reply_status": {"$in": ["pending_approval", "pending_review", "needs_manual_review"]}},
                                ],
                            },
                            {"auto_send_block_reason": {"$exists": False}},
                            retry_due_query,
                        ],
                    },
                    {
                        "reply_sent": {"$ne": True},
                        "auto_send_eligible": True,
                        "$and": [
                            {
                                "$or": [
                                    {"status": {"$in": ["pending_approval", "pending_review"]}},
                                    {"reply_status": {"$in": ["pending_approval", "pending_review"]}},
                                ],
                            },
                            retry_due_query,
                        ],
                    },
                    {
                        "reply_sent": {"$ne": True},
                        "auto_send_eligible": True,
                        "auto_send_error": {"$exists": True, "$ne": ""},
                        "$and": [retry_due_query],
                    },
                ],
            },
        ],
    }
    linked_trainer_reply_query = {
        "$and": [
            {"requirement_id": {"$nin": ["", None]}},
            {"trainer_id": {"$nin": ["", None]}},
            {"source_outbound_mail_type": {"$in": list(TRAINER_REPLY_SOURCE_MAIL_TYPES)}},
            {"processed": {"$ne": True}},
            {"status": {"$nin": list(FINAL_CLIENT_STATUSES)}},
            retry_due_query,
        ],
    }
    # Records written before the retry state existed were marked as manual
    # review even when the only problem was a transient downstream 502 or a
    # Gmail quota window. Pick up those old client handoffs automatically once
    # after deployment; invalid trainer slots do not match this query.
    legacy_client_handoff_retry_query = {
        "$and": [
            {"requirement_id": {"$nin": ["", None]}},
            {"trainer_id": {"$nin": ["", None]}},
            {"source_outbound_mail_type": {"$in": list(TRAINER_REPLY_SOURCE_MAIL_TYPES)}},
            {"status": "needs_manual_review"},
            {"legacy_client_handoff_retry_checked_at": {"$exists": False}},
            {"auto_send_error": {"$regex": r"(?:502\s+Bad\s+Gateway|Gmail\s+sending\s+quota|Client\s+handoff)", "$options": "i"}},
            retry_due_query,
        ],
    }
    # A trainer reply may have been marked as needing review solely because an
    # older parser did not understand its otherwise valid date/time layout.
    # Re-evaluate those saved replies once after a parser upgrade. The marker
    # prevents a genuinely incomplete reply from being processed repeatedly.
    legacy_slot_parser_recheck_query = {
        "$and": [
            {"requirement_id": {"$nin": ["", None]}},
            {"trainer_id": {"$nin": ["", None]}},
            {"source_outbound_mail_type": {"$in": list(TRAINER_REPLY_SOURCE_MAIL_TYPES)}},
            {"status": "needs_manual_review"},
            {"slot_parser_rechecked_at": {"$exists": False}},
            {"$or": [
                {"reply_status": {"$in": ["interested_without_slots", "needs_manual_review"]}},
                {"slot_result.reason": {"$in": ["one_missing_slot_followup", "invalid_slot_text"]}},
                {"trainer_slot_automation.reason": {"$in": ["one_missing_slot_followup", "invalid_slot_text"]}},
            ]},
        ],
    }
    calendar_slot_retry_query = {
        "$and": [
            {"requirement_id": {"$nin": ["", None]}},
            {"trainer_id": {"$nin": ["", None]}},
            {"source_outbound_mail_type": "client_slots"},
            {"calendar_retry_pending": True},
            {"calendar_retry_count": {"$lt": 3}},
            {
                "$or": [
                    {"calendar_retry_after": {"$exists": False}},
                    {"calendar_retry_after": None},
                    {"calendar_retry_after": {"$lte": now}},
                ],
            },
        ],
    }
    # Revisit the narrow historical case where the old ToC-only handler had
    # already sent its acknowledgement even though the client also requested
    # commercials and lab cost. The recovery branch creates the proposal
    # requirement only; it never sends a second client email.
    legacy_proposal_toc_recovery_query = {
        "$and": [
            {"classification_reason": "toc_only_request"},
            {"requirement_id": {"$in": ["", None]}},
            {"proposal_requirement_recovery_attempted": {"$ne": True}},
            {"$or": [
                {"clean_body": {"$regex": r"(?:commercial|pricing|quotation|quote)", "$options": "i"}},
                {"raw_body": {"$regex": r"(?:commercial|pricing|quotation|quote)", "$options": "i"}},
                {"body": {"$regex": r"(?:commercial|pricing|quotation|quote)", "$options": "i"}},
            ]},
            {"$or": [
                {"clean_body": {"$regex": r"(?:aws\s+)?lab(?:\s*cost)?", "$options": "i"}},
                {"raw_body": {"$regex": r"(?:aws\s+)?lab(?:\s*cost)?", "$options": "i"}},
                {"body": {"$regex": r"(?:aws\s+)?lab(?:\s*cost)?", "$options": "i"}},
            ]},
        ],
    }
    # When auto-send was disabled, older client requests are deliberately
    # left pending. Once an operator enables it, reprocess recent eligible
    # records instead of leaving those replies stuck in approval forever.
    auto_send_disabled_retry_query = None
    try:
        auto_send_enabled = (await _auto_send_settings(db)).get("enabled")
    except KeyError:
        auto_send_enabled = False
    if auto_send_enabled:
        auto_send_disabled_retry_query = {
            "$and": [
                {"created_at": {"$gte": now - timedelta(days=30)}},
                {"reply_sent": {"$ne": True}},
                {"auto_send_block_reason": "auto_send_disabled"},
                {"status": {"$in": ["pending_approval", "pending_review"]}},
                retry_due_query,
            ],
        }
    pending_email_queries = [
        linked_trainer_reply_query,
        legacy_client_handoff_retry_query,
        legacy_slot_parser_recheck_query,
        calendar_slot_retry_query,
        legacy_proposal_toc_recovery_query,
        {"$and": [today_query, {"pending_trainer_automation": True}, retry_due_query]},
        latest_message_needs_reply_query,
        pending_work_query,
    ]
    if auto_send_disabled_retry_query:
        pending_email_queries.append(auto_send_disabled_retry_query)
    query = {
        "$and": [
            {"deleted": {"$ne": True}},
            {
                "$or": pending_email_queries,
            },
        ]
    }
    cursor = (
        db["client_emails"]
        .find(query, {"_id": 0})
        .sort("created_at", -1)
        .limit(max(1, min(limit, 500)))
    )
    items = [doc async for doc in cursor]
    recheck_email_ids = {
        doc.get("email_id")
        for doc in items
        if doc.get("email_id")
        and doc.get("status") == "needs_manual_review"
        and not doc.get("slot_parser_rechecked_at")
        and str(doc.get("source_outbound_mail_type") or "") in TRAINER_REPLY_SOURCE_MAIL_TYPES
    }
    legacy_handoff_recheck_ids = {
        doc.get("email_id")
        for doc in items
        if doc.get("email_id")
        and doc.get("status") == "needs_manual_review"
        and not doc.get("legacy_client_handoff_retry_checked_at")
        and str(doc.get("source_outbound_mail_type") or "") in TRAINER_REPLY_SOURCE_MAIL_TYPES
        and re.search(
            r"(?:502\s+Bad\s+Gateway|Gmail\s+sending\s+quota|Client\s+handoff)",
            str(doc.get("auto_send_error") or ""),
            flags=re.IGNORECASE,
        )
    }
    results = []
    for doc in items:
        try:
            result = await _process_client_requirement_email(db, doc)
        finally:
            if doc.get("email_id") in legacy_handoff_recheck_ids:
                await db["client_emails"].update_one(
                    {"email_id": doc.get("email_id")},
                    {"$set": {"legacy_client_handoff_retry_checked_at": _now()}},
                )
        results.append(result)
        if doc.get("email_id") in recheck_email_ids:
            await db["client_emails"].update_one(
                {"email_id": doc.get("email_id")},
                {"$set": {"slot_parser_rechecked_at": _now()}},
            )
    return {
        "checked": len(items),
        "requirements_created": sum(1 for item in results if item.get("requirement_id")),
        "auto_sent": sum(1 for item in results if item.get("status") == "auto_sent"),
        "failed": sum(1 for item in results if item.get("reason") == "automation_failed"),
        "results": results,
    }


async def _poll_and_store(
    db: AsyncIOMotorDatabase,
    since_days: int = 7,
    max_messages: int = 50,
    from_emails: Optional[list] = None,
    search_query: str = "",
    process_client_requests: bool = True,
) -> int:
    """Poll the configured inbox provider and persist/process messages."""
    settings_doc = await _load_admin_settings(db)
    inbox_provider = ((settings_doc.get("clientInboxCfg") or {}).get("inboxProvider") or "gmail_api").lower()
    imap_config = settings_doc.get("emailCfg") or None
    loop = asyncio.get_event_loop()
    if inbox_provider == "gmail_api":
        replies = await loop.run_in_executor(
            None,
            lambda: check_gmail_api_replies(
                since_days=since_days,
                max_messages=max_messages,
                from_emails=from_emails,
                search_query=search_query,
            ),
        )
    else:
        replies = await loop.run_in_executor(
            None,
            lambda: check_imap_replies(
                since_days=since_days,
                max_messages=max_messages,
                from_emails=from_emails,
                imap_config=imap_config,
            ),
        )
    return await _process_and_store_replies(db, replies, process_client_requests)


@router.post("/poll")
async def poll_inbox(
    payload: PollRequest,
    background_tasks: BackgroundTasks,
    db: Annotated[AsyncIOMotorDatabase, Depends(get_db)],
):
    """Trigger a Gmail IMAP poll. Processing runs in background."""

    async def _run():
        await _poll_and_store(
            db,
            since_days=payload.since_days,
            max_messages=payload.max_messages,
            from_emails=payload.from_emails,
            search_query=payload.search_query,
        )

    background_tasks.add_task(_run)
    return {"message": "Inbox poll triggered", "since_days": payload.since_days}


@router.post("/poll/sync")
async def poll_inbox_sync(
    payload: PollRequest,
    db: Annotated[AsyncIOMotorDatabase, Depends(get_db)],
):
    """Synchronous poll - waits for completion and returns counts."""
    stored = await _poll_and_store(
        db,
        since_days=payload.since_days,
        max_messages=payload.max_messages,
        from_emails=payload.from_emails,
        search_query=payload.search_query,
    )
    pending = await _process_pending_client_emails(db, limit=payload.max_messages)
    return {"stored": stored, **pending}


@router.post("/process-pending")
async def process_pending_client_emails(
    payload: ProcessPendingRequest,
    db: Annotated[AsyncIOMotorDatabase, Depends(get_db)],
):
    """Re-run client requirement extraction/automation for stored inbox emails."""
    return {"success": True, **await _process_pending_client_emails(db, payload.limit)}


@router.get("/process-pending/preview")
async def preview_pending_client_emails(
    limit: int = Query(10, ge=1, le=100),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    """Return a bounded AI-processing preview; it never sends or generates."""
    query = {
        "$and": [
            _today_client_email_query(),
            {"deleted": {"$ne": True}},
            {"processed": {"$ne": True}},
            {"status": {"$nin": list(FINAL_CLIENT_STATUSES)}},
            {"reply_sent": {"$ne": True}},
            {"from_email": {"$not": re.compile(r"noreply|no-reply|mailer-daemon|postmaster", re.IGNORECASE)}},
        ]
    }
    eligible = await db["client_emails"].count_documents(query)
    planned = min(eligible, limit)
    # Based on observed GPT-5.5 usage in this workspace; it is an estimate,
    # not a billing guarantee.
    estimated_cost_usd = round(planned * 0.0112, 2)
    return {
        "success": True,
        "eligible": eligible,
        "planned": planned,
        "limit": limit,
        "estimated_ai_requests": planned,
        "estimated_cost_usd": estimated_cost_usd,
        "automation_enabled": (await _auto_send_settings(db))["enabled"],
    }


@router.get("/unprocessed")
async def get_unprocessed(
    limit: int = 50,
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    """Return inbound emails not yet processed by the pipeline."""
    cursor = db.email_logs.find(
        {"direction": "inbound", "processed": False},
        {"_id": 0},
    ).limit(limit).sort("created_at", 1)
    items = [doc async for doc in cursor]
    return {"items": items, "count": len(items)}


@router.patch("/{email_id}/mark-processed")
async def mark_processed(
    email_id: str,
    db: Annotated[AsyncIOMotorDatabase, Depends(get_db)],
):
    now = _now()
    await db.email_logs.update_one(
        {"email_id": email_id},
        {"$set": {"processed": True, "processed_at": now, "updated_at": now}},
    )
    return {"message": "Marked as processed", "email_id": email_id}
