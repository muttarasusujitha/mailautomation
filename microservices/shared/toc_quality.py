"""Scope normalization and fail-closed delivery checks for generated ToCs."""
import re


def normalize_topic(value):
    text = str(value or "").lower()
    aliases = (
        (r"\bk8s\b", "kubernetes"),
        (r"\bamazon web services\b", "aws"),
        (r"\bmicrosoft azure\b", "azure"),
        (r"\bgoogle cloud(?: platform)?\b", "gcp"),
        (r"\bcontinuous integration\s*(?:and|/|&)\s*continuous (?:delivery|deployment)\b", "ci cd"),
        (r"\bci\s*[/ -]\s*cd\b", "ci cd"),
        (r"\binfrastructure as code\b", "iac"),
    )
    for pattern, replacement in aliases:
        text = re.sub(pattern, replacement, text)
    return re.sub(r"[^a-z0-9]+", " ", text).strip()


def topic_is_covered(topic, curriculum):
    required = normalize_topic(topic)
    return bool(required) and f" {required} " in f" {normalize_topic(curriculum)} "


def toc_delivery_error(toc):
    # Topic-only proposals have no schedule days by design. Their curriculum
    # modules still make a usable scope outline for review and export.
    if toc.get("topic_only") and (toc.get("proposal_modules") or toc.get("topics")):
        return ""
    # Review warnings are advisory and must not add a trainer-review step
    # before delivery. A ToC flagged for regeneration (unknown domain,
    # placeholder, wrong day count) is not a usable curriculum and is blocked.
    if (toc.get("quality") or {}).get("status") == "requires_regeneration":
        return "TOC requires review before export or delivery; it must be regenerated first"
    if not toc.get("days"):
        return "TOC has no day-wise curriculum"
    return ""
