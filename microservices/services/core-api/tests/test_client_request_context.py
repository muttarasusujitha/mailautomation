from app.routes.client_portal import parse_client_request_text


def test_parse_client_context_preserves_requested_scope():
    parsed = parse_client_request_text(
        "We need 3 days of online DevOps training for 20 participants. "
        "We're concerned about the number of topics per day. Please send the ToC."
    )
    assert parsed["client_communication_signal"] == "concern"
    assert parsed["domain"] == "DevOps"
    assert parsed["duration_days"] == 3
    assert parsed["participant_count"] == 20
    assert parsed["requested_deliverables"] == ["Detailed day-wise ToC"]
