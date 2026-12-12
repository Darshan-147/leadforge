"""Tests for discovery_service, export_service, and user_rate_limit."""

import asyncio
import os
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import HTTPException
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import core.rate_limiter as rate_limiter
import services.discovery_service as discovery_service
import services.export_service as export_service
from core.security import AuthenticatedUser, require_user
from main import app
from models.requests import DiscoverRequest


class DiscoveryServiceTests(unittest.TestCase):
    def setUp(self):
        discovery_service._DISCOVER_CACHE.clear()
        discovery_service._SEARCH_BACKOFF_UNTIL = 0.0

    def test_discover_candidates_filters_social_dedups_domains_and_respects_limit(self):
        raw_results = [
            {"href": "https://www.linkedin.com/company/acme", "title": "Acme LinkedIn", "body": "Profile"},
            {"href": "https://sub.indeed.com/cmp/acme", "title": "Indeed", "body": "Jobs"},
            {"href": "ftp://files.example.com/list", "title": "FTP", "body": "Ignored"},
            {"href": "https://www.acme.com/about?ref=1#top", "title": "Acme Corp", "body": "Leading widgets"},
            {"href": "https://acme.com/contact", "title": "Acme Contact", "body": "Duplicate domain"},
            {"href": "https://beta.io", "title": "", "body": "Beta"},
            {"href": "https://gamma.org/home", "title": "Gamma", "body": "Should be cut by limit"},
        ]

        with patch.object(discovery_service, "search_web", return_value=raw_results) as mock_search:
            result = asyncio.run(
                discovery_service.discover_candidates(
                    DiscoverRequest(
                        industry="Solar",
                        location="Pune",
                        keywords="EPC",
                        country="IN",
                        limit=2,
                    )
                )
            )

        mock_search.assert_called_once_with("Solar companies official website Pune EPC", 2, "IN")
        self.assertEqual(result["count"], 2)
        self.assertEqual(
            [c["domain"] for c in result["candidates"]],
            ["acme.com", "beta.io"],
        )
        self.assertEqual(result["candidates"][0]["url"], "https://www.acme.com/about")
        self.assertEqual(result["candidates"][1]["url"], "https://beta.io/")
        self.assertEqual(result["candidates"][1]["title"], "beta.io")

    def test_search_web_caches_results_and_respects_provider_backoff(self):
        mock_ddgs = MagicMock()
        mock_ddgs.__enter__.return_value = mock_ddgs
        mock_ddgs.text.return_value = [{"href": "https://example.com", "title": "Example", "body": "Body"}]

        with patch.object(discovery_service, "DDGS", return_value=mock_ddgs):
            first = discovery_service.search_web("solar", 5, "IN")
            second = discovery_service.search_web("  SOLAR ", 5, "IN")

        self.assertEqual(first, second)
        self.assertEqual(mock_ddgs.text.call_count, 1)

        # Provider failure sets backoff and subsequent calls raise 503 with Retry-After
        discovery_service._DISCOVER_CACHE.clear()
        mock_ddgs.text.side_effect = RuntimeError("429 ratelimit")
        with patch.object(discovery_service, "DDGS", return_value=mock_ddgs):
            with self.assertRaises(RuntimeError):
                discovery_service.search_web("hvac", 5, "US")

        with self.assertRaises(HTTPException) as ctx:
            discovery_service.search_web("hvac", 5, "US")
        self.assertEqual(ctx.exception.status_code, 503)
        self.assertIn("Retry-After", ctx.exception.headers)

    def test_discover_candidates_translates_unexpected_error_to_503(self):
        with patch.object(discovery_service, "search_web", side_effect=RuntimeError("boom")):
            with self.assertRaises(HTTPException) as ctx:
                asyncio.run(
                    discovery_service.discover_candidates(
                        DiscoverRequest(industry="HVAC", country="US", limit=5)
                    )
                )
        self.assertEqual(ctx.exception.status_code, 503)
        self.assertEqual(ctx.exception.headers["Retry-After"], "30")

    def test_discover_endpoint_returns_candidates_for_authenticated_user(self):
        user = AuthenticatedUser(id="user-disc", email="u@example.com", access_token="tok")
        app.dependency_overrides[require_user] = lambda: user
        try:
            with patch(
                "api.routers.discovery.discover_candidates",
                new=AsyncMock(return_value={"query": "HVAC", "count": 1, "candidates": [{"domain": "cool.com"}]}),
            ):
                client = TestClient(app)
                resp = client.post("/api/discover", json={"industry": "HVAC", "country": "US", "limit": 5})
        finally:
            app.dependency_overrides.clear()

        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["count"], 1)


class ExportServiceTests(unittest.TestCase):
    def test_export_raises_503_when_bucket_not_configured(self):
        with patch.object(export_service.settings, "aws_s3_bucket", ""):
            with self.assertRaises(HTTPException) as ctx:
                export_service.export_leads_csv_to_s3(MagicMock(), "user-1")
        self.assertEqual(ctx.exception.status_code, 503)

    def test_export_uploads_csv_with_bom_and_returns_presigned_url(self):
        fake_s3 = MagicMock()
        fake_s3.generate_presigned_url.return_value = "https://s3.example.com/signed.csv"
        leads = [
            {
                "company_name": "Acme Corp",
                "domain": "acme.com",
                "website_url": "https://acme.com/",
                "emails": ["a@acme.com", "b@acme.com"],
                "phones": ["+15551234"],
                "completeness_score": 85,
                "status": "qualified",
                "created_at": "2026-01-01T00:00:00Z",
            }
        ]

        with (
            patch.object(export_service.settings, "aws_s3_bucket", "leadforge-exports"),
            patch.object(export_service.settings, "aws_region", "ap-south-1"),
            patch.object(export_service.settings, "aws_access_key_id", "AKIA"),
            patch.object(export_service.settings, "aws_secret_access_key", "SECRET"),
            patch.object(export_service.boto3, "client", return_value=fake_s3) as mock_boto,
            patch.object(export_service, "exportable_leads", return_value=leads),
        ):
            result = export_service.export_leads_csv_to_s3(
                MagicMock(),
                "user-1",
                search="acme",
                status="qualified",
                min_score=70,
            )

        mock_boto.assert_called_once_with(
            "s3",
            region_name="ap-south-1",
            aws_access_key_id="AKIA",
            aws_secret_access_key="SECRET",
        )
        put_kwargs = fake_s3.put_object.call_args.kwargs
        self.assertEqual(put_kwargs["Bucket"], "leadforge-exports")
        self.assertTrue(put_kwargs["Key"].startswith("exports/user-1/"))
        self.assertEqual(put_kwargs["ServerSideEncryption"], "AES256")
        csv_text = put_kwargs["Body"].decode("utf-8-sig")
        self.assertIn("company_name,domain,website_url,emails,phones,completeness_score,status,created_at", csv_text)
        self.assertIn("a@acme.com; b@acme.com", csv_text)
        self.assertEqual(result["download_url"], "https://s3.example.com/signed.csv")
        self.assertEqual(result["expires_in_seconds"], 300)
        self.assertEqual(result["rows_exported"], 1)

    def test_export_s3_error_returns_502(self):
        fake_s3 = MagicMock()
        fake_s3.put_object.side_effect = RuntimeError("secret-key-leak")

        with (
            patch.object(export_service.settings, "aws_s3_bucket", "leadforge-exports"),
            patch.object(export_service.boto3, "client", return_value=fake_s3),
            patch.object(export_service, "exportable_leads", return_value=[]),
        ):
            with self.assertRaises(HTTPException) as ctx:
                export_service.export_leads_csv_to_s3(MagicMock(), "user-1")

        self.assertEqual(ctx.exception.status_code, 502)
        self.assertNotIn("secret-key-leak", ctx.exception.detail)


class RateLimiterTests(unittest.TestCase):
    def setUp(self):
        rate_limiter._RATE_LIMIT_BUCKETS.clear()
        rate_limiter._RATE_LIMIT_REQUEST_COUNT = 0

    def test_rate_limiter_enforces_limit_and_resets_after_window(self):
        limiter = rate_limiter.user_rate_limit("test_scope", limit=2, window_seconds=60)
        user = SimpleNamespace(id="user-rl")

        with patch.object(rate_limiter, "monotonic", side_effect=[100.0, 110.0, 120.0, 165.0]):
            asyncio.run(limiter(user=user))
            asyncio.run(limiter(user=user))
            with self.assertRaises(HTTPException) as ctx:
                asyncio.run(limiter(user=user))
            self.assertEqual(ctx.exception.status_code, 429)
            self.assertIn("Retry-After", ctx.exception.headers)

            # At t=165.0, t=100.0 has expired (>= 60s), so 1 slot is free
            asyncio.run(limiter(user=user))

    def test_rate_limiter_cleans_up_stale_buckets_every_100_requests(self):
        rate_limiter._RATE_LIMIT_BUCKETS[("old", "stale-user")] = (
            10,
            rate_limiter.deque([1.0]),
        )
        rate_limiter._RATE_LIMIT_REQUEST_COUNT = 99
        limiter = rate_limiter.user_rate_limit("fresh", limit=5, window_seconds=60)
        user = SimpleNamespace(id="active-user")

        with patch.object(rate_limiter, "monotonic", return_value=1000.0):
            asyncio.run(limiter(user=user))

        self.assertNotIn(("old", "stale-user"), rate_limiter._RATE_LIMIT_BUCKETS)
        self.assertIn(("fresh", "active-user"), rate_limiter._RATE_LIMIT_BUCKETS)


if __name__ == "__main__":
    unittest.main()
