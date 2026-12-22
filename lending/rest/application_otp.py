"""Email OTP gate for customer-originated loan applications."""

import base64
import hashlib
import hmac
import json
import logging
import math
import re
import secrets
import smtplib
import time
import uuid
from datetime import date, timedelta
from email.mime.image import MIMEImage

from django.core.exceptions import ValidationError
from django.core.mail import EmailMultiAlternatives
from django.core.validators import validate_email
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from django.conf import settings
from django.db import transaction
from django.template import TemplateDoesNotExist
from django.template.loader import render_to_string
from django.utils import timezone
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle

from .. import domain
from ..models import LoanApplicationVerification, LoanContactVerification, Workspace
from .api import Resource
from .serializers import LoanInput, clean

OTP_TTL = timedelta(minutes=5)
RESEND_COOLDOWN = timedelta(seconds=45)
MAX_ATTEMPTS = 5
logger = logging.getLogger(__name__)


def smtp_configured():
    missing = [
        name
        for name, value in (
            ("EMAIL_HOST", settings.EMAIL_HOST),
            ("EMAIL_HOST_USER", settings.EMAIL_HOST_USER),
            ("EMAIL_HOST_PASSWORD", settings.EMAIL_HOST_PASSWORD),
            ("DEFAULT_FROM_EMAIL", settings.SMTP_FROM),
        )
        if not value
    ]
    if missing:
        logger.error(
            "Application SMTP delivery is not configured; missing=%s",
            ",".join(missing),
        )
    domain.require(
        not missing,
        "Email delivery is temporarily unavailable. Please try again later or contact Customer Support.",
        503,
    )
    return True


def send_branded_email(address, subject, template_name, context, message_key):
    smtp_configured()
    try:
        validate_email(address)
    except ValidationError as exc:
        raise domain.DomainError(
            "The registered email address is invalid. Update your account email and try again."
        ) from exc

    logo_path = settings.BASE_DIR / "static" / "workspace" / "potla-logo.png"
    context["has_logo"] = logo_path.is_file()
    plain_body = render_to_string(f"emails/{template_name}.txt", context)
    html_body = render_to_string(f"emails/{template_name}.html", context)
    message_id = f"<{message_key}@potla-finance-solutions>"

    for attempt in range(2):
        message = EmailMultiAlternatives(
            subject,
            plain_body,
            settings.SMTP_FROM,
            [address],
            headers={"Message-ID": message_id},
        )
        message.attach_alternative(html_body, "text/html")
        if logo_path.is_file():
            with logo_path.open("rb") as logo_file:
                logo = MIMEImage(logo_file.read(), _subtype="png")
            logo.add_header("Content-ID", "<potla-logo>")
            logo.add_header("Content-Disposition", "inline", filename="potla-logo.png")
            message.attach(logo)

        try:
            if EmailMultiAlternatives.send(message, fail_silently=False) != 1:
                raise smtplib.SMTPException("SMTP accepted no recipient.")
            logger.info("POTLA application email sent.")
            return
        except smtplib.SMTPAuthenticationError as exc:
            logger.error("SMTP authentication failed during application email delivery.")
            raise domain.DomainError(
                "The email service could not authenticate. Please try again later or contact Customer Support.",
                502,
            ) from exc
        except smtplib.SMTPRecipientsRefused as exc:
            logger.warning("SMTP refused the registered application email recipient.")
            raise domain.DomainError(
                "We could not deliver to your registered email address. Check it or contact Customer Support.",
                502,
            ) from exc
        except (smtplib.SMTPException, OSError) as exc:
            smtp_code = getattr(exc, "smtp_code", None)
            temporary = isinstance(exc, (smtplib.SMTPServerDisconnected, OSError)) or (
                isinstance(exc, smtplib.SMTPResponseException)
                and smtp_code is not None
                and 400 <= smtp_code < 500
            )
            if temporary and attempt == 0:
                time.sleep(0.25)
                continue
            logger.error(
                "SMTP application email delivery failed; error_type=%s smtp_code=%s",
                type(exc).__name__,
                smtp_code,
            )
            raise domain.DomainError(
                "Email delivery failed. Please try again later.", 502
            ) from exc


def application_email_context(record, **extra):
    profile = next(
        (
            person
            for person in record.workspace.data.get("profiles", [])
            if person.get("id") == record.actor
        ),
        None,
    )
    domain.require(profile, "Customer profile is not available.", 404)
    return {
        "customer_name": profile.get("name") or "Customer",
        "application_reference": record.application_reference,
        "expiry_minutes": int(OTP_TTL.total_seconds() // 60),
        "support_contact": settings.POTLA_CUSTOMER_SUPPORT,
        "support_email": settings.POTLA_OFFICIAL_EMAIL,
        **extra,
    }


def send_application_otp(record, code):
    send_branded_email(
        record.email,
        "POTLA FINANCE SOLUTIONS – Vehicle Loan Application Email Verification",
        "application_otp",
        application_email_context(record, otp=code),
        f"application-otp-{record.pk}-{record.otp_hash[:16]}",
    )


def send_application_confirmation(verification_id):
    with transaction.atomic():
        record = (
            LoanApplicationVerification.objects.select_for_update()
            .select_related("workspace")
            .get(pk=verification_id)
        )
        if (
            record.status != "submitted"
            or not record.confirmation_email_pending
            or record.confirmation_email_sent_at
        ):
            return bool(record.confirmation_email_sent_at)
        context = application_email_context(
            record,
            submitted_at=timezone.localtime(record.updated_at).strftime(
                "%d %B %Y, %I:%M %p"
            ),
        )
        try:
            send_branded_email(
                record.email,
                "POTLA FINANCE SOLUTIONS – Loan Application Submitted Successfully",
                "application_submitted",
                context,
                f"application-submitted-{record.pk}",
            )
        except (domain.DomainError, TemplateDoesNotExist, OSError) as exc:
            logger.warning(
                "Application confirmation email failed; error_type=%s",
                type(exc).__name__,
            )
            return False
        record.confirmation_email_pending = False
        record.confirmation_email_sent_at = timezone.now()
        record.save(
            update_fields=[
                "confirmation_email_pending",
                "confirmation_email_sent_at",
                "updated_at",
            ]
        )
        return True


def schedule_confirmation_email(record, response_data):
    def deliver_after_commit():
        sent = send_application_confirmation(record.pk)
        response_data["confirmation_email_sent"] = sent
        response_data["message"] = (
            "Your application has been submitted and a confirmation email has been sent."
            if sent
            else "Your application has been submitted, but the confirmation email could not be sent. You can check the application in your portal."
        )

    transaction.on_commit(deliver_after_commit)


def normalize_indian_mobile(value):
    phone = re.sub(r"[\s()-]", "", str(value or ""))
    if re.fullmatch(r"[6-9]\d{9}", phone):
        return "+91" + phone
    if re.fullmatch(r"\+91[6-9]\d{9}", phone):
        return phone
    return ""


def encrypt_payload(record_id, payload):
    key = hashlib.sha256(
        ("loan-application-pending:" + settings.SECRET_KEY).encode("utf-8")
    ).digest()
    nonce = secrets.token_bytes(12)
    plaintext = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode(
        "utf-8"
    )
    ciphertext = AESGCM(key).encrypt(nonce, plaintext, record_id.bytes)
    return base64.urlsafe_b64encode(nonce + ciphertext).decode("ascii")


def decrypt_payload(record):
    key = hashlib.sha256(
        ("loan-application-pending:" + settings.SECRET_KEY).encode("utf-8")
    ).digest()
    raw = base64.urlsafe_b64decode(record.payload_ciphertext.encode("ascii"))
    try:
        plaintext = AESGCM(key).decrypt(raw[:12], raw[12:], record.pk.bytes)
        return json.loads(plaintext.decode("utf-8"))
    except (InvalidTag, UnicodeDecodeError, json.JSONDecodeError):
        raise domain.DomainError(
            "The pending application could not be recovered securely. Please start again.",
            500,
        )


def otp_digest(record, code):
    return hmac.new(
        settings.SECRET_KEY.encode("utf-8"),
        (str(record.pk) + ":" + code).encode("ascii"),
        hashlib.sha256,
    ).hexdigest()


def masked_email(address):
    local, _, host = address.rpartition("@")
    return f"{local[:1]}***@{host}"


def verification_result(record, message=None):
    now = timezone.now()
    resend_after = 0
    if record.last_sent_at:
        resend_after = max(
            0,
            math.ceil(
                (record.last_sent_at + RESEND_COOLDOWN - now).total_seconds()
            ),
        )
    return {
        "verification_id": str(record.pk),
        "status": record.status,
        "email": masked_email(record.email),
        "expires_at": record.expires_at.isoformat(),
        "resend_after_seconds": resend_after,
        "message": message
        or {
            "pending": "An OTP has been sent to your registered email address.",
            "delivery_failed": (
                "We couldn't send the verification code. Please try again later "
                "or contact Customer Support."
            ),
            "expired": "The previous OTP expired. Resend a new code to continue.",
        }.get(record.status, "Continue email verification."),
    }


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
        not workspace.demo, "Loan applications are unavailable in demo mode.", 403
    )
    return workspace, actor, profile


def customer_email(profile):
    address = str(profile.get("email", "")).strip().lower()
    try:
        validate_email(address)
    except ValidationError:
        raise domain.DomainError(
            "Add a valid email address to your profile before applying."
        )
    return address


def validate_application(workspace, payload):
    required = {
        "fatherName": "father or spouse name",
        "dateOfBirth": "date of birth",
        "panNumber": "PAN number",
        "residentialAddress": "residential address",
        "state": "state",
        "district": "district",
        "city": "city or town",
        "pincode": "PIN code",
        "vehicleCondition": "vehicle condition",
        "vehicleCategory": "vehicle category",
        "vehicleManufacturer": "vehicle manufacturer",
        "vehicleModel": "vehicle model",
    }
    for key, label in required.items():
        domain.require(
            str(payload.get(key, "")).strip(),
            f"Enter your {label}.",
        )
    try:
        birth_date = date.fromisoformat(payload["dateOfBirth"])
    except ValueError:
        raise domain.DomainError("Enter a valid date of birth.")
    domain.require(
        birth_date.isoformat() == payload["dateOfBirth"]
        and birth_date < timezone.localdate(),
        "Enter a valid date of birth.",
    )
    domain.require(
        re.fullmatch(r"\d{6}", payload["pincode"]) is not None,
        "Enter a valid 6-digit PIN code.",
    )
    domain.require(
        payload["vehicleCondition"] in ("New", "Used"),
        "Choose a valid vehicle condition.",
    )
    domain.require(
        payload["vehicleCategory"]
        in (
            "Two-Wheeler",
            "Three-Wheeler",
            "Four-Wheeler",
            "Light Commercial Vehicle",
            "Heavy Commercial Vehicle",
            "Goods Transport Vehicle",
            "Passenger Commercial Vehicle",
            "Electric Vehicle",
        ),
        "Choose a valid vehicle category.",
    )
    product = next(
        (
            item
            for item in workspace.data.get("products", [])
            if item.get("id") == payload.get("product")
        ),
        None,
    )
    domain.require(
        product
        and product.get("active")
        and product.get("category") == "POTLA Auto Loan"
        and payload.get("consent") is True,
        "Select an active vehicle loan product and accept the declaration.",
    )
    domain.number(payload.get("amount"), product["min"], product["max"], "Amount")
    domain.number(
        payload.get("tenure"),
        product["minTerm"],
        product["maxTerm"],
        "Tenure",
    )
    domain.require(
        len(str(payload.get("employer", "")).strip()) >= 2,
        "Enter your employer or business.",
    )


def refresh_expiry(record):
    if record.status == "pending" and record.expires_at <= timezone.now():
        record.status = "expired"
        record.otp_hash = ""
        record.save(update_fields=["status", "otp_hash", "updated_at"])
    return record


def deliver_new_otp(record):
    code = f"{secrets.randbelow(1_000_000):06d}"
    now = timezone.now()
    record.otp_hash = otp_digest(record, code)
    record.attempts = 0
    record.status = "pending"
    record.expires_at = now + OTP_TTL
    record.last_sent_at = now
    record.save(
        update_fields=[
            "otp_hash",
            "attempts",
            "status",
            "expires_at",
            "last_sent_at",
            "updated_at",
        ]
    )
    try:
        send_application_otp(record, code)
    except (domain.DomainError, TemplateDoesNotExist, OSError) as exc:
        record.otp_hash = ""
        record.status = "delivery_failed"
        record.last_sent_at = None
        record.save(
            update_fields=["otp_hash", "status", "last_sent_at", "updated_at"]
        )
        if isinstance(exc, domain.DomainError):
            raise
        logger.error(
            "Application OTP email failed; error_type=%s",
            type(exc).__name__,
        )
        raise domain.DomainError(
            "Email delivery failed. Please try again later.", 502
        ) from exc


class ApplicationVerificationPending(Resource):
    throttle_scope = "application_otp"

    def get(self, request):
        workspace, actor, _profile = current_customer(request)
        records = LoanApplicationVerification.objects.filter(
            workspace=workspace,
            actor=actor,
            status__in=("pending", "delivery_failed", "expired"),
        ).order_by("-created_at")
        record = records.first()
        if not record:
            return Response({"pending": False})
        record = refresh_expiry(record)
        return Response({"pending": True, **verification_result(record)})


class ApplicationSubmission(Resource):
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "application_otp"

    def post(self, request):
        workspace, actor, profile = current_customer(request)
        payload = clean(LoanInput, request.data)
        phone = normalize_indian_mobile(payload.get("mobile"))
        domain.require(
            phone,
            "Enter a valid Indian mobile number for your application.",
        )
        email = customer_email(profile)
        requested_email = str(payload.get("email") or email).strip().lower()
        domain.require(
            requested_email == email,
            "The application email must match your registered account email.",
            403,
        )
        validate_application(workspace, payload)
        raw_submission_id = str(request.data.get("submission_id", ""))
        try:
            submission_id = uuid.UUID(raw_submission_id)
        except (ValueError, TypeError, AttributeError):
            raise domain.DomainError("A valid application submission identifier is required.")

        existing = LoanApplicationVerification.objects.filter(
            workspace=workspace, actor=actor, submission_id=submission_id
        ).first()
        if existing and existing.status == "submitted":
            return Response(
                {
                    "status": "submitted",
                    "application_reference": existing.application_reference,
                    "message": "This application has already been submitted.",
                }
            )

        payload["mobile"] = phone
        payload["email"] = email
        now = timezone.now()

        with transaction.atomic():
            Workspace.objects.select_for_update().get(pk=workspace.pk)
            existing = LoanApplicationVerification.objects.select_for_update().filter(
                workspace=workspace, actor=actor, submission_id=submission_id
            ).first()
            if existing and existing.status == "submitted":
                return Response(
                    {
                        "status": existing.status,
                        "application_reference": existing.application_reference,
                        "message": "This application has already been submitted.",
                    }
                )
            mobile_verification = (
                LoanContactVerification.objects.select_for_update()
                .filter(
                    workspace=workspace,
                    actor=actor,
                    channel="sms",
                    identifier=phone,
                    status="verified",
                )
                .first()
            )
            domain.require(
                mobile_verification,
                "Verify the current application mobile number before submitting.",
                403,
            )
            domain.require(
                mobile_verification.verified_at
                and mobile_verification.verified_at > now - OTP_TTL,
                "Mobile verification expired. Verify your mobile number again before submitting.",
                403,
            )
            email_verification = (
                LoanContactVerification.objects.select_for_update()
                .filter(
                    workspace=workspace,
                    actor=actor,
                    channel="email",
                    identifier=email,
                    status="verified",
                )
                .first()
            )
            domain.require(
                email_verification,
                "Verify your registered email address before submitting.",
                403,
            )
            domain.require(
                email_verification.verified_at
                and email_verification.verified_at > now - OTP_TTL,
                "Email verification expired. Verify your email address again before submitting.",
                403,
            )
            LoanApplicationVerification.objects.select_for_update().filter(
                workspace=workspace,
                actor=actor,
                status__in=("pending", "delivery_failed"),
            ).exclude(submission_id=submission_id).update(
                status="failed", otp_hash="", payload_ciphertext=""
            )
            reference = (
                existing.application_reference
                if existing and existing.application_reference
                else domain.ref("LN")
            )
            result = self.act(
                request,
                "apply",
                payload,
                application_reference=reference,
            )
            updated_workspace = Workspace.objects.select_for_update().get(
                pk=workspace.pk
            )
            updated_profile = next(
                person
                for person in updated_workspace.data.get("profiles", [])
                if person.get("id") == actor
            )
            updated_profile["mobile"] = phone
            updated_profile["mobileVerified"] = True
            updated_profile["verified"] = True
            updated_workspace.save(update_fields=["data"])
            record = existing or LoanApplicationVerification(
                workspace=workspace,
                actor=actor,
                submission_id=submission_id,
                mobile=phone,
                email=email,
                expires_at=now + OTP_TTL,
            )
            record.mobile = phone
            record.email = email
            record.application_reference = result["reference"]
            record.payload_ciphertext = ""
            record.otp_hash = ""
            record.status = "submitted"
            record.confirmation_email_pending = True
            record.save()
            response_data = {
                "status": "submitted",
                "application_reference": record.application_reference,
            }
            schedule_confirmation_email(record, response_data)
            return Response(response_data, status=201)


class ApplicationVerificationStatus(Resource):
    throttle_scope = "application_otp"

    def get(self, request, verification_id):
        workspace, actor, _profile = current_customer(request)
        record = LoanApplicationVerification.objects.filter(
            pk=verification_id, workspace=workspace, actor=actor
        ).first()
        domain.require(record, "Pending application verification not found.", 404)
        refresh_expiry(record)
        result = verification_result(record)
        if record.status == "submitted":
            result["application_reference"] = record.application_reference
            result["confirmation_email_sent"] = (
                send_application_confirmation(record.pk)
                if record.confirmation_email_pending
                else bool(record.confirmation_email_sent_at)
            )
        return Response(result)

    def post(self, request, verification_id, operation):
        workspace, actor, _profile = current_customer(request)
        if operation == "change-email":
            with transaction.atomic():
                record = (
                    LoanApplicationVerification.objects.select_for_update()
                    .filter(pk=verification_id, workspace=workspace, actor=actor)
                    .first()
                )
                domain.require(record, "Pending application verification not found.", 404)
                refresh_expiry(record)
                domain.require(
                    record.status in ("pending", "delivery_failed", "expired"),
                    "The registered email cannot be changed after submission.",
                    409,
                )
                address = str(request.data.get("email", "")).strip().lower()
                try:
                    validate_email(address)
                except ValidationError as exc:
                    raise domain.DomainError(
                        "Enter a valid email address.", 400
                    ) from exc
                workspace = Workspace.objects.select_for_update().get(pk=workspace.pk)
                profile = next(
                    person
                    for person in workspace.data.get("profiles", [])
                    if person.get("id") == actor
                )
                profile["email"] = address
                profile["verified"] = False
                workspace.save(update_fields=["data"])
                record.email = address
                record.otp_hash = ""
                record.attempts = 0
                record.status = "delivery_failed"
                record.last_sent_at = None
                record.save(
                    update_fields=[
                        "email",
                        "otp_hash",
                        "attempts",
                        "status",
                        "last_sent_at",
                        "updated_at",
                    ]
                )
            deliver_new_otp(record)
            return Response(
                verification_result(
                    record,
                    "A verification code has been sent to your changed email address.",
                )
            )
        if operation == "resend":
            with transaction.atomic():
                record = (
                    LoanApplicationVerification.objects.select_for_update()
                    .filter(pk=verification_id, workspace=workspace, actor=actor)
                    .first()
                )
                domain.require(
                    record, "Pending application verification not found.", 404
                )
                refresh_expiry(record)
                domain.require(
                    record.status in ("pending", "delivery_failed", "expired"),
                    "This application cannot request another OTP.",
                    409,
                )
                if record.last_sent_at:
                    remaining = (
                        (
                            record.last_sent_at + RESEND_COOLDOWN - timezone.now()
                        ).total_seconds()
                    )
                    if remaining > 0:
                        domain.require(
                            False,
                            f"Wait {max(1, math.ceil(remaining))} seconds before requesting another OTP.",
                            429,
                        )
                record.otp_hash = ""
                record.status = "delivery_failed"
                record.last_sent_at = timezone.now()
                record.save(
                    update_fields=["otp_hash", "status", "last_sent_at", "updated_at"]
                )
            deliver_new_otp(record)
            return Response(
                verification_result(
                    record, "A new OTP has been sent to your registered email address."
                )
            )

        domain.require(operation == "verify", "Unknown verification operation.", 404)
        with transaction.atomic():
            record = (
                LoanApplicationVerification.objects.select_for_update()
                .filter(pk=verification_id, workspace=workspace, actor=actor)
                .first()
            )
            domain.require(record, "Pending application verification not found.", 404)
            refresh_expiry(record)
            if record.status == "submitted":
                response_data = {
                    "status": record.status,
                    "application_reference": record.application_reference,
                }
                if record.confirmation_email_pending:
                    schedule_confirmation_email(record, response_data)
                else:
                    response_data.update(
                        {
                            "confirmation_email_sent": bool(
                                record.confirmation_email_sent_at
                            ),
                            "message": "This application has already been submitted.",
                        }
                    )
                return Response(response_data)
            if record.status != "pending" or record.expires_at <= timezone.now():
                return Response(
                    {
                        "error": (
                            "The OTP has expired. Request a new one to continue."
                        )
                    },
                    status=400,
                )
            code = str(request.data.get("code", ""))
            domain.require(
                re.fullmatch(r"\d{6}", code) is not None,
                "Enter the 6-digit OTP.",
            )
            if not hmac.compare_digest(record.otp_hash, otp_digest(record, code)):
                record.attempts += 1
                if record.attempts >= MAX_ATTEMPTS:
                    record.status = "failed"
                    record.otp_hash = ""
                record.save(
                    update_fields=["attempts", "status", "otp_hash", "updated_at"]
                )
                if record.status == "failed":
                    return Response(
                        {
                            "error": (
                                "Maximum OTP attempts reached. Submit the application "
                                "again to restart verification."
                            )
                        },
                        status=429,
                    )
                return Response({"error": "The OTP is incorrect."}, status=400)

            payload = decrypt_payload(record)
            domain.require(
                normalize_indian_mobile(payload.get("mobile")) == record.mobile,
                "The pending application mobile number could not be verified securely.",
                409,
            )
            result = self.act(
                request,
                "apply",
                payload,
                application_reference=record.application_reference,
            )
            workspace = Workspace.objects.select_for_update().get(pk=workspace.pk)
            profile = next(
                person
                for person in workspace.data.get("profiles", [])
                if person.get("id") == actor
            )
            mobile_was_changed = profile.get("mobile") != record.mobile
            profile["mobile"] = record.mobile
            profile["verified"] = True
            if mobile_was_changed:
                profile["mobileVerified"] = False
            workspace.save(update_fields=["data"])
            record.status = "submitted"
            record.application_reference = result["reference"]
            record.payload_ciphertext = ""
            record.otp_hash = ""
            record.confirmation_email_pending = True
            record.save(
                update_fields=[
                    "status",
                    "application_reference",
                    "payload_ciphertext",
                    "otp_hash",
                    "confirmation_email_pending",
                    "updated_at",
                ]
            )
            response_data = {
                "status": "submitted",
                "application_reference": record.application_reference,
            }
            schedule_confirmation_email(record, response_data)
            return Response(response_data)
