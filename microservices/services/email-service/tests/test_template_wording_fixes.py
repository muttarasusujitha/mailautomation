"""Client and trainer template wording: next steps, subjects, voices, and the separate final follow-up."""
import asyncio
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

import app.routes.inbox as inbox
from app.agents.reply_templates import build_auto_reply, reply_subject
from app.routes import templates as tp

ANNAPURNA_SIGN_OFF = "Thanks,\nAnnapurna U.\nClahan Technologies"
EXTRACTED = {
    "is_training_request": True,
    "technology_needed": "DevOps",
    "duration_days": 5,
    "mode": "Online",
    "participant_count": 20,
    "client_name": "Priya",
}


def _client(scenario, extracted=None, subject="DevOps Trainer Requirement"):
    return build_auto_reply(
        {"scenario": scenario, "person_type": "corporate_client", "requires_human": False, "auto_reply_allowed": True},
        dict(extracted if extracted is not None else EXTRACTED),
        subject=subject,
        sender_name="Priya",
    )


def _trainer(scenario, subject="Re: Training Requirement - DevOps", sender_name="Ravi Kumar"):
    return build_auto_reply(
        {"scenario": scenario, "person_type": "trainer", "requires_human": False, "auto_reply_allowed": True},
        {"technology_needed": "DevOps"},
        subject=subject,
        sender_name=sender_name,
    )


@pytest.fixture(autouse=True)
def _no_ack_book(monkeypatch):
    monkeypatch.setattr(inbox, "_ACK_BOOK_LOADED", True)
    monkeypatch.setattr(inbox, "_CLIENT_ACK_VERSIONS", {})
    monkeypatch.setattr(inbox, "_save_ack_book", lambda: None)


@pytest.mark.parametrize("version", inbox._ACK_ROTATION)
def test_every_requirement_ack_version_ends_with_our_next_step(monkeypatch, version):
    monkeypatch.setattr(inbox, "_ack_variant_index", lambda *_args, **_kwargs: version)
    complete = _client("new_training_requirement")["body"]
    missing = _client("new_training_requirement", {**EXTRACTED, "needs_clarification": ["Preferred training dates"]})["body"]

    for body in (complete, missing):
        assert "look forward" not in body.lower()
        assert "looking forward" not in body.lower()
        assert body.endswith(ANNAPURNA_SIGN_OFF)
    assert complete.split("\n\n")[-2] == "We're shortlisting suitable trainers and will share their profiles shortly."
    assert "- Preferred training dates" in missing
    assert missing.split("\n\n")[-2] == "Once we receive these, we'll share matching trainer profiles."


def test_profile_request_says_profiles_are_being_prepared():
    body = _client("client_asks_profiles")["body"]
    assert "We're preparing matching trainer profiles and will share them with you shortly." in body
    assert body != _client("new_training_requirement")["body"]


def test_status_update_has_one_next_step_sentence():
    body = _client("client_asks_status_update")["body"]
    assert body.count("update you") == 1
    assert "as soon as it is available" not in body


def test_trainer_confirmation_names_the_next_step_without_jargon():
    body = _client("client_confirms_trainer")["body"]
    assert "close the commercials" not in body
    assert "We'll finalise the schedule and commercials with the trainer and send you the confirmation." in body


@pytest.mark.parametrize("incoming", ["Re: DevOps Training", "RE: DevOps Training", "re: Re: DevOps Training", "Fwd: DevOps Training", "FW: DevOps Training"])
def test_reply_subject_never_stacks_prefixes(incoming):
    assert reply_subject(incoming, "fallback") == "Re: DevOps Training"
    assert _client("client_confirms_trainer", subject=incoming)["subject"] == "Re: DevOps Training"
    assert _trainer("trainer_toc_shared", subject=incoming)["subject"] == "Re: DevOps Training"


def test_reply_subject_falls_back_when_empty():
    assert reply_subject("", "DevOps Trainer Requirement") == "Re: DevOps Trainer Requirement"
    assert _trainer("trainer_toc_shared", subject="")["subject"] == "Re: DevOps Training Opportunity"


def test_trainer_interested_asks_for_cv_commercials_and_slots():
    reply = _trainer("trainer_interested")
    body = reply["body"]
    assert body.startswith("Hi Ravi,")
    assert "updated CV" in body
    assert "commercials per day" in body
    assert "Two or three slots for a short discussion" in body
    assert "We'll write if we still need" not in body
    assert reply["auto_send_safe"] is False


def test_trainer_commercials_reply_uses_the_trainer_name():
    body = _trainer("trainer_commercials_sent")["body"]
    assert body.startswith("Hi Ravi,")


def test_unknown_names_never_become_placeholder_greetings():
    body = _trainer("trainer_commercials_sent", sender_name="trainer@example.com")["body"]
    assert body.startswith("Hi,\n")
    client_body = _client("client_confirms_trainer", {"technology_needed": "DevOps", "client_name": "Client"})["body"]
    assert client_body.startswith("Hi,\n")


def test_interview_invite_is_signed_by_annapurna():
    reply = asyncio.run(tp.compose_interview(tp.InterviewEmailRequest(
        trainer_name="Ravi Kumar", technology="DevOps", req_id="REQ-1",
        interview_date="22 January 2027, 11:00 AM - 11:30 AM IST", interview_link="https://meet.google.com/abc",
    )))
    assert reply["body"].startswith("Hi Ravi,")
    assert reply["body"].endswith(ANNAPURNA_SIGN_OFF)
    assert "Murali" not in reply["body"]


def test_toc_request_subject_and_details_come_from_the_payload():
    reply = asyncio.run(tp.compose_toc_request(tp.TocRequestEmailRequest(
        trainer_name="Ravi", technology="DevOps", req_id="REQ-1", duration="5 days", dates="21-25 January 2027", mode="Online",
    )))
    assert reply["subject"] == "ToC Request - DevOps Training | Ref: REQ-1"
    for line in ("- Duration: 5 days", "- Dates: 21-25 January 2027", "- Mode: Online", "- Reference: REQ-1"):
        assert line in reply["body"]
    assert "day-wise outline" in reply["body"]


def test_toc_request_still_works_with_only_a_name():
    reply = asyncio.run(tp.compose_toc_request(tp.TocRequestEmailRequest(name="Ravi")))
    assert reply["subject"] == "ToC Request - Training Requirement"
    assert reply["body"].startswith("Hi Ravi,")
    assert "Training details:" not in reply["body"]


def test_second_follow_up_is_a_separate_shorter_final_mail():
    payload = tp.RetryEmailRequest(trainer_name="Ravi", technology="DevOps", req_id="REQ-1")
    first = asyncio.run(tp.compose_retry(payload))
    second = asyncio.run(tp.compose_followup2(payload))
    assert second["subject"] != first["subject"]
    assert second["body"] != first["body"]
    assert len(second["body"]) < len(first["body"]) + 60
    assert "last follow-up" in second["body"]
    assert second["body"].endswith(ANNAPURNA_SIGN_OFF)


def test_slot_examples_keep_the_parser_marker():
    reply = asyncio.run(tp.compose_mail3_slot_booking(tp.GenericSimpleRequest(name="Ravi", technology="DevOps")))
    assert "Example format only:" in reply["body"]
    assert "illustrative, not booked appointments" not in reply["body"]
    assert inbox._slot_options_from_text(reply["body"]) == []


def test_clarification_route_lists_requested_details():
    reply = asyncio.run(tp.compose_client_clarification(
        tp.GenericSimpleRequest(client_name="Priya", technology="DevOps", requested_details=["Training dates", "Participant count"]),
        x_internal_token=tp.settings.INTERNAL_SERVICE_TOKEN or "",
    ))
    assert "- Training dates\n- Participant count" in reply["body"]
    assert "Looking forward to sending these over to you." not in reply["body"]
    assert "Once we receive these, we'll share matching trainer profiles." in reply["body"]


def test_ai_reply_subjects_never_double_the_re_prefix():
    from app.agents.reply_templates import reply_subject
    assert reply_subject("Re: DevOps training", "Your Enquiry") == "Re: DevOps training"
    assert reply_subject("RE: Fwd: DevOps training", "Your Enquiry") == "Re: DevOps training"
    assert reply_subject("DevOps training", "Your Enquiry") == "Re: DevOps training"
    assert reply_subject("", "Your Enquiry") == "Re: Your Enquiry"