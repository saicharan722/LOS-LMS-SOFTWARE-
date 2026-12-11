from unittest.mock import Mock, patch

import requests
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from .models import (
    CustomerKYC,
    KYCConsent,
    KYCProviderResponse,
    KYCVerification,
    Membership,
    Workspace,
)


@override_settings(
    SANDBOX_BASE_URL="https://test-api.sandbox.co.in",
    SANDBOX_API_KEY="test-key",
    SANDBOX_API_SECRET="test-secret",
    SANDBOX_API_TIMEOUT=10,
    SANDBOX_API_VERSION="1.0.0",
    PAN_LOOKUP_KEY="test-pan-hmac-key",
)
class PANVerificationTests(TestCase):
    endpoint = "/api/kyc/pan/verify/"

    def setUp(self):
        cache.clear()
        self.user = get_user_model().objects.create_user(
            username="customer@example.test",
            email="customer@example.test",
            password="SecurePassword123",
        )
        self.workspace = Workspace.objects.create(
            data={
                "profiles": [
                    {"id": "customer-1", "role": "Customer", "active": True}
                ]
            }
        )
        self.membership = Membership.objects.create(
            user=self.user,
            workspace=self.workspace,
            actor="customer-1",
            recovery_hash="test-hash",
        )
        self.client = APIClient()
        self.client.force_authenticate(self.user)
        self.payload = {
            "pan": "ABCDX1234Z",
            "name_as_per_pan": "Alex Customer",
            "date_of_birth": "11/11/1990",
            "consent": True,
            "reason": "Customer onboarding for an auto loan",
        }
        auth_response = Mock(status_code=200)
        auth_response.json.return_value = {"data": {"access_token": "sandbox-token"}}
        pan_response = Mock(status_code=200)
        pan_response.json.return_value = {
            "transaction_id": "provider-transaction",
            "data": {
                "@entity": "in.co.sandbox.kyc.pan_verification.response",
                "pan": "ABCDX1234Z",
                "category": "individual",
                "status": "valid",
                "status_code": "E",
                "status_description": "Existing and Valid",
                "name_as_per_pan_match": True,
                "date_of_birth_match": True,
                "aadhaar_seeding_status": "y",
            },
        }
        self.provider_responses = [auth_response, pan_response]

    @patch("lending.rest.sandbox_client.requests.post")
    def test_success_uses_documented_auth_and_pan_contract_and_masks_result(
        self, post
    ):
        post.side_effect = self.provider_responses

        response = self.client.post(self.endpoint, self.payload, format="json")

        self.assertEqual(response.status_code, 200, response.content)
        result = response.json()
        self.assertEqual(result["status"], "verified")
        self.assertEqual(result["masked_document_number"], "******1234")
        self.assertNotIn(self.payload["pan"], str(result))
        self.assertEqual(post.call_count, 2)
        auth_call = post.call_args_list[0]
        self.assertEqual(
            auth_call.args[0], "https://test-api.sandbox.co.in/authenticate"
        )
        self.assertEqual(auth_call.kwargs["headers"]["x-api-secret"], "test-secret")
        verify_call = post.call_args_list[1]
        self.assertEqual(
            verify_call.args[0], "https://test-api.sandbox.co.in/kyc/pan/verify"
        )
        self.assertEqual(
            verify_call.kwargs["headers"]["authorization"], "sandbox-token"
        )
        self.assertEqual(
            verify_call.kwargs["json"]["@entity"],
            "in.co.sandbox.kyc.pan_verification.request",
        )
        verification = KYCVerification.objects.get()
        self.assertNotIn(self.payload["pan"], verification.masked_document_number)
        self.assertEqual(
            KYCProviderResponse.objects.get().sanitized_response["status"], "valid"
        )
        self.assertEqual(KYCConsent.objects.get().actor, self.membership.actor)

    @patch("lending.rest.sandbox_client.requests.post")
    def test_repeat_verified_request_does_not_call_provider_again(self, post):
        post.side_effect = self.provider_responses
        first = self.client.post(self.endpoint, self.payload, format="json")
        second = self.client.post(self.endpoint, self.payload, format="json")

        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(second.json()["id"], first.json()["id"])
        self.assertEqual(post.call_count, 2)
        self.assertEqual(KYCVerification.objects.count(), 1)

    @patch("lending.rest.sandbox_client.requests.post")
    def test_name_or_dob_mismatch_is_not_marked_verified(self, post):
        self.provider_responses[1].json.return_value["data"][
            "name_as_per_pan_match"
        ] = False
        post.side_effect = self.provider_responses

        response = self.client.post(self.endpoint, self.payload, format="json")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "failed")
        self.assertEqual(response.json()["failure_code"], "details_mismatch")

    @patch("lending.rest.sandbox_client.requests.post")
    def test_provider_event_status_is_sent_to_manual_review(self, post):
        self.provider_responses[1].json.return_value["data"]["status_code"] = "ED"
        post.side_effect = self.provider_responses

        response = self.client.post(self.endpoint, self.payload, format="json")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "manual_review")
        self.assertEqual(response.json()["manual_review_status"], "pending")
        self.assertEqual(
            response.json()["failure_code"], "provider_event_requires_review"
        )

    @patch("lending.rest.sandbox_client.requests.post")
    def test_timeout_is_recorded_as_provider_unavailable_and_retryable(self, post):
        post.side_effect = [
            self.provider_responses[0],
            requests.exceptions.Timeout("network timeout"),
        ]

        response = self.client.post(self.endpoint, self.payload, format="json")

        self.assertEqual(response.status_code, 503)
        verification = KYCVerification.objects.get()
        self.assertEqual(verification.status, "provider_unavailable")
        self.assertEqual(verification.failure_code, "provider_unavailable")
        self.assertIsNone(KYCProviderResponse.objects.get().http_status)

    @patch("lending.rest.sandbox_client.requests.post")
    def test_customer_can_retry_after_provider_timeout(self, post):
        post.side_effect = [
            self.provider_responses[0],
            requests.exceptions.Timeout("network timeout"),
            self.provider_responses[1],
        ]

        first = self.client.post(self.endpoint, self.payload, format="json")
        second = self.client.post(self.endpoint, self.payload, format="json")

        self.assertEqual(first.status_code, 503)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(second.json()["status"], "verified")
        self.assertEqual(KYCVerification.objects.count(), 2)
        retried = KYCVerification.objects.get(pk=second.json()["id"])
        self.assertEqual(retried.retry_of.status, "provider_unavailable")

    @patch("lending.rest.sandbox_client.requests.post")
    def test_invalid_credentials_do_not_leak_provider_details(self, post):
        auth_response = Mock(status_code=401)
        auth_response.json.return_value = {"message": "invalid secret"}
        post.return_value = auth_response

        response = self.client.post(self.endpoint, self.payload, format="json")

        self.assertEqual(response.status_code, 503)
        self.assertEqual(
            KYCVerification.objects.get().failure_code, "authentication_failed"
        )
        self.assertNotIn("secret", str(response.json()).lower())
        self.assertEqual(post.call_count, 1)

    @patch("lending.rest.sandbox_client.requests.post")
    def test_invalid_pan_and_missing_consent_are_rejected_before_provider_call(
        self, post
    ):
        invalid_pan = dict(self.payload, pan="not-a-pan")
        missing_consent = dict(self.payload, consent=False)

        invalid_response = self.client.post(self.endpoint, invalid_pan, format="json")
        consent_response = self.client.post(
            self.endpoint, missing_consent, format="json"
        )

        self.assertEqual(invalid_response.status_code, 400)
        self.assertEqual(consent_response.status_code, 400)
        post.assert_not_called()
        self.assertEqual(CustomerKYC.objects.count(), 0)

    @patch("lending.rest.sandbox_client.requests.post")
    def test_non_customer_cannot_start_verification(self, post):
        self.workspace.data["profiles"][0]["role"] = "Sales Officer"
        self.workspace.save(update_fields=["data"])

        response = self.client.post(self.endpoint, self.payload, format="json")

        self.assertEqual(response.status_code, 403)
        post.assert_not_called()
        self.assertEqual(CustomerKYC.objects.count(), 0)

    def test_customer_status_does_not_expose_another_members_kyc(self):
        customer_kyc = CustomerKYC.objects.create(
            membership=self.membership, workspace=self.workspace
        )
        KYCVerification.objects.create(
            customer_kyc=customer_kyc,
            requested_by=self.membership,
            verification_type="pan",
            status="verified",
            document_digest="private-digest",
            masked_document_number="******1234",
        )
        other_user = get_user_model().objects.create_user(
            username="other@example.test",
            email="other@example.test",
            password="SecurePassword456",
        )
        other_workspace = Workspace.objects.create(
            data={
                "profiles": [
                    {"id": "customer-2", "role": "Customer", "active": True}
                ]
            }
        )
        Membership.objects.create(
            user=other_user,
            workspace=other_workspace,
            actor="customer-2",
            recovery_hash="test-hash",
        )
        self.client.force_authenticate(other_user)

        response = self.client.get("/api/kyc/status/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["results"], [])