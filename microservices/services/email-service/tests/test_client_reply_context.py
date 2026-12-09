from app.agents.client_reply_context import client_reply_brief, draft_storage_fields, reply_context_record, with_draft_markdown
from app.agents.email_classifier import client_keyword_matches
from shared.client_communication import acknowledge_client_signal


def test_keyword_matching_is_bounded_case_insensitive_and_word_aware():
    assert client_keyword_matches("Need Kubernetes training and AWS.", ["AWS", "Kubernetes", "Kube", "aws"]) == [
        "AWS", "Kubernetes",
    ]


def test_latest_requirement_values_win_and_context_note_is_created():
    brief = client_reply_brief(
        "We need AWS training for 12 learners.",
        {"technology_needed": "AWS", "participant_count": 12},
        {"duration_days": 2},
        {"duration_days": 5, "required_skills": ["AWS", "IAM"]},
    )
    assert brief["facts"]["duration"]["value"] == 2
    assert brief["matched_keywords"] == ["AWS"]
    assert "# Client reply context" in reply_context_record(brief)["context_markdown"]


def test_markdown_stays_out_of_mongo_after_final_empathic_body_is_built():
    brief = client_reply_brief("We're still waiting for the revised dates.", {}, {}, {})
    reply = {
        "subject": "Re: Training dates",
        "body": "Hi Pat,\n\nWe will verify the dates.",
        **reply_context_record(brief),
    }
    reply["body"] = acknowledge_client_signal(reply["body"], brief["communication_signal"])
    reply = with_draft_markdown(reply)
    reply["markdown_s3"] = {
        "bucket": "markdown-bucket",
        "files": {"markdown": "markdown/emails/1/reply.md", "context_markdown": "markdown/emails/1/context.md"},
        "revision": "revision-1",
    }
    fields = draft_storage_fields(reply)
    assert "I understand you're waiting for an update." in reply["body"]
    assert "## Re: Training dates" in reply["markdown"]
    stored_reply = fields["generated_reply"]
    assert "markdown" not in stored_reply
    assert "context_markdown" not in stored_reply
    assert stored_reply["markdown_s3"]["bucket"] == "markdown-bucket"
