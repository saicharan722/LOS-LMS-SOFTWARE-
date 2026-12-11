from unittest.mock import patch
import re
from django.core import mail
from django.test import TestCase, override_settings
from django.core.cache import cache
from rest_framework.test import APIClient


@override_settings(
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    EMAIL_HOST="mail.example.test",
)
class MobileProofTests(TestCase):
    def setUp(self):
        cache.clear()
        mail.outbox.clear()
        self.c = APIClient()
        self.c.get("/")
        started = self.c.post(
            "/api/customers/check-pan-duplicate/",
            {"pan_number": "ABCDX1234Z", "email": "phone@example.test"},
            format="json",
        )
        code = re.search(r"code is (\d{6})", mail.outbox[-1].body).group(1)
        verified = self.c.post(
            "/api/customers/verify-pan-duplicate/",
            {"challenge": started.json()["challenge"], "code": code},
            format="json",
        )
        r = self.c.post(
            "/api/v1/auth/register/",
            {
                "name": "Private Customer",
                "email": "phone@example.test",
                "password": "VerifiedCustomer42",
                "mobile": "9876543210",
                "pan": "ABCDX1234Z",
                "pan_verification_token": verified.json()["registration_token"],
                "date_of_birth": "1990-04-15",
                "address": "12 Example Road, Pune",
                "customer_type": "Individual",
            },
            format="json",
        )
        self.c.credentials(HTTP_AUTHORIZATION="Bearer " + r.json()["access"])
        self.c.patch("/api/v1/me/", {"mobile": "+919999000001"}, format="json")

    @patch("lending.rest.mobile.configured", return_value=True)
    @patch("lending.rest.mobile.verify_provider")
    def test_phone_verification_bound_to_registered_number(self, provider, _configured):
        provider.return_value = {"status": "pending", "to": "+919999000001"}
        self.assertEqual(
            self.c.post("/api/v1/me/mobile/start/", {}, format="json").status_code, 200
        )
        provider.return_value = {
            "status": "approved",
            "valid": True,
            "to": "+919999000001",
        }
        r = self.c.post("/api/v1/me/mobile/verify/", {"code": "123456"}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(r.json()["data"]["me"]["mobileVerified"])
        r = self.c.patch("/api/v1/me/", {"mobile": "+919999000002"}, format="json")
        self.assertFalse(r.json()["data"]["me"]["mobileVerified"])

    def test_no_provider_does_not_fabricate_verification(self):
        with patch("lending.rest.mobile.configured", return_value=False):
            r = self.c.post("/api/v1/me/mobile/start/", {}, format="json")
            self.assertEqual(r.status_code, 503)
