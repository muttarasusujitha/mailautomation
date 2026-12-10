from app.routes.shortlists import _clean_confirmed_mail1_body, _trainer_missing_followup_details


def _proposal(**overrides):
    return {
        "batch_flow": "proposal",
        "pipeline_target": "shortlist1",
        "technology_needed": "SailPoint IdentityIQ",
        "requested_details": ["Updated profile/CV", "LinkedIn profile", "Availability"],
        **overrides,
    }


def test_proposal_mail1_always_requests_exactly_three_slots():
    body = _clean_confirmed_mail1_body("Trainer", _proposal(), "SailPoint IdentityIQ", {})
    assert "Please share exactly three interview/discussion slot options" in body
    assert "tentative availability for the proposed engagement" in body


def test_proposal_mail1_requests_three_slots_when_client_asks():
    requirement = _proposal(client_requirement_text="Please share three interview slots with the trainer profile.")
    body = _clean_confirmed_mail1_body("Trainer", requirement, "SailPoint IdentityIQ", {})
    assert "Please share exactly three interview/discussion slot options" in body


def test_slot_follow_up_requires_three_slots_after_interested_reply():
    trainer = {
        "mail1_reply_text": "I am interested and can deliver this training.",
        "pipeline_status": "mail1_replied",
    }
    assert _trainer_missing_followup_details(trainer, _proposal()) == [
        "Updated trainer profile/CV",
        "LinkedIn profile",
        "Exactly three interview/discussion slots (date, time, and time zone)",
    ]
