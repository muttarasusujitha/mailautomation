"""Build grounded context and archived Markdown for client and trainer replies."""

import asyncio
import html
import os
import re
from urllib.parse import quote

from app.agents.email_classifier import client_keyword_matches
from shared.client_communication import client_communication_signal, latest_client_text
from shared.markdown_archive import markdown_revision
from shared.object_storage import upload_bytes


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

TRAINER_FACT_FIELDS = {
    "availability": ("available_slots", "availability", "preferred_dates", "training_dates"),
    "rate": ("expected_rate", "per_day_rate", "rate", "commercials", "trainer_rate"),
    "experience": ("relevant_experience", "experience_years", "total_experience", "experience"),
    "profile": ("profile_status", "resume_status", "resume_received", "profile_received"),
    "interest": ("interest_status", "response_status", "trainer_status", "pipeline_status"),
    "question": ("trainer_question", "question", "latest_question"),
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
        for key in ("required_skills", "topics", "custom_topics", "requested_topics", "technology_needed", "technology"):
            names = record.get(key) or []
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
    matched = client_keyword_matches(latest_text, skills)
    return {
        "audience": "client",
        "latest_request": latest_text[:3000],
        "matched_keywords": matched,
        "communication_signal": client_communication_signal(latest_text),
        "exclusive_deliverable": bool(only),
        "requirement_id": requirement.get("requirement_id") or "",
        "original_client_scope": latest_client_text(
            requirement.get("client_requirement_text") or requirement.get("requirement_source_text") or ""
        )[:1400],
        "facts": facts,
        "unresolved_questions": unresolved,
        "reasoning": {
            "classification": "client_requirement_or_update",
            "evidence": [
                f"{label}: {fact['value']} (from {fact['source']})"
                for label, fact in facts.items()
            ][:8],
            "matched_requirement_terms": matched,
            "unknowns": unresolved[:8],
            "reply_strategy": "Answer the client's latest request using this requirement's verified facts; ask only for missing details needed to proceed.",
            "constraints": [
                "Do not carry facts or dates over from an unrelated requirement.",
                "Do not claim a trainer, document, price, or action is confirmed without an authoritative record.",
                "Acknowledge only emotions or urgency the sender explicitly stated.",
            ],
        },
    }


def trainer_reply_brief(message, latest, thread, requirement, trainer, classification):
    """Resolve a trainer reply against its own message and linked training request."""
    facts = {}
    for label, keys in TRAINER_FACT_FIELDS.items():
        for source, record in (
            ("latest_message", latest),
            ("conversation", thread),
            ("trainer_record", trainer),
            ("linked_requirement", requirement),
        ):
            for key in keys:
                value = record.get(key)
                if _usable(value):
                    if isinstance(value, list):
                        value = [str(item)[:140] for item in value[:12] if isinstance(item, (str, int, float))]
                    elif isinstance(value, str):
                        value = value.strip()[:800]
                    facts[label] = {"field": key, "value": value, "source": source}
                    break
            if label in facts:
                break

    requirement_terms = []
    for record in (latest, requirement, trainer):
        for key in ("required_skills", "skills", "topics", "custom_topics", "requested_topics", "domain"):
            values = record.get(key) or []
            requirement_terms.extend(values if isinstance(values, list) else [values])
        for key in ("technology_needed", "technology", "primary_technology", "expertise"):
            if record.get(key):
                requirement_terms.append(record[key])

    latest_text = latest_client_text(message)
    unresolved = []
    for value in (latest.get("needs_clarification") or thread.get("needs_clarification") or []):
        question = str(value).strip()
        if question and question not in unresolved:
            unresolved.append(question[:180])

    scenario = str(classification.get("scenario") or "trainer_reply")
    if scenario in {"trainer_interested", "trainer_slots_sent", "trainer_credentials_sent"}:
        strategy = "Acknowledge the trainer's response and advance only the verified next step for this requirement."
    elif scenario in {"trainer_not_interested", "trainer_unavailable"}:
        strategy = "Respect the trainer's answer; do not pressure them or claim the requirement has changed."
    elif scenario in {"trainer_payment_query", "finance_legal"}:
        strategy = "Use verified payment or finance records only; do not invent a payment status or date."
    else:
        strategy = "Answer the trainer's latest question from the linked requirement and verified conversation facts."

    return {
        "audience": "trainer",
        "latest_request": latest_text[:3000],
        "matched_keywords": client_keyword_matches(latest_text, requirement_terms),
        "communication_signal": client_communication_signal(latest_text),
        "requirement_id": requirement.get("requirement_id") or "",
        "original_scope": latest_client_text(
            requirement.get("client_requirement_text") or requirement.get("requirement_source_text")
            or requirement.get("scope_text") or ""
        )[:1400],
        "facts": facts,
        "unresolved_questions": unresolved,
        "reasoning": {
            "classification": scenario,
            "evidence": [
                f"{label}: {fact['value']} (from {fact['source']})"
                for label, fact in facts.items()
            ][:8],
            "matched_requirement_terms": client_keyword_matches(latest_text, requirement_terms),
            "unknowns": unresolved[:8],
            "reply_strategy": strategy,
            "constraints": [
                "Do not transfer facts from another requirement or recipient.",
                "Do not claim an attachment, booking, payment, selection, or confirmation without a record.",
                "Acknowledge only emotions or urgency the sender explicitly stated.",
            ],
        },
    }


_TONE_GUIDANCE = {
    "loss": "Sympathy. Offer a brief condolence for the loss the sender reported.",
    "personal_emergency": "Sympathy. Acknowledge the disruption without asking for personal details.",
    "concern": "Empathy. Acknowledge the sender's stated concern and address the specific request.",
    "waiting": "Empathy. Acknowledge the wait and give the verified status.",
    "time_sensitive": "Empathy. Recognize the sender's time constraint and use only confirmed dates.",
    "routine": "Neutral. Answer the request directly.",
}


def reply_context_record(brief, audience="client"):
    """Build a bounded reasoning record for the reply prompt and private S3 archive."""
    if not brief:
        return {}
    keywords = brief["matched_keywords"]
    signal = brief["communication_signal"]
    # Indented Markdown code blocks keep customer-supplied text literal in a rendered note.
    audience = "trainer" if audience == "trainer" else "client"
    lines = [f"# {audience.title()} reply context", "", "## Latest message", ""]
    lines.extend("    " + line for line in (brief["latest_request"] or "(empty)").splitlines())
    lines.extend(["", "## Verified facts", ""])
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
    reasoning = brief.get("reasoning") or {}
    if reasoning:
        lines.extend(["", "## Decision summary", "", f"Classification: {reasoning.get('classification', '')}"])
        lines.append(f"Reply strategy: {reasoning.get('reply_strategy', '')}")
        if reasoning.get("constraints"):
            lines.extend(["", "## Guardrails", ""])
            lines.extend("    " + str(item) for item in reasoning["constraints"][:8])
    lines.extend(["", "## Matched keywords", "", "    " + (", ".join(" ".join(k.split()) for k in keywords) or "(none)"),
                  "", "## Reply tone", "", _TONE_GUIDANCE[signal]])
    return {
        "context_markdown": "\n".join(lines),
        "matched_keywords": keywords,
        "communication_signal": signal,
        "context_reasoning": reasoning,
    }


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


async def archive_draft_markdown(db, email_id, reply):
    """Write client or trainer Markdown to S3 and persist only revision pointers in MongoDB."""
    pair = {key: reply[key] for key in ("markdown", "context_markdown") if reply.get(key)}
    if not pair:
        return reply

    # Unit tests and local development must not require AWS credentials. Production
    # keeps the archive mandatory so draft Markdown is always stored in S3 there.
    if os.getenv("ENVIRONMENT", "development").strip().lower() != "production":
        return {**reply, "markdown_archive_status": "skipped_non_production"}

    from app.config import get_settings

    settings = get_settings()
    bucket = str(settings.MARKDOWN_S3_BUCKET or "").strip()
    prefix = str(settings.MARKDOWN_S3_PREFIX or "").strip("/")
    region = str(settings.S3_REGION or "").strip()
    if not bucket or not prefix or not region:
        raise RuntimeError("Configure MARKDOWN_S3_BUCKET, MARKDOWN_S3_PREFIX, and S3_REGION")

    revision = markdown_revision(pair)
    audience = "trainer" if str(reply.get("reply_audience") or "client") == "trainer" else "client"
    directory = f"{prefix}/{audience}-replies/{quote(str(email_id), safe='')}/{revision}"
    names = {"markdown": "reply.md", "context_markdown": "context.md"}
    files = {field: f"{directory}/{names[field]}" for field in pair}

    async def put(field, key):
        await asyncio.to_thread(
            upload_bytes,
            bucket,
            key,
            pair[field].encode("utf-8"),
            "text/markdown; charset=utf-8",
            region,
        )

    await asyncio.gather(*(put(field, key) for field, key in files.items()))
    pointer = {"bucket": bucket, "files": files}
    identity = {"record": email_id, "audience": audience, "revision": revision}
    await db.email_markdown_archives.update_one(
        {"_id": identity}, {"$set": pointer}, upsert=True,
    )
    return {
        **reply,
        "markdown_s3": {**pointer, "revision": revision},
        "markdown_archive_status": "stored",
    }


def draft_storage_fields(reply):
    """Persist the live draft and its S3 pointer, never Markdown text, in MongoDB."""
    stored_reply = {
        key: value for key, value in reply.items()
        if key not in {"markdown", "context_markdown"}
    }
    return {"generated_reply": stored_reply}
