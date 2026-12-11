import hmac
import re

from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from .. import authentication
from ..models import (
    AutoLoanApplication,
    CustomerKYC,
    KYCAuditLog,
    KYCConsent,
    KYCProviderResponse,
    KYCVerification,
    Membership,
    PanIdentity,
)
from .sandbox_client import (
    SandboxAuthenticationError,
    SandboxClient,
    SandboxClientError,
    SandboxConfigurationError,
    SandboxRejected,
)


class PANVerificationInput(serializers.Serializer):
    pan = serializers.CharField(min_length=10, max_length=10)
    name_as_per_pan = serializers.CharField(min_length=2, max_length=120)
    date_of_birth = serializers.DateField(input_formats=["%d/%m/%Y", "%Y-%m-%d"])
    consent = serializers.BooleanField()
    reason = serializers.CharField(min_length=20, max_length=200)
    application_id = serializers.IntegerField(required=False, min_value=1)

    def validate_pan(self, value):
        normalized = value.strip().upper()
        if not re.fullmatch(r"[A-Z]{5}[0-9]{4}[A-Z]", normalized):
            raise serializers.ValidationError("Enter a valid PAN number.")
        return normalized

    def validate_consent(self, value):
        if not value:
            raise serializers.ValidationError(
                "Explicit customer consent is required for PAN verification."
            )
        return value

    def validate_reason(self, value):
        value = value.strip()
        if (
            re.search(r"\b[A-Z]{5}\d{4}[A-Z]\b", value, re.IGNORECASE)
            or re.search(r"\d{4,}", value)
        ):
            raise serializers.ValidationError(
                "Do not include identity numbers in the verification reason."
            )
        return value

    def validate_name_as_per_pan(self, value):
        value = " ".join(value.split())
        if not value:
            raise serializers.ValidationError(
                "Enter the name as printed on the PAN."
            )
        return value


def _member_and_customer(request):
    membership = Membership.objects.select_related("workspace").filter(
        user=request.user
    ).first()
    if not membership:
        raise PermissionDenied("A customer membership is required.")
    profile = next(
        (
            item
            for item in membership.workspace.data.get("profiles", [])
            if item.get("id") == membership.actor
        ),
        {},
    )
    if profile.get("role") != "Customer" or not profile.get("active", True):
        raise PermissionDenied("Only the customer can initiate their KYC.")
    return membership


def _application(membership, application_id):
    if application_id is None:
        return None
    application = AutoLoanApplication.objects.filter(
        pk=application_id, workspace=membership.workspace
    ).first()
    if not application:
        raise serializers.ValidationError(
            {"application_id": "Application not found."}
        )
    if application.owner != membership.actor:
        raise PermissionDenied("This application does not belong to the customer.")
    return application


def _mask_document(value):
    return "*" * max(0, len(value) - 4) + value[-4:]


def _verification_data(record):
    return {
        "id": str(record.pk),
        "verification_type": record.verification_type,
        "status": record.status,
        "masked_document_number": record.masked_document_number,
        "provider_status": record.provider_status,
        "result": record.result_summary,
        "failure_code": record.failure_code,
        "manual_review_status": record.manual_review_status,
        "created_at": record.created_at.isoformat(),
        "completed_at": record.completed_at.isoformat() if record.completed_at else None,
    }


def _pan_summary(data):
    return {
        "category": str(data.get("category", ""))[:40],
        "status": str(data.get("status", ""))[:24],
        "status_code": str(data.get("status_code", ""))[:8],
        "status_description": str(data.get("status_description", ""))[:100],
        "name_as_per_pan_match": data.get("name_as_per_pan_match") is True,
        "date_of_birth_match": data.get("date_of_birth_match") is True,
        "aadhaar_seeding_status": str(data.get("aadhaar_seeding_status", ""))[:8],
    }


def _audit(membership, customer_kyc, action, verification=None, **details):
    KYCAuditLog.objects.create(
        workspace=membership.workspace,
        customer_kyc=customer_kyc,
        verification=verification,
        actor=membership.actor,
        action=action,
        details=details,
    )


class PANVerify(APIView):
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "kyc_verify"

    def post(self, request):
        serializer = PANVerificationInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        body = serializer.validated_data
        membership = _member_and_customer(request)
        application = _application(membership, body.get("application_id"))
        pan_digest = authentication.pan_digest(body["pan"])
        request_digest = authentication.pan_digest(
            "pan-verify:"
            + body["pan"]
            + ":"
            + body["name_as_per_pan"].casefold()
            + ":"
            + body["date_of_birth"].isoformat()
        )
        registered_pan_digest = PanIdentity.objects.filter(
            membership=membership
        ).values_list("pan_digest", flat=True).first()
        if registered_pan_digest and not hmac.compare_digest(
            registered_pan_digest, pan_digest
        ):
            raise serializers.ValidationError(
                {"pan": "This PAN does not match the identity linked to your account. Contact support."}
            )
        if PanIdentity.objects.filter(pan_digest=pan_digest).exclude(
            membership=membership
        ).exists():
            raise serializers.ValidationError(
                {"pan": "This identity cannot be verified for this account. Contact support."}
            )

        with transaction.atomic():
            customer_kyc, _ = CustomerKYC.objects.get_or_create(
                membership=membership,
                defaults={"workspace": membership.workspace},
            )
            customer_kyc = CustomerKYC.objects.select_for_update().get(
                pk=customer_kyc.pk
            )
            existing = (
                KYCVerification.objects.filter(
                    customer_kyc=customer_kyc,
                    verification_type="pan",
                    document_digest=request_digest,
                    status__in=["pending", "verified"],
                )
                .order_by("-created_at")
                .first()
            )
            if existing and existing.status == "verified":
                return Response(_verification_data(existing))
            if existing:
                return Response(
                    {
                        "detail": "This verification is already in progress.",
                        "verification": _verification_data(existing),
                    },
                    status=409,
                )
            previous = (
                KYCVerification.objects.filter(
                    customer_kyc=customer_kyc,
                    verification_type="pan",
                    document_digest=request_digest,
                )
                .order_by("-created_at")
                .first()
            )
            try:
                with transaction.atomic():
                    verification = KYCVerification.objects.create(
                        customer_kyc=customer_kyc,
                        application=application,
                        requested_by=membership,
                        retry_of=previous,
                        verification_type="pan",
                        document_digest=request_digest,
                        masked_document_number=_mask_document(body["pan"]),
                    )
            except IntegrityError:
                existing = KYCVerification.objects.filter(
                    customer_kyc=customer_kyc,
                    verification_type="pan",
                    document_digest=request_digest,
                    status__in=["pending", "verified"],
                ).first()
                if existing and existing.status == "verified":
                    return Response(_verification_data(existing))
                return Response(
                    {"detail": "This verification is already in progress."},
                    status=409,
                )
            KYCConsent.objects.create(
                customer_kyc=customer_kyc,
                verification_type="pan",
                purpose=body["reason"],
                consented=True,
                consented_at=timezone.now(),
                actor=membership.actor,
            )
            _audit(membership, customer_kyc, "pan_consent_recorded", verification)
            _audit(membership, customer_kyc, "pan_verification_started", verification)

        payload = {
            "@entity": "in.co.sandbox.kyc.pan_verification.request",
            "pan": body["pan"],
            "name_as_per_pan": body["name_as_per_pan"],
            "date_of_birth": body["date_of_birth"].strftime("%d/%m/%Y"),
            "consent": "Y",
            "reason": body["reason"],
        }
        try:
            response_body, data = SandboxClient().post("/kyc/pan/verify", payload)
        except SandboxRejected as exc:
            verification.status = "failed"
            verification.failure_code = "provider_rejected"
            verification.completed_at = timezone.now()
            verification.save(
                update_fields=["status", "failure_code", "completed_at"]
            )
            KYCProviderResponse.objects.create(
                verification=verification,
                http_status=exc.http_status,
                transaction_id=exc.transaction_id,
            )
            _audit(
                membership,
                customer_kyc,
                "pan_verification_failed",
                verification,
                code=verification.failure_code,
            )
            return Response(_verification_data(verification), status=422)
        except SandboxClientError as exc:
            verification.status = "provider_unavailable"
            if isinstance(exc, SandboxConfigurationError):
                verification.failure_code = "configuration_error"
            elif isinstance(exc, SandboxAuthenticationError):
                verification.failure_code = "authentication_failed"
            else:
                verification.failure_code = "provider_unavailable"
            verification.completed_at = timezone.now()
            verification.save(
                update_fields=["status", "failure_code", "completed_at"]
            )
            KYCProviderResponse.objects.create(verification=verification)
            _audit(
                membership,
                customer_kyc,
                "pan_provider_unavailable",
                verification,
                code=verification.failure_code,
            )
            return Response(
                {
                    "detail": "PAN verification is pending because the provider is unavailable. You may retry later.",
                    "verification": _verification_data(verification),
                },
                status=503,
            )

        summary = _pan_summary(data)
        details_match = (
            summary["status"].lower() == "valid"
            and summary["name_as_per_pan_match"]
            and summary["date_of_birth_match"]
        )
        requires_review = (
            details_match
            and summary["status_code"]
            and summary["status_code"] != "E"
        )
        verification.status = (
            "manual_review"
            if requires_review
            else "verified"
            if details_match
            else "failed"
        )
        if requires_review:
            verification.manual_review_status = "pending"
            customer_kyc.manual_review_status = "pending"
            customer_kyc.save(update_fields=["manual_review_status", "updated_at"])
        verification.provider_status = summary["status"]
        verification.provider_reference_id = str(
            response_body.get("transaction_id", "")
        )[:100]
        verification.result_summary = summary
        verification.failure_code = (
            "provider_event_requires_review"
            if requires_review
            else ""
            if details_match
            else "details_mismatch"
        )
        verification.completed_at = timezone.now()
        verification.save(
            update_fields=[
                "status",
                "provider_status",
                "provider_reference_id",
                "result_summary",
                "failure_code",
                "manual_review_status",
                "completed_at",
            ]
        )
        KYCProviderResponse.objects.create(
            verification=verification,
            http_status=200,
            transaction_id=verification.provider_reference_id,
            sanitized_response=summary,
        )
        _audit(
            membership,
            customer_kyc,
            "pan_verification_completed",
            verification,
            status=verification.status,
        )
        return Response(_verification_data(verification))


class KYCStatus(APIView):
    def get(self, request):
        membership = _member_and_customer(request)
        customer_kyc = CustomerKYC.objects.filter(membership=membership).first()
        if not customer_kyc:
            return Response({"results": []})
        latest_by_type = {}
        for record in customer_kyc.verifications.all():
            latest_by_type.setdefault(record.verification_type, record)
        return Response(
            {"results": [_verification_data(item) for item in latest_by_type.values()]}
        )


class KYCHistory(APIView):
    def get(self, request):
        membership = _member_and_customer(request)
        customer_kyc = CustomerKYC.objects.filter(membership=membership).first()
        if not customer_kyc:
            return Response({"results": []})
        records = customer_kyc.verifications.all()[:100]
        return Response({"results": [_verification_data(item) for item in records]})