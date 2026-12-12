"""Tests for API routers (scan, status, validate, chat) and repository edge cases."""

import asyncio
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import HTTPException
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from core.security import AuthenticatedUser, require_user
from main import app
from repositories.email_cache_repository import persist_hunter_cache, read_hunter_cache
from repositories.lead_repository import (
    delete_lead,
    get_lead,
    list_leads,
    update_lead_fields,
    update_lead_status,
    update_lead_validation,
)


class _ChainTable:
    def __init__(self, data=None, error=None):
        self._data = data
        self._error = error
        self.calls = []

    def select(self, *args, **kwargs):
        self.calls.append(("select", args, kwargs))
        return self

    def update(self, *args, **kwargs):
        self.calls.append(("update", args, kwargs))
        return self

    def delete(self, *args, **kwargs):
        self.calls.append(("delete", args, kwargs))
        return self

    def upsert(self, *args, **kwargs):
        self.calls.append(("upsert", args, kwargs))
        return self

    def eq(self, *args, **kwargs):
        self.calls.append(("eq", args, kwargs))
        return self

    def ilike(self, *args, **kwargs):
        self.calls.append(("ilike", args, kwargs))
        return self

    def or_(self, *args, **kwargs):
        self.calls.append(("or_", args, kwargs))
        return self

    def gte(self, *args, **kwargs):
        self.calls.append(("gte", args, kwargs))
        return self

    def order(self, *args, **kwargs):
        self.calls.append(("order", args, kwargs))
        return self

    def range(self, *args, **kwargs):
        self.calls.append(("range", args, kwargs))
        return self

    def limit(self, *args, **kwargs):
        self.calls.append(("limit", args, kwargs))
        return self

    def execute(self):
        if self._error is not None:
            raise self._error
        return SimpleNamespace(data=self._data)


class _FakeDB:
    def __init__(self, table):
        self._table = table

    def table(self, _name):
        return self._table


class RouterEndpointTests(unittest.TestCase):
    def setUp(self):
        self.user = AuthenticatedUser(id="user-router", email="u@example.com", access_token="tok")
        app.dependency_overrides[require_user] = lambda: self.user
        self.client = TestClient(app)

    def tearDown(self):
        app.dependency_overrides.clear()

    def test_scan_endpoint_delegates_to_scan_and_save_lead(self):
        with patch(
            "api.routers.scans.scan_and_save_lead",
            new=AsyncMock(return_value={"lead": {"id": "lead-1", "domain": "acme.com"}, "created": True}),
        ) as mock_scan:
            resp = self.client.post("/api/scan", json={"url": "https://acme.com"})

        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["lead"]["id"], "lead-1")
        self.assertEqual(mock_scan.call_args.args[1], "user-router")

    def test_update_status_endpoint_checks_ownership_and_updates(self):
        with (
            patch("api.routers.leads.get_db", return_value=MagicMock()),
            patch("api.routers.leads.get_user_db", return_value=MagicMock()),
            patch("api.routers.leads.require_owned_lead") as mock_own,
            patch(
                "api.routers.leads.update_lead_status",
                return_value={"id": "lead-1", "status": "qualified"},
            ) as mock_update,
        ):
            resp = self.client.patch("/api/leads/lead-1/status", json={"status": "qualified"})

        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["lead"]["status"], "qualified")
        mock_own.assert_called_once()
        mock_update.assert_called_once()

    def test_validate_lead_endpoint_runs_validation_and_persists(self):
        lead_row = {
            "id": "lead-1",
            "website_url": "https://acme.com/",
            "emails": ["info@acme.com"],
            "hunter_verification_results": [],
        }
        validation_data = {
            "validation_status": "verified",
            "validation_summary": "Website and email verified.",
            "validation_details": {
                "website": {"reachable": True},
                "emails": [{"email": "info@acme.com", "status": "valid"}],
                "remarks": [],
            },
        }
        with (
            patch("api.routers.validation.get_db", return_value=MagicMock()),
            patch("api.routers.validation.get_user_db", return_value=MagicMock()),
            patch("api.routers.validation.require_owned_lead") as mock_own,
            patch("api.routers.validation.get_lead", return_value=lead_row),
            patch(
                "api.routers.validation.build_lead_validation",
                new=AsyncMock(return_value=validation_data),
            ),
            patch(
                "api.routers.validation.update_lead_validation",
                return_value={**lead_row, **validation_data},
            ),
        ):
            resp = self.client.post("/api/leads/lead-1/validate")

        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body["validation"]["status"], "verified")
        self.assertEqual(body["lead"]["id"], "lead-1")
        mock_own.assert_called_once()

    def test_chat_confirm_and_cancel_endpoints(self):
        with patch(
            "api.routers.chat.run_chat_turn",
            new=AsyncMock(return_value={"reply": "Hello!", "tool_calls": []}),
        ) as mock_chat:
            chat_resp = self.client.post(
                "/api/chat",
                json={"message": "Hi", "history": [{"role": "user", "content": "prev"}]},
            )
        self.assertEqual(chat_resp.status_code, 200)
        self.assertEqual(chat_resp.json()["reply"], "Hello!")
        mock_chat.assert_awaited_once()

        with patch(
            "api.routers.chat.execute_confirmed_action",
            return_value={"status": "executed", "action_id": "act-1"},
        ) as mock_confirm:
            confirm_resp = self.client.post("/api/chat/confirm", json={"action_id": "act-1"})
        self.assertEqual(confirm_resp.status_code, 200)
        self.assertEqual(confirm_resp.json()["status"], "executed")
        mock_confirm.assert_called_once_with("act-1", self.user)

        with patch(
            "api.routers.chat.cancel_action",
            return_value={"status": "cancelled", "action_id": "act-1"},
        ) as mock_cancel:
            cancel_resp = self.client.post("/api/chat/cancel", json={"action_id": "act-1"})
        self.assertEqual(cancel_resp.status_code, 200)
        self.assertEqual(cancel_resp.json()["status"], "cancelled")
        mock_cancel.assert_called_once_with("act-1", self.user)


class EmailCacheRepositoryTests(unittest.TestCase):
    def test_read_hunter_cache_handles_hit_miss_expiry_and_errors(self):
        fresh_ts = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
        stale_ts = (datetime.now(timezone.utc) - timedelta(hours=48)).isoformat()

        hit = asyncio.run(
            read_hunter_cache(
                _FakeDB(_ChainTable(data=[{"email": "a@b.com", "status": "valid", "checked_at": fresh_ts}])),
                "a@b.com",
                24,
            )
        )
        self.assertIsNotNone(hit)
        self.assertEqual(hit["status"], "valid")

        expired = asyncio.run(
            read_hunter_cache(
                _FakeDB(_ChainTable(data=[{"email": "a@b.com", "status": "valid", "checked_at": stale_ts}])),
                "a@b.com",
                24,
            )
        )
        self.assertIsNone(expired)

        miss = asyncio.run(read_hunter_cache(_FakeDB(_ChainTable(data=[])), "a@b.com", 24))
        self.assertIsNone(miss)

        db_err = asyncio.run(read_hunter_cache(_FakeDB(_ChainTable(error=RuntimeError("db down"))), "a@b.com", 24))
        self.assertIsNone(db_err)

    def test_persist_hunter_cache_upserts_and_swallows_errors(self):
        table = _ChainTable(data=[{}])
        asyncio.run(persist_hunter_cache(_FakeDB(table), "a@b.com", "valid", 95, {"mx": True}))
        self.assertEqual(table.calls[0][0], "upsert")

        err_table = _ChainTable(error=RuntimeError("db down"))
        # Should not raise
        asyncio.run(persist_hunter_cache(_FakeDB(err_table), "a@b.com", "valid", 95, {}))


class LeadRepositoryEdgeTests(unittest.TestCase):
    def test_list_leads_uses_range_when_offset_positive(self):
        table = _ChainTable(data=[{"id": "1", "completeness_score": 80}])
        rows = list_leads(_FakeDB(table), "", "all", 0, 10, offset=20)
        self.assertEqual(len(rows), 1)
        self.assertIn(("range", (20, 29), {}), table.calls)

    def test_update_get_delete_raise_404_when_missing(self):
        empty_db = _FakeDB(_ChainTable(data=[]))
        with self.assertRaises(HTTPException) as ctx1:
            update_lead_status(empty_db, "missing", "new")
        self.assertEqual(ctx1.exception.status_code, 404)

        with self.assertRaises(HTTPException) as ctx2:
            update_lead_fields(empty_db, "missing", {"company_name": "X"})
        self.assertEqual(ctx2.exception.status_code, 404)

        with self.assertRaises(HTTPException) as ctx3:
            delete_lead(empty_db, "missing")
        self.assertEqual(ctx3.exception.status_code, 404)

        with self.assertRaises(HTTPException) as ctx4:
            get_lead(empty_db, "missing")
        self.assertEqual(ctx4.exception.status_code, 404)

        with self.assertRaises(HTTPException) as ctx5:
            update_lead_validation(empty_db, "missing", {"validation_status": "verified"})
        self.assertEqual(ctx5.exception.status_code, 500)

    def test_update_lead_fields_and_validation_return_aliases(self):
        db = _FakeDB(_ChainTable(data=[{"id": "l1", "completeness_score": 90}]))
        updated = update_lead_fields(db, "l1", {"company_name": "Acme"})
        self.assertEqual(updated["completeness_score"], 90)

        validated = update_lead_validation(db, "l1", {"validation_status": "verified"})
        self.assertEqual(validated["id"], "l1")


if __name__ == "__main__":
    unittest.main()
