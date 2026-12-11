import hashlib

import requests
from django.conf import settings
from django.core.cache import cache


class SandboxClientError(Exception):
    pass


class SandboxConfigurationError(SandboxClientError):
    pass


class SandboxAuthenticationError(SandboxClientError):
    pass


class SandboxUnavailable(SandboxClientError):
    pass


class SandboxRejected(SandboxClientError):
    def __init__(self, http_status, transaction_id=""):
        super().__init__("Sandbox rejected the verification request.")
        self.http_status = http_status
        self.transaction_id = transaction_id


class SandboxClient:
    ALLOWED_BASE_URLS = {
        "https://test-api.sandbox.co.in",
        "https://api.sandbox.co.in",
    }

    def __init__(self):
        self.base_url = settings.SANDBOX_BASE_URL.rstrip("/")
        if self.base_url not in self.ALLOWED_BASE_URLS:
            raise SandboxConfigurationError(
                "SANDBOX_BASE_URL must use an official Sandbox environment."
            )
        if not settings.SANDBOX_API_KEY or not settings.SANDBOX_API_SECRET:
            raise SandboxConfigurationError(
                "Sandbox KYC credentials are not configured."
            )
        cache_key = hashlib.sha256(
            settings.SANDBOX_API_KEY.encode("utf-8")
        ).hexdigest()
        self.token_cache_key = "sandbox:access-token:" + cache_key

    def _access_token(self):
        token = cache.get(self.token_cache_key)
        if token:
            return token
        try:
            response = requests.post(
                self.base_url + "/authenticate",
                headers={
                    "x-api-key": settings.SANDBOX_API_KEY,
                    "x-api-secret": settings.SANDBOX_API_SECRET,
                    "x-api-version": settings.SANDBOX_API_VERSION,
                },
                timeout=(3.05, settings.SANDBOX_API_TIMEOUT),
            )
        except requests.exceptions.RequestException as exc:
            raise SandboxUnavailable(
                "Sandbox authentication is temporarily unavailable."
            ) from exc
        if response.status_code in (401, 403):
            raise SandboxAuthenticationError(
                "Sandbox authentication was rejected. Check the configured credentials."
            )
        if response.status_code != 200:
            raise SandboxUnavailable("Sandbox authentication failed.")
        try:
            token = response.json().get("data", {}).get("access_token")
        except (ValueError, AttributeError):
            token = None
        if not isinstance(token, str) or not token:
            raise SandboxUnavailable(
                "Sandbox returned an invalid authentication response."
            )
        cache.set(self.token_cache_key, token, timeout=23 * 60 * 60)
        return token

    def _post_with_token(self, path, payload, token):
        try:
            response = requests.post(
                self.base_url + path,
                json=payload,
                headers={
                    "x-api-key": settings.SANDBOX_API_KEY,
                    "authorization": token,
                    "x-api-version": settings.SANDBOX_API_VERSION,
                    "content-type": "application/json",
                },
                timeout=(3.05, settings.SANDBOX_API_TIMEOUT),
            )
        except requests.exceptions.RequestException as exc:
            raise SandboxUnavailable(
                "Sandbox verification is temporarily unavailable."
            ) from exc
        try:
            body = response.json()
        except ValueError as exc:
            raise SandboxUnavailable(
                "Sandbox returned an invalid verification response."
            ) from exc
        if not isinstance(body, dict):
            raise SandboxUnavailable(
                "Sandbox returned an invalid verification response."
            )
        transaction_id = str(body.get("transaction_id", ""))[:100]
        if response.status_code == 401:
            return None, None, transaction_id, 401
        if response.status_code == 403:
            raise SandboxAuthenticationError(
                "Sandbox credentials are not authorized for this verification."
            )
        if response.status_code == 429 or response.status_code >= 500:
            raise SandboxUnavailable(
                "Sandbox verification is temporarily unavailable."
            )
        if response.status_code >= 400:
            raise SandboxRejected(response.status_code, transaction_id)
        data = body.get("data")
        if response.status_code != 200 or not isinstance(data, dict):
            raise SandboxUnavailable(
                "Sandbox returned an invalid verification response."
            )
        return body, data, transaction_id, response.status_code

    def post(self, path, payload):
        result = self._post_with_token(path, payload, self._access_token())
        if result[3] == 401:
            cache.delete(self.token_cache_key)
            result = self._post_with_token(path, payload, self._access_token())
        body, data, transaction_id, status = result
        if status != 200 or body is None or data is None:
            raise SandboxAuthenticationError(
                "Sandbox authentication was rejected. Check the configured credentials."
            )
        return body, data