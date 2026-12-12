"""Tests for lead deletion and filter-respected CSV export."""

import os
import sys
import unittest
from unittest import mock

from fastapi.testclient import TestClient

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from api.routers.exports import export_leads_to_s3
from api.routers.leads import remove_lead
from core.security import AuthenticatedUser
from main import app
from repositories.lead_repository import exportable_leads


class LeadDeletionTests(unittest.TestCase):
    def test_delete_endpoint_allows_cors_preflight(self):
        client = TestClient(app)
        response = client.options(
            "/api/leads/lead-1",
            headers={
                "Origin": "http://localhost:3000",
                "Access-Control-Request-Method": "DELETE",
                "Access-Control-Request-Headers": "authorization",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn(
            "DELETE", response.headers.get("access-control-allow-methods", "")
        )

    def test_delete_endpoint_requires_authentication(self):
        client = TestClient(app)
        response = client.delete("/api/leads/lead-1")
        self.assertEqual(response.status_code, 401)

    @mock.patch("api.routers.leads.delete_lead")
    @mock.patch("api.routers.leads.require_owned_lead")
    @mock.patch("api.routers.leads.get_user_db")
    @mock.patch("api.routers.leads.get_db")
    def test_remove_lead_verifies_ownership_and_deletes_via_user_db(
        self,
        mock_get_db,
        mock_get_user_db,
        mock_require_owned_lead,
        mock_delete_lead,
    ):
        user = AuthenticatedUser(id="user-a", access_token="token-a")
        service_db = mock.Mock()
        user_db = mock.Mock()
        mock_get_db.return_value = service_db
        mock_get_user_db.return_value = user_db

        result = remove_lead("lead-1", user=user)

        self.assertEqual(result, {"deleted": True, "id": "lead-1"})
        mock_require_owned_lead.assert_called_once_with(service_db, "lead-1", "user-a")
        mock_get_user_db.assert_called_once_with(user)
        mock_delete_lead.assert_called_once_with(user_db, "lead-1")


class FilteredExportTests(unittest.TestCase):
    @mock.patch("api.routers.exports.export_leads_csv_to_s3")
    @mock.patch("api.routers.exports.get_user_db")
    def test_export_endpoint_forwards_active_filters(
        self,
        mock_get_user_db,
        mock_export_csv,
    ):
        user = AuthenticatedUser(id="user-a", access_token="token-a")
        user_db = mock.Mock()
        mock_get_user_db.return_value = user_db
        mock_export_csv.return_value = {
            "download_url": "https://s3.example/file.csv",
            "rows_exported": 1,
        }

        result = export_leads_to_s3(
            search="acme",
            status="qualified",
            min_score=40,
            user=user,
        )

        self.assertEqual(result["rows_exported"], 1)
        mock_export_csv.assert_called_once_with(
            user_db,
            "user-a",
            search="acme",
            status="qualified",
            min_score=40,
        )

    def test_exportable_leads_applies_status_min_score_and_search_filters(self):
        db = mock.Mock()
        table = db.table.return_value
        select = table.select.return_value
        gte = select.gte.return_value
        eq = gte.eq.return_value
        or_query = eq.or_.return_value
        order = or_query.order.return_value
        limit = order.limit.return_value
        limit.execute.return_value.data = [
            {"domain": "acme.example", "status": "qualified", "completeness_score": 75}
        ]

        rows = exportable_leads(
            db, search="acme", lead_status="qualified", min_score=40
        )

        self.assertEqual(len(rows), 1)
        select.gte.assert_called_once_with("completeness_score", 40)
        gte.eq.assert_called_once_with("status", "qualified")
        eq.or_.assert_called_once()


if __name__ == "__main__":
    unittest.main()
