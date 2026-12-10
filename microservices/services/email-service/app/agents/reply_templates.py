"""Deterministic reply templates for classified emails."""
import re
from typing import Any, Dict


from app.agents.natural_voice import ANNAPURNA, apply_voice, choose_voice, signature_for

CLIENT_SIGNATURE = signature_for(ANNAPURNA)
TRAINER_SIGNATURE = signature_for(ANNAPURNA)
SIGNATURE = CLIENT_SIGNATURE


def _clean(value: Any, default: str = "") -> str:
    text = str(value or "").strip()
    return text if text else default


def _hostinger_style_body(body: str, hint: str = "") -> str:
    """Apply Annapurna's or Murali's sent-mail voice without changing the facts."""
    text = str(body or "")
    text = re.sub(r"\bDevops\s+Devops\b", "DevOps", text, flags=re.IGNORECASE)
    text = re.sub(r"\bDevops\b", "DevOps", text)
    text = text.replace("TrainerSync Team", "Clahan Technologies")
    return apply_voice(text, choose_voice(hint))


_PLACEHOLDER_NAMES = {"client", "team", "sender", "trainer", "there", "candidate", "vendor", "student", "sir", "madam"}
_HONORIFICS = {"mr", "mrs", "ms", "miss", "dr", "prof", "shri", "smt"}
_COMPANY_WORDS = re.compile(
    r"\b(?:inc|ltd|limited|llp|llc|corp|corporation|company|pvt|private|solutions|services|"
    r"technologies|technology|systems|group|consulting|software|infotech|labs)\b\.?",
    re.IGNORECASE,
)
# Leading reply/forward markers, including stacked ones like "RE: Fwd: re:".
_REPLY_PREFIX = re.compile(r"^\s*(?:(?:re|fwd?|fw)\s*(?:\[\d+\])?\s*:\s*)+", re.IGNORECASE)


def _first_name(value: Any) -> str:
    """The spoken first name, or "" when the value is a placeholder or an address."""
    text = re.sub(r"\s+", " ", str(value or "")).strip(" ,")
    if not text or "@" in text:
        return ""
    words = [word.strip(".,") for word in text.split(" ") if word.strip(".").lower() not in _HONORIFICS]
    # Skip leading initials, as in "K. Ravi Kumar".
    first = next((word for word in words if len(word) > 1), words[0] if words else "")
    if not first or first.lower() in _PLACEHOLDER_NAMES:
        return ""
    return first


def _greeting(name: str) -> str:
    """apply_voice turns this "Hi" into "Hello" for finance mail."""
    return f"Hi {name}," if name else "Hi,"


def reply_subject(subject: Any, fallback: str) -> str:
    """One "Re:" on a reply subject, whatever prefixes the incoming subject carried."""
    core = _REPLY_PREFIX.sub("", _clean(subject)).strip()
    if not core:
        core = _REPLY_PREFIX.sub("", _clean(fallback)).strip() or "Your Email"
    return f"Re: {core}"


def _client_name(extracted: Dict[str, Any]) -> str:
    """The contact's first name, or "" when no reliable person name is known."""
    for key in ("contact_name", "client_name"):
        raw = _clean(extracted.get(key))
        if raw and _COMPANY_WORDS.search(raw):
            continue
        name = _first_name(raw)
        if name:
            return name
    return ""


def _sender_name(sender_name: str, default: str = "") -> str:
    return _first_name(sender_name) or default


def _opportunity_subject(tech: str) -> str:
    topic = _clean(tech)
    if not topic or topic.lower() == "training":
        return "Re: Training Opportunity"
    return f"Re: {topic} Training Opportunity"


def _technology(extracted: Dict[str, Any]) -> str:
    return _clean(extracted.get("technology_needed") or extracted.get("technology") or extracted.get("domain"), "training")


def _duration(extracted: Dict[str, Any]) -> str:
    if extracted.get("duration_text"):
        return str(extracted["duration_text"])
    if extracted.get("duration_days"):
        return f"{extracted['duration_days']} days"
    if extracted.get("duration_hours"):
        return f"{extracted['duration_hours']} hours"
    return "To be confirmed"


def _dates_or_timing(extracted: Dict[str, Any]) -> str:
    return _clean(
        extracted.get("training_dates")
        or extracted.get("preferred_dates")
        or " to ".join(part for part in [extracted.get("timeline_start"), extracted.get("timeline_end")] if part)
        or extracted.get("timing"),
        "To be confirmed",
    )


def _budget(extracted: Dict[str, Any]) -> str:
    currency = _clean(extracted.get("budget_currency"), "INR")
    if extracted.get("budget_range"):
        return str(extracted["budget_range"])
    if extracted.get("budget_min") and extracted.get("budget_max"):
        return f"{currency} {extracted['budget_min']} - {extracted['budget_max']}"
    if extracted.get("budget_total"):
        return f"{currency} {extracted['budget_total']}"
    if extracted.get("budget_per_day"):
        return f"{currency} {extracted['budget_per_day']} per day"
    return "To be confirmed"


def _missing_lines(extracted: Dict[str, Any]) -> str:
    requested_details = extracted.get("requested_details") or []
    if isinstance(requested_details, (list, tuple, set)):
        profile_markers = ("cv", "resume", "profile", "linkedin", "linked in")
        if any(
            any(marker in str(item or "").lower() for marker in profile_markers)
            for item in requested_details
        ):
            return ""

    missing = list(extracted.get("needs_clarification") or [])
    if extracted.get("duration_inferred_from_dates") and "Training duration" not in missing:
        missing.insert(0, "Training duration")
    return "\n".join(f"* {item}" for item in missing)


def _details_block(extracted: Dict[str, Any]) -> str:
    rows = [
        ("Technology", _technology(extracted)),
        ("Duration", _duration(extracted)),
        ("Dates", _dates_or_timing(extracted)),
        ("Mode", _clean(extracted.get("mode"), "To be confirmed")),
        ("Participant Count", _clean(extracted.get("participant_count"), "To be confirmed")),
        ("Participant Level", _clean(extracted.get("audience_level"), "To be confirmed")),
        ("Client Domain", _clean(extracted.get("client_domain") or extracted.get("client_industry"), "To be confirmed")),
        ("Commercials", _budget(extracted)),
    ]
    topics = _clean(extracted.get("topics") or extracted.get("custom_topics"))
    if topics:
        rows.append(("Topics", topics))
    return "\n".join(f"{label}: {value}" for label, value in rows)


def _client_short_requirement_ack(
    client: str,
    tech: str,
    extracted: Dict[str, Any] | None = None,
    template_key: str = "client_requirement_ack",
    extra_text: str = "",
    intro: str = "",
) -> Dict[str, Any]:
    """Every requirement acknowledgement uses the one professional version pool.

    The domain string is read from the requirement input, in this order:
    technology_needed, technology, domain. That exact string is placed in the
    sentence. There is no template per domain name. When none of those fields
    is present, the note says "training requirement". Days, mode, topics, and
    lab hours are filled in only when this requirement has them. The older
    intro is not the opening.
    """
    del intro
    # Imported lazily: inbox already imports this module while it loads.
    from app.routes.inbox import _client_short_requirement_ack as render_ack

    payload = dict(extracted or {})
    if client and not _clean(payload.get("client_name")):
        payload["client_name"] = client
    if tech and not _clean(payload.get("technology_needed") or payload.get("technology") or payload.get("domain")):
        payload["technology_needed"] = tech
    if extra_text and not payload.get("needs_clarification"):
        items = []
        for line in str(extra_text).splitlines():
            cleaned = re.sub(r"^\s*(?:[-*]|\d+[.)])\s*", "", line).strip()
            if cleaned:
                items.append(cleaned)
        if items:
            payload["needs_clarification"] = items
    reply = render_ack(payload)
    return {
        "subject": reply.get("subject") or f"Re: {_clean(tech, 'training')} Trainer Requirement",
        "body": _with_ack_next_step(reply.get("body") or "", template_key),
        "auto_send_safe": True,
        "template_key": template_key,
    }


# The client is waiting on us after a requirement acknowledgement, so the mail
# ends with what we do next, never with "We look forward to your thoughts."
_ACK_NEXT_STEPS = {
    "client_profiles_requested_ack": "We're preparing matching trainer profiles and will share them with you shortly.",
    "client_requirement_update_ack": "We've updated the requirement on our side and will share matching trainer profiles shortly.",
    "client_alternative": "We're checking other suitable trainers and will share their profiles shortly.",
}
_ACK_DEFAULT_NEXT_STEP = "We're shortlisting suitable trainers and will share their profiles shortly."
_ACK_MISSING_NEXT_STEP = "Once we receive these, we'll share matching trainer profiles."


def _ack_closing_lines() -> set[str]:
    from app.routes.inbox import _ACK_VERSIONS

    return {str(version.get("close") or "").strip() for version in _ACK_VERSIONS if version.get("close")}


def _with_ack_next_step(body: str, template_key: str) -> str:
    """Replace the version's sign-off line with the next step we will take."""
    text = str(body or "")
    if not text.strip():
        return text
    paragraphs = text.split("\n\n")
    closes = _ack_closing_lines()
    paragraphs = [part for part in paragraphs if part.strip() not in closes]
    asks_for_details = any(part.strip().startswith("Please share:") for part in paragraphs)
    step = _ACK_MISSING_NEXT_STEP if asks_for_details else _ACK_NEXT_STEPS.get(template_key, _ACK_DEFAULT_NEXT_STEP)
    sign_at = next(
        (index for index in range(len(paragraphs) - 1, -1, -1)
         if paragraphs[index].strip().lower().startswith(("thanks,", "thanks and regards,", "regards,"))),
        len(paragraphs),
    )
    paragraphs.insert(sign_at, step)
    return "\n\n".join(paragraphs)


def _safe_ack(sender_name: str, subject: str) -> Dict[str, Any]:
    body = (
        f"{_greeting(_sender_name(sender_name))}\n\n"
        "Thanks for your email.\n\n"
        "We will review it and reply.\n\n"
        f"{TRAINER_SIGNATURE}"
    )
    return {
        "subject": reply_subject(subject, "Your Email"),
        "body": apply_voice(body, ANNAPURNA),
        "auto_send_safe": False,
        "template_key": "human_review_ack",
    }


def _reply(subject: str, body: str, template_key: str, auto_send_safe: bool = True) -> Dict[str, Any]:
    return {
        "subject": subject,
        "body": _hostinger_style_body(body, template_key),
        "auto_send_safe": auto_send_safe,
        "template_key": template_key,
    }


_SITUATION_KEYS = {
    "toc": "client_toc_only",
    "lab_cost": "client_lab_cost_grounded",
    "toc_and_lab_cost": "client_toc_and_lab_cost",
    "invoice": "client_invoice_request_ack",
    "po": "client_po_received_ack",
    "payment": "client_payment_terms_ack",
}


def compose_typed_client_reply(
    kind: str,
    client_name: str,
    subject: str,
    lines: list[str],
    *,
    technology: str = "",
) -> Dict[str, Any]:
    """Render one situation in one voice. Finance uses Murali; coordination uses Annapurna."""
    template_key = _SITUATION_KEYS.get(kind, "client_toc_only")
    name = _first_name(client_name)
    subject_line = reply_subject(subject, _clean(technology, "Your request"))
    spoken = [str(line).strip() for line in lines if str(line or "").strip()]
    body = f"{_greeting(name)}\n\n" + "\n\n".join(spoken) + f"\n\n{SIGNATURE}"
    return _reply(subject_line, body, template_key)


def render_delivery_reply(
    *,
    client_name: str,
    subject: str,
    technology: str = "",
    toc_requested: bool = False,
    lab_requested: bool = False,
    toc_attached: bool = False,
    lab_attached: bool = False,
    lab_sentence: str = "",
    missing_lab: str = "",
    toc_missing: str = "",
    closing_note: str = "",
) -> Dict[str, Any]:
    """One ToC and/or lab-cost reply. Callers attach every ready file to this same mail."""
    tech = _clean(technology, "the training")
    if toc_requested and lab_requested:
        kind = "toc_and_lab_cost"
        lines = [f"Thanks for sharing the ToC and lab-cost request for the {tech} training."]
    elif toc_requested:
        kind = "toc"
        lines = [f"Thanks for sharing the ToC request for the {tech} training."]
    else:
        kind = "lab_cost"
        lines = ["Thanks for sharing the lab-cost request."]
    if toc_requested:
        if toc_attached:
            lines.append("Please find the day-wise ToC attached.")
        elif toc_missing:
            lines.append(f"To prepare the ToC, please confirm {toc_missing}.")
        else:
            lines.append("We'll prepare the day-wise ToC from the technology and duration you shared and send it to you.")
    if lab_requested:
        if lab_attached:
            lines.append(_clean(lab_sentence, "Please find the lab-cost estimate attached."))
        elif missing_lab:
            lines.append(f"To prepare the lab-cost total, please confirm {missing_lab}.")
        else:
            lines.append("We'll prepare the lab-cost estimate from these details and send it to you.")
    if toc_requested and lab_requested:
        lines.append("We've covered both in this email.")
    if closing_note:
        lines.append(closing_note)
    return compose_typed_client_reply(kind, client_name, subject, lines, technology=tech)


def _client_missing_details_reply(
    client: str,
    tech: str,
    missing: str,
    extracted: Dict[str, Any] | None = None,
) -> Dict[str, Any]:
    return _client_short_requirement_ack(
        client,
        tech,
        extracted=extracted,
        template_key="client_missing_details",
        extra_text=missing,
    )


def _client_details_ack_reply(
    client: str,
    tech: str,
    extracted: Dict[str, Any],
    template_key: str,
    intro: str,
) -> Dict[str, Any]:
    return _client_short_requirement_ack(client, tech, extracted, template_key, intro=intro)


def _requirement_subject(tech: str) -> str:
    topic = _clean(tech)
    if not topic or topic.lower() == "training":
        return "Training Requirement"
    return f"{topic} Trainer Requirement"


def _client_simple_reply(client: str, tech: str, subject: str, body_lines: list[str], template_key: str) -> Dict[str, Any]:
    body = (
        f"{_greeting(client)}\n\n"
        + "\n\n".join(body_lines)
        + f"\n\n{SIGNATURE}"
    )
    return _reply(reply_subject(subject, _requirement_subject(tech)), body, template_key)


def _trainer_reply(trainer_name: str, subject: str, lines: list[str], template_key: str, auto_send_safe: bool = True) -> Dict[str, Any]:
    body = f"{_greeting(trainer_name)}\n\n" + "\n\n".join(lines) + f"\n\n{TRAINER_SIGNATURE}"
    return _reply(subject, body, template_key, auto_send_safe=auto_send_safe)


CONSULTANCY_REPLY_LINES = {
    "client_asks_technology_catalogue": (
        "client_technology_catalogue_ack",
        [
            "Thanks for your interest in our training programmes.",
            "We run instructor-led courses across software development, cloud, DevOps, data, AI, and cybersecurity.",
            "Please let us know the technologies you're looking for, and we'll send you the closest options.",
        ],
    ),
    "client_escalation_delay": (
        "client_escalation_delay_ack",
        [
            "Thanks for following up, and sorry for the delay.",
            "We're checking the pending item now and will send you an update shortly.",
        ],
    ),
    "client_cancels_requirement": (
        "client_cancellation_ack",
        [
            "Thanks for letting us know. We've put this requirement on hold.",
            "We won't take any further action until we hear from you.",
        ],
    ),
    "client_reopens_requirement": (
        "client_reopen_ack",
        [
            "Thanks for confirming that this requirement is active again.",
            "We'll pick it up from where we left off and share the next update shortly.",
        ],
    ),
    "client_asks_contract": (
        "client_contract_request_ack",
        [
            "Thanks for your question about the agreement.",
            "We'll check the document and get back to you with the next step.",
        ],
    ),
    "client_vendor_registration": (
        "client_vendor_registration_ack",
        [
            "Thanks for the vendor registration request.",
            "We'll check which company and billing documents you need and get them ready.",
            "Please share the portal link or the registration format, if there is one.",
        ],
    ),
    "client_asks_trainer_docs": (
        "client_trainer_docs_ack",
        [
            "Thanks for asking for the trainer's documents.",
            "We'll collect the profile and supporting details and send them for your review.",
            "If you need them in a specific format, please share it in this thread.",
        ],
    ),
    "client_asks_customization": (
        "client_customization_ack",
        [
            "Thanks for sharing the customisation request.",
            "We'll work with the trainer to align the agenda with the topics you listed.",
            "Please let us know any topics that must be included or left out.",
        ],
    ),
    "client_asks_recording": (
        "client_recording_ack",
        [
            "Thanks for checking about session recording.",
            "We'll confirm this with the trainer and the training platform and let you know before the session is fixed.",
        ],
    ),
    "client_asks_materials": (
        "client_materials_ack",
        [
            "Thanks for asking about the training materials.",
            "We'll check the slides, handouts, and labs with the trainer and let you know what can be shared.",
        ],
    ),
    "client_asks_attendance": (
        "client_attendance_ack",
        [
            "Thanks for checking about attendance.",
            "We'll arrange an attendance or completion report for this training.",
            "If your team needs a specific format, please share it with us.",
        ],
    ),
    "client_asks_certificate": (
        "client_certificate_ack",
        [
            "Thanks for asking about certificates.",
            "We'll confirm the completion document we can provide.",
            "Please share the participant names in the format you need.",
        ],
    ),
    "client_asks_lab_setup": (
        "client_lab_setup_ack",
        [
            "Thanks for your question about the lab setup.",
            "We'll check the tools, access, and setup with the trainer and send you the requirements before the session.",
        ],
    ),
    "client_asks_preassessment": (
        "client_assessment_ack",
        [
            "Thanks for asking about assessments.",
            "We'll check whether a pre- or post-training assessment can be included and let you know what we can offer.",
        ],
    ),
    "client_asks_timezone": (
        "client_timezone_ack",
        [
            "Thanks for the note on the time zone.",
            "We'll plan the schedule in that time zone and check the trainer's availability.",
            "Please confirm the time zone if it is not IST.",
        ],
    ),
    "client_asks_mode_change": (
        "client_mode_change_ack",
        [
            "Thanks for letting us know about the change in mode.",
            "We'll check whether the trainer can deliver in the revised mode.",
            "If this changes the commercials or logistics, we'll let you know.",
        ],
    ),
    "client_asks_location": (
        "client_location_ack",
        [
            "Thanks for your question about the location.",
            "We'll check whether the trainer can travel there.",
            "Please share the city and venue if they're not confirmed yet.",
        ],
    ),
    "client_asks_batch_split": (
        "client_batch_split_ack",
        [
            "Thanks for the request to split the batch.",
            "We'll check the trainer's availability and commercials for the additional batches.",
            "Please share the batch size and preferred dates for each batch.",
        ],
    ),
    "client_asks_rate_card": (
        "client_rate_card_ack",
        [
            "Thanks for asking about the rate.",
            "We'll check the trainer's commercials for this requirement and send them for your review.",
            "Please note that the final figure depends on the trainer, duration, mode, and dates.",
        ],
    ),
    "client_asks_availability": (
        "client_availability_ack",
        [
            "Thanks for checking on availability.",
            "We'll match the trainer's dates with yours and get back to you.",
            "Please let us know if any of your dates cannot be changed.",
        ],
    ),
    "client_asks_shortlist_eta": (
        "client_shortlist_eta_ack",
        [
            "Thanks for checking on the profiles.",
            "We're preparing the trainer profiles and will share them, with commercials and availability, shortly.",
        ],
    ),
}


TRAINER_REPLY_LINES = {
    "trainer_not_interested": (
        "trainer_not_interested_ack",
        [
            "Thanks for letting us know.",
            "We'll reach out when a requirement that better suits your profile comes up.",
        ],
    ),
    "trainer_partial_availability": (
        "trainer_partial_availability_ack",
        [
            "Thanks for sharing your availability.",
            "We'll check it against the client's dates and update you.",
            "Please let us know if any of your dates cannot be changed.",
        ],
    ),
    "trainer_commercial_acceptance": (
        "trainer_commercial_acceptance_ack",
        [
            "Thanks for confirming the revised commercials.",
            "We'll share this with the client and update you once they confirm.",
        ],
    ),
    "trainer_commercial_rejection": (
        "trainer_commercial_rejection_ack",
        [
            "Thanks for your feedback on the commercials.",
            "We've noted that this rate doesn't work for you.",
            "We'll let you know if the client can revise the budget.",
        ],
    ),
    "trainer_slot_confirmed": (
        "trainer_slot_confirmed_ack",
        [
            "Thanks for confirming the slot.",
            "Please keep it blocked until we send the final confirmation.",
        ],
    ),
    "trainer_reschedule_request": (
        "trainer_reschedule_request_ack",
        [
            "Thanks for letting us know about the schedule.",
            "We'll check a new time with the client.",
            "If you haven't already, please share two or three other slots that suit you.",
        ],
    ),
    "trainer_interview_done": (
        "trainer_interview_done_ack",
        [
            "Thanks for the update. We've noted that the client discussion is complete.",
            "We'll let you know the next step once we hear from the client.",
        ],
    ),
    "trainer_selected_ack": (
        "trainer_selected_ack",
        [
            "Thanks for confirming.",
            "We'll share the schedule and the remaining documents next.",
            "Please keep the agreed dates free.",
        ],
    ),
    "trainer_toc_shared": (
        "trainer_toc_shared_ack",
        [
            "Thanks for sharing the ToC.",
            "We'll review it, send it to the client, and let you know if they ask for any changes.",
        ],
    ),
    "trainer_content_doubt": (
        "trainer_content_doubt_ack",
        [
            "Thanks for raising your question on the topics.",
            "We'll confirm the topics and depth with the client.",
            "Please let us know any topics you can't cover, or the minimum duration you'd need.",
        ],
    ),
    "trainer_logistics_query": (
        "trainer_logistics_query_ack",
        [
            "Thanks for checking on the setup.",
            "We'll confirm the platform, participant details, and lab access before the session.",
            "Please let us know if you need anything installed beforehand.",
        ],
    ),
    "trainer_recording_material_policy": (
        "trainer_recording_material_policy_ack",
        [
            "Thanks for letting us know your preference on recording and materials.",
            "We'll check this with the client before the training is confirmed.",
        ],
    ),
    "trainer_payment_query": (
        "trainer_payment_query_ack",
        [
            "Thanks for your question about payment.",
            "We'll check the payment terms, invoice process, and GST/TDS handling, and confirm them to you.",
        ],
    ),
    "trainer_onsite_travel_query": (
        "trainer_onsite_travel_query_ack",
        [
            "Thanks for your question about travel.",
            "We'll confirm the location, what travel is covered, and whether it affects the commercials.",
            "Please let us know of any travel constraints on your side.",
        ],
    ),
    "trainer_meeting_issue": (
        "trainer_meeting_issue_ack",
        [
            "Thanks for letting us know about the meeting issue.",
            "We'll send you a working link or updated joining details.",
            "Please stay reachable on email or phone while we sort it out.",
        ],
    ),
    "trainer_training_update": (
        "trainer_training_update_ack",
        [
            "Thanks for the session update.",
            "Please let us know if you need anything from the client.",
        ],
    ),
    "trainer_referral": (
        "trainer_referral_ack",
        [
            "Thanks for the referral.",
            "Please share the trainer's profile, skills, availability, commercials, and contact details, and we'll take it forward.",
        ],
    ),
    "trainer_duplicate_reply": (
        "trainer_duplicate_reply_ack",
        [
            "Thanks for the update.",
            "We'll use the latest details in this thread. If anything has changed, please send us the updated version.",
        ],
    ),
    "trainer_attachment_issue": (
        "trainer_attachment_issue_ack",
        [
            "Thanks for sending the file.",
            "We'll open it and let you know if we can't access it.",
            "If it's a Drive link, please make sure anyone with the link can view it.",
        ],
    ),
}


def build_auto_reply(
    classification: Dict[str, Any],
    extracted: Dict[str, Any],
    subject: str = "",
    sender_name: str = "",
) -> Dict[str, Any]:
    """Return a deterministic reply for classifier output and extracted fields."""
    if classification.get("requires_human") or not classification.get("auto_reply_allowed", True):
        return _safe_ack(sender_name, subject)

    scenario = classification.get("scenario") or "general_enquiry"
    person_type = str(classification.get("person_type") or "").strip().lower()
    if (
        scenario.startswith("trainer_")
        and person_type != "trainer"
        and extracted.get("is_training_request")
        and not extracted.get("is_non_client_email")
    ):
        scenario = "client_sent_details" if not _missing_lines(extracted) else "new_training_requirement"
    tech = _technology(extracted)
    client = _client_name(extracted)
    missing = _missing_lines(extracted)

    if scenario in {"new_training_requirement", "quote_request"}:
        if missing:
            return _client_missing_details_reply(client, tech, missing, extracted)
        return _client_details_ack_reply(
            client,
            tech,
            extracted,
            "client_requirement_ack",
            "Thank you for sharing the training requirement details.",
        )

    if scenario == "client_sent_details":
        if missing:
            return _client_missing_details_reply(client, tech, missing, extracted)
        return _client_details_ack_reply(
            client,
            tech,
            extracted,
            "client_details_ack",
            "Thank you for sharing the required details.",
        )

    if scenario == "client_asks_profiles":
        if missing:
            return _client_missing_details_reply(client, tech, missing, extracted)
        return _client_details_ack_reply(
            client,
            tech,
            extracted,
            "client_profiles_requested_ack",
            "Thank you for confirming the requirement and requesting suitable trainer profiles.",
        )

    if scenario == "client_updates_requirement":
        if missing:
            return _client_missing_details_reply(client, tech, missing, extracted)
        return _client_details_ack_reply(
            client,
            tech,
            extracted,
            "client_requirement_update_ack",
            "Thank you for sharing the updated requirement details.",
        )

    if scenario == "reschedule":
        body = (
            f"{_greeting(client)}\n\n"
            "Thanks for the schedule update.\n\n"
            "We've noted the revised details below and will check the trainer's availability:\n\n"
            f"{_details_block(extracted)}\n\n"
            "We'll come back to you with the trainer's availability and commercials for your review.\n\n"
            f"{TRAINER_SIGNATURE}"
        )
        return _reply(f"Re: {_requirement_subject(tech)}", body, "client_reschedule_ack")

    if scenario == "client_confirms_trainer":
        return _client_simple_reply(client, tech, subject, [
            f"Thanks for confirming the trainer for the {tech} requirement.",
            "We'll finalise the schedule and commercials with the trainer and send you the confirmation.",
        ], "client_trainer_confirmation_ack")

    if scenario == "client_rejects_trainer":
        return _client_simple_reply(client, tech, subject, [
            "Thanks for your feedback.",
            f"We've noted that this profile isn't the right fit for the {tech} requirement.",
            "We'll share other profiles for your review shortly.",
        ], "client_trainer_rejection_ack")

    if scenario == "client_requests_replacement":
        return _client_simple_reply(client, tech, subject, [
            "Thanks for letting us know.",
            f"We'll share other trainer profiles for the {tech} requirement.",
            "Please let us know the gaps you'd like the next profiles to cover.",
        ], "client_replacement_request_ack")

    if scenario == "client_shared_meeting_link_to_trainer":
        return _client_simple_reply(client, tech, subject, [
            "Thanks for sharing the joining link for the technical call.",
            "We'll forward it to the trainer and confirm once they've received the invite.",
            "If there's any issue with the timing or access, we'll let you know.",
        ], "client_meeting_link_forward_to_trainer_ack")

    if scenario == "client_confirms_interview_slot":
        return _client_simple_reply(client, tech, subject, [
            "Thanks for confirming the discussion slot.",
            "We'll confirm it with the trainer and send you the meeting link.",
            "Please let us know if anyone else should be added to the invite.",
        ], "client_interview_slot_confirmation_ack")

    if scenario == "client_requests_interview_slots":
        return _client_simple_reply(client, tech, subject, [
            "Thanks for your message.",
            f"We'll get discussion slots from the {tech} trainer and share the options with you.",
            "Once a slot is confirmed, we'll send the meeting link and the final schedule.",
        ], "client_interview_slots_request_ack")

    if scenario == "client_asks_meeting_link":
        return _client_simple_reply(client, tech, subject, [
            "Thanks for checking.",
            "We'll check the confirmed schedule and send you the meeting link.",
            "If the timing or participants have changed, please let us know.",
        ], "client_meeting_link_request_ack")

    if scenario == "client_asks_toc":
        return _client_simple_reply(client, tech, subject, [
            f"Thanks for asking for the ToC for the {tech} training.",
            "We'll prepare the course outline and send it for your review.",
            "If there are specific topics or a participant level we should cover, please share them.",
        ], "client_toc_request_ack")

    if scenario == "client_sends_po":
        return _client_simple_reply(client, tech, subject, [
            "Thanks for sharing the purchase order.",
            "We've received it and will check the billing and training details.",
            "We'll send the invoice next.",
        ], "client_po_received_ack")

    if scenario == "client_asks_invoice":
        return _client_simple_reply(client, tech, subject, [
            "Thanks for your message.",
            "We'll check the invoice and send you a copy or the current status.",
            "If we should use a specific PO number, GST details, or billing address, please share it in this thread.",
        ], "client_invoice_request_ack")

    if scenario == "client_payment_terms":
        return _client_simple_reply(client, tech, subject, [
            "Thanks for your question on the payment terms.",
            "We'll confirm the terms that apply to this engagement.",
        ], "client_payment_terms_ack")

    if scenario == "client_budget_negotiation":
        return _client_simple_reply(client, tech, subject, [
            "Thanks for your feedback on the commercials.",
            f"We'll review the commercials for the {tech} requirement with the trainer and send you an updated option.",
        ], "client_budget_negotiation_ack")

    if scenario == "client_changes_training_details":
        return _client_simple_reply(client, tech, subject, [
            "Thanks for sharing the revised training details.",
            "We've noted the change and will update the trainer search and schedule.",
            "If the duration, timing, mode, participant count, or dates are still tentative, please confirm them so we can plan accurately.",
        ], "client_training_change_ack")

    if scenario == "client_asks_final_logistics":
        return _client_simple_reply(client, tech, subject, [
            "Thanks for checking on the final logistics.",
            "We'll send you the confirmed trainer, schedule, and meeting link.",
            "Please let us know if there are additional participants or any instructions we should include.",
        ], "client_final_logistics_ack")

    if scenario == "client_asks_status_update":
        return _client_simple_reply(client, tech, subject, [
            "Thanks for following up.",
            f"We're checking the latest status of the {tech} requirement and will update you shortly.",
        ], "client_status_update_ack")

    if scenario == "client_asks_more_profiles":
        return _client_simple_reply(client, tech, subject, [
            "Thanks for the update.",
            f"We'll look for more trainer profiles for the {tech} requirement.",
            "Please let us know any skills, experience, budget, or location we should prioritise.",
        ], "client_more_profiles_ack")

    if scenario == "client_training_completed":
        return _client_simple_reply(client, tech, subject, [
            "Thanks for confirming that the training is complete.",
            "We'll close out the pending feedback, documents, and billing.",
            "Please share the participants' feedback if it's available.",
        ], "client_training_completion_ack")

    if scenario == "client_feedback_shared":
        return _client_simple_reply(client, tech, subject, [
            "Thanks for sharing the feedback.",
            "We'll review it with the trainer.",
            "If a follow-up session is needed, we'll arrange it with you.",
        ], "client_feedback_ack")

    if scenario == "client_thanks":
        return _client_simple_reply(client, tech, subject, [
            "You're welcome. Please let us know if you need anything else.",
        ], "client_thanks_ack")

    if scenario in CONSULTANCY_REPLY_LINES:
        template_key, lines = CONSULTANCY_REPLY_LINES[scenario]
        return _client_simple_reply(client, tech, subject, list(lines), template_key)

    trainer_name = _sender_name(sender_name)
    opportunity_subject = _opportunity_subject(tech)

    if scenario == "trainer_interested":
        # This stays a draft (auto_send_safe=False). The shortlist workflow
        # checks the analysed trainer record and sends Mail 2 only for items
        # that are genuinely missing, so nothing here repeats a sent item.
        return _trainer_reply(trainer_name, opportunity_subject, [
            f"Thanks for your interest in the {tech} training." if tech.lower() != "training"
            else "Thanks for your interest in this training.",
            "To take this forward with the client, please share:\n"
            "- Your updated CV\n"
            "- Your commercials per day (or per session)\n"
            "- Two or three slots for a short discussion, with the date, time, and time zone",
            "Once we receive these, we'll share your profile with the client.",
        ], "trainer_interested_ack", auto_send_safe=False)

    if scenario in TRAINER_REPLY_LINES:
        template_key, lines = TRAINER_REPLY_LINES[scenario]
        return _trainer_reply(trainer_name, reply_subject(subject, opportunity_subject), list(lines), template_key)

    if scenario == "trainer_details_sent":
        return _trainer_reply(trainer_name, opportunity_subject, [
            "Thanks for sharing your profile, availability, and commercials.",
            "We'll share your details with the client and, if they'd like to proceed, arrange a discussion slot.",
        ], "trainer_details_ack")

    if scenario == "trainer_credentials_sent":
        return _trainer_reply(trainer_name, opportunity_subject, [
            "Thanks for sharing your profile.",
            "Please also share your availability and commercials so we can send your details to the client.",
        ], "trainer_credentials_ack")

    if scenario == "trainer_commercials_sent":
        return _trainer_reply(trainer_name, opportunity_subject, [
            "Thanks for sharing your commercials.",
            "Please also confirm your availability for the proposed dates so we can share your complete profile with the client.",
        ], "trainer_commercials_ack")

    if scenario == "trainer_slots_sent":
        return _trainer_reply(trainer_name, opportunity_subject, [
            "Thanks for sharing your slots.",
            "We're checking them with the client and will confirm the next step shortly.",
        ], "trainer_slots_ack", auto_send_safe=False)

    if scenario == "trainer_more_details":
        return _trainer_reply(trainer_name, opportunity_subject, [
            "Thanks for your reply.",
            "Please share any remaining details the client has asked for, such as your profile, availability, commercials, LinkedIn, ToC, or certifications.",
        ], "trainer_more_details")

    if scenario == "trainer_unavailable":
        return _trainer_reply(trainer_name, opportunity_subject, [
            "Thanks for letting us know. We've noted that you're not available for this requirement.",
            "We'll reach out for suitable opportunities in the future.",
        ], "trainer_unavailable_ack")

    if scenario == "job_application":
        body = (
            "Dear Candidate,\n\n"
            "Thank you for sharing your profile.\n\n"
            "We will review your details and get back to you if there is a suitable opening or trainer engagement.\n\n"
            f"{SIGNATURE}"
        )
        return _reply(reply_subject(subject, "Profile Received"), body, "job_application_ack")

    if scenario == "vendor_hotlist":
        body = (
            "Dear Vendor,\n\n"
            "Thanks for sharing the profiles.\n\n"
            "We will review the details and reach out if there is a matching requirement.\n\n"
            f"{SIGNATURE}"
        )
        return _reply(reply_subject(subject, "Profiles Received"), body, "vendor_hotlist_ack")

    if scenario == "referral":
        body = (
            f"Dear {_clean(sender_name, 'Team')},\n\n"
            "Thank you for the referral.\n\n"
            "We will review the shared details and reach out if the profile or requirement matches our current needs.\n\n"
            f"{SIGNATURE}"
        )
        return _reply(reply_subject(subject, "Referral Received"), body, "referral_ack")

    if scenario == "student_enquiry":
        body = (
            f"Dear {_clean(sender_name, 'Student')},\n\n"
            "Thank you for reaching out.\n\n"
            "We have received your course enquiry and will review it.\n\n"
            f"{SIGNATURE}"
        )
        return _reply(reply_subject(subject, "Training Enquiry"), body, "student_enquiry_ack")

    if scenario == "government_enquiry":
        body = (
            f"Dear {_clean(sender_name, 'Team')},\n\n"
            "Thanks for the public-sector training enquiry.\n\n"
            "We will review the requirement and take the next step.\n\n"
            f"{SIGNATURE}"
        )
        return _reply(reply_subject(subject, "Government Training Enquiry"), body, "government_enquiry_ack")

    if scenario == "media_enquiry":
        body = (
            f"Dear {_clean(sender_name, 'Team')},\n\n"
            "Thank you for reaching out.\n\n"
            "We have received your press enquiry and will review it.\n\n"
            f"{SIGNATURE}"
        )
        return _reply(reply_subject(subject, "Media Enquiry"), body, "media_enquiry_ack")

    if scenario == "partnership":
        body = (
            f"Dear {_clean(sender_name, 'Team')},\n\n"
            "Thanks for the partnership enquiry.\n\n"
            "We will review the details and get back to you if there is a suitable opportunity to proceed.\n\n"
            f"{SIGNATURE}"
        )
        return _reply(reply_subject(subject, "Partnership Enquiry"), body, "partnership_ack")

    if scenario == "finance_legal":
        body = (
            f"Dear {_clean(sender_name, 'Team')},\n\n"
            "Thanks for the finance and legal details.\n\n"
            "We have received your message and will review it.\n\n"
            f"{SIGNATURE}"
        )
        return _reply(reply_subject(subject, "Your Email"), body, "finance_legal_ack")

    if scenario == "general_enquiry":
        body = (
            f"Dear {_clean(sender_name, 'Team')},\n\n"
            "Thank you for reaching out.\n\n"
            "We have received your message and will review it.\n\n"
            f"{SIGNATURE}"
        )
        return _reply(reply_subject(subject, "Your Email"), body, "general_enquiry_ack")

    return _safe_ack(sender_name, subject)
