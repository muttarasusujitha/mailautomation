"""Resolve client reply facts across the current message, thread and linked requirement."""

import html
import re

from app.agents.email_classifier import client_keyword_matches
from shared.client_communication import client_communication_signal, latest_client_text
from shared.markdown_archive import markdown_revision


FACT_FIELDS = {
    "domain": ("technology_needed", "technology", "domain"),
    "duration": ("duration_days", "duration_hours", "duration_text"),
    "dates": ("training_dates", "preferred_dates", "timeline_start", "timeline_end"),
    "timing": ("timing",),
    "delivery": ("delivery_mode", "mode", "training_mode"),
    "location": ("preferred_location", "location"),
    "participants": ("participant_count",),
    "audience": ("audience_level",),
    "goals": ("client_goals",),
    "scope": ("custom_topics", "topics", "requested_topics"),
    "deliverables": ("requested_details", "requested_deliverables"),
}

_QUESTION_FACTS = {
    "training duration": ("duration",),
    "preferred dates or timings": ("dates", "timing"),
    "training mode/location": ("delivery", "location"),
    "participant count": ("participants",),
}


def _usable(value):
    return isinstance(value, (str, int, float, list)) and bool(value) and str(value).strip().lower() not in {
        "", "unknown", "tbd", "unspecified", "not specified", "to be confirmed",
    }


def client_reply_brief(message, latest, thread, requirement):
    """Resolve aliases together, so e.g. a new duration in hours supersedes old days."""
    facts = {}
    for name, keys in FACT_FIELDS.items():
        for source, record in (("latest_message", latest), ("thread", thread), ("linked_requirement", requirement)):
            for key in keys:
                value = record.get(key)
                if _usable(value):
                    if isinstance(value, list):
                        value = [str(item)[:140] for item in value[:12] if isinstance(item, (str, int, float))]
                    elif isinstance(value, str):
                        value = value.strip()[:800]
                    facts[name] = {"field": key, "value": value, "source": source}
                    break
            if name in facts:
                break
    latest_text = latest_client_text(message)
    skills = []
    for record in (latest, thread, requirement):
        names = record.get("required_skills") or []
        skills.extend(names if isinstance(names, list) else [names])
    if "domain" in facts:
        skills.append(facts["domain"]["value"])
    only = re.search(
        r"(?<!not )\bonly\s+(?:(?:need|want|require)\s+)?(?:the |an? )?"
        r"(toc|course outline|trainer profile|trainer cv|lab cost|lab estimate)\s*(?:[.!?]|$)",
        latest_text, re.I,
    )
    if only:
        facts["deliverables"] = {"field": "requested_details", "value": [only.group(1)],
                                 "source": "latest_message"}
    questions = latest.get("needs_clarification") or thread.get("needs_clarification") or []
    unresolved = []
    for question in questions:
        fields = _QUESTION_FACTS.get(str(question).strip().lower())
        if fields and not any(field in facts for field in fields) and question not in unresolved:
            unresolved.append(question)
    return {
        "latest_request": latest_text[:3000],
        "matched_keywords": client_keyword_matches(latest_text, skills),
        "communication_signal": client_communication_signal(latest_text),
        "exclusive_deliverable": bool(only),
        "requirement_id": requirement.get("requirement_id") or "",
        "original_client_scope": latest_client_text(
            requirement.get("client_requirement_text") or requirement.get("requirement_source_text") or ""
        )[:1400],
        "facts": facts,
        "unresolved_questions": unresolved,
    }


_TONE_GUIDANCE = {
    "loss": "Sympathy. Offer a brief condolence for the loss the client reported.",
    "personal_emergency": "Sympathy. Acknowledge the disruption without asking for personal details.",
    "concern": "Empathy. Acknowledge the stated concern and address the specific request.",
    "waiting": "Empathy. Acknowledge the wait and give the verified status.",
    "time_sensitive": "Empathy. Recognize the time constraint and use only confirmed dates.",
    "routine": "Neutral. Answer the request directly.",
}


def reply_context_record(brief):
    """Internal Markdown and searchable terms stored with the draft in one MongoDB write."""
    if not brief:
        return {}
    keywords = brief["matched_keywords"]
    signal = brief["communication_signal"]
    # Indented Markdown code blocks keep customer-supplied text literal in a rendered note.
    lines = ["# Client reply context", "", "## Latest request", ""]
    lines.extend("    " + line for line in (brief["latest_request"] or "(empty)").splitlines())
    lines.extend(["", "## Requirement", ""])
    for label, fact in brief["facts"].items():
        value = fact["value"]
        if isinstance(value, list):
            value = ", ".join(map(str, value))
        value = " ".join(str(value).split())
        lines.append(f"    {label} ({fact['field']}, {fact['source']}): {value}")
    if not brief["facts"]:
        lines.append("No structured facts identified.")
    if brief["unresolved_questions"]:
        lines.extend(["", "## Open questions", ""])
        lines.extend("    " + " ".join(str(item).split()) for item in brief["unresolved_questions"])
    lines.extend(["", "## Matched keywords", "", "    " + (", ".join(" ".join(k.split()) for k in keywords) or "(none)"),
                  "", "## Reply tone", "", _TONE_GUIDANCE[signal]])
    return {"context_markdown": "\n".join(lines), "matched_keywords": keywords, "communication_signal": signal}


def client_visible_history(history, sender):
    """A client draft can use the exchange with that recipient in the linked conversation."""
    if not sender:
        return []
    sender = sender.strip().casefold()
    return [
        {"direction": entry["direction"], "text": str(entry.get("text") or "")[:1100]}
        for entry in history
        if (entry.get("direction") == "inbound" and entry.get("from", "").casefold() == sender)
        or (entry.get("direction") == "outbound" and entry.get("to", "").casefold() == sender)
    ][-8:]


def with_draft_markdown(reply):
    """Render the final client draft after wording and privacy filters have run."""
    if not reply.get("context_markdown"):
        return reply

    def literal(text):
        return re.sub(r"([\\`*_\[\]#|~])", r"\\\1", html.escape(text, quote=False))

    subject = literal(" ".join(str(reply.get("subject") or "Reply").split()))
    body = literal(str(reply.get("body") or "").strip())
    paragraphs = ["  \n".join(part.splitlines()) for part in re.split(r"\n\s*\n", body)]
    return {**reply, "markdown": "## " + subject + "\n\n" + "\n\n".join(paragraphs)}


def draft_storage_fields(reply):
    """Queue each distinct Markdown pair atomically with the MongoDB draft."""
    fields = {"generated_reply": reply}
    pair = {key: reply[key] for key in ("markdown", "context_markdown") if reply.get(key)}
    if pair:
        fields["markdown_outbox." + markdown_revision(pair)] = pair
    return fields
