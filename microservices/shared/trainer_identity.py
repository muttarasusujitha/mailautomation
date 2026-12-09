"""Validate supplied trainer identity links without constructing missing URLs."""
import re
from urllib.parse import urlsplit
from pymongo.errors import OperationFailure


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
        "$regexReplace": {
            "input": _normalized_identity_value("phone"),
            "regex": "[^0-9]",
            "replacement": "",
        }
    }
    linkedin = _normalized_identity_value("linkedin")
    return {
        "$switch": {
            "branches": [
                {"case": {"$ne": [email, ""]}, "then": {"$concat": ["email:", email]}},
                {"case": {"$ne": [phone, ""]}, "then": {"$concat": ["phone:", phone]}},
                {"case": {"$ne": [linkedin, ""]}, "then": {"$concat": ["linkedin:", linkedin]}},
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
    try:
        rows = await collection.aggregate(pipeline).to_list(length=1)
    except OperationFailure as exc:
        # AWS DocumentDB and some Mongo-compatible servers do not implement
        # $regexReplace. Fall back to Python normalization for that one
        # unsupported-operator error so dashboard stats remain available.
        if exc.code != 168 or "$regexReplace" not in str(exc):
            raise
        projection = {"email": 1, "phone": 1, "linkedin": 1}
        documents = await collection.find(query or {}, projection).to_list(length=None)
        identities = set()
        for document in documents:
            email = str(document.get("email") or "").strip().lower()
            if email:
                identities.add("email:" + email)
                continue
            phone = re.sub(r"[^0-9]", "", str(document.get("phone") or ""))
            if phone:
                identities.add("phone:" + phone)
                continue
            linkedin = str(document.get("linkedin") or "").strip().lower()
            if linkedin:
                identities.add("linkedin:" + linkedin)
                continue
            identities.add("record:" + str(document.get("_id", "")))
        return len(identities)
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
