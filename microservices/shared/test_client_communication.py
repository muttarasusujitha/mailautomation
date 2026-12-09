import pytest

from shared.client_communication import acknowledge_client_signal, client_communication_signal


@pytest.mark.parametrize(("message", "signal"), [
    ("Please send the DevOps outline.", "routine"),
    ("Our deadline is Friday.", "time_sensitive"),
    ("It isn't urgent. We're not worried about the agenda.", "routine"),
    ("We train urgent care staff in incident response.", "routine"),
    ("The ToC is urgent and we still haven't received it.", "waiting"),
    ("We’re concerned about the number of topics per day.", "concern"),
    ("Please reschedule due to a family emergency.", "personal_emergency"),
    ("My father passed away. Please move the session.", "loss"),
    ("I recently lost my mother. Please move the session.", "loss"),
    ("I lost my mother at the station.", "routine"),
    ("Thanks.\nOn Monday, Pat wrote:\nMy father passed away.", "routine"),
    ("Thanks.<blockquote>My father passed away.</blockquote>", "routine"),
    ("> Our deadline is Friday.", "routine"),
    ("Please include emergency response and packet loss.", "routine"),
])
def test_signal_from_latest_message(message, signal):
    assert client_communication_signal(message) == signal


def test_acknowledgment_preserves_greeting_and_verified_details():
    body = "Hi Jo,\n\nThe estimate for 15 participants is attached.\n\nThanks,\nAnnapurna"
    result = acknowledge_client_signal(body, "time_sensitive")
    assert result == body.replace("The estimate", "I understand this is time-sensitive.\n\nThe estimate")
    assert acknowledge_client_signal(result, "time_sensitive") == result
    assert acknowledge_client_signal(body, "routine") == body


def test_existing_condolence_is_preserved():
    body = "Hi Jo,\n\nPlease accept my condolences. We can review another date."
    assert acknowledge_client_signal(body, "loss") == body
