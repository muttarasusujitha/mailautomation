"""Freshness and explicit urgency checks for automated client lead collection."""
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import unquote, urlsplit


_ACTIVITY_ID = re.compile(r"(?:activity[-:]|urn:li:activity:)(\d{6,})", re.IGNORECASE)
_URGENT = re.compile(
    r"\b(?:urgent(?:ly)?|immediate(?:ly)?|asap|as soon as possible|"
    r"right away|starting today|starts today|starting tomorrow|starts tomorrow|"
    r"this week|within (?:the )?next (?:24|48|72) hours?)\b",
    re.IGNORECASE,
)


def linkedin_posted_at(url):
    """Decode LinkedIn's activity snowflake timestamp; return None if unavailable."""
    match = _ACTIVITY_ID.search(unquote(urlsplit(url or "").path))
    if not match:
        return None
    try:
        return datetime.fromtimestamp((int(match.group(1)) >> 22) / 1000, tz=timezone.utc)
    except (OverflowError, OSError, ValueError):
        return None


def current_urgent_post(url, text, now=None, max_age=timedelta(hours=24)):
    """Automated collection accepts only timestamped posts from the last day with urgency evidence."""
    posted_at = linkedin_posted_at(url)
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    if posted_at is None or posted_at > now + timedelta(minutes=5) or posted_at < now - max_age:
        return False, posted_at, "stale_or_unknown_date"
    if not _URGENT.search(text or ""):
        return False, posted_at, "no_urgency_signal"
    return True, posted_at, "current_and_urgent"
