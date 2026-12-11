import json

from django.test import TestCase, Client
from django.utils import timezone
from django.utils.timezone import timedelta

from .models import Workspace, EmployeeInvitation
from .domain import LIVE_ID


class PortalAuthTests(TestCase):
    def setUp(self):
        self.client = Client(HTTP_HOST="127.0.0.1")
        self.client.get("/")
        csrf = self.client.cookies["csrftoken"].value
        self.headers = {"HTTP_X_CSRFTOKEN": csrf}

    def post_auth(self, operation, payload):
        return self.client.post(
            f"/api/v1/auth/{operation}/",
            json.dumps(payload),
            content_type="application/json",
            **self.headers,
        )

    def test_customer_register_and_wrong_portal_rejection(self):
        registered = self.post_auth("register", {
            "email": "portal.customer@example.test",
            "password": "StrongPass123",
            "confirm_password": "StrongPass123",
            "confirm_password": "StrongPass123",
            "name": "Portal Customer",
            "role": "customer",
            "mobile": "9876543210",
        })
        self.assertEqual(registered.status_code, 201)

        wrong = self.post_auth("login", {
            "email": "portal.customer@example.test",
            "password": "StrongPass123",
            "role": "loan_officer",
            "institution_code": "POTLA-DEMO-001",
        })
        self.assertEqual(wrong.status_code, 403)

        login = self.post_auth("login", {
            "email": "portal.customer@example.test",
            "password": "StrongPass123",
            "role": "customer",
        })
        self.assertEqual(login.status_code, 200)
        self.assertEqual(login.json()["data"]["role"], "Customer")

    def test_finance_audit_sign_in_uses_neutral_failure_message(self):
        response = self.post_auth("login", {
            "email": "missing.finance@example.test",
            "password": "StrongPass123",
            "role": "finance_audit",
        })

        self.assertEqual(response.status_code, 401)
        self.assertEqual(
            response.json()["error"],
            "Finance & Audit access requires authorized account approval. "
            "If your registration is pending, wait for approval; otherwise "
            "check your credentials or contact your administrator.",
        )

    def test_employee_portal_registration_without_invitation(self):
        registered = self.client.post(
            "/api/v1/auth/employee/register/",
            json.dumps({
                "email": "officer.portal@example.test",
                "password": "StrongPass123",
                "confirm_password": "StrongPass123",
                "name": "Portal Officer",
                "role": "loan_officer",
                "employee_id": "EMP-200",
            }),
            content_type="application/json",
            **self.headers,
        )
        self.assertEqual(registered.status_code, 201)

    def test_administrator_registration_uses_employee_credentials_not_customer_pan(self):
        registered = self.client.post(
            "/api/v1/auth/employee/register/",
            json.dumps({
                "email": "portal.admin@example.test",
                "password": "StrongPass123",
                "confirm_password": "StrongPass123",
                "name": "Portal Administrator",
                "role": "administrator",
                "employee_id": "ADMIN-200",
            }),
            content_type="application/json",
            **self.headers,
        )

        self.assertEqual(registered.status_code, 201, registered.content)
        self.assertEqual(registered.json()["data"]["role"], "Administrator")

    def test_privileged_admin_roles_cannot_be_self_registered(self):
        for role in ("super_administrator", "system_administrator"):
            with self.subTest(role=role):
                registered = self.post_auth("register", {
                    "email": f"{role}@example.test",
                    "password": "StrongPass123",
                    "confirm_password": "StrongPass123",
                    "name": "Portal Administrator",
                    "role": role,
                    "mobile": "9876543210",
                })
                self.assertEqual(registered.status_code, 403)

    def test_sales_officer_registration_and_authority_ceiling(self):
        registered = self.client.post(
            "/api/v1/auth/employee/register/",
            json.dumps({
                "email": "sales.portal@example.test",
                "password": "StrongPass123",
                "confirm_password": "StrongPass123",
                "name": "Portal Sales Officer",
                "role": "sales_officer",
                "employee_id": "SALES-200",
            }),
            content_type="application/json",
            **self.headers,
        )
        self.assertEqual(registered.status_code, 201, registered.content)
        self.assertEqual(registered.json()["data"]["role"], "Sales Officer")
        caps = set(registered.json()["data"]["capabilities"])
        self.assertIn("sales.manage", caps)
        self.assertNotIn("applications.decide", caps)
        self.assertNotIn("applications.sanction", caps)
        self.assertNotIn("documents.verify", caps)
        self.assertNotIn("finance.post", caps)

        wrong_portal = self.post_auth("login", {
            "email": "sales.portal@example.test",
            "password": "StrongPass123",
            "role": "loan_officer",
        })
        self.assertEqual(wrong_portal.status_code, 403)

    def test_portal_urls_render_application_shell(self):
        for path in (
            "/customer/login/",
            "/customer/register/",
            "/loan-officer/login/",
            "/credit-manager/login/",
            "/finance-manager/login/",
            "/finance-manager/register/",
            "/finance-audit/login/",
            "/finance-audit/register/",
            "/administrator/login/",
            "/customer-support/login/",
            "/sales-officer/login/",
        ):
            self.assertEqual(self.client.get(path).status_code, 200)
