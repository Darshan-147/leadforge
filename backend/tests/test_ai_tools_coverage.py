"""Additional tests for AI assistant read/write tools and non-streaming run_chat_turn."""

import asyncio
import os
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import services.ai_confirmations as ai_confirmations
import services.ai_orchestrator as ai_orchestrator
import services.ai_tools as ai_tools
from core.security import AuthenticatedUser


class AIToolsCoverageTests(unittest.TestCase):
    def setUp(self):
        self.user = AuthenticatedUser(id="user-ai", email="ai@example.com", access_token="tok")

    def test_search_get_and_analyze_lead_tools(self):
        sample_lead = {
            "id": "lead-1",
            "company_name": "Acme Solar",
            "domain": "acmesolar.com",
            "website_url": "https://acmesolar.com/",
            "emails": ["hello@acmesolar.com"],
            "phones": [],
            "social_links": {"linkedin": "https://linkedin.com/company/acmesolar"},
            "addresses": [],
            "completeness_score": 65,
            "status": "new",
            "validation_status": "partially_verified",
            "validation_summary": "Website reachable.",
            "validation_details": {},
            "created_at": "2026-01-01T00:00:00Z",
        }

        with (
            patch("services.ai_tools.get_db", return_value=MagicMock()),
            patch("services.ai_tools.get_user_db", return_value=MagicMock()),
            patch("services.ai_tools.require_owned_lead"),
            patch("services.ai_tools.list_leads", return_value=[sample_lead]),
            patch("services.ai_tools.get_lead", return_value=sample_lead),
        ):
            search_res, pending1 = ai_tools.dispatch_tool_call(
                "search_leads",
                {"search": "Acme", "status": "new", "limit": 10},
                self.user,
            )
            get_res, pending2 = ai_tools.dispatch_tool_call(
                "get_lead",
                {"lead_id": "lead-1"},
                self.user,
            )
            analyze_res, pending3 = ai_tools.dispatch_tool_call(
                "analyze_lead_quality",
                {"lead_id": "lead-1"},
                self.user,
            )

        self.assertIsNone(pending1)
        self.assertIsNone(pending2)
        self.assertIsNone(pending3)
        self.assertEqual(search_res["count"], 1)
        self.assertEqual(search_res["leads"][0]["domain"], "acmesolar.com")
        self.assertEqual(get_res["lead"]["company_name"], "Acme Solar")
        self.assertEqual(analyze_res["completeness_score"], 65)
        self.assertIn("missing_fields", analyze_res)
        self.assertIn("phones", analyze_res["missing_fields"])

    def test_prepare_and_execute_delete_and_bulk_delete_leads(self):
        lead_row = {
            "id": "lead-del-1",
            "company_name": "Old Corp",
            "domain": "oldcorp.com",
            "status": "disqualified",
            "completeness_score": 20,
        }
        with (
            patch("services.ai_tools.get_db", return_value=MagicMock()),
            patch("services.ai_tools.get_user_db", return_value=MagicMock()),
            patch("services.ai_tools.require_owned_lead"),
            patch("services.ai_tools.get_lead", return_value=lead_row),
            patch("services.ai_tools.delete_lead") as mock_delete,
        ):
            res, pending = ai_tools.dispatch_tool_call(
                "prepare_delete_lead",
                {"lead_id": "lead-del-1"},
                self.user,
            )
            self.assertIsNotNone(pending)
            self.assertEqual(res["status"], "confirmation_required")

            exec_res = ai_tools.execute_confirmed_action(pending.action_id, self.user)
            self.assertEqual(exec_res["status"], "executed")
            mock_delete.assert_called_once()

        # Bulk delete
        matching = [
            {"id": "l1", "company_name": "A", "domain": "a.com", "status": "disqualified", "completeness_score": 10},
            {"id": "l2", "company_name": "B", "domain": "b.com", "status": "disqualified", "completeness_score": 15},
        ]
        with (
            patch("services.ai_tools.get_db", return_value=MagicMock()),
            patch("services.ai_tools.get_user_db", return_value=MagicMock()),
            patch("services.ai_tools.list_leads", return_value=matching),
            patch("services.ai_tools.require_owned_lead"),
            patch("services.ai_tools.delete_lead") as mock_bulk_del,
        ):
            res_bulk, pending_bulk = ai_tools.dispatch_tool_call(
                "prepare_bulk_delete_leads",
                {"status": "disqualified", "max_count": 10},
                self.user,
            )
            self.assertIsNotNone(pending_bulk)
            self.assertEqual(res_bulk["status"], "confirmation_required")

            exec_bulk = ai_tools.execute_confirmed_action(pending_bulk.action_id, self.user)
            self.assertEqual(exec_bulk["status"], "executed")
            self.assertEqual(mock_bulk_del.call_count, 2)


class AIOrchestratorNonStreamingTests(unittest.TestCase):
    def test_run_chat_turn_raises_503_when_api_key_missing(self):
        from fastapi import HTTPException

        user = AuthenticatedUser(id="user-ai", email="ai@example.com", access_token="tok")
        with patch.object(ai_orchestrator.settings, "gemini_api_key", ""):
            with self.assertRaises(HTTPException) as ctx:
                asyncio.run(ai_orchestrator.run_chat_turn(user=user, message="Hi", history=[]))
        self.assertEqual(ctx.exception.status_code, 503)
        self.assertIn("GEMINI_API_KEY", ctx.exception.detail)


if __name__ == "__main__":
    unittest.main()
