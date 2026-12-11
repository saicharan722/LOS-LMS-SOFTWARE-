from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient


class CollectionPortalTests(TestCase):
    def setUp(self):
        cache.clear()
        self.api = APIClient()
        self.api.get("/")
        response = self.api.post("/api/v1/auth/demo/", {}, format="json")
        self.assertEqual(response.status_code, 200, response.content)
        self.use(response)

    def use(self, response):
        self.api.credentials(HTTP_AUTHORIZATION="Bearer " + response.json()["access"])

    def role(self, role):
        response = self.api.post(
            "/api/v1/workspace/role/",
            {"role": role},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.use(response)
        return response.json()["data"]

    def test_collection_manager_demo_portal_uses_real_account_records(self):
        data = self.role("Collection Manager")
        self.assertIn("collection.manage", data["capabilities"])
        self.assertNotIn("finance.post", data["capabilities"])
        dashboard = self.api.get("/api/v1/collection/dashboard/")
        self.assertEqual(dashboard.status_code, 200, dashboard.content)
        metrics = dashboard.json()["metrics"]
        self.assertIn("active_accounts", metrics)
        self.assertIn("outstanding_amount", metrics)
        customers = self.api.get("/api/v1/collection/customers/")
        self.assertEqual(customers.status_code, 200, customers.content)
        self.assertGreaterEqual(customers.json()["count"], 1)
        overdue = self.api.get("/api/v1/collection/overdue/")
        self.assertEqual(overdue.status_code, 200, overdue.content)

    def test_collection_manager_cannot_disburse_or_change_loan_terms(self):
        self.role("Collection Manager")
        denied = self.api.post(
            "/api/v1/applications/LN-2026-1048/disburse/",
            {"bankReference": "COLL-TEST-001", "settledOn": "2026-11-25", "fundsTransferred": True},
            format="json",
        )
        self.assertEqual(denied.status_code, 403)

    def test_public_registration_can_create_collection_roles(self):
        self.api.post("/api/v1/auth/logout/", {}, format="json")
        response = self.api.post(
            "/api/v1/auth/employee/register/",
            {
                "name": "Public Collection Manager",
                "email": "public.collection.manager@example.test",
                "password": "StrongPass123",
                "confirm_password": "StrongPass123",
                "role": "collection_manager",
                "employee_id": "COL-MGR",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.content)

    def test_collection_report_exports_real_overdue_rows(self):
        self.role("Collection Manager")
        response = self.api.get(
            "/api/v1/collection/reports/overdue/?format_file=xlsx"
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn(
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            response["Content-Type"],
        )
