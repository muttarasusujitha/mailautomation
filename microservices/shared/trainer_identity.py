"""Validate supplied trainer identity links without constructing missing URLs."""
import re
from urllib.parse import urlsplit


def _normalized_identity_value(field):
    """Mongo expression for a normalized contact identity field."""
    return {
        "$toLower": {
            "$trim": {
                "input": {
                    "$convert": {
                        "input": {"$ifNull": [f"${field}", ""]},
                        "to": "string",
                        "onError": "",
                        "onNull": "",
                    }
                }
            }
        }
    }


def trainer_identity_key_expression():
    """Build a stable Mongo key to collapse obvious duplicate trainer records.

    Email, phone, and personal LinkedIn URL are used in that order. Records
    without a usable contact identity remain distinct by Mongo _id, avoiding
    risky merges based on a possibly shared name.
    """
    email = _normalized_identity_value("email")
    phone = {
        "$reduce": {
            "input": {"$regexFindAll": {"input": _normalized_identity_value("phone"), "regex": "[0-9]+"}},
            "initialValue": "",
            "in": {"$concat": ["$$value", "$$this.match"]},
        }
    }
    linkedin = _normalized_identity_value("linkedin")
    return {
        "$switch": {
            "branches": [
                {"case": {"$regexMatch": {"input": email, "regex": r"^[^@\s]+@[^@\s]+\.[^@\s]+$"}}, "then": {"$concat": ["email:", email]}},
                {"case": {"$regexMatch": {"input": phone, "regex": "^[0-9]{7,15}$"}}, "then": {"$concat": ["phone:", phone]}},
                {"case": {"$regexMatch": {"input": linkedin, "regex": r"^https?://(?:[a-z]+\.)?linkedin\.com/(?:in|pub)/[^/?#]+"}}, "then": {"$concat": ["linkedin:", linkedin]}},
            ],
            "default": {"$concat": ["record:", {"$toString": "$_id"}]},
        }
    }


async def count_unique_trainers(collection, query=None):
    """Count distinct trainer identities without modifying stored records."""
    pipeline = []
    if query:
        pipeline.append({"$match": query})
    pipeline.extend([
        {"$group": {"_id": trainer_identity_key_expression()}},
        {"$count": "total"},
    ])
    rows = await collection.aggregate(pipeline).to_list(length=1)
    return int(rows[0]["total"]) if rows else 0


def linkedin_profile_url(value):
    """Extract a personal LinkedIn URL; company/search links are not profiles."""
    for candidate in re.findall(r"https?://[^\s<>\"')]+", str(value or ""), re.I):
        candidate = candidate.rstrip(".,;:")
        try:
            parsed = urlsplit(candidate)
            host = (parsed.hostname or "").lower()
            if host != "linkedin.com" and not re.fullmatch(r"(?:www|[a-z]{2,3})\.linkedin\.com", host):
                continue
            if parsed.username or parsed.password or parsed.port:
                continue
            if re.fullmatch(r"/(?:in|pub)/[^/?#]+(?:/[^?#]*)?", parsed.path):
                return candidate
        except ValueError:
            continue
    return ""
