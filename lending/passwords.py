"""Read-only legacy scrypt verifier. Successful login upgrades to Django's current hasher."""

import hashlib
import hmac
from django.contrib.auth.hashers import BasePasswordHasher, mask_hash
from django.utils.crypto import get_random_string


class ImportedScryptHasher(BasePasswordHasher):
    algorithm = "lendora_scrypt"

    def salt(self):
        return get_random_string(32)

    def encode(self, password, salt):
        if not password or not salt or "$" in salt:
            raise ValueError("Invalid password encoding input")
        digest = hashlib.scrypt(
            password.encode(), salt=salt.encode(), n=16384, r=8, p=1, dklen=64
        ).hex()
        return f"{self.algorithm}${salt}${digest}"

    def verify(self, password, encoded):
        try:
            alg, salt, _digest = encoded.split("$", 2)
            return alg == self.algorithm and hmac.compare_digest(
                self.encode(password, salt), encoded
            )
        except (ValueError, TypeError):
            return False

    def safe_summary(self, encoded):
        algorithm, salt, digest = encoded.split("$", 2)
        return {
            "algorithm": algorithm,
            "salt": mask_hash(salt),
            "hash": mask_hash(digest),
        }

    def must_update(self, encoded):
        return True

    def harden_runtime(self, password, encoded):
        return None
