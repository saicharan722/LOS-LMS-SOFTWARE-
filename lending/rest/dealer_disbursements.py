import base64
import hashlib
import hmac
import json
import os
import re
import secrets
from decimal import Decimal, InvalidOperation
from urllib.error import URLError
from urllib.request import Request, urlopen

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.exceptions import InvalidTag
from django.conf import settings
from django.db import transaction
from django.utils import timezone
from rest_framework.response import Response
from rest_framework.views import APIView

from .. import domain
from ..models import (
    AutoDealer,
    DealerBankAccount,
    DealerDisbursement,
    DisbursementHistory,
    DisbursementTransaction,
    LoanDisbursement,
)
from .disbursements import identity


IFSC_PATTERN = re.compile(r"^[A-Z]{4}0[A-Z0-9]{6}$")
HOLDER_PATTERN = re.compile(r"^[A-Za-z][A-Za-z .'-]{1,159}$")
ALLOWED_PROOF_TYPES = {"application/pdf", "image/jpeg", "image/png"}
DETAIL_SNAPSHOT_FIELDS = (
    "dealer_name",
    "dealer_id",
    "contact_person",
    "mobile",
    "email",
    "address",
    "gstin",
    "customer_name",
    "loan_application_id",
    "vehicle_make",
    "vehicle_model",
    "vehicle_registration",
    "approved_loan_amount",
    "customer_down_payment",
    "processing_fee",
    "other_charges",
    "final_disbursement_amount",
)


def finance_identity(request):
    workspace, me, role, branch, broad = identity(request, "finance.disbursement.prepare")
    domain.require(role == "Finance Manager", "Only authorized Finance Managers may manage dealer bank details.", 403)
    domain.require(branch or broad, "Assign a branch to this Finance Manager.", 403)
    return workspace, me, role, branch


def encryption_key():
    return hashlib.sha256(("dealer-bank-account:" + settings.SECRET_KEY).encode("utf-8")).digest()


def encrypt_account(account_number):
    nonce = secrets.token_bytes(12)
    encrypted = AESGCM(encryption_key()).encrypt(nonce, account_number.encode("ascii"), None)
    return base64.urlsafe_b64encode(nonce + encrypted).decode("ascii")


def decrypt_account(ciphertext):
    try:
        raw = base64.urlsafe_b64decode(ciphertext.encode("ascii"))
        return AESGCM(encryption_key()).decrypt(raw[:12], raw[12:], None).decode("ascii")
    except (InvalidTag, ValueError, TypeError):
        raise domain.DomainError("Encrypted bank account could not be decrypted.", 500)


def account_fingerprint(workspace, account_number):
    key = getattr(settings, "PAN_LOOKUP_KEY", "") or settings.SECRET_KEY
    return hmac.new(key.encode("utf-8"), f"{workspace.pk}:{account_number}".encode("ascii"), hashlib.sha256).hexdigest()


def payout_mode(workspace):
    if workspace.demo:
        return "DEMO"
    mode = os.environ.get("RAZORPAYX_MODE", "").strip().lower()
    configured = all(
        os.environ.get(key, "").strip()
        for key in (
            "RAZORPAYX_KEY_ID",
            "RAZORPAYX_KEY_SECRET",
            "RAZORPAYX_ACCOUNT_NUMBER",
        )
    )
    if configured and mode == "test":
        return "RAZORPAYX_TEST"
    if configured and mode == "live":
        return "RAZORPAYX_LIVE"
    return "NOT_CONFIGURED"


def scoped_case(workspace, branch, case_id, lock=False):
    qs = LoanDisbursement.objects.filter(workspace=workspace, pk=case_id)
    if branch:
        qs = qs.filter(branch=branch)
    qs = qs.select_related("application", "application__product", "application__vehicle", "application__dealer", "application__vehicle__dealer")
    if lock:
        qs = qs.select_for_update()
    case = qs.first()
    domain.require(case, "Disbursement case not found.", 404)
    return case


def dealer_for(case):
    app = case.application
    if app is not None:
        return app.dealer or (app.vehicle.dealer if app.vehicle_id else None)
    legacy = next((row for row in case.workspace.data.get("applications", []) if row.get("id") == case.application_reference), {})
    dealer_details = legacy.get("dealerDetails") or {}
    vehicle = legacy.get("vehicleDetails") or {}
    code = str(dealer_details.get("code", "")).strip()
    if code:
        dealer = AutoDealer.objects.filter(workspace=case.workspace, code=code).first()
        if dealer:
            return dealer
    name = dealer_details.get("name") or vehicle.get("dealer", "")
    return AutoDealer.objects.filter(workspace=case.workspace, name=name).first() if name else None


def dealer_name_for(case, dealer):
    if dealer:
        return dealer.name
    app = case.application
    if app is not None:
        return getattr(app, "dealer_name", "") or getattr(app.vehicle, "dealer_name", "")
    legacy = next((row for row in case.workspace.data.get("applications", []) if row.get("id") == case.application_reference), {})
    dealer_details = legacy.get("dealerDetails") or {}
    vehicle = legacy.get("vehicleDetails") or {}
    return dealer_details.get("name") or vehicle.get("dealer", "")


def case_details(workspace, case):
    app = case.application
    owner = next((p for p in workspace.data.get("profiles", []) if p.get("id") == case.owner), {})
    dealer = dealer_for(case)
    if app is not None:
        sanction = getattr(app, "sanction", None)
        vehicle = app.vehicle
        approved = sanction.approved_amount if sanction else case.approved_amount
        down_payment = app.down_payment
        processing_fee = (approved * (app.product.processing_fee_percent or Decimal("0")) / Decimal("100")).quantize(Decimal("0.01"))
        customer_name = owner.get("name", "Customer")
        vehicle_make = vehicle.manufacturer
        vehicle_model = " ".join(value for value in (vehicle.model, vehicle.variant) if value)
        vehicle_registration = getattr(vehicle, "vehicle_registration", "")
    else:
        legacy = next((row for row in workspace.data.get("applications", []) if row.get("id") == case.application_reference), {})
        vehicle = legacy.get("vehicleDetails") or {}
        approved = Decimal(str(legacy.get("recommended") or legacy.get("amount", 0)))
        down_payment = Decimal(str(legacy.get("downPayment", legacy.get("down_payment", 0))))
        processing_fee = Decimal("0")
        customer_name = owner.get("name", "Customer")
        vehicle_make = str(vehicle.get("manufacturer", ""))
        vehicle_model = " ".join(str(vehicle.get(k, "")) for k in ("model", "variant") if vehicle.get(k))
        vehicle_registration = str(vehicle.get("registrationNumber", vehicle.get("registration_number", "")))

    final_amount = case.final_disbursement_amount or approved
    disbursement = DealerDisbursement.objects.filter(
        workspace=workspace, loan_application_reference=case.application_reference
    ).select_related("dealer_bank_account").order_by("-created_at").first()
    dealer_name = disbursement.dealer_name if disbursement else dealer_name_for(case, dealer)
    bank = disbursement.dealer_bank_account if disbursement else (
        DealerBankAccount.objects.filter(workspace=workspace, dealer=dealer, is_active=True).order_by("-updated_at").first()
        if dealer else None
    )
    details_snapshot = disbursement.details_snapshot if disbursement else {}
    dealer_defaults = {
        "dealer_name": dealer_name or "Dealer not assigned",
        "dealer_id": dealer.code if dealer else "",
        "contact_person": dealer.contact_name if dealer else "",
        "mobile": dealer.contact_phone if dealer else "",
        "email": dealer.contact_email if dealer else "",
        "address": dealer.address if dealer else "",
        "gstin": dealer.gstin if dealer else "",
    }
    payment_defaults = {
        "customer_name": customer_name,
        "loan_application_id": case.application_reference,
        "vehicle_make": vehicle_make,
        "vehicle_model": vehicle_model,
        "vehicle_registration": vehicle_registration,
        "approved_loan_amount": str(approved),
        "customer_down_payment": str(down_payment),
        "processing_fee": str(processing_fee),
        "other_charges": "0.00",
        "final_disbursement_amount": str(final_amount),
    }
    for key in dealer_defaults:
        dealer_defaults[key] = details_snapshot.get(key, dealer_defaults[key])
    for key in payment_defaults:
        payment_defaults[key] = details_snapshot.get(key, payment_defaults[key])
    mode = payout_mode(workspace)
    return {
        "case_id": case.pk,
        "demo_mode": mode == "DEMO",
        "payment_mode": mode,
        "dealer": {
            "id": dealer.pk if dealer else None,
            "name": dealer_defaults["dealer_name"],
            "dealer_id": dealer_defaults["dealer_id"],
            "contact_person": dealer_defaults["contact_person"],
            "mobile": dealer_defaults["mobile"],
            "email": dealer_defaults["email"],
            "address": dealer_defaults["address"],
            "gstin": dealer_defaults["gstin"],
        },
        "payment": {
            **payment_defaults,
            "approved_disbursement_limit": str(final_amount),
            "dealer_invoice_number": disbursement.invoice_number if disbursement else "",
            "dealer_invoice_amount": str(disbursement.dealer_invoice_amount) if disbursement else str(final_amount),
            "payment_remarks": disbursement.payment_remarks if disbursement else "",
            "disbursement_reference": disbursement.disbursement_reference if disbursement else "",
        },
        "bank": ({
            "id": bank.pk,
            "account_holder_name": bank.account_holder_name,
            "bank_name": bank.bank_name,
            "branch_name": bank.branch_name,
            "masked_account_number": "XXXX XXXX " + bank.account_number_last_four,
            "ifsc_code": bank.ifsc_code,
            "account_type": bank.account_type,
            "bank_branch_address": bank.bank_branch_address,
            "verification_status": bank.verification_status,
        } if bank else None),
        "disbursement": ({
            "id": disbursement.pk,
            "payment_status": disbursement.payment_status,
            "provider_transaction_id": disbursement.provider_transaction_id,
            "payment_provider": disbursement.payment_provider,
        } if disbursement else None),
    }


class DealerDisbursementDetails(APIView):
    def get(self, request, case_id):
        workspace, me, role, branch = finance_identity(request)
        case = scoped_case(workspace, branch, case_id)
        domain.require(case.status in ("approved", "processing", "failed"), "Only an approved disbursement case can receive dealer bank details.", 409)
        return Response(case_details(workspace, case))


class DealerBankDetailsSave(APIView):
    @transaction.atomic
    def post(self, request, case_id):
        workspace, me, role, branch = finance_identity(request)
        case = scoped_case(workspace, branch, case_id, lock=True)
        domain.require(case.status in ("approved", "processing", "failed"), "Dealer bank details require a Branch Manager-approved case.", 409)
        domain.require(case.approvals.filter(decision="approved").exists(), "Required loan approvals are missing.", 409)
        dealer = dealer_for(case)
        current_details = case_details(workspace, case)
        snapshot_defaults = {
            "dealer_name": current_details["dealer"]["name"] if current_details["dealer"]["name"] != "Dealer not assigned" else "",
            "dealer_id": current_details["dealer"]["dealer_id"],
            "contact_person": current_details["dealer"]["contact_person"],
            "mobile": current_details["dealer"]["mobile"],
            "email": current_details["dealer"]["email"],
            "address": current_details["dealer"]["address"],
            "gstin": current_details["dealer"]["gstin"],
            **current_details["payment"],
        }
        keys = (
            "account_holder_name", "bank_name", "branch_name", "account_number",
            "confirm_account_number", "ifsc_code", "account_type",
            "bank_branch_address", "dealer_invoice_number", "dealer_invoice_amount",
            "payment_remarks", "disbursement_reference", *DETAIL_SNAPSHOT_FIELDS,
        )
        values = {
            key: str(request.data.get(key, snapshot_defaults.get(key, ""))).strip()
            for key in keys
        }
        dealer_name = values["dealer_name"]
        domain.require(bool(dealer_name), "Enter the dealer name to continue.", 400)
        required = ("account_holder_name", "bank_name", "branch_name", "account_number", "confirm_account_number",
                    "ifsc_code", "account_type", "bank_branch_address", "dealer_invoice_number", "dealer_invoice_amount")
        missing = [key for key in required if not values[key]]
        domain.require(not missing, "Required fields missing: " + ", ".join(missing), 400)
        domain.require(HOLDER_PATTERN.fullmatch(values["account_holder_name"]) is not None, "Enter a valid account holder name.", 400)
        account_number = re.sub(r"\s+", "", values["account_number"])
        confirmation = re.sub(r"\s+", "", values["confirm_account_number"])
        domain.require(account_number.isdigit() and 6 <= len(account_number) <= 34, "Enter a valid 6 to 34 digit account number.", 400)
        domain.require(account_number == confirmation, "Account number and confirmation do not match.", 400)
        values["ifsc_code"] = values["ifsc_code"].upper()
        domain.require(IFSC_PATTERN.fullmatch(values["ifsc_code"]) is not None, "Enter a valid IFSC code.", 400)
        domain.require(values["account_type"] in ("current", "savings"), "Choose Current or Savings account.", 400)

        existing = DealerDisbursement.objects.filter(workspace=workspace, loan_application_reference=case.application_reference).order_by("-created_at").first()
        bank = existing.dealer_bank_account if existing else None
        proof = request.FILES.get("bank_proof")
        bank_details_changed = bank is None or any((
            bank.account_holder_name != values["account_holder_name"],
            bank.bank_name != values["bank_name"],
            bank.branch_name != values["branch_name"],
            bank.bank_branch_address != values["bank_branch_address"],
            decrypt_account(bank.account_number_encrypted) != account_number,
            bank.ifsc_code != values["ifsc_code"],
            bank.account_type != values["account_type"],
        ))
        domain.require(
            proof or (bank and bank.bank_proof and not bank_details_changed),
            "Upload new bank proof when adding or changing bank account details.",
            400,
        )
        if proof:
            domain.require(proof.size <= 4_000_000, "Bank proof must be 4 MB or smaller.", 400)
            domain.require(proof.content_type in ALLOWED_PROOF_TYPES, "Bank proof must be PDF, JPEG or PNG.", 400)

        fingerprint = account_fingerprint(workspace, account_number)
        duplicate_accounts = DealerBankAccount.objects.filter(
            workspace=workspace, account_fingerprint=fingerprint, is_active=True
        )
        if dealer:
            duplicate_accounts = duplicate_accounts.filter(dealer=dealer)
        else:
            duplicate_accounts = duplicate_accounts.filter(dealer__isnull=True)
        duplicate = duplicate_accounts.exclude(pk=bank.pk if bank else None).exists()
        domain.require(not duplicate, "This bank account is already registered for this dealer.", 409)

        approved = case.final_disbursement_amount or case.approved_amount
        try:
            invoice_amount = Decimal(values["dealer_invoice_amount"])
        except (InvalidOperation, TypeError, ValueError):
            invoice_amount = Decimal("-1")
        domain.require(invoice_amount.is_finite() and invoice_amount > 0, "Enter a valid dealer invoice amount.", 400)
        domain.require(invoice_amount <= approved, "Dealer payment amount exceeds the approved disbursement amount.", 400)

        previous = bank.verification_status if bank else ""
        if bank is None:
            bank = DealerBankAccount(workspace=workspace, dealer=dealer, created_by=me["id"])
        bank.account_holder_name = values["account_holder_name"][:160]
        bank.bank_name = values["bank_name"][:120]
        bank.branch_name = values["branch_name"][:120]
        bank.bank_branch_address = values["bank_branch_address"][:500]
        bank.account_number_encrypted = encrypt_account(account_number)
        bank.account_number_last_four = account_number[-4:]
        bank.account_fingerprint = fingerprint
        bank.ifsc_code = values["ifsc_code"]
        bank.account_type = values["account_type"]
        if bank_details_changed or proof:
            bank.verification_status = "pending"
        bank.is_active = True
        bank.updated_by = me["id"]
        if proof:
            bank.bank_proof = proof
        bank.save()

        if existing is None:
            existing = DealerDisbursement(
                workspace=workspace, loan_application=case.application,
                loan_application_reference=case.application_reference, dealer=dealer,
                dealer_name=dealer_name,
                dealer_bank_account=bank, approved_amount=approved,
                initiated_by=me["id"], idempotency_key="",
            )
        existing.dealer_bank_account = bank
        existing.dealer = dealer
        existing.dealer_name = dealer_name[:160]
        existing.details_snapshot = {
            key: values[key][:500] for key in DETAIL_SNAPSHOT_FIELDS
        }
        existing.invoice_number = values["dealer_invoice_number"][:80]
        existing.dealer_invoice_amount = invoice_amount
        existing.approved_amount = approved
        existing.disbursement_amount = invoice_amount
        existing.payment_remarks = values["payment_remarks"][:3000]
        existing.disbursement_reference = values["disbursement_reference"][:100]
        existing.payment_status = "PENDING_APPROVAL"
        existing.save()
        if not existing.idempotency_key:
            existing.idempotency_key = f"dealer-{existing.pk}-{secrets.token_hex(8)}"
            existing.save(update_fields=["idempotency_key", "updated_at"])

        DisbursementHistory.objects.create(
            case=case, actor=me["id"], actor_role=role, action="dealer_bank_details_saved",
            previous_status=previous, new_status=bank.verification_status,
            remarks=f"Dealer bank details and proof saved for {dealer_name[:160]}.",
            details={
                "dealer_id": dealer.pk if dealer else None,
                "dealer_name": dealer_name[:160],
                "bank_id": bank.pk,
                "masked_account": "XXXX XXXX " + bank.account_number_last_four,
                "disbursement_details": existing.details_snapshot,
            },
        )
        payload = case_details(workspace, case)
        return Response({
            "bank": payload["bank"],
            "disbursement": payload["disbursement"],
            "payment": payload["payment"],
            "demo_mode": payload["demo_mode"],
            "payment_mode": payload["payment_mode"],
            "message": "Dealer bank details saved. Review the uploaded proof and mark the bank details verified before release.",
        })


class DealerBankDetailsVerify(APIView):
    @transaction.atomic
    def post(self, request, case_id):
        workspace, me, role, branch = finance_identity(request)
        case = scoped_case(workspace, branch, case_id, lock=True)
        disbursement = DealerDisbursement.objects.select_for_update().filter(
            workspace=workspace,
            loan_application_reference=case.application_reference,
        ).select_related("dealer_bank_account").order_by("-created_at").first()
        domain.require(disbursement, "Save dealer bank details before verification.", 409)
        bank = DealerBankAccount.objects.select_for_update().get(
            pk=disbursement.dealer_bank_account_id,
            workspace=workspace,
        )
        domain.require(bank.bank_proof, "Bank account proof is required.", 409)
        domain.require(
            request.data.get("confirmation") is True,
            "Confirm that you reviewed the uploaded proof against the bank details.",
            400,
        )
        if bank.verification_status != "verified":
            bank.verification_status = "verified"
            bank.updated_by = me["id"]
            bank.save(update_fields=["verification_status", "updated_by", "updated_at"])
            DisbursementHistory.objects.create(
                case=case,
                actor=me["id"],
                actor_role=role,
                action="dealer_bank_details_manually_verified",
                previous_status="pending",
                new_status="verified",
                remarks="Finance Manager reviewed the uploaded proof. Account ownership is not independently confirmed by format validation.",
                details={
                    "bank_id": bank.pk,
                    "masked_account": "XXXX XXXX " + bank.account_number_last_four,
                },
            )
        payload = case_details(workspace, case)
        return Response({
            "bank": payload["bank"],
            "disbursement": payload["disbursement"],
            "message": "Bank proof marked as reviewed by Finance Manager. This does not independently confirm account ownership.",
        })


def razorpayx_request(path, body, idempotency_key=None):
    key_id = os.environ.get("RAZORPAYX_KEY_ID", "").strip()
    key_secret = os.environ.get("RAZORPAYX_KEY_SECRET", "").strip()
    domain.require(key_id and key_secret, "RazorpayX Payouts are not configured.", 503)
    token = base64.b64encode(f"{key_id}:{key_secret}".encode()).decode()
    headers = {
        "Authorization": "Basic " + token,
        "Content-Type": "application/json",
    }
    if idempotency_key:
        headers["X-Payout-Idempotency"] = idempotency_key
    req = Request(
        "https://api.razorpay.com/v1/" + path,
        data=json.dumps(body).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with urlopen(req, timeout=20) as response:
            return json.loads(response.read().decode("utf-8"))
    except (URLError, ValueError, TimeoutError):
        raise domain.DomainError("RazorpayX payout provider unavailable.", 502)


class DealerDisbursementHistory(APIView):
    def get(self, request):
        workspace, me, role, branch = finance_identity(request)
        qs = DealerDisbursement.objects.filter(workspace=workspace).select_related(
            "dealer", "dealer_bank_account", "loan_application"
        ).order_by("-created_at")
        if branch:
            loan_references = set(LoanDisbursement.objects.filter(workspace=workspace, branch=branch).values_list("application_reference", flat=True))
            qs = qs.filter(loan_application_reference__in=loan_references)
        results = []
        for row in qs:
            owner = next((p for p in workspace.data.get("profiles", []) if p.get("id") == (
                row.loan_application.owner if row.loan_application else ""
            )), {})
            results.append({
                "id": row.pk,
                "loan_application_id": row.loan_application_reference,
                "customer_name": owner.get("name", "Customer"),
                "dealer_name": row.dealer_name or (row.dealer.name if row.dealer else "Dealer"),
                "bank_name": row.dealer_bank_account.bank_name,
                "masked_account_number": "XXXX XXXX " + row.dealer_bank_account.account_number_last_four,
                "ifsc_code": row.dealer_bank_account.ifsc_code,
                "invoice_number": row.invoice_number,
                "disbursement_amount": str(row.disbursement_amount),
                "transaction_reference": row.provider_transaction_id or row.disbursement_reference,
                "payment_date": row.completed_at.isoformat() if row.completed_at else row.updated_at.isoformat(),
                "payment_status": row.payment_status,
            })
        return Response({"count": len(results), "results": results})


def record_payout_result(case, disbursement, actor, mode, provider_id, payout_status):
    old_status = case.status
    status = (
        "succeeded"
        if payout_status == "SUCCESS"
        else "failed"
        if payout_status in ("FAILED", "REVERSED")
        else "processing"
    )
    tx, _ = DisbursementTransaction.objects.get_or_create(
        case=case,
        idempotency_key=disbursement.idempotency_key,
        defaults={
            "amount": disbursement.disbursement_amount,
            "status": "processing",
            "is_sandbox": mode == "RAZORPAYX_TEST",
            "created_by": actor,
        },
    )
    tx.amount = disbursement.disbursement_amount
    tx.status = status
    tx.is_sandbox = mode == "RAZORPAYX_TEST"
    tx.provider_reference = provider_id
    tx.confirmed_at = timezone.now() if status != "processing" else None
    tx.save()

    account = None
    if payout_status == "SUCCESS" and case.status != "disbursed":
        from .disbursements import activate_successful_disbursement

        account = activate_successful_disbursement(case, tx)
        case.status = "disbursed"
    elif payout_status == "FAILED":
        case.status = "failed"
    elif payout_status == "PROCESSING":
        case.status = "processing"
    case.save(update_fields=["status", "updated_at"])
    DisbursementHistory.objects.create(
        case=case,
        actor=actor,
        actor_role="Finance Manager",
        action="razorpayx_payout_" + payout_status.lower(),
        previous_status=old_status,
        new_status=case.status,
        remarks="RazorpayX payout " + payout_status.lower() + ".",
        transaction_reference=provider_id,
        details={"payment_status": payout_status, "payment_mode": mode},
    )
    return account


@transaction.atomic
def record_verified_payout_webhook(event_name, entity):
    provider_id = str(entity.get("id", "")).strip()
    domain.require(
        re.fullmatch(r"pout_[A-Za-z0-9]+", provider_id) is not None,
        "Invalid payout webhook reference.",
        400,
    )
    disbursement = DealerDisbursement.objects.select_for_update().filter(
        provider_transaction_id=provider_id
    ).first()
    if disbursement is None:
        if str(entity.get("reference_id", "")).startswith("dealer-"):
            raise domain.DomainError(
                "Payout webhook arrived before its disbursement was recorded.",
                503,
            )
        return

    domain.require(
        entity.get("amount") == int(disbursement.disbursement_amount * 100)
        and entity.get("currency") == "INR"
        and entity.get("reference_id") == disbursement.idempotency_key,
        "Payout webhook does not match this disbursement.",
        409,
    )
    remote_status = str(entity.get("status", "")).lower()
    status_by_event = {
        "payout.processed": "SUCCESS",
        "payout.failed": "FAILED",
        "payout.reversed": "REVERSED",
    }
    payout_status = status_by_event.get(event_name)
    if payout_status is not None:
        domain.require(
            remote_status == payout_status.lower(),
            "Payout webhook event and provider status do not match.",
            409,
        )
    else:
        payout_status = {
            "processed": "SUCCESS",
            "failed": "FAILED",
            "reversed": "REVERSED",
        }.get(remote_status, "PROCESSING")
    if payout_status == disbursement.payment_status:
        return
    if disbursement.payment_status in ("SUCCESS", "FAILED", "REVERSED") and not (
        disbursement.payment_status == "SUCCESS" and payout_status == "REVERSED"
    ):
        return

    case = LoanDisbursement.objects.select_for_update().get(
        workspace=disbursement.workspace,
        application_reference=disbursement.loan_application_reference,
    )
    disbursement.payment_status = payout_status
    if payout_status in ("SUCCESS", "FAILED", "REVERSED"):
        disbursement.completed_at = timezone.now()
    disbursement.save(update_fields=["payment_status", "completed_at", "updated_at"])
    record_payout_result(
        case,
        disbursement,
        disbursement.initiated_by,
        disbursement.payment_provider,
        provider_id,
        payout_status,
    )


class DealerDisbursementConfirm(APIView):
    @transaction.atomic
    def post(self, request, case_id):
        workspace, me, role, branch = finance_identity(request)
        case = scoped_case(workspace, branch, case_id, lock=True)
        domain.require(case.status in ("approved", "processing"), "Required loan approvals have not produced a disbursement-ready case.", 409)
        domain.require(case.approvals.filter(decision="approved").exists(), "Required loan approvals are missing.", 409)
        disbursement = DealerDisbursement.objects.select_for_update().filter(
            workspace=workspace, loan_application_reference=case.application_reference
        ).select_related("dealer_bank_account").order_by("-created_at").first()
        domain.require(disbursement, "Save dealer bank details before confirming payment.", 409)
        domain.require(disbursement.payment_status not in ("SUCCESS", "PROCESSING"), "This disbursement is already completed or processing.", 409)
        approved = case.final_disbursement_amount or case.approved_amount
        domain.require(disbursement.disbursement_amount <= approved, "Dealer payment amount exceeds the approved disbursement amount.", 400)
        bank = disbursement.dealer_bank_account
        domain.require(bank.bank_proof, "Bank proof is required.", 400)
        domain.require(bank.verification_status == "verified", "Bank details must be verified before payout.", 409)

        mode = payout_mode(workspace)
        domain.require(
            mode != "NOT_CONFIGURED",
            "RazorpayX Payouts are not configured for this private workspace. Standard Checkout keys cannot transfer money to a dealer.",
            503,
        )
        demo_mode = mode == "DEMO"
        disbursement.payment_status = "PROCESSING"
        disbursement.payment_provider = mode
        disbursement.save(update_fields=["payment_status", "payment_provider", "updated_at"])
        if demo_mode:
            disbursement.provider_transaction_id = f"DEMO-{timezone.now().strftime('%Y%m%d')}-{disbursement.pk:08d}"
            disbursement.save(update_fields=["provider_transaction_id", "updated_at"])
            case.status = "processing"
            case.save(update_fields=["status", "updated_at"])
            return Response({
                "demo_mode": True,
                "payment_mode": mode,
                "status": "PROCESSING",
                "message": "DEMO MODE: no real bank transfer was made.",
                "disbursement": case_details(workspace, case)["disbursement"],
            })

        domain.require(
            re.fullmatch(r"[A-Za-z0-9 _-]{4,36}", disbursement.idempotency_key) is not None,
            "The payout idempotency key is invalid.",
            409,
        )
        account_number = decrypt_account(bank.account_number_encrypted)
        contact_details = {
            "name": bank.account_holder_name,
            "type": "vendor",
            "reference_id": f"dealer-{disbursement.dealer_id or disbursement.pk}",
        }
        if disbursement.dealer:
            if disbursement.dealer.contact_email:
                contact_details["email"] = disbursement.dealer.contact_email
            if disbursement.dealer.contact_phone:
                contact_details["contact"] = disbursement.dealer.contact_phone
        contact = razorpayx_request("contacts", contact_details)
        contact_id = str(contact.get("id", ""))
        domain.require(re.fullmatch(r"cont_[A-Za-z0-9]+", contact_id) is not None, "Invalid RazorpayX contact response.", 502)
        fund_account = razorpayx_request("fund_accounts", {
            "contact_id": contact_id,
            "account_type": "bank_account",
            "bank_account": {
                "name": bank.account_holder_name,
                "ifsc": bank.ifsc_code,
                "account_number": account_number,
            },
        })
        fund_account_id = str(fund_account.get("id", ""))
        domain.require(re.fullmatch(r"fa_[A-Za-z0-9]+", fund_account_id) is not None, "Invalid RazorpayX fund account response.", 502)
        narration = re.sub(
            r"[^A-Za-z0-9 ]",
            " ",
            f"Dealer invoice {disbursement.invoice_number}",
        ).strip()[:30]
        payout = razorpayx_request("payouts", {
            "account_number": os.environ["RAZORPAYX_ACCOUNT_NUMBER"],
            "fund_account_id": fund_account_id,
            "amount": int(disbursement.disbursement_amount * 100),
            "currency": "INR",
            "mode": "IMPS",
            "purpose": "payout",
            "narration": narration,
            "reference_id": disbursement.idempotency_key,
        }, disbursement.idempotency_key)
        provider_id = str(payout.get("id", "")).strip()
        domain.require(re.fullmatch(r"pout_[A-Za-z0-9]+", provider_id) is not None, "Invalid RazorpayX payout response.", 502)
        domain.require(
            payout.get("amount") == int(disbursement.disbursement_amount * 100)
            and payout.get("currency") == "INR"
            and payout.get("fund_account_id") == fund_account_id
            and payout.get("reference_id") == disbursement.idempotency_key,
            "RazorpayX payout response did not match this disbursement.",
            502,
        )
        remote_status = str(payout.get("status", "")).lower()
        disbursement.provider_transaction_id = provider_id
        if remote_status in ("processed", "completed", "success"):
            disbursement.payment_status = "SUCCESS"
            disbursement.completed_at = timezone.now()
        elif remote_status in ("failed", "reversed", "cancelled"):
            disbursement.payment_status = "REVERSED" if remote_status == "reversed" else "FAILED"
            disbursement.completed_at = timezone.now()
        else:
            disbursement.payment_status = "PROCESSING"
        disbursement.save()
        record_payout_result(
            case, disbursement, me["id"], mode, provider_id,
            disbursement.payment_status,
        )
        return Response({
            "demo_mode": False,
            "payment_mode": mode,
            "status": disbursement.payment_status,
            "provider_transaction_id": provider_id,
            "message": "RazorpayX payout status received and verified.",
            "disbursement": case_details(workspace, case)["disbursement"],
        })
