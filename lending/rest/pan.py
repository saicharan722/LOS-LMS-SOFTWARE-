import hashlib
import re
import secrets
import smtplib
from datetime import timedelta

from django.conf import settings
from django.core.mail import send_mail
from django.contrib.auth.hashers import check_password, make_password
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import APIException
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView
from rest_framework.authentication import SessionAuthentication

from .. import authentication, domain
from ..models import (
    AuditEvent,
    Membership,
    PanCheckChallenge,
    PanDuplicateReview,
    PanIdentity,
    PanCheckChallenge,
    SalesLead,
)
from .serializers import (
    PanCheckInput,
    PanReviewResolutionInput,
    PanVerifyInput,
    clean,
)


class PanEmailUnavailable(APIException):
    status_code = 503
    default_code = "email_unavailable"


class PanCheck(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "pan_check"

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        SessionAuthentication().enforce_csrf(request)

    def post(self, request):
        body = clean(PanCheckInput, request.data)
        pan_hash = authentication.pan_digest(body["pan_number"])
        existing = PanIdentity.objects.select_related(
            "membership__user", "membership__workspace", "sales_lead__workspace"
        ).filter(pan_digest=pan_hash).filter(
            Q(membership__workspace__demo=False)
            | Q(sales_lead__workspace__demo=False)
        ).first()
        lead = (
            SalesLead.objects.filter(
                pan_lookup=pan_hash, workspace__demo=False
            )
            .order_by("-updated_at", "-pk")
            .first()
            if not existing
            else None
        )
        recipient = (
            existing.membership.user.email
            if existing and existing.membership_id
            else existing.sales_lead.email
            if existing
            else lead.email
            if lead
            else body["email"]
        )
        if not recipient:
            raise PanEmailUnavailable(
                "Email verification is unavailable for this record. Contact Customer Support."
            )
        code = str(secrets.randbelow(900000) + 100000)
        try:
            with transaction.atomic():
                challenge = PanCheckChallenge.objects.create(
                    pan_digest=pan_hash,
                    email=body["email"].lower(),
                    digest=make_password(code),
                    expires=timezone.now() + timedelta(minutes=10),
                )
                sent = send_mail(
                    "Your POTLA identity verification code",
                    f"Your single-use code is {code}. It expires in 10 minutes. Do not share it.",
                    settings.DEFAULT_FROM_EMAIL,
                    [recipient],
                    fail_silently=False,
                )
                if sent != 1:
                    raise smtplib.SMTPException("Verification email was not accepted.")
        except (smtplib.SMTPException, OSError) as exc:
            raise PanEmailUnavailable(
                "Email verification is temporarily unavailable. Contact Customer Support."
            ) from exc
        return Response(
            {
                "challenge": str(challenge.id),
                "message": "If the details can be verified, a code has been sent to the registered or supplied email address.",
            }
        )


class PanVerify(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "pan_verify"

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        SessionAuthentication().enforce_csrf(request)

    def post(self, request):
        body = clean(PanVerifyInput, request.data)
        with transaction.atomic():
            challenge = (
                PanCheckChallenge.objects.select_for_update()
                .filter(id=body["challenge"])
                .first()
            )
            if (
                not challenge
                or challenge.expires <= timezone.now()
                or challenge.attempts >= 5
                or challenge.verified_at
            ):
                return Response(
                    {"error": "Code expired. Request a new one."}, status=400
                )
            if not check_password(body["code"], challenge.digest):
                challenge.attempts += 1
                challenge.save(update_fields=["attempts"])
                return Response({"error": "Incorrect verification code."}, status=400)
            challenge.verified_at = timezone.now()
            challenge.save(update_fields=["verified_at"])
            identity = (
                PanIdentity.objects.select_related(
                    "membership__user",
                    "membership__workspace",
                    "sales_lead__workspace",
                )
                .filter(pan_digest=challenge.pan_digest)
                .filter(
                    Q(membership__workspace__demo=False)
                    | Q(sales_lead__workspace__demo=False)
                )
                .first()
            )
            if identity and identity.membership_id:
                membership = identity.membership
                workspace = membership.workspace
                customer = next(
                    (
                        profile
                        for profile in workspace.data.get("profiles", [])
                        if profile.get("id") == membership.actor
                    ),
                    {},
                )
                return Response(
                    {
                        "exists": True,
                        "duplicate_customer_id": membership.actor,
                        "masked_customer_name": _mask_name(customer.get("name", "")),
                        "masked_mobile_number": _mask_mobile(customer.get("mobile", "")),
                        "registration_date": membership.user.date_joined.date().isoformat(),
                        "customer_status": (
                            "Active"
                            if customer.get("active", True) and membership.user.is_active
                            else "Inactive"
                        ),
                        "can_login": True,
                    }
                )
            lead = (
                identity.sales_lead
                if identity and identity.sales_lead_id
                else SalesLead.objects.filter(
                    pan_lookup=challenge.pan_digest, workspace__demo=False
                ).order_by("-updated_at", "-pk").first()
            )
            if not lead:
                return Response(
                    {
                        "exists": False,
                        "registration_token": str(challenge.id),
                        "message": "PAN is available for registration.",
                    }
                )
            return Response(
                {
                    "exists": True,
                    "duplicate_customer_id": f"POTLA-PROSPECT-{lead.pk}",
                    "masked_customer_name": _mask_name(lead.name),
                    "masked_mobile_number": _mask_mobile(lead.mobile),
                    "registration_date": lead.created_at.date().isoformat(),
                    "customer_status": f"Prospect — {lead.get_status_display()}",
                    "can_login": False,
                }
            )


class PanDuplicateReviews(APIView):
    def get(self, request):
        membership, role = _membership_role(request)
        domain.require(
            role in _REVIEWER_ROLES,
            "You are not authorized to review duplicate-customer requests.",
            403,
        )
        reviews = (
            PanDuplicateReview.objects.filter(
                Q(customer__workspace=membership.workspace)
                | Q(sales_lead__workspace=membership.workspace)
            ).select_related(
                "customer__user",
                "sales_lead",
                "raised_by__user",
                "reviewed_by__user",
            )
            .order_by("-created_at")
        )
        return Response({"results": [_review_data(review) for review in reviews[:100]]})

    def post(self, request):
        membership, role = _membership_role(request)
        domain.require(
            role == "Customer Support Executive",
            "Only Customer Support Executives may raise duplicate-customer reviews.",
            403,
        )
        customer_id = str(request.data.get("customer_id", "")).strip()
        reason = str(request.data.get("reason", "")).strip()
        domain.require(2 <= len(customer_id) <= 80, "Enter a valid customer ID.")
        domain.require(10 <= len(reason) <= 2000, "Enter a review reason.")
        domain.require(
            not re.search(r"\b[A-Z]{5}\d{4}[A-Z]\b", reason, re.IGNORECASE),
            "Do not include PAN values in review reasons.",
        )
        identity = (
            PanIdentity.objects.select_related(
                "membership__workspace", "sales_lead__workspace"
            )
            .filter(
                membership__workspace=membership.workspace,
                membership__actor=customer_id,
            )
            .first()
        )
        if identity:
            target_customer = identity.membership
            target_lead = None
        else:
            lead_id = customer_id.removeprefix("POTLA-PROSPECT-")
            target_lead = (
                SalesLead.objects.filter(
                    workspace=membership.workspace, pk=lead_id
                ).first()
                if lead_id.isdigit()
                else None
            )
            target_customer = None
        domain.require(target_customer or target_lead, "Customer not found.", 404)
        try:
            with transaction.atomic():
                review = PanDuplicateReview.objects.create(
                    customer=target_customer,
                    sales_lead=target_lead,
                    raised_by=membership,
                    reason=reason,
                )
                _audit_review(
                    membership,
                    target_customer or target_lead,
                    "PAN duplicate review requested",
                    "",
                    reason,
                )
        except IntegrityError:
            return Response(
                {
                    "error": "A duplicate-customer review is already pending for this customer."
                },
                status=409,
            )
        return Response(_review_data(review), status=201)


class PanDuplicateReviewDetail(APIView):
    def post(self, request, review_id):
        membership, role = _membership_role(request)
        domain.require(
            role in _REVIEWER_ROLES,
            "You are not authorized to review duplicate-customer requests.",
            403,
        )
        body = clean(PanReviewResolutionInput, request.data)
        resolution = body["resolution"]
        note = body["resolution_note"].strip()
        domain.require(10 <= len(note) <= 2000, "Enter a resolution note.")
        with transaction.atomic():
            review = (
                PanDuplicateReview.objects.select_for_update()
                .filter(
                    pk=review_id,
                    status="pending",
                )
                .filter(
                    Q(customer__workspace=membership.workspace)
                    | Q(sales_lead__workspace=membership.workspace)
                )
                .first()
            )
            domain.require(review, "Pending review not found.", 404)
            audit_current = resolution + ":" + note
            if resolution == "data_correction":
                domain.require(
                    body["kyc_verified"],
                    "Confirm approved KYC verification before correcting PAN data.",
                    403,
                )
                new_pan = body.get("new_pan_number", "")
                token = body.get("correction_token")
                domain.require(
                    new_pan and token,
                    "Provide the corrected PAN and its verified email challenge.",
                )
                new_digest = authentication.pan_digest(new_pan)
                if review.customer_id:
                    old_identity = PanIdentity.objects.select_for_update().filter(
                        membership=review.customer
                    ).first()
                    domain.require(
                        old_identity,
                        "Customer PAN identity is not available for correction.",
                        409,
                    )
                    target_email = review.customer.user.email.lower()
                    target_lead = None
                else:
                    target_lead = SalesLead.objects.select_for_update().get(
                        pk=review.sales_lead_id
                    )
                    old_identity = PanIdentity.objects.select_for_update().filter(
                        sales_lead=target_lead
                    ).first()
                    target_email = target_lead.email.lower()
                old_digest = (
                    old_identity.pan_digest
                    if old_identity
                    else target_lead.pan_lookup
                    if target_lead
                    else ""
                )
                domain.require(
                    new_digest != old_digest,
                    "The corrected PAN must differ from the current PAN.",
                )
                challenge = PanCheckChallenge.objects.select_for_update().filter(
                    id=token,
                    pan_digest=new_digest,
                    email=target_email,
                    verified_at__isnull=False,
                    used_at__isnull=True,
                    expires__gt=timezone.now(),
                ).first()
                domain.require(
                    challenge,
                    "Verify the corrected PAN using the customer's registered email.",
                    403,
                )
                domain.require(
                    not PanIdentity.objects.filter(pan_digest=new_digest).exists(),
                    "The corrected PAN is already associated with another record.",
                    409,
                )
                lead_matches = SalesLead.objects.filter(
                    pan_lookup=new_digest, workspace__demo=False
                )
                if target_lead:
                    lead_matches = lead_matches.exclude(pk=target_lead.pk)
                domain.require(
                    not lead_matches.exists(),
                    "The corrected PAN is already associated with another prospect.",
                    409,
                )
                if old_identity:
                    try:
                        with transaction.atomic():
                            old_identity.pan_digest = new_digest
                            old_identity.save(update_fields=["pan_digest"])
                    except IntegrityError as exc:
                        raise domain.DomainError(
                            "The corrected PAN is already associated with another record.",
                            409,
                        ) from exc
                if target_lead:
                    target_lead.pan_lookup = new_digest
                    target_lead.pan_last4 = new_pan[-4:]
                    target_lead.save(update_fields=["pan_lookup", "pan_last4", "updated_at"])
                challenge.used_at = timezone.now()
                challenge.save(update_fields=["used_at"])
                audit_current += ":" + old_digest + ":" + new_digest
            review.status = "resolved"
            review.resolution = resolution
            review.resolution_note = note
            review.reviewed_by = membership
            review.reviewed_at = timezone.now()
            review.save(
                update_fields=[
                    "status",
                    "resolution",
                    "resolution_note",
                    "reviewed_by",
                    "reviewed_at",
                ]
            )
            _audit_review(
                membership,
                review.customer or review.sales_lead,
                "PAN duplicate review resolved",
                review.reason,
                audit_current,
            )
        return Response(_review_data(review))


_REVIEWER_ROLES = {
    "Administrator",
    "Super Administrator",
    "System Administrator",
    "Compliance Officer",
}


def _membership_role(request):
    membership = Membership.objects.select_related("workspace").get(user=request.user)
    profile = next(
        (
            item
            for item in membership.workspace.data.get("profiles", [])
            if item.get("id") == membership.actor
        ),
        {},
    )
    return membership, profile.get("role", "")


def _mask_name(name):
    parts = str(name).strip().split()
    if not parts:
        return "Customer"
    return " ".join(
        part[0].upper() + "*" * max(3, len(part) - 1) for part in parts[:3]
    )


def _mask_mobile(mobile):
    digits = "".join(character for character in str(mobile) if character.isdigit())
    return "*" * max(0, len(digits) - 4) + digits[-4:] if digits else ""


def _review_data(review):
    return {
        "id": review.pk,
        "customer_id": (
            review.customer.actor
            if review.customer_id
            else f"POTLA-PROSPECT-{review.sales_lead_id}"
        ),
        "raised_by": review.raised_by.actor,
        "reason": review.reason,
        "status": review.status,
        "resolution": review.resolution,
        "resolution_note": review.resolution_note,
        "reviewed_by": review.reviewed_by.actor if review.reviewed_by_id else "",
        "created_at": review.created_at.isoformat(),
        "reviewed_at": review.reviewed_at.isoformat() if review.reviewed_at else "",
    }


def _audit_review(actor, customer, action, previous, current):
    AuditEvent.objects.create(
        workspace=actor.workspace,
        actor=actor.actor,
        action=action,
        target=customer.actor if isinstance(customer, Membership) else f"POTLA-PROSPECT-{customer.pk}",
        before_hash=hashlib.sha256(previous.encode("utf-8")).hexdigest(),
        after_hash=hashlib.sha256(current.encode("utf-8")).hexdigest(),
    )
