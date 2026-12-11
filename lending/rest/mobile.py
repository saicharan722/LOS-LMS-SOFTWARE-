"""Optional, account-bound Twilio Verify mobile proof. No SMS is sent in demo mode."""

import base64
import json
import os
import re
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from urllib.error import URLError
from django.core.cache import cache
from django.db import transaction
from rest_framework.response import Response
from .api import Resource
from .workspace import snapshot, log
from ..models import Workspace
from ..domain import require, digest, DomainError


def configured():
    return bool(
        re.fullmatch(r"AC[0-9a-fA-F]{32}", os.getenv("TWILIO_ACCOUNT_SID", ""))
        and re.fullmatch(
            r"VA[0-9a-fA-F]{32}", os.getenv("TWILIO_VERIFY_SERVICE_SID", "")
        )
        and os.getenv("TWILIO_AUTH_TOKEN")
    )


def verify_provider(route, body):
    require(
        configured(), "SMS verification is not configured for this institution.", 503
    )
    service = os.environ["TWILIO_VERIFY_SERVICE_SID"]
    credentials = base64.b64encode(
        (
            os.environ["TWILIO_ACCOUNT_SID"] + ":" + os.environ["TWILIO_AUTH_TOKEN"]
        ).encode()
    ).decode()
    request = Request(
        f"https://verify.twilio.com/v2/Services/{service}/{route}",
        data=urlencode(body).encode(),
        headers={
            "Authorization": "Basic " + credentials,
            "Content-Type": "application/x-www-form-urlencoded",
        },
        method="POST",
    )
    try:
        with urlopen(request, timeout=12) as response:
            return json.load(response)
    except (URLError, ValueError, TimeoutError):
        raise DomainError(
            "Verification was not completed. Check the number or request a new code.",
            400,
        )


class MobileVerification(Resource):
    throttle_scope = "login"

    def post(self, r, operation):
        wid, actor = r.lending_identity
        m = r.lending_member
        require(
            not m.workspace.demo, "Demo profiles cannot send real SMS messages.", 403
        )
        require(configured(), "SMS verification is not configured.", 503)
        p = next(p for p in m.workspace.data["profiles"] if p["id"] == actor)
        phone = re.sub(r"[\s()-]", "", p.get("mobile", ""))
        require(
            re.fullmatch(r"\+[1-9]\d{6,14}", phone),
            "Save your mobile number with its international calling code first.",
        )
        key = "mobile-proof:" + str(r.lending_grant.id)
        if operation == "start":
            require(
                cache.add("sms-throttle:" + str(m.pk), 1, 60),
                "Wait one minute before requesting another SMS.",
                429,
            )
            result = verify_provider("Verifications", {"To": phone, "Channel": "sms"})
            require(
                result.get("status") == "pending" and result.get("to") == phone,
                "SMS verification could not be started.",
            )
            cache.set(key, phone, 600)
            return Response(
                {
                    "message": "A verification code has been sent to your saved mobile number."
                }
            )
        require(operation == "verify", "Unknown verification operation.", 404)
        require(
            cache.get(key) == phone,
            "Start a new verification for your saved mobile number.",
        )
        code = str(r.data.get("code", ""))
        require(re.fullmatch(r"\d{4,10}", code), "Enter the code from your SMS.")
        result = verify_provider("VerificationCheck", {"To": phone, "Code": code})
        require(
            result.get("status") == "approved"
            and result.get("valid") is True
            and result.get("to") == phone,
            "Incorrect or expired verification code.",
        )
        with transaction.atomic():
            w = Workspace.objects.select_for_update().get(pk=wid)
            me = next(p for p in w.data["profiles"] if p["id"] == actor)
            require(
                me["active"] and re.sub(r"[\s()-]", "", me.get("mobile", "")) == phone,
                "Your contact information changed. Start again.",
            )
            before = digest(w.data)
            me["mobileVerified"] = True
            log(
                w,
                me,
                "Mobile verified",
                actor,
                "Registered mobile number verified through the configured provider.",
                before,
            )
            cache.delete(key)
            return Response(
                {
                    "data": snapshot(w, actor),
                    "message": "Your mobile number is verified.",
                }
            )
