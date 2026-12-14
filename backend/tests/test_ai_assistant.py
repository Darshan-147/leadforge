"""Unit, security, and API integration tests for the LeadForge AI assistant."""

import asyncio
import json
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest import mock

from fastapi import HTTPException
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from core.config import settings
from core.security import AuthenticatedUser, require_user
from main import app
from services.ai_confirmations import (
    _CONFIRMATIONS,
    clear_confirmations_for_testing,
    create_pending_confirmation,
)
from services.ai_knowledge import get_product_knowledge
from services.ai_orchestrator import (
    _build_thinking_config,
    run_chat_turn,
    stream_chat_turn,
)
from services.ai_tools import (
    cancel_action,
    dispatch_tool_call,
    execute_confirmed_action,
)


class _AsyncChunkIterator:
    def __init__(self, chunks):
        self._iter = iter(chunks)

    def __aiter__(self):
        return self

    async def __anext__(self):
        try:
            return next(self._iter)
        except StopIteration as exc:
            raise StopAsyncIteration from exc


class AIAssistantTests(unittest.TestCase):
    def setUp(self):
        clear_confirmations_for_testing()
        self.user_a = AuthenticatedUser(id="user-a", access_token="token-a")
        self.user_b = AuthenticatedUser(id="user-b", access_token="token-b")

    def tearDown(self):
        app.dependency_overrides.clear()
        clear_confirmations_for_testing()

    def test_chat_endpoints_require_authentication(self):
        client = TestClient(app)
        endpoints = [
            ("/api/chat", {"message": "Hello"}),
            ("/api/chat/stream", {"message": "Hello"}),
            ("/api/chat/confirm", {"action_id": "act-1"}),
            ("/api/chat/cancel", {"action_id": "act-1"}),
        ]
        for path, body in endpoints:
            with self.subTest(path=path):
                response = client.post(path, json=body)
                self.assertEqual(response.status_code, 401)

    def test_product_knowledge_reflects_actual_scoring_and_exports(self):
        scoring = get_product_knowledge("scoring")
        self.assertEqual(scoring["topic"], "scoring")
        self.assertIn("+25", scoring["summary"])
        self.assertIn("+20", scoring["summary"])

        exports = get_product_knowledge("csv")
        self.assertEqual(exports["topic"], "exports")
        self.assertIn("500", exports["summary"])
        self.assertIn("S3", exports["summary"])

        limitations = get_product_knowledge("limitations")
        self.assertIn("contact names", limitations["summary"])

    def test_dispatch_rejects_unknown_tool_and_invalid_args(self):
        res, conf = dispatch_tool_call("drop_table", {}, self.user_a)
        self.assertIsNone(conf)
        self.assertIn("not allowlisted", res["error"])

        res_bad, _ = dispatch_tool_call(
            "search_leads",
            {"status": "not_a_real_status"},
            self.user_a,
        )
        self.assertIn("Invalid tool arguments", res_bad["error"])

        res_email, _ = dispatch_tool_call(
            "prepare_create_lead",
            {
                "company_name": "Acme",
                "website_url": "https://acme.com",
                "emails": ["not-an-email"],
            },
            self.user_a,
        )
        self.assertIn("Invalid email format", res_email["error"])

    def test_prepare_create_lead_requires_url_or_domain_and_bulk_delete_requires_filters(
        self,
    ):
        res, conf = dispatch_tool_call(
            "prepare_create_lead",
            {"company_name": "Acme"},
            self.user_a,
        )
        self.assertIsNone(conf)
        self.assertTrue(res.get("needs_more_info"))

        bulk_res, bulk_conf = dispatch_tool_call(
            "prepare_bulk_delete_leads",
            {},
            self.user_a,
        )
        self.assertIsNone(bulk_conf)
        self.assertTrue(bulk_res.get("needs_more_info"))

    @mock.patch("services.ai_tools.get_db")
    @mock.patch("services.ai_tools.require_owned_lead")
    def test_cross_user_access_is_blocked_on_tools_and_confirmations(
        self,
        mock_require_owned,
        mock_get_db,
    ):
        mock_get_db.return_value = mock.Mock()
        mock_require_owned.side_effect = HTTPException(
            status_code=403,
            detail="You do not have permission to access this lead.",
        )

        res, conf = dispatch_tool_call(
            "prepare_delete_lead",
            {"lead_id": "lead-owned-by-b"},
            self.user_a,
        )
        self.assertIsNone(conf)
        self.assertIn("permission", res["error"].lower())

        pending = create_pending_confirmation(
            user_id="user-a",
            operation="delete_lead",
            payload={"lead_id": "lead-1"},
            preview={"action": "Delete Lead"},
            expected_state={"lead_id": "lead-1", "updated_at": "t1"},
        )
        with self.assertRaises(HTTPException) as ctx:
            execute_confirmed_action(pending.action_id, self.user_b)
        self.assertEqual(ctx.exception.status_code, 403)

        with self.assertRaises(HTTPException) as cancel_ctx:
            cancel_action(pending.action_id, self.user_b)
        self.assertEqual(cancel_ctx.exception.status_code, 403)

    @mock.patch(
        "services.ai_tools.scan_website_to_lead_payload",
        new_callable=mock.AsyncMock,
        side_effect=HTTPException(status_code=422, detail="Unreachable in unit test"),
    )
    @mock.patch("services.ai_tools.normalized_url", return_value="https://acme.com")
    @mock.patch("services.ai_tools.upsert_lead")
    @mock.patch("services.ai_tools.existing_lead_status", return_value=None)
    @mock.patch("services.ai_tools.get_user_db")
    @mock.patch("services.ai_tools.get_db")
    def test_create_lead_confirmation_is_single_use_and_executes_once(
        self,
        mock_get_db,
        mock_get_user_db,
        _mock_existing,
        mock_upsert,
        _mock_normalized_url,
        _mock_scan,
    ):
        mock_get_db.return_value = mock.Mock()
        mock_get_user_db.return_value = mock.Mock()
        mock_upsert.return_value = {
            "id": "lead-new",
            "company_name": "Acme Technologies",
            "domain": "acme.com",
            "website_url": "https://acme.com",
            "emails": ["john@acme.com"],
            "phones": [],
            "status": "new",
            "completeness_score": 60,
        }

        res, conf = dispatch_tool_call(
            "prepare_create_lead",
            {
                "company_name": "Acme Technologies",
                "website_url": "https://acme.com",
                "emails": ["john@acme.com"],
            },
            self.user_a,
        )
        self.assertIsNotNone(conf)
        self.assertEqual(res["status"], "confirmation_required")
        mock_upsert.assert_not_called()

        executed = execute_confirmed_action(conf.action_id, self.user_a)
        self.assertEqual(executed["status"], "executed")
        self.assertTrue(executed["mutated"])
        mock_upsert.assert_called_once()

        # Replay must be rejected
        with self.assertRaises(HTTPException) as replay_ctx:
            execute_confirmed_action(conf.action_id, self.user_a)
        self.assertEqual(replay_ctx.exception.status_code, 409)

    @mock.patch("services.ai_tools.update_lead_fields")
    @mock.patch("services.ai_tools.get_lead")
    @mock.patch("services.ai_tools.require_owned_lead")
    @mock.patch("services.ai_tools.get_user_db")
    @mock.patch("services.ai_tools.get_db")
    def test_update_lead_regenerates_preview_if_record_changed_before_confirm(
        self,
        mock_get_db,
        mock_get_user_db,
        _mock_owned,
        mock_get_lead,
        mock_update_fields,
    ):
        mock_get_db.return_value = mock.Mock()
        mock_get_user_db.return_value = mock.Mock()
        mock_get_lead.side_effect = [
            {
                "id": "lead-1",
                "company_name": "Old Co",
                "domain": "old.com",
                "website_url": "https://old.com",
                "emails": [],
                "phones": [],
                "status": "new",
                "updated_at": "2026-01-01T00:00:00Z",
            },
            {
                "id": "lead-1",
                "company_name": "Old Co",
                "domain": "old.com",
                "website_url": "https://old.com",
                "emails": [],
                "phones": [],
                "status": "reviewed",
                "updated_at": "2026-01-01T00:05:00Z",
            },
        ]

        _res, conf = dispatch_tool_call(
            "prepare_update_lead",
            {"lead_id": "lead-1", "company_name": "Acme Corporation"},
            self.user_a,
        )
        self.assertIsNotNone(conf)

        result = execute_confirmed_action(conf.action_id, self.user_a)
        self.assertEqual(result["status"], "preview_updated")
        self.assertIn("confirmation", result)
        mock_update_fields.assert_not_called()

    def test_expired_and_cancelled_confirmations_are_rejected(self):
        expired = create_pending_confirmation(
            user_id="user-a",
            operation="delete_lead",
            payload={"lead_id": "lead-1"},
            preview={"action": "Delete"},
            expected_state={"lead_id": "lead-1"},
        )
        _CONFIRMATIONS[expired.action_id].expires_at = datetime.now(
            timezone.utc
        ) - timedelta(seconds=5)

        with self.assertRaises(HTTPException) as exp_ctx:
            execute_confirmed_action(expired.action_id, self.user_a)
        self.assertEqual(exp_ctx.exception.status_code, 410)

        to_cancel = create_pending_confirmation(
            user_id="user-a",
            operation="delete_lead",
            payload={"lead_id": "lead-2"},
            preview={"action": "Delete"},
            expected_state={"lead_id": "lead-2"},
        )
        cancelled = cancel_action(to_cancel.action_id, self.user_a)
        self.assertEqual(cancelled["status"], "cancelled")

        with self.assertRaises(HTTPException) as cancel_confirm_ctx:
            execute_confirmed_action(to_cancel.action_id, self.user_a)
        self.assertEqual(cancel_confirm_ctx.exception.status_code, 409)

    @mock.patch("services.ai_tools.list_leads")
    @mock.patch("services.ai_tools.get_user_db")
    def test_gemini_orchestrator_handles_tool_call_and_streaming(
        self,
        mock_get_user_db,
        mock_list_leads,
    ):
        mock_get_user_db.return_value = mock.Mock()
        mock_list_leads.return_value = [
            {
                "id": "lead-1",
                "company_name": "Ahmedabad SoftTech",
                "domain": "softtech.in",
                "website_url": "https://softtech.in",
                "emails": ["hello@softtech.in"],
                "phones": [],
                "completeness_score": 60,
                "status": "new",
                "validation_status": "not_verified",
            }
        ]

        fc_part = SimpleNamespace(
            text=None,
            function_call=SimpleNamespace(
                name="search_leads",
                args={"search": "Ahmedabad"},
            ),
        )
        text_part = SimpleNamespace(
            text="I found 1 matching lead: Ahmedabad SoftTech (softtech.in).",
            function_call=None,
        )

        call_count = {"n": 0}

        async def fake_generate_stream(**_kwargs):
            call_count["n"] += 1
            if call_count["n"] == 1:
                return _AsyncChunkIterator(
                    [
                        SimpleNamespace(
                            candidates=[
                                SimpleNamespace(
                                    content=SimpleNamespace(parts=[fc_part])
                                )
                            ]
                        )
                    ]
                )
            return _AsyncChunkIterator(
                [
                    SimpleNamespace(
                        candidates=[
                            SimpleNamespace(content=SimpleNamespace(parts=[text_part]))
                        ]
                    )
                ]
            )

        fake_client = SimpleNamespace(
            aio=SimpleNamespace(
                models=SimpleNamespace(generate_content_stream=fake_generate_stream)
            )
        )

        with mock.patch.object(
            settings, "gemini_api_key", "test-key"
        ), mock.patch.object(settings, "gemini_model", "gemini-3.8-flash"):
            result = asyncio.run(
                run_chat_turn(
                    user=self.user_a,
                    message="Find leads in Ahmedabad",
                    history=[],
                    client_factory=lambda: fake_client,
                )
            )

        self.assertIn("Ahmedabad SoftTech", result["reply"])
        self.assertEqual(result["tools_used"], ["search_leads"])

    def test_gemini_orchestrator_handles_timeout_gracefully(self):
        async def slow_stream(**_kwargs):
            raise asyncio.TimeoutError()

        fake_client = SimpleNamespace(
            aio=SimpleNamespace(
                models=SimpleNamespace(generate_content_stream=slow_stream)
            )
        )

        async def collect():
            events = []
            async for ev in stream_chat_turn(
                user=self.user_a,
                message="Hello",
                history=[],
                client_factory=lambda: fake_client,
            ):
                events.append(ev)
            return events

        with mock.patch.object(
            settings, "gemini_api_key", "test-key"
        ), mock.patch.object(settings, "gemini_model", "gemini-3.8-flash"):
            events = asyncio.run(collect())

        self.assertEqual(events[-1]["type"], "error")
        self.assertEqual(events[-1]["code"], "timeout")

    def test_authenticated_chat_stream_endpoint(self):
        app.dependency_overrides[require_user] = lambda: self.user_a
        client = TestClient(app)

        async def fake_stream_turn(**_kwargs):
            yield {"type": "delta", "text": "Hello from LeadForge AI!"}
            yield {"type": "done", "confirmations": [], "tools_used": []}

        with mock.patch(
            "api.routers.chat.stream_chat_turn", side_effect=fake_stream_turn
        ):
            response = client.post(
                "/api/chat/stream",
                json={"message": "Hi", "history": []},
            )

        self.assertEqual(response.status_code, 200)
        self.assertIn("text/event-stream", response.headers["content-type"])
        lines = [
            line for line in response.text.splitlines() if line.startswith("data: ")
        ]
        events = [json.loads(line[6:]) for line in lines]
        self.assertEqual(events[0]["text"], "Hello from LeadForge AI!")
        self.assertEqual(events[1]["type"], "done")

    def test_thinking_config_reads_gemini_thinking_level(self):
        with mock.patch.object(settings, "gemini_thinking_level", ""):
            self.assertIsNone(_build_thinking_config())

        with mock.patch.object(settings, "gemini_thinking_level", "low"):
            cfg = _build_thinking_config()
            self.assertIsNotNone(cfg)
            self.assertEqual(cfg.thinking_level.value, "LOW")

        with mock.patch.object(settings, "gemini_thinking_level", "HIGH"):
            cfg = _build_thinking_config()
            self.assertIsNotNone(cfg)
            self.assertEqual(cfg.thinking_level.value, "HIGH")

        with mock.patch.object(settings, "gemini_thinking_level", "invalid-level"):
            self.assertIsNone(_build_thinking_config())

    @mock.patch("services.ai_tools.normalized_url", return_value="https://wpcapital.com/")
    @mock.patch("services.ai_tools.existing_lead_status", return_value=None)
    @mock.patch("services.ai_tools.get_user_db")
    @mock.patch("services.ai_tools.get_db")
    @mock.patch("services.ai_tools.scan_website_to_lead_payload", new_callable=mock.AsyncMock)
    def test_prepare_create_lead_scans_website_and_matches_manual_score(
        self,
        mock_scan,
        mock_get_db,
        mock_get_user_db,
        _mock_existing,
        _mock_norm,
    ):
        mock_get_db.return_value = mock.Mock()
        mock_get_user_db.return_value = mock.Mock()
        mock_scan.return_value = {
            "lead": {
                "user_id": "user-a",
                "domain": "wpcapital.com",
                "website_url": "https://wpcapital.com/",
                "company_name": "WestPark Capital",
                "description": "Full service investment banking firm.",
                "emails": [],
                "phones": ["310-843-9300"],
                "social_links": {"linkedin": ["https://linkedin.com/company/westpark"]},
                "source_url": "https://wpcapital.com/",
                "completeness_score": 75,
                "completeness_reasons": ["Public website found (+15)"],
                "validation_status": "partially_verified",
                "validation_summary": "Website: Reachable.",
            },
            "pages_checked": 3,
            "company_name_source": "organization_schema",
            "hunter_verification": [],
        }

        res, conf = dispatch_tool_call(
            "prepare_create_lead",
            {"website_url": "https://wpcapital.com/"},
            self.user_a,
        )
        self.assertIsNotNone(conf)
        self.assertEqual(res["status"], "confirmation_required")
        preview_lead = conf.preview["lead"]
        self.assertEqual(preview_lead["company_name"], "WestPark Capital")
        self.assertEqual(preview_lead["completeness_score"], 75)
        self.assertEqual(preview_lead["phones"], ["310-843-9300"])
        self.assertEqual(preview_lead["validation_status"], "partially_verified")

    @mock.patch("services.ai_tools.normalized_url", return_value="https://blocked.example/")
    @mock.patch(
        "services.ai_tools.scan_website_to_lead_payload",
        new_callable=mock.AsyncMock,
        side_effect=HTTPException(
            status_code=422,
            detail="No accessible HTML pages found.",
        ),
    )
    def test_prepare_create_lead_returns_error_when_url_only_scan_fails(
        self,
        _mock_scan,
        _mock_norm,
    ):
        res, conf = dispatch_tool_call(
            "prepare_create_lead",
            {"website_url": "https://blocked.example/"},
            self.user_a,
        )
        self.assertIsNone(conf)
        self.assertTrue(res.get("needs_more_info"))
        self.assertIn("No accessible HTML pages found", res["error"])

    @mock.patch("services.ai_tools.discover_candidates", new_callable=mock.AsyncMock)
    def test_discover_companies_tool_uses_manual_discovery_pipeline(
        self,
        mock_discover,
    ):
        mock_discover.return_value = {
            "count": 1,
            "query": "jewellery shops companies official website Surat",
            "candidates": [
                {
                    "title": "Surat Jewels",
                    "url": "https://suratjewels.in",
                    "domain": "suratjewels.in",
                    "snippet": "Fine jewellery in Surat",
                }
            ],
        }

        res, conf = dispatch_tool_call(
            "discover_companies",
            {
                "industry": "jewellery shops",
                "location": "Surat",
                "country": "IN",
                "limit": 10,
            },
            self.user_a,
        )
        self.assertIsNone(conf)
        self.assertEqual(res["count"], 1)
        self.assertEqual(res["candidates"][0]["domain"], "suratjewels.in")
        self.assertEqual(res["search_params"]["industry"], "jewellery shops")
        self.assertEqual(res["search_params"]["location"], "Surat")

    @mock.patch("services.ai_tools.discover_candidates", new_callable=mock.AsyncMock)
    def test_stream_chat_turn_emits_discovery_results_event(self, mock_discover):
        mock_discover.return_value = {
            "count": 1,
            "query": "jewellery shops companies official website Surat",
            "candidates": [
                {
                    "title": "Surat Jewels",
                    "url": "https://suratjewels.in",
                    "domain": "suratjewels.in",
                    "snippet": "Fine jewellery in Surat",
                }
            ],
        }

        async def fake_stream_1(**_kwargs):
            yield SimpleNamespace(
                candidates=[
                    SimpleNamespace(
                        content=SimpleNamespace(
                            parts=[
                                SimpleNamespace(
                                    text=None,
                                    function_call=SimpleNamespace(
                                        name="discover_companies",
                                        args={
                                            "industry": "jewellery shops",
                                            "location": "Surat",
                                            "country": "IN",
                                            "limit": 10,
                                        },
                                    ),
                                )
                            ]
                        )
                    )
                ]
            )

        async def fake_stream_2(**_kwargs):
            yield SimpleNamespace(
                candidates=[
                    SimpleNamespace(
                        content=SimpleNamespace(
                            parts=[
                                SimpleNamespace(
                                    text="I found 1 jewellery shop in Surat.",
                                    function_call=None,
                                )
                            ]
                        )
                    )
                ]
            )

        fake_client = SimpleNamespace(
            aio=SimpleNamespace(
                models=SimpleNamespace(
                    generate_content_stream=mock.AsyncMock(
                        side_effect=[fake_stream_1(), fake_stream_2()]
                    )
                )
            )
        )

        async def collect():
            events = []
            async for ev in stream_chat_turn(
                user=self.user_a,
                message="Find me jewellery shops in Surat",
                history=[],
                client_factory=lambda: fake_client,
            ):
                events.append(ev)
            return events

        with mock.patch.object(settings, "gemini_api_key", "test-key"), mock.patch.object(
            settings, "gemini_model", "gemini-3.5-flash-lite"
        ):
            events = asyncio.run(collect())

        discovery_events = [e for e in events if e.get("type") == "discovery_results"]
        self.assertEqual(len(discovery_events), 1)
        self.assertEqual(discovery_events[0]["count"], 1)
        self.assertEqual(discovery_events[0]["search_params"]["location"], "Surat")
        self.assertEqual(discovery_events[0]["candidates"][0]["domain"], "suratjewels.in")


if __name__ == "__main__":
    unittest.main()
