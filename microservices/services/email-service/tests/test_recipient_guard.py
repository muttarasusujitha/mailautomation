import asyncio
import unittest
from unittest.mock import AsyncMock, patch

from app import recipient_guard


class RecipientGuardTests(unittest.TestCase):
    def check(self, email, kind):
        async def run():
            with patch.object(recipient_guard, "get_requirement", AsyncMock(return_value={"client_email": "client@example.com"})), \
                 patch.object(recipient_guard, "get_shortlist", AsyncMock(return_value={"top_trainers": [{"trainer_id": "T1", "email": "trainer@example.com"}]})):
                return await recipient_guard.recipient_error({}, email, "R1", "T1", kind)
        return asyncio.run(run())

    def test_trainer_followup_cannot_go_to_client(self):
        for kind in ("mail2_followup", "mail2followup", "trainer_auto_reply"):
            self.assertEqual(self.check("client@example.com", kind), "trainer_mail_recipient_is_client")

    def test_client_handoff_cannot_go_to_trainer(self):
        self.assertEqual(self.check("trainer@example.com", "client_slots"), "client_mail_recipient_is_trainer")

    def test_correct_recipients_are_allowed(self):
        self.assertEqual(self.check("Trainer <TRAINER@example.com>", "mail2_followup"), "")
        self.assertEqual(self.check("client@example.com", "client_slots"), "")

    def test_unknown_address_requires_review(self):
        self.assertEqual(self.check("unknown@example.com", "mail4"), "workflow_recipient_unverified")

    def test_legacy_requirement_without_client_email_allows_client_reply(self):
        async def run():
            with patch.object(recipient_guard, "get_requirement", AsyncMock(return_value={})), \
                 patch.object(recipient_guard, "get_shortlist", AsyncMock(return_value={"top_trainers": [{"trainer_id": "T1", "email": "trainer@example.com"}]})):
                return await recipient_guard.recipient_error({}, "client@example.com", "R1", "T1", "client_auto_reply")
        result = asyncio.run(run())
        self.assertEqual(result, "")
