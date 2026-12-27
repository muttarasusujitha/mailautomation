import json
from unittest.mock import MagicMock

import pytest

from app.celery_app import celery_app
from app.tasks import requirement_archive
from app.tasks.requirement_archive import archive_batch, archive_requirement
from app.tasks.requirement_archive import archive_email_markdown
from shared.markdown_archive import markdown_revision


def test_markdown_revisions_retry_without_losing_earlier_draft():
    db, s3 = MagicMock(), MagicMock()
    old = {"markdown": "Earlier reply", "context_markdown": "Earlier context"}
    new = {"markdown": "Current reply", "context_markdown": "Current context"}
    revision = markdown_revision(old)
    db.client_emails.find_one.return_value = {"markdown_outbox": {revision: old}, "generated_reply": new}
    db.email_markdown_archives.find_one.return_value = None
    s3.put_object.side_effect = [{}, OSError("upload interrupted")]
    with pytest.raises(OSError):
        archive_email_markdown(12, db, s3, "bucket", "markdown")
    db.client_emails.update_one.assert_not_called()
    db.email_markdown_archives.update_one.assert_not_called()
    s3.put_object.reset_mock(side_effect=True)
    assert archive_email_markdown(12, db, s3, "bucket", "markdown") == 2
    calls = [call.kwargs for call in s3.put_object.call_args_list]
    assert {c["Body"] for c in calls} == {v.encode() for pair in (old, new) for v in pair.values()}
    assert all(c["Key"].startswith("markdown/emails/12/") and c["Key"].endswith(".md") for c in calls)
    db.client_emails.update_one.assert_called_once_with(
        {"_id": 12},
        {
            "$unset": {
                "markdown_outbox." + revision: "",
                "generated_reply.markdown": "",
                "generated_reply.context_markdown": "",
            },
            "$set": {"generated_reply.markdown_s3": {
                "bucket": "bucket",
                "files": {
                    "markdown": f"markdown/emails/12/{markdown_revision(new)}/reply.md",
                    "context_markdown": f"markdown/emails/12/{markdown_revision(new)}/context.md",
                },
                "revision": markdown_revision(new),
            }},
        },
    )
    db.email_markdown_archives.find_one.return_value = {"_id": 1}
    assert archive_email_markdown(12, db, s3, "bucket", "markdown") == 0
    assert s3.put_object.call_count == 4


def test_archive_is_repeatable_and_revision_specific():
    db, s3 = MagicMock(), MagicMock()
    doc = {"_id": 42, "requirement_id": "REQ-1", "domain": "DevOps",
           "metadata": {"original_body": "A two-day workshop"}, "trainer_private_rate": 1234}
    db.requirements.find_one.return_value = doc
    db.requirement_archives.find_one.return_value = None
    assert archive_requirement(42, db, s3, "bucket", "client-requirements")
    uploaded = s3.put_object.call_args.kwargs
    pointer = db.requirement_archives.insert_one.call_args.args[0]
    assert uploaded["Key"] == "client-requirements/REQ-1/" + pointer["sha256"] + ".json"
    assert json.loads(uploaded["Body"]) == {
        "requirement_id": "REQ-1", "domain": "DevOps", "original_body": "A two-day workshop",
    }
    db.requirement_archives.find_one.return_value = pointer
    assert not archive_requirement(42, db, s3, "bucket", "client-requirements")
    assert s3.put_object.call_count == 1
    doc["duration_days"] = 3
    assert archive_requirement(42, db, s3, "bucket", "client-requirements")
    assert s3.put_object.call_args.kwargs["Key"] != pointer["key"]
    assert db.requirement_archives.update_one.call_args.args[0]["key"] == pointer["key"]


def test_failed_upload_leaves_index_untouched_and_sweep_progresses(monkeypatch):
    db, s3 = MagicMock(), MagicMock()
    candidates = [
        {"record_id": "1", "document": {"_id": 1}},
        {"record_id": "2", "document": {"_id": 2}},
    ]
    monkeypatch.setattr(requirement_archive, "_requirement_archive_batch", lambda after, limit: candidates if not after else [])
    db.scheduler_state.find_one.return_value = {"after": 0}
    db.requirement_archives.find_one.return_value = None
    s3.put_object.side_effect = [OSError("unavailable"), {}]
    with pytest.raises(RuntimeError, match="1 requirement archive"):
        archive_batch(db, s3, "bucket", "client-requirements", limit=2)
    assert db.requirement_archives.insert_one.call_count == 1
    assert db.requirement_archives.insert_one.call_args.args[0]["_id"] == 2
    assert db.scheduler_state.update_one.call_args.args[1]["$set"]["after"] == "2"
    db.scheduler_state.find_one.return_value = {"after": 2}
    db.requirements.find.return_value.sort.return_value.limit.return_value = []
    assert archive_batch(db, s3, "bucket", "client-requirements", limit=2)["scanned"] == 0
    assert db.scheduler_state.update_one.call_args.args[1]["$set"]["after"] is None
    assert celery_app.conf.beat_schedule["archive-client-requirements"]["task"].endswith("sync_requirements")
