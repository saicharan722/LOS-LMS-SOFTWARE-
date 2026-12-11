"""Authenticated Twilio Verify flows for loan-application contact details."""

import base64
import hashlib
import hmac
import json
import logging
import re
import secrets
import smtplib
from datetime import timedelta
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.mail import EmailMultiAlternatives
from django.core.validators import validate_email
from django.db import transaction
from django.utils import timezone
from rest_framework.response import Response

from .. import domain
from ..models import LoanContactVerification, Workspace
from .api import Resource
from .application_otp import OTP_TTL, normalize_indian_mobile
from .workspace import log

OTP_RESEND_COOLDOWN = timedelta(seconds=60)
MAX_ATTEMPTS = 5
logger = logging.getLogger(__name__)


class TwilioDevelopmentFallback(domain.DomainError):
    pass


def current_customer(request):
    workspace_id, actor = request.lending_identity
    workspace = Workspace.objects.get(pk=workspace_id)
    profile = next(
        (
            person
            for person in workspace.data.get("profiles", [])
            if person.get("id") == actor
        ),
        None,
    )
    domain.require(
        profile and profile.get("active", True) and profile.get("role") == "Customer",
        "Customer portal access is required.",
        403,
    )
    domain.require(
        not workspace.demo, "Loan contact verification is unavailable in demo mode.", 403
    )
    return workspace, actor, profile


def normalize_contact(channel, value, profile):
    if channel == "sms":
        phone = normalize_indian_mobile(value)
        domain.require(
            phone,
            "Enter a valid Indian mobile number before requesting SMS verification.",
        )
        return phone

    address = str(value or "").strip().lower()
    try:
        validate_email(address)
    except ValidationError as exc:
        raise domain.DomainError("Enter a valid email address.") from exc
    registered_email = str(profile.get("email", "")).strip().lower()
    domain.require(
        address == registered_email,
        "Email verification is limited to your registered account email address.",
        403,
    )
    return address


def twilio_configuration_errors(channel):
    missing = [
        key
        for key, value in (
            ("TWILIO_ACCOUNT_SID", settings.TWILIO_ACCOUNT_SID),
            ("TWILIO_AUTH_TOKEN", settings.TWILIO_AUTH_TOKEN),
            ("TWILIO_VERIFY_SERVICE_SID", settings.TWILIO_VERIFY_SERVICE_SID),
        )
        if not value
    ]
    if settings.TWILIO_ACCOUNT_SID and not re.fullmatch(
        r"AC[0-9a-fA-F]{32}", settings.TWILIO_ACCOUNT_SID
    ):
        missing.append("TWILIO_ACCOUNT_SID (expected AC... format)")
    if settings.TWILIO_VERIFY_SERVICE_SID and not re.fullmatch(
        r"VA[0-9a-fA-F]{32}", settings.TWILIO_VERIFY_SERVICE_SID
    ):
        missing.append("TWILIO_VERIFY_SERVICE_SID (expected VA... format)")
    if channel == "email":
        missing.extend(
            key
            for key, value in (
                ("SENDGRID_API_KEY", settings.SENDGRID_API_KEY),
                ("SENDGRID_TEMPLATE_ID", settings.SENDGRID_TEMPLATE_ID),
                ("SENDGRID_FROM_EMAIL", settings.SENDGRID_FROM_EMAIL),
            )
            if not value
        )
    return missing


def development_configuration_errors():
    if not settings.DEBUG:
        return ["DEBUG=1 is required for the development OTP provider"]
    return [
        key
        for key, value in (
            ("EMAIL_HOST", settings.EMAIL_HOST),
            ("EMAIL_HOST_USER", settings.EMAIL_HOST_USER),
            ("EMAIL_HOST_PASSWORD", settings.EMAIL_HOST_PASSWORD),
            ("DEFAULT_FROM_EMAIL or EMAIL_HOST_USER", settings.SMTP_FROM or settings.EMAIL_HOST_USER),
        )
        if not value
    ]


def require_provider_configuration(provider, channel):
    if provider == "twilio":
        missing = twilio_configuration_errors(channel)
    else:
        missing = development_configuration_errors()
    if missing:
        logger.error(
            "Contact OTP provider is not configured; provider=%s channel=%s missing=%s",
            provider,
            channel,
            ",".join(missing),
        )
    domain.require(
        not missing,
        "Contact verification is not configured correctly for "
        + provider
        + ": "
        + ", ".join(missing)
        + ". Check the provider settings.",
        503,
    )


def contact_provider(channel):
    configured = settings.OTP_PROVIDER
    if configured == "twilio":
        require_provider_configuration("twilio", channel)
        return "twilio"
    if configured == "development":
        require_provider_configuration("development", channel)
        return "development"

    twilio_missing = twilio_configuration_errors(channel)
    if not twilio_missing:
        return "twilio"
    if settings.DEBUG:
        require_provider_configuration("development", channel)
        return "development"
    require_provider_configuration("twilio", channel)
    return "twilio"


def twilio_verify_request(route, fields, channel):
    credentials = base64.b64encode(
        (
            settings.TWILIO_ACCOUNT_SID
            + ":"
            + settings.TWILIO_AUTH_TOKEN
        ).encode("utf-8")
    ).decode("ascii")
    request = Request(
        "https://verify.twilio.com/v2/Services/"
        + settings.TWILIO_VERIFY_SERVICE_SID
        + "/"
        + route,
        data=urlencode(fields).encode("ascii"),
        headers={
            "Authorization": "Basic " + credentials,
            "Content-Type": "application/x-www-form-urlencoded",
        },
        method="POST",
    )
    try:
        with urlopen(request, timeout=12) as response:
            return json.load(response)
    except HTTPError as exc:
        provider_code = None
        try:
            error_payload = json.loads(exc.read().decode("utf-8"))
            provider_code = error_payload.get("code")
        except (UnicodeDecodeError, json.JSONDecodeError, AttributeError):
            pass
        logger.warning(
            "Twilio Verify request failed; channel=%s http_status=%s provider_code=%s",
            channel,
            exc.code,
            provider_code,
        )
        if provider_code == 21608 and channel == "sms":
            raise TwilioDevelopmentFallback(
                "Twilio trial accounts can only send SMS to phone numbers verified in Twilio Console.",
                400,
            ) from exc
        if provider_code == 20404:
            raise TwilioDevelopmentFallback(
                "Twilio could not find the Verify Service. Configure its Service SID (VA...) in TWILIO_VERIFY_SERVICE_SID.",
                503,
            ) from exc
        if provider_code == 20003:
            raise domain.DomainError(
                "Twilio rejected the account credentials. Check TWILIO_ACCOUNT_SID and TWILIO_AUTH_TOKEN.",
                503,
            ) from exc
        if route == "VerificationCheck" and exc.code in (400, 404):
            raise domain.DomainError(
                "The code is incorrect or expired.",
                400,
            ) from exc
    except (URLError, TimeoutError, ValueError, OSError) as exc:
        logger.warning(
            "Twilio Verify request failed; channel=%s error_type=%s",
            channel,
            type(exc).__name__,
        )
    raise domain.DomainError(
        "The verification service could not complete this request. Please try again later.",
        502,
    )


def otp_digest(workspace_id, actor, channel, identifier, code):
    material = "\0".join(
        (str(workspace_id), str(actor), channel, identifier, code)
    ).encode("utf-8")
    return hmac.new(
        settings.SECRET_KEY.encode("utf-8"), material, hashlib.sha256
    ).hexdigest()


def send_development_otp(address, channel, code):
    label = "mobile" if channel == "sms" else "email"
    simulation_notice = (
        "<p>This is a development-only SMS simulation. It does not verify "
        "ownership of a real mobile number.</p>"
        if channel == "sms"
        else ""
    )
    text_notice = (
        "Development-only SMS simulation; this does not verify ownership of a real mobile number.\n"
        if channel == "sms"
        else ""
    )
    message = EmailMultiAlternatives(
        subject=f"POTLA FINANCE SOLUTIONS – Development {label.title()} OTP",
        body=(
            "POTLA FINANCE SOLUTIONS\n\n"
            f"Your {label} verification code is {code}.\n"
            "This code expires in 5 minutes. Do not share it.\n"
            + text_notice
        ),
        from_email=settings.SMTP_FROM or settings.EMAIL_HOST_USER,
        to=[address],
    )
    message.attach_alternative(
        "<p>POTLA FINANCE SOLUTIONS</p>"
        f"<p>Your {label} verification code is <strong>{code}</strong>.</p>"
        "<p>This code expires in 5 minutes. Do not share it.</p>"
        + simulation_notice,
        "text/html",
    )
    try:
        if message.send(fail_silently=False) != 1:
            raise smtplib.SMTPException("SMTP accepted no recipient.")
    except (smtplib.SMTPException, OSError) as exc:
        logger.error(
            "Development contact OTP email delivery failed; channel=%s error_type=%s",
            channel,
            type(exc).__name__,
        )
        raise domain.DomainError(
            "The development verification email could not be delivered. Check SMTP settings.",
            502,
        ) from exc


def mark_contact_send_failed(record, workspace, actor, channel):
    LoanContactVerification.objects.filter(pk=record.pk).update(
        status="failed", otp_hash=""
    )
    log_contact_event(
        workspace.pk,
        actor,
        channel,
        "Contact OTP send failed",
        "The configured contact verification provider did not accept the request.",
    )


def log_contact_event(workspace_id, actor, channel, action, detail):
    with transaction.atomic():
        workspace = Workspace.objects.select_for_update().get(pk=workspace_id)
        profile = next(
            person
            for person in workspace.data.get("profiles", [])
            if person.get("id") == actor
        )
        before = domain.digest(workspace.data)
        log(workspace, profile, action, channel, detail, before)


def contact_status(workspace, actor):
    records = {
        record.channel: record
        for record in LoanContactVerification.objects.filter(
            workspace=workspace, actor=actor
        )
    }

    def result(channel):
        record = records.get(channel)
        if not record:
            return {
                "status": "pending",
                "identifier": "",
                "verified_at": None,
            }
        if (
            record.status == "pending"
            and record.last_sent_at
            and record.last_sent_at + OTP_TTL <= timezone.now()
        ):
            record.status = "expired"
            record.otp_hash = ""
            record.save(update_fields=["status", "otp_hash", "updated_at"])
            log_contact_event(
                workspace.pk,
                actor,
                channel,
                "Contact verification expired",
                "The contact verification code expired before approval.",
            )
        verified = (
            record.status == "verified"
            and record.verified_at is not None
            and record.verified_at + OTP_TTL > timezone.now()
        )
        if record.status == "verified" and not verified:
            record.status = "expired"
            record.verified_at = None
            record.otp_hash = ""
            record.save(
                update_fields=["status", "verified_at", "otp_hash", "updated_at"]
            )
            log_contact_event(
                workspace.pk,
                actor,
                channel,
                "Contact verification expired",
                "The Twilio Verify approval exceeded the allowed application verification age.",
            )
        return {
            "status": (
                "verified"
                if verified
                else record.status
                if record.status in ("expired", "failed")
                else "pending"
            ),
            "identifier": record.identifier,
            "verified_at": record.verified_at.isoformat()
            if verified and record.verified_at
            else None,
        }

    return {"mobile": result("sms"), "email": result("email")}


def send_contact_otp(request, channel):
    workspace, actor, profile = current_customer(request)
    field = "mobile" if channel == "sms" else "email"
    identifier = normalize_contact(channel, request.data.get(field), profile)
    provider = contact_provider(channel)
    code = (
        f"{secrets.randbelow(1_000_000):06d}"
        if provider == "development"
        else ""
    )
    delivery_address = identifier if channel == "email" else str(
        profile.get("email", "")
    ).strip().lower()
    if provider == "development":
        try:
            validate_email(delivery_address)
        except ValidationError as exc:
            raise domain.DomainError(
                "A valid registered email is required for development OTP delivery."
            ) from exc
    now = timezone.now()

    with transaction.atomic():
        Workspace.objects.select_for_update().get(pk=workspace.pk)
        record = (
            LoanContactVerification.objects.select_for_update()
            .filter(workspace=workspace, actor=actor, channel=channel)
            .first()
        )
        if (
            record
            and record.identifier == identifier
            and record.status == "verified"
            and record.verified_at
            and record.verified_at + OTP_TTL > now
        ):
            return Response(
                {
                    "status": "verified",
                    "channel": channel,
                    "message": "This contact detail is already verified.",
                }
            )
        if record and record.last_sent_at:
            remaining = (
                record.last_sent_at + OTP_RESEND_COOLDOWN - now
            ).total_seconds()
            domain.require(
                remaining <= 0,
                f"Wait {max(1, int(remaining) + 1)} seconds before requesting another code.",
                429,
            )
        if not record:
            record = LoanContactVerification(
                workspace=workspace,
                actor=actor,
                channel=channel,
                identifier=identifier,
            )
        record.identifier = identifier
        record.provider = provider
        record.status = "pending"
        record.otp_hash = (
            otp_digest(workspace.pk, actor, channel, identifier, code)
            if code
            else ""
        )
        record.attempts = 0
        record.last_sent_at = now
        record.verified_at = None
        record.save()

    used_development_fallback = False
    try:
        if provider == "development":
            send_development_otp(delivery_address, channel, code)
        else:
            result = twilio_verify_request(
                "Verifications",
                {"To": identifier, "Channel": channel},
                channel,
            )
            domain.require(
                result.get("status") == "pending"
                and str(result.get("to", "")).lower() == identifier.lower(),
                "The verification request was not accepted by Twilio.",
                502,
            )
    except TwilioDevelopmentFallback:
        if settings.OTP_PROVIDER != "auto" or not settings.DEBUG:
            mark_contact_send_failed(record, workspace, actor, channel)
            raise
        try:
            require_provider_configuration("development", channel)
            if provider != "development":
                try:
                    validate_email(delivery_address)
                except ValidationError as validation_exc:
                    raise domain.DomainError(
                        "A valid registered email is required for development OTP delivery."
                    ) from validation_exc
            code = f"{secrets.randbelow(1_000_000):06d}"
            record.provider = "development"
            record.otp_hash = otp_digest(
                workspace.pk, actor, channel, identifier, code
            )
            record.attempts = 0
            record.save(update_fields=["provider", "otp_hash", "attempts", "updated_at"])
            send_development_otp(delivery_address, channel, code)
            used_development_fallback = True
            logger.info(
                "Twilio OTP unavailable; development email simulation used; channel=%s",
                channel,
            )
        except domain.DomainError:
            mark_contact_send_failed(record, workspace, actor, channel)
            raise
    except domain.DomainError:
        mark_contact_send_failed(record, workspace, actor, channel)
        raise

    if provider == "development" or used_development_fallback:
        provider = "development"
        message = (
            "Development mode: SMS is simulated; the code was sent to your registered email. This does not verify a real mobile number."
            if channel == "sms"
            else "Development mode: the email verification code was sent using configured SMTP."
        )
        audit_detail = "A development verification code was delivered by email."
    else:
        message = (
            "A verification code was sent to your mobile number."
            if channel == "sms"
            else "A verification code was sent to your email address."
        )
        audit_detail = "A contact verification was initiated through Twilio Verify."
    log_contact_event(
        workspace.pk,
        actor,
        channel,
        "Contact OTP sent",
        audit_detail,
    )
    return Response(
        {
            "status": "pending",
            "channel": channel,
            "provider": provider,
            "message": message,
        }
    )


def begin_contact_attempt(workspace, actor, channel, identifier):
    failure = None
    with transaction.atomic():
        record = (
            LoanContactVerification.objects.select_for_update()
            .filter(
                workspace=workspace,
                actor=actor,
                channel=channel,
                identifier=identifier,
            )
            .first()
        )
        domain.require(
            record and record.status == "pending" and record.last_sent_at,
            "Request a new verification code before submitting it.",
            409,
        )
        if record.last_sent_at + OTP_TTL <= timezone.now():
            record.status = "expired"
            record.otp_hash = ""
            record.save(update_fields=["status", "otp_hash", "updated_at"])
            failure = "expired"
        elif record.attempts >= MAX_ATTEMPTS:
            record.status = "failed"
            record.otp_hash = ""
            record.save(update_fields=["status", "otp_hash", "updated_at"])
            failure = "attempts"
        else:
            record.attempts += 1
            record.save(update_fields=["attempts", "updated_at"])
            attempt_count = record.attempts

    if failure:
        action = (
            "Contact verification expired"
            if failure == "expired"
            else "Contact OTP attempt limit reached"
        )
        log_contact_event(
            workspace.pk,
            actor,
            channel,
            action,
            "The contact verification could not continue.",
        )
        if failure == "expired":
            raise domain.DomainError(
                "The verification code expired. Request a new code.", 400
            )
        raise domain.DomainError(
            "Too many verification attempts. Request a new code.", 429
        )
    return attempt_count


def fail_contact_attempt(record_id, attempt_count):
    if attempt_count < MAX_ATTEMPTS:
        return
    LoanContactVerification.objects.filter(
        pk=record_id, status="pending"
    ).update(status="failed", otp_hash="")


def mark_contact_verified(record_id, identifier):
    expired = False
    with transaction.atomic():
        record = (
            LoanContactVerification.objects.select_for_update()
            .filter(pk=record_id, identifier=identifier, status="pending")
            .first()
        )
        domain.require(
            record and record.last_sent_at,
            "Request a new verification code before submitting it.",
            409,
        )
        if record.last_sent_at + OTP_TTL <= timezone.now():
            record.status = "expired"
            record.otp_hash = ""
            record.save(update_fields=["status", "otp_hash", "updated_at"])
            expired = True
        else:
            record.status = "verified"
            record.verified_at = timezone.now()
            record.otp_hash = ""
            record.save(
                update_fields=["status", "verified_at", "otp_hash", "updated_at"]
            )
    if expired:
        log_contact_event(
            record.workspace_id,
            record.actor,
            record.channel,
            "Contact verification expired",
            "The contact verification code expired before approval.",
        )
        raise domain.DomainError(
            "The verification code expired. Request a new code.", 400
        )


def verify_development_code(record, workspace, actor, channel, identifier, code):
    attempt_count = begin_contact_attempt(
        workspace, actor, channel, identifier
    )
    expired = False
    valid = False
    exhausted = False
    with transaction.atomic():
        current = (
            LoanContactVerification.objects.select_for_update()
            .filter(pk=record.pk, identifier=identifier, status="pending")
            .first()
        )
        domain.require(
            current and current.last_sent_at,
            "Request a new verification code before submitting it.",
            409,
        )
        if current.last_sent_at + OTP_TTL <= timezone.now():
            current.status = "expired"
            current.otp_hash = ""
            current.save(update_fields=["status", "otp_hash", "updated_at"])
            expired = True
        else:
            expected_hash = otp_digest(
                workspace.pk, actor, channel, identifier, code
            )
            valid = hmac.compare_digest(current.otp_hash, expected_hash)
            if valid:
                current.status = "verified"
                current.verified_at = timezone.now()
                current.otp_hash = ""
            elif attempt_count >= MAX_ATTEMPTS:
                current.status = "failed"
                current.otp_hash = ""
                exhausted = True
            current.save(
                update_fields=[
                    "status",
                    "verified_at",
                    "otp_hash",
                    "updated_at",
                ]
            )

    if expired:
        log_contact_event(
            workspace.pk,
            actor,
            channel,
            "Contact verification expired",
            "The development verification code expired before approval.",
        )
        raise domain.DomainError(
            "The verification code expired. Request a new code.", 400
        )
    if not valid:
        log_contact_event(
            workspace.pk,
            actor,
            channel,
            "Contact OTP rejected",
            "The development provider did not approve the submitted code.",
        )
        if exhausted:
            raise domain.DomainError(
                "Too many verification attempts. Request a new code.", 429
            )
        raise domain.DomainError("The code is incorrect or expired.", 400)


def verify_contact_otp(request, channel):
    workspace, actor, profile = current_customer(request)
    field = "mobile" if channel == "sms" else "email"
    identifier = normalize_contact(channel, request.data.get(field), profile)
    code = str(request.data.get("code", ""))
    domain.require(re.fullmatch(r"\d{6}", code) is not None, "Enter the 6-digit code.")
    record = LoanContactVerification.objects.filter(
        workspace=workspace, actor=actor, channel=channel, identifier=identifier
    ).first()
    domain.require(
        record and record.status == "pending" and record.last_sent_at,
        "Request a new verification code before submitting it.",
        409,
    )
    domain.require(
        record.provider in ("twilio", "development"),
        "The verification provider for this code is not supported.",
        409,
    )

    if record.provider == "development":
        domain.require(
            settings.DEBUG,
            "Development verification codes are disabled outside DEBUG mode.",
            503,
        )
        verify_development_code(
            record, workspace, actor, channel, identifier, code
        )
    else:
        require_provider_configuration("twilio", channel)
        attempt_count = begin_contact_attempt(
            workspace, actor, channel, identifier
        )
        try:
            result = twilio_verify_request(
                "VerificationCheck",
                {"To": identifier, "Code": code},
                channel,
            )
        except domain.DomainError as exc:
            fail_contact_attempt(record.pk, attempt_count)
            if exc.status == 400:
                log_contact_event(
                    workspace.pk,
                    actor,
                    channel,
                    "Contact OTP rejected",
                    "Twilio Verify did not approve the submitted code.",
                )
            raise
        if not (
            result.get("status") == "approved"
            and result.get("valid") is True
            and str(result.get("to", "")).lower() == identifier.lower()
        ):
            fail_contact_attempt(record.pk, attempt_count)
            log_contact_event(
                workspace.pk,
                actor,
                channel,
                "Contact OTP rejected",
                "Twilio Verify did not approve the submitted code.",
            )
            raise domain.DomainError("The code is incorrect or expired.", 400)
        mark_contact_verified(record.pk, identifier)

    record.refresh_from_db(fields=["verified_at"])
    domain.require(
        record.verified_at is not None,
        "The verified contact timestamp could not be recorded.",
        500,
    )
    log_contact_event(
        workspace.pk,
        actor,
        channel,
        "Contact verified",
        "The configured verification provider approved the contact.",
    )
    return Response(
        {
            "status": "verified",
            "channel": channel,
            "verified_at": record.verified_at.isoformat(),
            "message": (
                "Your mobile number is verified."
                if channel == "sms"
                else "Your email address is verified."
            ),
        }
    )


class ContactVerification(Resource):
    throttle_scope = "contact_otp"

    def get(self, request):
        workspace, actor, _profile = current_customer(request)
        return Response(contact_status(workspace, actor))

    def post(self, request, operation):
        domain.require(
            operation in ("send-sms", "verify-sms", "send-email", "verify-email"),
            "Unknown contact verification operation.",
            404,
        )
        channel = "sms" if operation.endswith("sms") else "email"
        if operation.startswith("send-"):
            return send_contact_otp(request, channel)
        return verify_contact_otp(request, channel)
