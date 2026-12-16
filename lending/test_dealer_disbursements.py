import os
from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase

from .rest.dealer_disbursements import (
    IFSC_PATTERN,
    HOLDER_PATTERN,
    decrypt_account,
    encrypt_account,
    payout_mode,
)


class DealerBankDetailsValidationTests(SimpleTestCase):
    def test_ifsc_format_validation(self):
        self.assertIsNotNone(IFSC_PATTERN.fullmatch("HDFC0001234"))
        self.assertIsNone(IFSC_PATTERN.fullmatch("HDFC1234"))

    def test_account_holder_validation(self):
        self.assertIsNotNone(HOLDER_PATTERN.fullmatch("POTLA Dealer Motors"))
        self.assertIsNone(HOLDER_PATTERN.fullmatch("123 Dealer"))

    def test_account_number_encryption_round_trip(self):
        encrypted = encrypt_account("123456789012")
        self.assertNotIn("123456789012", encrypted)
        self.assertEqual(decrypt_account(encrypted), "123456789012")

    def test_private_workspace_never_uses_demo_mode(self):
        private_workspace = SimpleNamespace(demo=False)
        with patch.dict(os.environ, {"DISBURSEMENT_TEST_MODE": "true"}, clear=True):
            self.assertEqual(payout_mode(private_workspace), "NOT_CONFIGURED")

    def test_configured_razorpayx_test_mode_is_explicit(self):
        workspace = SimpleNamespace(demo=False)
        environment = {
            "RAZORPAYX_MODE": "test",
            "RAZORPAYX_KEY_ID": "test_key",
            "RAZORPAYX_KEY_SECRET": "test_secret",
            "RAZORPAYX_ACCOUNT_NUMBER": "account",
        }
        with patch.dict(os.environ, environment, clear=True):
            self.assertEqual(payout_mode(workspace), "RAZORPAYX_TEST")

    def test_demo_workspace_stays_local_with_razorpayx_test_credentials(self):
        workspace = SimpleNamespace(demo=True)
        environment = {
            "RAZORPAYX_MODE": "test",
            "RAZORPAYX_KEY_ID": "test_key",
            "RAZORPAYX_KEY_SECRET": "test_secret",
            "RAZORPAYX_ACCOUNT_NUMBER": "account",
        }
        with patch.dict(os.environ, environment, clear=True):
            self.assertEqual(payout_mode(workspace), "DEMO")
