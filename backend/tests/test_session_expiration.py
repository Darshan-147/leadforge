"""Tests for the 24-hour session expiration enforcement in core.security."""

import os
import sys
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest import mock

from fastapi import HTTPException

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from core.security import SESSION_MAX_AGE, is_session_expired, require_user


class SessionExpirationHelperTests(unittest.TestCase):
    def test_accepts_sign_in_within_24_hours(self):
        now = datetime(2026, 12, 12, 12, 0, 0, tzinfo=timezone.utc)
        recent = now - timedelta(hours=23, minutes=59)
        self.assertFalse(is_session_expired(recent, now=now))
        self.assertFalse(
            is_session_expired(recent.isoformat().replace("+00:00", "Z"), now=now)
        )

    def test_rejects_sign_in_at_or_beyond_24_hours(self):
        now = datetime(2026, 12, 12, 12, 0, 0, tzinfo=timezone.utc)
        exact_limit = now - SESSION_MAX_AGE
        older = now - timedelta(hours=25)
        self.assertTrue(is_session_expired(exact_limit, now=now))
        self.assertTrue(is_session_expired(older, now=now))
        self.assertTrue(is_session_expired(older.isoformat(), now=now))

    def test_rejects_missing_or_unparseable_sign_in_timestamp(self):
        self.assertTrue(is_session_expired(None))
        self.assertTrue(is_session_expired("not-a-timestamp"))


class RequireUserExpirationTests(unittest.IsolatedAsyncioTestCase):
    @mock.patch("core.security.get_db")
    async def test_require_user_rejects_token_older_than_24_hours(self, mock_get_db):
        expired_sign_in = datetime.now(timezone.utc) - timedelta(hours=24, minutes=1)
        mock_get_db.return_value.auth.get_user.return_value = SimpleNamespace(
            user=SimpleNamespace(id="user-1", last_sign_in_at=expired_sign_in)
        )

        with self.assertRaises(HTTPException) as raised:
            await require_user(authorization="Bearer valid-but-old-token")

        self.assertEqual(raised.exception.status_code, 401)
        self.assertIn("24-hour session has expired", raised.exception.detail)

    @mock.patch("core.security.get_db")
    async def test_require_user_allows_recent_sign_in(self, mock_get_db):
        recent_sign_in = datetime.now(timezone.utc) - timedelta(hours=2)
        mock_get_db.return_value.auth.get_user.return_value = SimpleNamespace(
            user=SimpleNamespace(id="user-1", last_sign_in_at=recent_sign_in)
        )

        user = await require_user(authorization="Bearer fresh-token")

        self.assertEqual(user.id, "user-1")
        self.assertEqual(user.access_token, "fresh-token")


if __name__ == "__main__":
    unittest.main()
