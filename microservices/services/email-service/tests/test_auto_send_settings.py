import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from app.routes import inbox


@pytest.mark.parametrize(
    ("saved_enabled", "environment_enabled", "expected_enabled"),
    [(True, False, True), (False, True, False)],
)
def test_saved_inbox_auto_send_choice_is_authoritative(
    monkeypatch, saved_enabled, environment_enabled, expected_enabled
):
    monkeypatch.setattr(inbox.settings, "GMAIL_USER", "")
    monkeypatch.setattr(inbox.settings, "FROM_EMAIL", "")
    monkeypatch.setattr(
        inbox,
        "_load_admin_settings",
        AsyncMock(return_value={
            "clientInboxCfg": {"autoSendEnabled": saved_enabled, "autoSendThreshold": 72},
            "emailCfg": {"fromEmail": "team@example.com"},
        }),
    )
    monkeypatch.setattr(
        inbox,
        "get_settings",
        lambda: SimpleNamespace(
            AUTO_SEND_ENABLED=environment_enabled,
            AUTO_SEND_CONFIDENCE_THRESHOLD=0.85,
            GMAIL_USER="",
            FROM_EMAIL="",
        ),
    )

    result = asyncio.run(inbox._auto_send_settings(object()))

    assert result["enabled"] is expected_enabled
    assert result["threshold"] == 0.72
    assert result["mailbox_addresses"] == ["team@example.com"]


def test_auto_send_defaults_to_environment_when_no_saved_choice(monkeypatch):
    monkeypatch.setattr(inbox.settings, "GMAIL_USER", "")
    monkeypatch.setattr(inbox.settings, "FROM_EMAIL", "")
    monkeypatch.setattr(inbox, "_load_admin_settings", AsyncMock(return_value={}))
    monkeypatch.setattr(
        inbox,
        "get_settings",
        lambda: SimpleNamespace(
            AUTO_SEND_ENABLED=False,
            AUTO_SEND_CONFIDENCE_THRESHOLD=0.8,
            GMAIL_USER="",
            FROM_EMAIL="",
        ),
    )

    result = asyncio.run(inbox._auto_send_settings(object()))

    assert result["enabled"] is False
    assert result["threshold"] == 0.8
