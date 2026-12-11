import re

from django.core import mail
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from . import authentication
from .models import AuditEvent, Membership, PanIdentity, SalesLead, Workspace


@override_settings(
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    EMAIL_HOST="mail.example.test",
    PAN_LOOKUP_KEY="pan-test-key",
)
class PanDuplicateDetectionTests(TestCase):
    def setUp(self):
        cache.clear()
        mail.outbox.clear()
        self.api = APIClient()
        self.api.get("/")
        self.pan = "ABCDX1234Z"

    def post(self, url, body):
        return self.api.post(url, body, format="json")

    def start_pan_check(self, pan=None, email="new@example.test"):
        return self.post(
            "/api/customers/check-pan-duplicate/",
            {"pan_number": pan or self.pan, "email": email},
        )

    def verify_code(self, challenge, message=None):
        sent = message or mail.outbox[-1]
        code = re.search(r"code is (\d{6})", sent.body).group(1)
        return self.post(
            "/api/customers/verify-pan-duplicate/",
            {"challenge": challenge, "code": code},
        )

    def complete_registration(self, pan=None, email="new@example.test"):
        selected_pan = pan or self.pan
        started = self.start_pan_check(selected_pan, email)
        self.assertEqual(started.status_code, 200, started.content)
        self.assertNotIn("exists", started.json())
        verified = self.verify_code(started.json()["challenge"])
        self.assertEqual(verified.status_code, 200, verified.content)
        self.assertFalse(verified.json()["exists"])
        response = self.post(
            "/api/v1/auth/register/",
            {
                "name": "Charlie Sample",
                "email": email,
                "password": "SampleCustomer42",
                "confirm_password": "SampleCustomer42",
                "mobile": "9876543210",
                "pan": selected_pan,
                "pan_verification_token": verified.json()["registration_token"],
                "date_of_birth": "1990-04-15",
                "address": "12 Example Road, Pune",
                "customer_type": "Individual",
            },
        )
        self.assertEqual(response.status_code, 201, response.content)
        return response

    def test_available_pan_is_verified_then_registered_as_hmac_only(self):
        response = self.complete_registration(" abcdx 1234z ")
        self.assertEqual(PanIdentity.objects.count(), 1)
        identity = PanIdentity.objects.get()
        self.assertEqual(
            identity.pan_digest,
            authentication.pan_digest("ABCDX1234Z"),
        )
        self.assertNotIn("ABCDX1234Z", str(response.json()["data"]["me"]))
        self.assertEqual(response.json()["data"]["me"]["mobile"], "9876543210")
        self.assertNotIn(
            "pan",
            str(identity.membership.workspace.data["profiles"]).lower(),
        )

    def test_invalid_pan_is_rejected_without_sending_email(self):
        response = self.start_pan_check("not-a-pan")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(mail.outbox, [])

    def test_existing_sales_prospect_is_matched_and_routed_to_support(self):
        workspace = Workspace.objects.create(data={"profiles": []})
        SalesLead.objects.create(
            workspace=workspace,
            sales_officer="sales-user",
            name="Riley Prospect",
            mobile="9876543210",
            email="prospect@example.test",
            pan_lookup=authentication.pan_digest(self.pan),
            pan_last4=self.pan[-4:],
            vehicle_type="new_car",
        )
        started = self.start_pan_check(self.pan, "new@example.test")
        self.assertEqual(started.status_code, 200, started.content)
        self.assertEqual(mail.outbox[-1].to, ["prospect@example.test"])
        result = self.verify_code(started.json()["challenge"]).json()
        self.assertTrue(result["exists"])
        self.assertFalse(result["can_login"])
        self.assertTrue(result["duplicate_customer_id"].startswith("POTLA-PROSPECT-"))
        self.assertEqual(result["masked_mobile_number"], "******3210")
        self.assertNotIn(self.pan, str(result))

    def test_duplicate_is_disclosed_only_after_otp_and_inactive_accounts_match(self):
        first = self.complete_registration()
        membership = Membership.objects.get(user__email="new@example.test")
        membership.user.is_active = False
        membership.user.save(update_fields=["is_active"])
        profile = next(
            item
            for item in membership.workspace.data["profiles"]
            if item["id"] == membership.actor
        )
        profile["active"] = False
        membership.workspace.save(update_fields=["data"])

        started = self.start_pan_check(self.pan, "other@example.test")
        self.assertEqual(started.status_code, 200)
        self.assertNotIn("exists", started.json())
        self.assertEqual(mail.outbox[-1].to, ["new@example.test"])
        response = self.verify_code(started.json()["challenge"])
        self.assertEqual(response.status_code, 200)
        result = response.json()
        self.assertTrue(result["exists"])
        self.assertEqual(result["duplicate_customer_id"], first.json()["data"]["me"]["id"])
        self.assertEqual(result["masked_customer_name"], "C****** S*****")
        self.assertEqual(result["masked_mobile_number"], "******3210")
        self.assertEqual(result["customer_status"], "Inactive")
        self.assertNotIn(self.pan, str(result))
        self.assertNotIn("email", result)

    def test_registration_api_requires_unused_verified_token_and_blocks_replay(self):
        direct = self.post(
            "/api/v1/auth/register/",
            {
                "name": "Charlie Sample",
                "email": "new@example.test",
                "password": "SampleCustomer42",
                "mobile": "9876543210",
                "pan": self.pan,
                "date_of_birth": "1990-04-15",
                "address": "12 Example Road, Pune",
                "customer_type": "Individual",
            },
        )
        self.assertEqual(direct.status_code, 403, direct.content)
        self.assertEqual(Membership.objects.count(), 0)

        started = self.start_pan_check()
        verified = self.verify_code(started.json()["challenge"])
        payload = {
            "name": "Charlie Sample",
            "email": "new@example.test",
            "password": "SampleCustomer42",
            "mobile": "9876543210",
            "pan": self.pan,
            "pan_verification_token": verified.json()["registration_token"],
            "date_of_birth": "1990-04-15",
            "address": "12 Example Road, Pune",
            "customer_type": "Individual",
        }
        first = self.post("/api/v1/auth/register/", payload)
        self.assertEqual(first.status_code, 201, first.content)
        replay = self.post("/api/v1/auth/register/", payload)
        self.assertEqual(replay.status_code, 403, replay.content)
        self.assertEqual(PanIdentity.objects.count(), 1)

    def test_two_preverified_registrations_cannot_claim_the_same_pan(self):
        first_check = self.start_pan_check(self.pan, "first@example.test")
        first_token = self.verify_code(first_check.json()["challenge"]).json()[
            "registration_token"
        ]
        second_check = self.start_pan_check(self.pan, "second@example.test")
        second_token = self.verify_code(second_check.json()["challenge"]).json()[
            "registration_token"
        ]
        first = self.post(
            "/api/v1/auth/register/",
            {
                "name": "First Customer",
                "email": "first@example.test",
                "password": "SampleCustomer42",
                "mobile": "9876543210",
                "pan": self.pan,
                "pan_verification_token": first_token,
                "date_of_birth": "1990-04-15",
                "address": "12 Example Road, Pune",
                "customer_type": "Individual",
            },
        )
        self.assertEqual(first.status_code, 201, first.content)
        second = self.post(
            "/api/v1/auth/register/",
            {
                "name": "Second Customer",
                "email": "second@example.test",
                "password": "SampleCustomer42",
                "mobile": "9876543211",
                "pan": self.pan,
                "pan_verification_token": second_token,
                "date_of_birth": "1990-04-15",
                "address": "14 Example Road, Pune",
                "customer_type": "Individual",
            },
        )
        self.assertEqual(second.status_code, 409, second.content)
        self.assertEqual(PanIdentity.objects.count(), 1)

    def test_customer_cannot_read_or_resolve_staff_duplicate_reviews(self):
        customer = self.complete_registration()
        customer_user = get_user_model().objects.get(email="new@example.test")
        self.api.force_authenticate(user=customer_user)
        response = self.api.get("/api/v1/pan/duplicate-reviews/")
        self.assertEqual(response.status_code, 403)

        workspace = Membership.objects.get(user=customer_user).workspace
        admin_user = get_user_model().objects.create_user(
            username="compliance@example.test",
            email="compliance@example.test",
            password="CompliancePassword42",
        )
        staff_actor = "EMP-PAN-REVIEW"
        Membership.objects.create(
            user=admin_user,
            workspace=workspace,
            actor=staff_actor,
            recovery_hash="!",
        )
        workspace.data["profiles"].append(
            {
                "id": staff_actor,
                "name": "Compliance Reviewer",
                "email": "compliance@example.test",
                "role": "Compliance Officer",
                "active": True,
            }
        )
        workspace.save(update_fields=["data"])
        self.api.force_authenticate(user=admin_user)
        created = self.post(
            "/api/v1/pan/duplicate-reviews/",
            {
                "customer_id": customer.json()["data"]["me"]["id"],
                "reason": "Customer identity details need authorized review.",
            },
        )
        self.assertEqual(created.status_code, 403)

        support_user = get_user_model().objects.create_user(
            username="support@example.test",
            email="support@example.test",
            password="SupportPassword42",
        )
        support_actor = "EMP-PAN-SUPPORT"
        Membership.objects.create(
            user=support_user,
            workspace=workspace,
            actor=support_actor,
            recovery_hash="!",
        )
        workspace.data["profiles"].append(
            {
                "id": support_actor,
                "name": "Support Executive",
                "email": "support@example.test",
                "role": "Customer Support Executive",
                "active": True,
            }
        )
        workspace.save(update_fields=["data"])
        self.api.force_authenticate(user=support_user)
        created = self.post(
            "/api/v1/pan/duplicate-reviews/",
            {
                "customer_id": customer.json()["data"]["me"]["id"],
                "reason": "Customer identity details need authorized review.",
            },
        )
        self.assertEqual(created.status_code, 201, created.content)
        self.api.force_authenticate(user=admin_user)
        corrected_pan = "WXYZQ9876R"
        correction_check = self.start_pan_check(corrected_pan, "new@example.test")
        correction_token = self.verify_code(
            correction_check.json()["challenge"]
        ).json()["registration_token"]
        resolved = self.post(
            f"/api/v1/pan/duplicate-reviews/{created.json()['id']}/",
            {
                "resolution": "data_correction",
                "resolution_note": "Approved KYC confirmed the original PAN was entered incorrectly.",
                "kyc_verified": True,
                "new_pan_number": corrected_pan,
                "correction_token": correction_token,
            },
        )
        self.assertEqual(resolved.status_code, 200, resolved.content)
        self.assertEqual(resolved.json()["status"], "resolved")
        self.assertTrue(
            PanIdentity.objects.filter(
                pan_digest=authentication.pan_digest(corrected_pan)
            ).exists()
        )
        self.assertEqual(AuditEvent.objects.count(), 2)
