import hashlib
import secrets
from django.test import TestCase
from django.contrib.auth import get_user_model
from .authentication import recovery_matches


class UpgradeCredentialTests(TestCase):
    def test_preserved_credential_upgrades_after_login(self):
        password = "ExistingLoanCustomer42"
        salt = secrets.token_hex(16)
        digest = hashlib.scrypt(
            password.encode(), salt=salt.encode(), n=16384, r=8, p=1, dklen=64
        ).hex()
        u = get_user_model().objects.create(
            username="imported@example.test",
            password="lendora_scrypt$" + salt + "$" + digest,
        )
        self.assertFalse(u.check_password("incorrect"))
        self.assertTrue(u.check_password(password))
        u.refresh_from_db()
        self.assertTrue(u.password.startswith("pbkdf2_sha256$"))

    def test_imported_recovery_key_is_verified_by_hash(self):
        key = secrets.token_hex(16)
        encoded = "imported_sha256$" + hashlib.sha256(key.encode()).hexdigest()
        self.assertTrue(recovery_matches(key, encoded))
        self.assertFalse(recovery_matches("incorrect-key", encoded))
