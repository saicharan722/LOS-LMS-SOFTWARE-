from django.test import override_settings
import json
import re
from django.core import mail
from django.core.cache import cache
from django.test import Client, TestCase, override_settings
from .models import Challenge


@override_settings(
    REQUIRE_EMAIL_MFA=True,
    EMAIL_HOST="test-mail.local",
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
)
@override_settings(LEGACY_API_ENABLED=True)
class StaffSessionTests(TestCase):
    def setUp(self):
        cache.clear()
        self.email = "mfa-test@example.test"
        self.password = "TestAccountPassword42"
        self.client.get("/api/portal")
        account = self.post(
            "register",
            email=self.email,
            name="MFA Test Customer",
            password=self.password,
        )
        self.assertEqual(account.status_code, 200, account.content)
        self.assertNotIn("data", account.json())
        self.assertTrue(account.json()["requiresSignIn"])
        self.recovery = account.json()["recovery"]

    def post(self, action, **fields):
        return self.client.post(
            "/api/portal",
            data=json.dumps({"action": action, **fields}),
            content_type="application/json",
        )

    def start(self):
        r = self.post("login", email=self.email, password=self.password)
        self.assertEqual(r.status_code, 200, r.content)
        data = r.json()
        self.assertNotIn("data", data)
        return data["challenge"], re.search(r"\b(\d{6})\b", mail.outbox[-1].body).group(
            1
        )

    def test_mandatory_mfa_requires_password_and_same_browser(self):
        self.assertEqual(self.post("request_otp", email=self.email).status_code, 403)
        challenge, code = self.start()
        other = Client()
        r = other.post(
            "/api/portal",
            data=json.dumps(dict(action="verify_otp", challenge=challenge, code=code)),
            content_type="application/json",
        )
        self.assertEqual(r.status_code, 403)
        success = self.post("verify_otp", challenge=challenge, code=code)
        self.assertEqual(success.status_code, 200, success.content)
        self.assertTrue(success.json()["data"]["me"]["verified"])
        self.assertFalse(success.json()["data"]["demo"])
        self.assertEqual(
            self.post("verify_otp", challenge=challenge, code=code).status_code, 400
        )

    def test_recovery_invalidates_outstanding_email_codes(self):
        challenge, code = self.start()
        r = self.post(
            "reset",
            email=self.email,
            recovery=self.recovery,
            password="NewAccountPassword42",
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertNotEqual(self.recovery, r.json()["recovery"])
        self.assertFalse(Challenge.objects.filter(pk=challenge).exists())
        self.assertEqual(
            self.post("verify_otp", challenge=challenge, code=code).status_code, 400
        )

    def test_invalid_code_attempts_persist(self):
        challenge, code = self.start()
        wrong = "000000" if code != "000000" else "999999"
        for _ in range(5):
            self.assertEqual(
                self.post("verify_otp", challenge=challenge, code=wrong).status_code,
                400,
            )
        self.assertEqual(Challenge.objects.get(pk=challenge).attempts, 5)
        self.assertEqual(
            self.post("verify_otp", challenge=challenge, code=code).status_code, 400
        )
