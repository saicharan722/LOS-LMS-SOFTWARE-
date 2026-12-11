import re
from datetime import timedelta
from urllib.parse import parse_qs, urlparse
from unittest.mock import patch

from django.core import mail
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from .models import LoanApplicationVerification, LoanContactVerification
from .rest.contact_verification import TwilioDevelopmentFallback


@override_settings(
    DEBUG=True,
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    EMAIL_HOST="mail.example.test",
    EMAIL_HOST_USER="smtp-test-user",
    EMAIL_HOST_PASSWORD="smtp-test-password",
    SMTP_FROM="POTLA FINANCE SOLUTIONS <no-reply@example.test>",
    TWILIO_ACCOUNT_SID="AC" + "1" * 32,
    TWILIO_AUTH_TOKEN="twilio-test-token",
    TWILIO_VERIFY_SERVICE_SID="VA" + "2" * 32,
    SENDGRID_API_KEY="sendgrid-test-key",
    SENDGRID_TEMPLATE_ID="d-" + "3" * 32,
    SENDGRID_FROM_EMAIL="verify@example.test",
)
class ApplicationOTPTests(TestCase):
    def setUp(self):
        cache.clear()
        mail.outbox.clear()
        self.api = APIClient()
        self.api.get("/")
        started = self.api.post(
            "/api/customers/check-pan-duplicate/",
            {"pan_number": "ABCDX1234Z", "email": "loan-otp@example.test"},
            format="json",
        )
        code = re.search(r"code is (\d{6})", mail.outbox[-1].body).group(1)
        verified = self.api.post(
            "/api/customers/verify-pan-duplicate/",
            {"challenge": started.json()["challenge"], "code": code},
            format="json",
        )
        registered = self.api.post(
            "/api/v1/auth/register/",
            {
                "name": "OTP Applicant",
                "email": "loan-otp@example.test",
                "password": "VerifiedApplicant42",
                "mobile": "9876543210",
                "pan": "ABCDX1234Z",
                "pan_verification_token": verified.json()["registration_token"],
                "date_of_birth": "1992-06-20",
                "address": "12 Example Road, Pune",
                "customer_type": "Individual",
            },
            format="json",
        )
        self.assertEqual(registered.status_code, 201, registered.content)
        self.api.credentials(
            HTTP_AUTHORIZATION="Bearer " + registered.json()["access"]
        )
        self.api.patch("/api/v1/me/", {"mobile": "+919876543210"}, format="json")
        self.application_data = {
            "product": "PA-200",
            "amount": 700000,
            "tenure": 84,
            "employment": "Salaried",
            "employer": "OTP Test Ltd",
            "income": 100000,
            "obligations": 2000,
            "propertyValue": 2000000,
            "mobile": "+919876543210",
            "email": "loan-otp@example.test",
            "consent": True,
            "fatherName": "Test Parent",
            "dateOfBirth": "1992-06-20",
            "gender": "Other",
            "maritalStatus": "Single",
            "panNumber": "ABCDX1234Z",
            "residentialAddress": "12 Example Road, Pune",
            "state": "Maharashtra",
            "district": "Pune",
            "city": "Pune",
            "pincode": "411001",
            "vehicleCondition": "New",
            "vehicleCategory": "Four-Wheeler",
            "vehicleManufacturer": "Example Motors",
            "vehicleModel": "Sample",
            "submission_id": "ce51d3fb-169e-4838-9466-265e801d45b5",
        }

    @staticmethod
    def provider_response(route, fields, _channel):
        if route == "Verifications":
            return {"status": "pending", "to": fields["To"]}
        if fields["Code"] == "123456":
            return {"status": "approved", "valid": True, "to": fields["To"]}
        return {"status": "pending", "valid": False, "to": fields["To"]}

    @patch("lending.rest.contact_verification.urlopen")
    def test_twilio_request_uses_verify_service_endpoint(self, urlopen_mock):
        response = urlopen_mock.return_value.__enter__.return_value
        response.read.return_value = (
            b'{"status":"pending","to":"+919876543210"}'
        )
        from .rest.contact_verification import twilio_verify_request

        result = twilio_verify_request(
            "Verifications",
            {"To": "+919876543210", "Channel": "sms"},
            "sms",
        )
        request = urlopen_mock.call_args.args[0]
        self.assertIn(
            "/Services/" + ("VA" + "2" * 32) + "/Verifications",
            request.full_url,
        )
        self.assertEqual(
            parse_qs(request.data.decode("ascii")),
            {"To": ["+919876543210"], "Channel": ["sms"]},
        )
        self.assertEqual(result["status"], "pending")
        urlopen_mock.assert_called_once()

    def verify_contact(self, channel, value):
        field = "mobile" if channel == "sms" else "email"
        started = self.api.post(
            f"/api/v1/otp/send-{channel}/",
            {field: value},
            format="json",
        )
        self.assertEqual(started.status_code, 200, started.content)
        return self.api.post(
            f"/api/v1/otp/verify-{channel}/",
            {field: value, "code": "123456"},
            format="json",
        )

    @patch(
        "lending.rest.contact_verification.twilio_verify_request",
        side_effect=provider_response,
    )
    def test_correct_codes_rate_limit_and_no_plaintext_storage(self, provider):
        sms = self.api.post(
            "/api/v1/otp/send-sms/",
            {"mobile": "9876543210"},
            format="json",
        )
        self.assertEqual(sms.status_code, 200, sms.content)
        self.assertEqual(provider.call_args.args[1]["To"], "+919876543210")
        limited = self.api.post(
            "/api/v1/otp/send-sms/",
            {"mobile": "+919876543210"},
            format="json",
        )
        self.assertEqual(limited.status_code, 429)
        mobile = self.api.post(
            "/api/v1/otp/verify-sms/",
            {"mobile": "+919876543210", "code": "123456"},
            format="json",
        )
        email = self.verify_contact("email", "loan-otp@example.test")
        self.assertEqual(mobile.status_code, 200, mobile.content)
        self.assertEqual(email.status_code, 200, email.content)
        self.assertTrue(mobile.json()["verified_at"])
        self.assertTrue(email.json()["verified_at"])
        self.assertEqual(
            LoanContactVerification.objects.filter(status="verified").count(), 2
        )
        status = self.api.get("/api/v1/otp/verification-status/")
        self.assertEqual(status.json()["mobile"]["status"], "verified")
        self.assertEqual(status.json()["email"]["status"], "verified")
        self.assertNotIn(
            "123456",
            str(list(LoanContactVerification.objects.values())),
        )

    def test_api_key_sid_is_rejected_as_verify_service_sid(self):
        with self.settings(
            OTP_PROVIDER="twilio",
            TWILIO_VERIFY_SERVICE_SID="SK" + "4" * 32,
        ):
            response = self.api.post(
                "/api/v1/otp/send-sms/",
                {"mobile": "9876543210"},
                format="json",
            )
        self.assertEqual(response.status_code, 503)
        self.assertIn("TWILIO_VERIFY_SERVICE_SID", response.json()["error"])

    def test_auto_provider_falls_back_to_development_for_invalid_service_sid(self):
        with self.settings(
            OTP_PROVIDER="auto",
            TWILIO_VERIFY_SERVICE_SID="SK" + "4" * 32,
        ):
            sent = self.api.post(
                "/api/v1/otp/send-sms/",
                {"mobile": "9876543210"},
                format="json",
            )
        self.assertEqual(sent.status_code, 200, sent.content)
        self.assertEqual(sent.json()["provider"], "development")
        self.assertIn("does not verify a real mobile number", sent.json()["message"])
        self.assertNotIn("code", sent.json())
        self.assertEqual(mail.outbox[-1].to, ["loan-otp@example.test"])
        code = re.search(
            r"Your mobile verification code is (\d{6})", mail.outbox[-1].body
        ).group(1)
        record = LoanContactVerification.objects.get(channel="sms")
        self.assertEqual(record.provider, "development")
        self.assertNotEqual(record.otp_hash, code)
        self.assertNotIn(code, str(list(LoanContactVerification.objects.values())))

        verified = self.api.post(
            "/api/v1/otp/verify-sms/",
            {"mobile": "9876543210", "code": code},
            format="json",
        )
        self.assertEqual(verified.status_code, 200, verified.content)
        self.assertTrue(verified.json()["verified_at"])
        reused = self.api.post(
            "/api/v1/otp/verify-sms/",
            {"mobile": "9876543210", "code": code},
            format="json",
        )
        self.assertEqual(reused.status_code, 409)

    @patch(
        "lending.rest.contact_verification.twilio_verify_request",
        side_effect=TwilioDevelopmentFallback("Verify Service unavailable", 503),
    )
    def test_auto_provider_falls_back_when_twilio_service_is_unavailable(
        self, twilio_mock
    ):
        with self.settings(OTP_PROVIDER="auto"):
            sent = self.api.post(
                "/api/v1/otp/send-sms/",
                {"mobile": "9876543210"},
                format="json",
            )
        self.assertEqual(sent.status_code, 200, sent.content)
        self.assertEqual(sent.json()["provider"], "development")
        self.assertEqual(twilio_mock.call_count, 1)
        code = re.search(
            r"Your mobile verification code is (\d{6})", mail.outbox[-1].body
        ).group(1)
        verified = self.api.post(
            "/api/v1/otp/verify-sms/",
            {"mobile": "9876543210", "code": code},
            format="json",
        )
        self.assertEqual(verified.status_code, 200, verified.content)

    def test_development_provider_enforces_attempt_limit_and_expiry(self):
        with self.settings(OTP_PROVIDER="development"):
            sent = self.api.post(
                "/api/v1/otp/send-email/",
                {"email": "loan-otp@example.test"},
                format="json",
            )
            self.assertEqual(sent.status_code, 200, sent.content)
            code = re.search(
                r"Your email verification code is (\d{6})", mail.outbox[-1].body
            ).group(1)
            wrong_code = "000000" if code != "000000" else "000001"
            for _ in range(5):
                rejected = self.api.post(
                    "/api/v1/otp/verify-email/",
                    {"email": "loan-otp@example.test", "code": wrong_code},
                    format="json",
                )
            self.assertEqual(rejected.status_code, 429)
            record = LoanContactVerification.objects.get(channel="email")
            self.assertEqual(record.status, "failed")
            self.assertEqual(record.otp_hash, "")

            sent = self.api.post(
                "/api/v1/otp/send-sms/",
                {"mobile": "9876543210"},
                format="json",
            )
            self.assertEqual(sent.status_code, 200, sent.content)
            code = re.search(
                r"Your mobile verification code is (\d{6})", mail.outbox[-1].body
            ).group(1)
            record = LoanContactVerification.objects.get(channel="sms")
            record.last_sent_at = timezone.now() - timedelta(minutes=6)
            record.save(update_fields=["last_sent_at"])
            expired = self.api.post(
                "/api/v1/otp/verify-sms/",
                {"mobile": "9876543210", "code": code},
                format="json",
            )
            self.assertEqual(expired.status_code, 400, expired.content)
            record.refresh_from_db()
            self.assertEqual(record.status, "expired")
            self.assertEqual(record.otp_hash, "")

    @patch(
        "lending.rest.contact_verification.twilio_verify_request",
        side_effect=provider_response,
    )
    def test_submission_checks_both_identifiers_and_is_idempotent(self, _provider):
        blocked = self.api.post(
            "/api/v1/applications/submit/",
            self.application_data,
            format="json",
        )
        self.assertEqual(blocked.status_code, 403, blocked.content)
        self.assertEqual(
            self.verify_contact("sms", self.application_data["mobile"]).status_code,
            200,
        )
        self.assertEqual(
            self.api.post(
                "/api/v1/applications/submit/",
                self.application_data,
                format="json",
            ).status_code,
            403,
        )
        self.assertEqual(
            self.verify_contact("email", self.application_data["email"]).status_code,
            200,
        )
        mobile_record = LoanContactVerification.objects.get(channel="sms")
        mobile_record.verified_at = timezone.now() - timedelta(minutes=6)
        mobile_record.save(update_fields=["verified_at"])
        expired_submission = self.api.post(
            "/api/v1/applications/submit/",
            self.application_data,
            format="json",
        )
        self.assertEqual(expired_submission.status_code, 403)
        self.assertIn("expired", expired_submission.json()["error"].lower())
        mobile_record.verified_at = timezone.now()
        mobile_record.save(update_fields=["verified_at"])

        changed_mobile = {**self.application_data, "mobile": "+919876543211"}
        self.assertEqual(
            self.api.post(
                "/api/v1/applications/submit/", changed_mobile, format="json"
            ).status_code,
            403,
        )
        changed_email = {**self.application_data, "email": "other@example.test"}
        self.assertEqual(
            self.api.post(
                "/api/v1/applications/submit/", changed_email, format="json"
            ).status_code,
            403,
        )

        submitted = self.api.post(
            "/api/v1/applications/submit/",
            self.application_data,
            format="json",
        )
        self.assertEqual(submitted.status_code, 201, submitted.content)
        self.assertEqual(submitted.json()["status"], "submitted")
        duplicate = self.api.post(
            "/api/v1/applications/submit/",
            self.application_data,
            format="json",
        )
        self.assertEqual(duplicate.status_code, 200, duplicate.content)
        self.assertEqual(
            duplicate.json()["application_reference"],
            submitted.json()["application_reference"],
        )
        self.assertEqual(
            LoanApplicationVerification.objects.filter(status="submitted").count(), 1
        )

    @patch(
        "lending.rest.contact_verification.twilio_verify_request",
        side_effect=provider_response,
    )
    def test_incorrect_and_expired_codes_are_rejected(self, provider):
        self.api.post(
            "/api/v1/otp/send-email/",
            {"email": "loan-otp@example.test"},
            format="json",
        )
        incorrect = self.api.post(
            "/api/v1/otp/verify-email/",
            {"email": "loan-otp@example.test", "code": "000000"},
            format="json",
        )
        self.assertEqual(incorrect.status_code, 400, incorrect.content)
        record = LoanContactVerification.objects.get(channel="email")
        record.last_sent_at = timezone.now() - timedelta(minutes=11)
        record.save(update_fields=["last_sent_at"])
        expired = self.api.post(
            "/api/v1/otp/verify-email/",
            {"email": "loan-otp@example.test", "code": "123456"},
            format="json",
        )
        self.assertEqual(expired.status_code, 400, expired.content)
        record.refresh_from_db()
        self.assertEqual(record.status, "expired")
        self.assertEqual(provider.call_count, 2)
