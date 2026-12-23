"""Isolated demo-only dealer disbursements; this module never calls a bank provider."""

import hashlib
import hmac
import re
import secrets
import base64
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from uuid import uuid4

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from django.conf import settings
from django.db import transaction
from django.db.models import Max, Q, Sum
from django.http import FileResponse
from django.utils import timezone
from rest_framework.response import Response
from rest_framework.views import APIView

from .. import domain
from ..models import (
    AutoApproval,
    AutoDealer,
    AutoLoanApplication,
    DemoBankLedger,
    DemoCentralBankAccount,
    DemoDisbursementBeneficiary,
    DemoDisbursementPayment,
    DemoDisbursementReceipt,
    DemoFinanceLedgerEntry,
    DemoLoanAccount,
    DemoLoanEMISchedule,
    DisbursementApproval,
    DisbursementHistory,
    LoanDisbursement,
    Workspace,
)
from .disbursements import BRANCH_CHECKS, FINANCE_CHECKS, identity, log, notify
from .reports import report_file

IFSC_PATTERN = re.compile(r"^[A-Z]{4}0[A-Z0-9]{6}$")
PAYMENT_OUTCOMES = {"SUCCESS", "FAILED", "PENDING"}
EDITABLE_DEMO_DETAILS = {
    "application_reference",
    "customer_name",
    "customer_id",
    "mobile",
    "vehicle_model",
    "vehicle_on_road_price",
    "dealer_name",
    "dealer_id",
    "dealer_contact_person",
    "dealer_mobile",
    "dealer_gstin",
    "dealer_address",
    "final_sanctioned_amount",
    "customer_down_payment",
    "processing_fee",
    "processing_fee_percent",
    "other_charges",
    "interest_rate",
    "tenure_months",
    "payment_purpose",
}


def finance_identity(request):
    workspace, actor, role, branch, _ = identity(
        request, "finance.disbursement.prepare"
    )
    domain.require(role == "Finance Manager", "Only Finance Managers may use this demo payment module.", 403)
    domain.require(
        settings.DEMO_ENABLED
        and settings.DEMO_PAYMENTS_ENABLED,
        "The DEMO NEFT / RTGS simulator is disabled.",
        403,
    )
    domain.require(branch, "Assign a branch to this Finance Manager before processing payments.", 403)
    return workspace, actor, role, branch


def central_account_identity(request, write=False):
    permission = "users.manage" if write else "finance.disbursement.prepare"
    workspace, actor, role, branch, _ = identity(request, permission)
    domain.require(
        settings.DEMO_ENABLED
        and settings.DEMO_PAYMENTS_ENABLED,
        "The DEMO NEFT / RTGS simulator is disabled.",
        403,
    )
    administrators = ("Administrator", "Super Administrator", "System Administrator")
    if write:
        domain.require(
            role in administrators,
            "Only authorized administrators can configure demo central accounts.",
            403,
        )
    else:
        domain.require(
            role == "Finance Manager" or role in administrators,
            "You are not authorized to view demo central accounts.",
            403,
        )
        if role == "Finance Manager":
            domain.require(
                branch,
                "Assign a branch to this Finance Manager before processing payments.",
                403,
            )
    return workspace, actor, role


def _central_encryption_key():
    return hashlib.sha256(
        ("demo-central-bank-account:" + settings.SECRET_KEY).encode("utf-8")
    ).digest()


def _encrypt_central_account(account_number):
    nonce = secrets.token_bytes(12)
    encrypted = AESGCM(_central_encryption_key()).encrypt(
        nonce, account_number.encode("ascii"), None
    )
    return base64.urlsafe_b64encode(nonce + encrypted).decode("ascii")


def _central_account_balance(account):
    debits = account.ledger_entries.filter(direction="debit").aggregate(
        total=Sum("amount")
    )["total"] or Decimal("0.00")
    credits = account.ledger_entries.filter(direction="credit").aggregate(
        total=Sum("amount")
    )["total"] or Decimal("0.00")
    return account.opening_demo_balance - debits + credits


def _central_account_payload(account):
    ledger = account.ledger_entries.select_related("payment").order_by("-created_at")[:50]
    return {
        "id": account.pk,
        "account_reference": account.account_reference,
        "company_name": account.company_name,
        "bank_name": account.bank_name,
        "branch_name": account.branch_name,
        "account_holder_name": account.account_holder_name,
        "masked_account_number": "**** " + account.account_number_last_four,
        "ifsc_code": account.ifsc_code,
        "account_type": account.account_type,
        "currency": account.currency,
        "opening_demo_balance": str(account.opening_demo_balance),
        "available_demo_balance": str(_central_account_balance(account)),
        "neft_charge": str(account.neft_charge),
        "rtgs_charge": str(account.rtgs_charge),
        "rtgs_minimum": str(account.rtgs_minimum),
        "maker_checker_enabled": account.maker_checker_enabled,
        "is_active": account.is_active,
        "ledger_entries": [
            {
                "payment_id": entry.payment_id,
                "transaction_reference": entry.transaction_reference,
                "payment_reference": entry.payment.transaction_reference,
                "payment_mode": entry.payment.payment_mode,
                "amount": str(entry.amount),
                "balance_after": str(entry.balance_after),
                "created_at": entry.created_at.isoformat(),
            }
            for entry in ledger
        ],
        "demo_only": True,
    }


def _ensure_default_central_account(workspace, actor):
    account, _ = DemoCentralBankAccount.objects.get_or_create(
        workspace=workspace,
        account_reference="DEMO-HO-001",
        defaults={
            "company_name": "POTLA Finance Solutions",
            "bank_name": "SAMPLE DEMO BANK",
            "branch_name": "SAMPLE HEAD OFFICE",
            "account_holder_name": "SAMPLE POTLA FINANCE SOLUTIONS",
            "account_number_encrypted": _encrypt_central_account(
                "SAMPLEPOTLA000001"
            ),
            "account_number_last_four": "0001",
            "ifsc_code": "DEMO0000001",
            "account_type": "Head Office Central Account",
            "opening_demo_balance": Decimal("50000000.00"),
            "created_by": actor["id"],
        },
    )
    return account


def _money_value(value, label, default=None, maximum=Decimal("99999999999999.99")):
    if value in (None, "") and default is not None:
        return default
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        amount = Decimal("-1")
    domain.require(
        amount.is_finite()
        and Decimal("0.00") <= amount <= maximum
        and amount.as_tuple().exponent >= -2,
        f"Enter a valid {label} with no more than two decimal places.",
    )
    return amount.quantize(Decimal("0.01"))


def scoped_case(workspace, branch, case_id, lock=False):
    queryset = LoanDisbursement.objects.filter(
        workspace=workspace, branch=branch, pk=case_id
    ).select_related(
        "application",
        "application__product",
        "application__vehicle",
        "application__dealer",
        "application__vehicle__dealer",
    )
    if lock:
        queryset = queryset.select_for_update(of=("self",))
    case = queryset.first()
    domain.require(case, "Disbursement case not found.", 404)
    return case


def source_approval(case, role, decision):
    return case.approvals.filter(role=role, decision=decision).order_by("-created_at").first()


def credit_approval(case, workspace):
    if case.application_id:
        return case.application.approvals.filter(
            role="Credit Manager", decision="approved"
        ).order_by("-created_at").first()
    legacy = next(
        (
            row
            for row in workspace.data.get("applications", [])
            if row.get("id") == case.application_reference
        ),
        {},
    )
    return next(
        (
            row
            for row in legacy.get("history", [])
            if row.get("action") == "Approved"
        ),
        None,
    )


def dealer_for(case):
    app = case.application
    if app is None:
        return None
    return app.dealer or app.vehicle.dealer


def owner_profile(case, workspace):
    return next(
        (
            profile
            for profile in workspace.data.get("profiles", [])
            if profile.get("id") == case.owner
        ),
        {},
    )


def loan_details(case, workspace):
    profile = owner_profile(case, workspace)
    app = case.application
    if app is not None:
        sanction = getattr(app, "sanction", None)
        dealer = dealer_for(case)
        credit = credit_approval(case, workspace)
        amount = case.final_disbursement_amount or case.approved_amount
        fee_percent = app.product.processing_fee_percent or Decimal("0")
        fee = (amount * fee_percent / Decimal("100")).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        details = {
            "application_reference": app.application_number,
            "customer_name": profile.get("name", "Customer"),
            "customer_id": app.owner,
            "mobile": profile.get("mobile", ""),
            "branch": case.branch,
            "vehicle_model": " ".join(
                value
                for value in (
                    app.vehicle.manufacturer,
                    app.vehicle.model,
                    app.vehicle.variant,
                )
                if value
            ),
            "vehicle_on_road_price": str(app.vehicle.on_road_price),
            "dealer_name": dealer.name if dealer else "Dealer not assigned",
            "dealer_id": dealer.code if dealer else "",
            "dealer_contact_person": dealer.contact_name if dealer else "",
            "dealer_mobile": dealer.contact_phone if dealer else "",
            "dealer_gstin": dealer.gstin if dealer else "",
            "dealer_address": dealer.address if dealer else "",
            "approved_amount": str(case.approved_amount),
            "final_sanctioned_amount": str(amount),
            "customer_down_payment": str(app.down_payment),
            "processing_fee": str(fee),
            "processing_fee_percent": str(fee_percent),
            "other_charges": "Not separately itemized in the LOS sanction.",
            "interest_rate": str(sanction.interest_rate if sanction else app.product.interest_rate),
            "tenure_months": sanction.tenure_months if sanction else app.requested_tenure_months,
            "credit_approval_date": (
                credit.created_at.isoformat()
                if credit and hasattr(credit, "created_at")
                else sanction.issued_at.isoformat()
                if sanction
                else ""
            ),
            "finance_verified": bool(case.finance_verified_at),
            "disbursement_status": case.status,
        }
        details.update(
            {
                key: value
                for key, value in (case.demo_details_snapshot or {}).items()
                if key in EDITABLE_DEMO_DETAILS
            }
        )
        details.setdefault("payment_purpose", "Auto Loan Disbursement")
        return details

    legacy = next(
        (
            row
            for row in workspace.data.get("applications", [])
            if row.get("id") == case.application_reference
        ),
        {},
    )
    vehicle = legacy.get("vehicleDetails") or {}
    dealer = legacy.get("dealerDetails") or {}
    amount = case.final_disbursement_amount or case.approved_amount
    credit = credit_approval(case, workspace)
    details = {
        "application_reference": case.application_reference,
        "customer_name": profile.get("name", "Customer"),
        "customer_id": case.owner,
        "mobile": profile.get("mobile", ""),
        "branch": case.branch,
        "vehicle_model": " ".join(
            value
            for value in (
                vehicle.get("manufacturer", ""),
                vehicle.get("model", ""),
                vehicle.get("variant", ""),
            )
            if value
        ),
        "vehicle_on_road_price": str(
            vehicle.get("onRoadPrice", vehicle.get("on_road_price", 0))
        ),
        "dealer_name": dealer.get("name") or vehicle.get("dealer", "Dealer not assigned"),
        "dealer_id": dealer.get("code") or vehicle.get("dealerCode", ""),
        "dealer_contact_person": dealer.get("contact_name", ""),
        "dealer_mobile": dealer.get("contact_phone", ""),
        "dealer_gstin": dealer.get("gstin", ""),
        "dealer_address": dealer.get("address", ""),
        "approved_amount": str(case.approved_amount),
        "final_sanctioned_amount": str(amount),
        "customer_down_payment": str(
            legacy.get("downPayment", legacy.get("down_payment", 0))
        ),
        "processing_fee": "0.00",
        "processing_fee_percent": "0",
        "other_charges": "Not separately itemized in the legacy LOS record.",
        "interest_rate": str(legacy.get("rate", 0)),
        "tenure_months": legacy.get("tenure", 0),
        "credit_approval_date": (
            credit.get("date", "") if isinstance(credit, dict) else ""
        ),
        "finance_verified": bool(case.finance_verified_at),
        "disbursement_status": case.status,
    }
    details.update(
        {
            key: value
            for key, value in (case.demo_details_snapshot or {}).items()
            if key in EDITABLE_DEMO_DETAILS
        }
    )
    details.setdefault("payment_purpose", "Auto Loan Disbursement")
    return details


def demo_sanction_amount(case):
    approved_limit = case.final_disbursement_amount or case.approved_amount
    snapshot_amount = (case.demo_details_snapshot or {}).get(
        "final_sanctioned_amount"
    )
    if snapshot_amount in (None, ""):
        return approved_limit
    return min(Decimal(str(snapshot_amount)), approved_limit)


def validate_demo_details(case, payload):
    domain.require(isinstance(payload, dict), "Editable disbursement details are required.")
    current = loan_details(case, case.workspace)
    updated = {}
    text_limits = {
        "application_reference": 80,
        "customer_name": 160,
        "customer_id": 80,
        "mobile": 24,
        "vehicle_model": 200,
        "dealer_name": 160,
        "dealer_id": 60,
        "dealer_contact_person": 120,
        "dealer_mobile": 24,
        "dealer_gstin": 20,
        "dealer_address": 500,
        "other_charges": 300,
        "payment_purpose": 120,
    }
    for key, maximum_length in text_limits.items():
        if key not in payload:
            continue
        value = str(payload[key]).strip()
        domain.require(
            len(value) <= maximum_length,
            f"{key.replace('_', ' ').capitalize()} is too long.",
        )
        updated[key] = value
    decimal_limits = {
        "vehicle_on_road_price": (Decimal("99999999999999.99"), 2),
        "final_sanctioned_amount": (Decimal("99999999999999.99"), 2),
        "customer_down_payment": (Decimal("99999999999999.99"), 2),
        "processing_fee": (Decimal("99999999999999.99"), 2),
        "processing_fee_percent": (Decimal("100.00"), 2),
        "interest_rate": (Decimal("100.000"), 3),
    }
    for key, (maximum, decimal_places) in decimal_limits.items():
        if key not in payload:
            continue
        try:
            value = Decimal(str(payload[key]))
        except (InvalidOperation, TypeError, ValueError):
            value = Decimal("-1")
        domain.require(
            value.is_finite()
            and Decimal("0") <= value <= maximum
            and value.as_tuple().exponent >= -decimal_places,
            f"Enter a valid {key.replace('_', ' ')}.",
        )
        updated[key] = str(value)
    if "tenure_months" in payload:
        try:
            tenure = int(payload["tenure_months"])
        except (TypeError, ValueError):
            tenure = 0
        domain.require(
            1 <= tenure <= 360,
            "Tenure must be between 1 and 360 months.",
        )
        updated["tenure_months"] = tenure
    sanctioned_amount = Decimal(
        updated.get(
            "final_sanctioned_amount",
            current["final_sanctioned_amount"],
        )
    )
    approved_limit = case.final_disbursement_amount or case.approved_amount
    domain.require(
        sanctioned_amount <= approved_limit,
        "Editable demo sanctioned amount cannot exceed the approved loan limit.",
        400,
    )
    domain.require(
        sanctioned_amount >= successful_total(case),
        "Editable demo sanctioned amount cannot be below already simulated payments.",
        409,
    )
    return updated


def is_payment_eligible(case, workspace):
    if case.status not in (
        "approved",
        "processing",
        "failed",
        "demo_failed",
        "demo_processing",
    ):
        return False
    if case.status == "failed" and case.transactions.exclude(status="failed").exists():
        return False
    if not case.finance_verified_at:
        return False
    finance_values = (case.checklist or {}).get("finance", {})
    branch_values = (case.checklist or {}).get("branch", {})
    if not all(finance_values.get(key) is True for key in FINANCE_CHECKS):
        return False
    if not all(branch_values.get(key) is True for key in BRANCH_CHECKS):
        return False
    credit = credit_approval(case, workspace)
    branch_approval = source_approval(case, "Branch Manager", "approved")
    if not credit or not branch_approval:
        return False
    sanctioned = case.final_disbursement_amount or case.approved_amount
    if (
        branch_approval.amount != sanctioned
        or branch_approval.reference != case.approval_reference
        or branch_approval.actor != case.approved_by
    ):
        return False
    if case.application_id:
        app = case.application
        sanction = getattr(app, "sanction", None)
        return bool(
            app.status == "accepted"
            and sanction
            and sanction.accepted_at
            and sanction.expires_at >= timezone.localdate()
        )
    legacy = next(
        (
            row
            for row in workspace.data.get("applications", [])
            if row.get("id") == case.application_reference
        ),
        None,
    )
    return bool(
        legacy
        and legacy.get("stage") == "Accepted"
        and isinstance(credit, dict)
    )


def beneficiary_data(beneficiary):
    if not beneficiary:
        return None
    return {
        "id": beneficiary.pk,
        "case_id": beneficiary.case_id,
        "beneficiary_reference": beneficiary.beneficiary_reference,
        "account_holder_name": beneficiary.account_holder_name,
        "bank_name": beneficiary.bank_name,
        "bank_branch": beneficiary.bank_branch,
        "masked_account_number": beneficiary.masked_account_number,
        "ifsc_code": beneficiary.ifsc_code,
        "account_type": beneficiary.account_type,
        "verification_status": beneficiary.verification_status,
        "verified_at": beneficiary.verified_at.isoformat() if beneficiary.verified_at else "",
        "demo_only": True,
    }


def successful_total(case):
    return case.demo_payments.filter(status="successful").aggregate(
        amount=Sum("amount")
    )["amount"] or Decimal("0.00")


def case_payload(case, workspace):
    details = loan_details(case, workspace)
    beneficiary = case.demo_beneficiaries.filter(is_active=True).first()
    payments = list(
        case.demo_payments.select_related("beneficiary").order_by("-created_at")[:10]
    )
    sanctioned = demo_sanction_amount(case)
    paid = successful_total(case)
    return {
        "id": case.pk,
        **details,
        "remaining_amount": str(max(Decimal("0.00"), sanctioned - paid)),
        "total_demo_paid": str(paid),
        "case_status": case.status,
        "branch_approval_reference": case.approval_reference,
        "beneficiary": beneficiary_data(beneficiary),
        "payments": [payment_payload(payment, workspace) for payment in payments],
    }


def payment_payload(payment, workspace):
    case = payment.case
    details = loan_details(case, workspace)
    receipt = DemoDisbursementReceipt.objects.filter(payment=payment).first()
    return {
        "id": payment.pk,
        "case_id": case.pk,
        "case_status": case.status,
        "transaction_reference": payment.transaction_reference,
        "receipt_number": receipt.receipt_number if receipt else "",
        "application_reference": case.application_reference,
        "customer_name": details["customer_name"],
        "customer_id": details["customer_id"],
        "dealer_name": details["dealer_name"],
        "branch": case.branch,
        "beneficiary_name": payment.beneficiary.account_holder_name,
        "bank_name": payment.beneficiary.bank_name,
        "masked_account_number": payment.beneficiary.masked_account_number,
        "ifsc_code": payment.beneficiary.ifsc_code,
        "payment_amount": str(payment.amount),
        "transaction_charges": str(payment.transaction_charges),
        "total_debit": str(payment.total_debit),
        "payment_type": payment.payment_type,
        "payment_date": payment.created_at.isoformat(),
        "payment_mode": payment.payment_mode,
        "source_account": payment.source_account_snapshot,
        "simulated_utr_reference": payment.simulated_utr_reference,
        "status": payment.status,
        "failure_reason": payment.failure_reason,
        "processed_by": payment.processed_by,
        "processed_by_name": next(
            (
                profile.get("name", payment.processed_by)
                for profile in workspace.data.get("profiles", [])
                if profile.get("id") == payment.processed_by
            ),
            payment.processed_by,
        ),
        "remarks": payment.remarks,
        "attempt_number": payment.attempt_number,
        "demo_only": True,
        "receipt_available": bool(receipt),
    }


def payment_result(payment, workspace, http_status=201):
    return Response(
        {
            "payment": payment_payload(payment, workspace),
            "status": payment.status,
            "message": {
                "successful": "Demo payment simulation completed successfully. No funds were transferred.",
                "failed": "Demo payment simulation failed. No funds were transferred.",
                "pending": "Demo payment is pending. No loan account or production ledger was updated.",
                "awaiting_approval": "Demo payment is awaiting a different authorized Finance Manager for checker approval.",
            }[payment.status],
        },
        status=http_status,
    )


def _record_success(
    payment, case, workspace, actor, outcome, old_status, account, balance_before
):
    payment.status = "successful"
    payment.simulator_outcome = outcome
    payment.simulated_utr_reference = (
        "DEMO-UTR-" + timezone.localdate().strftime("%Y%m%d") + "-" + uuid4().hex[:12].upper()
    )
    payment.failure_reason = ""
    payment.resolved_at = timezone.now()
    payment.response_details = {
        "mode": payment.payment_mode,
        "outcome": outcome,
        "funds_transferred": False,
        "simulated_utr_reference": payment.simulated_utr_reference,
    }
    payment.save(
        update_fields=[
            "status",
            "simulator_outcome",
            "simulated_utr_reference",
            "failure_reason",
            "resolved_at",
            "response_details",
            "updated_at",
        ]
    )
    DemoBankLedger.objects.create(
        account=account,
        payment=payment,
        direction="debit",
        amount=payment.total_debit,
        balance_before=balance_before,
        balance_after=balance_before - payment.total_debit,
        transaction_reference=payment.simulated_utr_reference,
        memo=f"DEMO {payment.payment_mode} disbursement and charges",
        created_by=actor["id"],
    )
    DemoDisbursementReceipt.objects.get_or_create(
        payment=payment,
        defaults={
            "receipt_number": payment.transaction_reference.replace(
                "DEMO-DISB", "DEMO-RCPT", 1
            )
        },
    )
    DemoFinanceLedgerEntry.objects.get_or_create(
        payment=payment,
        direction="debit",
        defaults={"account_code": "DEMO-LOAN-RECEIVABLE", "amount": payment.amount},
    )
    DemoFinanceLedgerEntry.objects.get_or_create(
        payment=payment,
        direction="credit",
        defaults={"account_code": "DEMO-SIMULATED-BANK", "amount": payment.amount},
    )
    if workspace.demo:
        sanctioned = demo_sanction_amount(case)
        case.status = (
            "demo_disbursed"
            if successful_total(case) >= sanctioned
            else "approved"
        )
        case.save(update_fields=["status", "updated_at"])
        if case.status == "demo_disbursed":
            if case.application_id:
                case.application.status = "demo_disbursed"
                case.application.save(update_fields=["status", "updated_at"])
                if settings.DEMO_LMS_ENABLED:
                    activate_demo_loan(case, payment)
            else:
                legacy = next(
                    (
                        row
                        for row in workspace.data.get("applications", [])
                        if row.get("id") == case.application_reference
                    ),
                    None,
                )
                if legacy:
                    legacy["stage"] = "DEMO_DISBURSED"
                    legacy.setdefault("history", []).append(
                        {
                            "date": timezone.now().isoformat(),
                            "action": "DEMO_DISBURSED",
                            "actor": actor["id"],
                            "note": payment.transaction_reference
                            + " · simulated only; no funds transferred.",
                        }
                    )
                    workspace.save(update_fields=["data"])
    log(
        case,
        actor,
        "Finance Manager",
        "demo_payment_success",
        old_status,
        "Simulated success; no funds transferred.",
        payment.transaction_reference,
    )
    notify(
        workspace,
        case,
        "Demo loan disbursement successful",
        payment.transaction_reference
        + " · DEMO / SANDBOX only; no funds were transferred.",
        ("Finance Manager",),
        customer=workspace.demo,
    )


def activate_demo_loan(case, payment):
    app = case.application
    if app is None:
        return None
    existing = DemoLoanAccount.objects.filter(application=app).first()
    if existing:
        return existing
    sanction = getattr(app, "sanction", None)
    rate = sanction.interest_rate if sanction else app.product.interest_rate
    term = sanction.tenure_months if sanction else app.requested_tenure_months
    principal = case.final_disbursement_amount or case.approved_amount
    settled_on = timezone.localdate()
    account = DemoLoanAccount.objects.create(
        workspace=case.workspace,
        application=app,
        payment=payment,
        account_number="DEMO-LMS-" + uuid4().hex[:16].upper(),
        principal=principal,
        outstanding_principal=principal,
        interest_rate=rate,
        tenure_months=term,
        disbursed_on=settled_on,
        first_emi_date=settled_on + timedelta(days=30),
        maturity_date=settled_on + timedelta(days=30 * term),
    )
    monthly_rate = rate / Decimal("1200")
    factor = (Decimal("1") + monthly_rate) ** term
    emi_amount = (
        principal * monthly_rate * factor / (factor - Decimal("1"))
        if monthly_rate
        else principal / term
    ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    balance = principal
    due = account.first_emi_date
    for number in range(1, term + 1):
        interest = (balance * monthly_rate).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        principal_component = min(balance, emi_amount - interest)
        closing = max(Decimal("0"), balance - principal_component)
        DemoLoanEMISchedule.objects.create(
            account=account,
            installment_number=number,
            due_date=due,
            opening_balance=balance,
            emi_amount=emi_amount,
            principal_component=principal_component,
            interest_component=interest,
            closing_balance=closing,
        )
        balance = closing
        due += timedelta(days=30)
    return account


def apply_simulator_outcome(payment, case, workspace, actor, outcome):
    domain.require(outcome in PAYMENT_OUTCOMES, "Demo payment simulator outcome is misconfigured.", 503)
    old_status = case.status
    payment.simulator_outcome = outcome
    if outcome == "SUCCESS":
        account = (
            DemoCentralBankAccount.objects.select_for_update()
            .filter(pk=payment.source_account_id, workspace=workspace, is_active=True)
            .first()
        )
        domain.require(account, "The selected demo central account is no longer active.", 409)
        balance_before = _central_account_balance(account)
        if balance_before < payment.total_debit:
            outcome = "FAILED"
            payment.simulator_outcome = outcome
            payment.failure_reason = (
                "Insufficient demo central account balance for the payment and charges."
            )
        else:
            _record_success(
                payment,
                case,
                workspace,
                actor,
                outcome,
                old_status,
                account,
                balance_before,
            )
            return
    if outcome == "FAILED":
        if not payment.failure_reason:
            payment.failure_reason = "Configured demo simulator outcome: FAILED."
        payment.status = "failed"
        payment.response_details = {
            "mode": payment.payment_mode,
            "outcome": outcome,
            "funds_transferred": False,
        }
        payment.resolved_at = timezone.now()
        payment.save(
            update_fields=[
                "status",
                "simulator_outcome",
                "failure_reason",
                "response_details",
                "resolved_at",
                "updated_at",
            ]
        )
        if workspace.demo:
            case.status = "demo_failed"
            case.save(update_fields=["status", "updated_at"])
        log(
            case,
            actor,
            "Finance Manager",
            "demo_payment_failed",
            old_status,
            payment.failure_reason,
            payment.transaction_reference,
        )
        notify(
            workspace,
            case,
            "Demo loan disbursement failed",
            payment.transaction_reference
            + " · Demo only. Retry is available; no funds were transferred.",
            ("Finance Manager",),
            customer=workspace.demo,
        )
    else:
        payment.status = "pending"
        payment.response_details = {
            "mode": payment.payment_mode,
            "outcome": outcome,
            "funds_transferred": False,
        }
        payment.save(
            update_fields=[
                "status",
                "simulator_outcome",
                "response_details",
                "updated_at",
            ]
        )
        if workspace.demo:
            case.status = "demo_processing"
            case.save(update_fields=["status", "updated_at"])
        log(
            case,
            actor,
            "Finance Manager",
            "demo_payment_pending",
            old_status,
            "Simulator returned PENDING; no funds transferred.",
            payment.transaction_reference,
        )
        notify(
            workspace,
            case,
            "Demo loan disbursement pending",
            payment.transaction_reference
            + " · Demo only; awaiting simulator status refresh.",
            ("Finance Manager",),
            customer=workspace.demo,
        )


def create_demo_payment(request, workspace, actor, case):
    idempotency_key = str(request.data.get("idempotency_key", "")).strip()
    domain.require(
        12 <= len(idempotency_key) <= 100,
        "A unique idempotency key is required.",
    )
    try:
        amount = Decimal(str(request.data.get("amount", "")))
    except (InvalidOperation, TypeError, ValueError):
        amount = Decimal("0")
    domain.require(
        amount.is_finite() and amount > 0 and amount.as_tuple().exponent >= -2,
        "Enter a positive payment amount with no more than two decimal places.",
    )
    payment_type = str(request.data.get("payment_type", "")).strip().lower()
    domain.require(payment_type in ("full", "partial"), "Choose Full or Partial payment.")
    payment_mode = str(request.data.get("payment_mode", "NEFT")).strip().upper()
    domain.require(payment_mode in ("NEFT", "RTGS"), "Choose NEFT or RTGS.")
    account_id = request.data.get("source_account_id")
    if account_id:
        source_account = (
            DemoCentralBankAccount.objects.select_for_update()
            .filter(workspace=workspace, pk=account_id, is_active=True)
            .first()
        )
    else:
        source_account = (
            DemoCentralBankAccount.objects.select_for_update()
            .filter(
                workspace=workspace,
                account_reference="DEMO-HO-001",
                is_active=True,
            )
            .first()
        )
        if not source_account:
            source_account = _ensure_default_central_account(workspace, actor)
    domain.require(source_account, "Choose an active demo Head Office account.", 409)
    domain.require(
        source_account.workspace_id == workspace.pk,
        "The selected source account is outside this demo workspace.",
        403,
    )
    if payment_mode == "RTGS":
        domain.require(
            amount >= source_account.rtgs_minimum,
            "RTGS payments must meet the configured minimum amount of INR "
            + str(source_account.rtgs_minimum)
            + ".",
        )
    transaction_charges = (
        source_account.rtgs_charge
        if payment_mode == "RTGS"
        else source_account.neft_charge
    )
    total_debit = amount + transaction_charges
    domain.require(request.data.get("confirmation") is True, "Confirm that you verified the demo beneficiary and payment details.")
    remarks = str(request.data.get("remarks", "")).strip()[:3000]
    domain.require(len(remarks) >= 5, "Finance Manager remarks are required.")

    existing = DemoDisbursementPayment.objects.filter(
        workspace=workspace, idempotency_key=idempotency_key
    ).select_related("case", "beneficiary").first()
    if existing:
        domain.require(
            existing.case_id == case.pk
            and existing.amount == amount
            and existing.payment_type == payment_type
            and existing.payment_mode == payment_mode
            and existing.source_account_id == source_account.pk,
            "This idempotency key has already been used for a different payment.",
            409,
        )
        return payment_result(existing, workspace, 200)

    domain.require(
        _central_account_balance(source_account) >= total_debit,
        "The selected demo central account has insufficient balance for this payment and its charges.",
        409,
    )
    domain.require(
        is_payment_eligible(case, workspace)
        and case.status in ("approved", "processing", "failed", "demo_failed"),
        "Only a Branch Manager-approved application can be processed or retried.",
        409,
    )
    domain.require(
        not case.demo_payments.filter(
            status__in=("pending", "awaiting_approval")
        ).exists(),
        "A demo payment is already pending. Refresh its status before continuing.",
        409,
    )
    beneficiary = case.demo_beneficiaries.filter(
        is_active=True, verification_status="demo_verified"
    ).first()
    domain.require(
        beneficiary,
        "Verify the sample beneficiary before confirming a demo payment.",
        409,
    )
    sanctioned = demo_sanction_amount(case)
    remaining = sanctioned - successful_total(case)
    domain.require(remaining > 0, "The approved amount has already been fully paid.", 409)
    domain.require(amount <= remaining, "Payment amount exceeds the remaining approved amount.", 409)
    if payment_type == "full":
        domain.require(amount == remaining, "Full payment must equal the remaining approved amount.")
    else:
        domain.require(amount < remaining, "Choose Full payment when the amount equals the remaining sanction.")

    outcome = settings.DEMO_PAYMENT_OUTCOME
    domain.require(
        outcome in PAYMENT_OUTCOMES,
        "Demo payment simulator outcome must be SUCCESS, FAILED or PENDING.",
        503,
    )
    attempt = (
        case.demo_payments.aggregate(value=Max("attempt_number"))["value"] or 0
    ) + 1
    payment = DemoDisbursementPayment.objects.create(
        workspace=workspace,
        case=case,
        source_account=source_account,
        beneficiary=beneficiary,
        attempt_number=attempt,
        idempotency_key=idempotency_key,
        transaction_reference="TMP-" + uuid4().hex.upper(),
        amount=amount,
        transaction_charges=transaction_charges,
        total_debit=total_debit,
        payment_type=payment_type,
        status=(
            "awaiting_approval"
            if source_account.maker_checker_enabled
            else "pending"
        ),
        payment_mode=payment_mode,
        simulator_outcome=outcome,
        processed_by=actor["id"],
        source_account_snapshot={
            "account_reference": source_account.account_reference,
            "bank_name": source_account.bank_name,
            "branch_name": source_account.branch_name,
            "masked_account_number": "**** "
            + source_account.account_number_last_four,
            "ifsc_code": source_account.ifsc_code,
        },
        remarks=remarks,
    )
    payment.transaction_reference = (
        f"DEMO-DISB-{timezone.localdate().year}-{payment.pk:06d}"
    )
    payment.save(update_fields=["transaction_reference", "updated_at"])
    if source_account.maker_checker_enabled:
        old_status = case.status
        if workspace.demo:
            case.status = "demo_processing"
            case.save(update_fields=["status", "updated_at"])
        log(
            case,
            actor,
            "Finance Manager",
            "demo_payment_awaiting_approval",
            old_status,
            "Maker-checker is enabled; waiting for a different authorized Finance Manager.",
            payment.transaction_reference,
        )
        notify(
            workspace,
            case,
            "Demo loan disbursement awaiting checker",
            payment.transaction_reference
            + " · DEMO only; a different Finance Manager must authorize.",
            ("Finance Manager",),
            customer=workspace.demo,
        )
        payment.refresh_from_db()
        return payment_result(payment, workspace)
    apply_simulator_outcome(payment, case, workspace, actor, outcome)
    payment.refresh_from_db()
    return payment_result(payment, workspace)


class DemoDisbursementQueue(APIView):
    def get(self, request, case_id=None):
        workspace, actor, role, branch = finance_identity(request)
        if case_id is not None:
            case = scoped_case(workspace, branch, case_id)
            domain.require(
                is_payment_eligible(case, workspace),
                "This disbursement has not passed Finance and Branch approval.",
                409,
            )
            return Response(case_payload(case, workspace))
        cases = LoanDisbursement.objects.filter(
            workspace=workspace,
            branch=branch,
            status__in=(
                "approved",
                "processing",
                "failed",
                "demo_failed",
                "demo_processing",
            ),
        ).select_related(
            "application",
            "application__product",
            "application__vehicle",
            "application__dealer",
            "application__vehicle__dealer",
        ).prefetch_related("approvals", "demo_payments", "demo_beneficiaries")
        results = [
            case_payload(case, workspace)
            for case in cases
            if is_payment_eligible(case, workspace)
            and demo_sanction_amount(case) > successful_total(case)
        ]
        return Response({"count": len(results), "branch": branch, "results": results})


class DemoCentralBankAccounts(APIView):
    @transaction.atomic
    def get(self, request):
        workspace, actor, role = central_account_identity(request)
        _ensure_default_central_account(workspace, actor)
        accounts = DemoCentralBankAccount.objects.filter(
            workspace=workspace
        ).order_by("-is_active", "account_reference")
        return Response(
            {
                "count": accounts.count(),
                "results": [_central_account_payload(account) for account in accounts],
                "demo_only": True,
            }
        )

    @transaction.atomic
    def post(self, request):
        workspace, actor, role = central_account_identity(request, write=True)
        account_id = request.data.get("id")
        account = None
        if account_id:
            account = (
                DemoCentralBankAccount.objects.select_for_update()
                .filter(workspace=workspace, pk=account_id)
                .first()
            )
            domain.require(account, "Demo central account not found.", 404)

        reference = str(
            request.data.get(
                "account_reference",
                account.account_reference if account else "",
            )
        ).strip().upper()
        domain.require(
            re.fullmatch(r"DEMO-[A-Z0-9-]{3,34}", reference) is not None,
            "Account reference must be a DEMO-labelled reference.",
        )
        duplicates = DemoCentralBankAccount.objects.filter(
            workspace=workspace, account_reference=reference
        )
        if account:
            duplicates = duplicates.exclude(pk=account.pk)
        domain.require(
            not duplicates.exists(),
            "That demo central account reference is already configured.",
            409,
        )
        for field, label, current_value in (
            ("bank_name", "bank name", account.bank_name if account else ""),
            ("branch_name", "branch name", account.branch_name if account else ""),
            (
                "account_holder_name",
                "account holder name",
                account.account_holder_name if account else "",
            ),
        ):
            value = str(request.data.get(field, current_value)).strip()
            domain.require(
                value.upper().startswith("SAMPLE "),
                f"The {label} must be clearly labelled SAMPLE.",
            )

        bank_name = str(
            request.data.get("bank_name", account.bank_name if account else "")
        ).strip()
        branch_name = str(
            request.data.get("branch_name", account.branch_name if account else "")
        ).strip()
        holder_name = str(
            request.data.get(
                "account_holder_name",
                account.account_holder_name if account else "",
            )
        ).strip()
        ifsc_code = str(
            request.data.get("ifsc_code", account.ifsc_code if account else "")
        ).strip().upper()
        domain.require(
            IFSC_PATTERN.fullmatch(ifsc_code) is not None
            and ifsc_code.startswith("DEMO"),
            "Use a valid demo IFSC in Indian format, such as DEMO0000001.",
        )
        account_number = str(request.data.get("account_number", "")).strip().upper()
        if account is None or account_number:
            domain.require(
                re.fullmatch(r"SAMPLE[A-Z0-9]{6,24}", account_number) is not None,
                "Use a SAMPLE-prefixed demo account number; real bank account numbers are not accepted.",
            )
        if account is None:
            account = DemoCentralBankAccount(workspace=workspace)
            account.account_reference = reference
            account.created_by = actor["id"]
        else:
            domain.require(
                reference == account.account_reference,
                "Demo central account references cannot be changed.",
            )

        opening_balance = _money_value(
            request.data.get(
                "opening_demo_balance",
                account.opening_demo_balance if account.pk else None,
            ),
            "opening demo balance",
        )
        if account.pk and account.ledger_entries.exists():
            domain.require(
                opening_balance == account.opening_demo_balance,
                "Opening balance cannot be changed after demo ledger entries exist.",
                409,
            )
        account.company_name = "POTLA Finance Solutions"
        account.bank_name = bank_name[:120]
        account.branch_name = branch_name[:120]
        account.account_holder_name = holder_name[:160]
        account.ifsc_code = ifsc_code
        account.account_type = "Head Office Central Account"
        account.currency = "INR"
        account.opening_demo_balance = opening_balance
        account.neft_charge = _money_value(
            request.data.get(
                "neft_charge", account.neft_charge if account.pk else "25.00"
            ),
            "NEFT charge",
            maximum=Decimal("99999999.99"),
        )
        account.rtgs_charge = _money_value(
            request.data.get(
                "rtgs_charge", account.rtgs_charge if account.pk else "50.00"
            ),
            "RTGS charge",
            maximum=Decimal("99999999.99"),
        )
        account.rtgs_minimum = _money_value(
            request.data.get(
                "rtgs_minimum", account.rtgs_minimum if account.pk else "200000.00"
            ),
            "RTGS minimum",
            maximum=Decimal("999999999999.99"),
        )
        for key in ("maker_checker_enabled", "is_active"):
            value = request.data.get(
                key, getattr(account, key) if account.pk else False
            )
            domain.require(isinstance(value, bool), f"{key} must be true or false.")
            setattr(account, key, value)
        if account_number:
            account.account_number_encrypted = _encrypt_central_account(account_number)
            account.account_number_last_four = account_number[-4:]
        account.updated_by = actor["id"]
        account.save()
        return Response(
            {"account": _central_account_payload(account), "demo_only": True},
            status=201 if not account_id else 200,
        )


class DemoBeneficiaryCreate(APIView):
    @transaction.atomic
    def post(self, request, case_id):
        workspace, actor, role, branch = finance_identity(request)
        case = scoped_case(workspace, branch, case_id, lock=True)
        domain.require(
            is_payment_eligible(case, workspace)
            and case.status
            in ("approved", "processing", "failed", "demo_failed"),
            "The case must have completed Finance and Branch approval before demo details can be edited.",
            409,
        )
        domain.require(
            not case.demo_payments.filter(
                status__in=("pending", "awaiting_approval", "successful")
            ).exists(),
            "Demo details cannot be changed while a payment is pending or after a successful payment.",
            409,
        )
        details = validate_demo_details(
            case, request.data.get("details", {})
        )
        values = {
            key: str(request.data.get(key, "")).strip()
            for key in (
                "account_holder_name",
                "bank_name",
                "bank_branch",
                "account_number",
                "confirm_account_number",
                "ifsc_code",
                "account_type",
                "beneficiary_reference",
            )
        }
        values["ifsc_code"] = values["ifsc_code"].upper()
        account_number = values["account_number"].upper()
        confirmation = values["confirm_account_number"].upper()
        domain.require(account_number == confirmation, "Account number and confirmation do not match.")
        domain.require(
            re.fullmatch(r"SAMPLE[A-Z0-9]{6,24}", account_number) is not None,
            "Use the supplied SAMPLE-prefixed demo account number; real bank account numbers are not accepted.",
        )
        domain.require(
            values["account_holder_name"].upper().startswith("SAMPLE "),
            "Demo account holder names must be clearly labelled SAMPLE.",
        )
        domain.require(
            values["bank_name"].upper().startswith("SAMPLE "),
            "Use a clearly labelled SAMPLE bank name.",
        )
        domain.require(
            values["bank_branch"].upper().startswith("SAMPLE "),
            "Use a clearly labelled SAMPLE bank branch.",
        )
        domain.require(
            IFSC_PATTERN.fullmatch(values["ifsc_code"]) is not None
            and values["ifsc_code"].startswith("DEMO"),
            "Use a valid demo IFSC in Indian format, such as DEMO0000001.",
        )
        domain.require(
            values["account_type"] in ("current", "savings"),
            "Choose Current or Savings account type.",
        )
        reference = values["beneficiary_reference"].upper()
        domain.require(
            reference.startswith("SAMPLE-") and len(reference) <= 80,
            "Beneficiary reference must be clearly labelled SAMPLE.",
        )
        domain.require(
            all(
                values[key]
                for key in (
                    "account_holder_name",
                    "bank_name",
                    "bank_branch",
                    "ifsc_code",
                )
            ),
            "Complete all sample beneficiary details.",
        )
        fingerprint = hmac.new(
            settings.SECRET_KEY.encode("utf-8"),
            account_number.encode("ascii"),
            hashlib.sha256,
        ).hexdigest()
        dealer = dealer_for(case)
        case.demo_details_snapshot = {
            **(case.demo_details_snapshot or {}),
            **details,
        }
        case.save(update_fields=["demo_details_snapshot", "updated_at"])
        case.demo_beneficiaries.filter(is_active=True).update(is_active=False)
        beneficiary = DemoDisbursementBeneficiary.objects.create(
            case=case,
            dealer=dealer,
            beneficiary_reference=reference,
            account_holder_name=values["account_holder_name"][:160],
            bank_name=values["bank_name"][:120],
            bank_branch=values["bank_branch"][:120],
            masked_account_number="**** " + account_number[-4:],
            account_fingerprint=fingerprint,
            ifsc_code=values["ifsc_code"],
            account_type=values["account_type"],
            created_by=actor["id"],
        )
        log(
            case,
            actor,
            role,
            "demo_beneficiary_saved",
            case.status,
            "Sample bank data saved without storing the account number.",
            reference,
        )
        return Response(
            {"beneficiary": beneficiary_data(beneficiary), "demo_only": True},
            status=201,
        )


class DemoBeneficiaryVerify(APIView):
    @transaction.atomic
    def post(self, request, beneficiary_id):
        workspace, actor, role, branch = finance_identity(request)
        beneficiary = (
            DemoDisbursementBeneficiary.objects.select_for_update()
            .select_related("case")
            .filter(
                pk=beneficiary_id,
                case__workspace=workspace,
                case__branch=branch,
                is_active=True,
            )
            .first()
        )
        domain.require(beneficiary, "Sample beneficiary not found.", 404)
        domain.require(
            beneficiary.account_holder_name.upper().startswith("SAMPLE ")
            and beneficiary.bank_name.upper().startswith("SAMPLE ")
            and beneficiary.ifsc_code.startswith("DEMO")
            and IFSC_PATTERN.fullmatch(beneficiary.ifsc_code)
            and len(beneficiary.account_fingerprint) == 64,
            "Sample beneficiary validation failed.",
            400,
        )
        beneficiary.verification_status = "demo_verified"
        beneficiary.verified_by = actor["id"]
        beneficiary.verified_at = timezone.now()
        beneficiary.save(
            update_fields=[
                "verification_status",
                "verified_by",
                "verified_at",
                "updated_at",
            ]
        )
        log(
            beneficiary.case,
            actor,
            role,
            "demo_beneficiary_verified",
            beneficiary.case.status,
            "DEMO VERIFIED by local sample-data validation; no bank network check was performed.",
            beneficiary.beneficiary_reference,
        )
        return Response(
            {
                "beneficiary": beneficiary_data(beneficiary),
                "verification_result": "DEMO VERIFIED",
                "message": "Simulated validation only. This does not confirm that a bank account exists or belongs to the dealer.",
            }
        )


class DemoPaymentExecute(APIView):
    @transaction.atomic
    def post(self, request, case_id):
        workspace, actor, role, branch = finance_identity(request)
        case = scoped_case(workspace, branch, case_id, lock=True)
        return create_demo_payment(request, workspace, actor, case)


class DemoPaymentList(APIView):
    def get(self, request, payment_id=None):
        workspace, actor, role, branch = finance_identity(request)
        if payment_id is not None:
            payment = (
                DemoDisbursementPayment.objects.select_related(
                    "case", "beneficiary", "case__application"
                )
                .filter(
                    workspace=workspace,
                    case__branch=branch,
                    pk=payment_id,
                )
                .first()
            )
            domain.require(payment, "Demo payment not found.", 404)
            return Response({"payment": payment_payload(payment, workspace)})

        queryset = DemoDisbursementPayment.objects.filter(
            workspace=workspace, case__branch=branch
        ).select_related(
            "case",
            "case__application",
            "case__application__product",
            "case__application__vehicle",
            "case__application__dealer",
            "beneficiary",
        )
        requested_branch = request.query_params.get("branch", "").strip()
        domain.require(
            not requested_branch or requested_branch == branch,
            "You may only view your assigned branch.",
            403,
        )
        status_filter = request.query_params.get("status", "").strip().lower()
        domain.require(
            not status_filter
            or status_filter
            in ("successful", "failed", "pending", "awaiting_approval"),
            "Choose a valid demo payment status.",
        )
        if status_filter:
            queryset = queryset.filter(status=status_filter)
        dealer_filter = request.query_params.get("dealer", "").strip()
        if dealer_filter:
            queryset = queryset.filter(
                Q(beneficiary__dealer__name__icontains=dealer_filter)
                | Q(case__application__dealer__name__icontains=dealer_filter)
            )
        start = request.query_params.get("date_from", "").strip()
        end = request.query_params.get("date_to", "").strip()
        if start:
            try:
                queryset = queryset.filter(created_at__date__gte=date.fromisoformat(start))
            except ValueError:
                raise domain.DomainError("Enter a valid start date.")
        if end:
            try:
                queryset = queryset.filter(created_at__date__lte=date.fromisoformat(end))
            except ValueError:
                raise domain.DomainError("Enter a valid end date.")
        if start and end:
            domain.require(
                date.fromisoformat(start) <= date.fromisoformat(end),
                "The start date must not be after the end date.",
            )
        rows = [payment_payload(payment, workspace) for payment in queryset]
        metrics = {
            "pending": sum(row["status"] == "pending" for row in rows),
            "awaiting_approval": sum(
                row["status"] == "awaiting_approval" for row in rows
            ),
            "successful": sum(row["status"] == "successful" for row in rows),
            "failed": sum(row["status"] == "failed" for row in rows),
            "neft_successful": sum(
                row["payment_mode"] == "NEFT" and row["status"] == "successful"
                for row in rows
            ),
            "rtgs_successful": sum(
                row["payment_mode"] == "RTGS" and row["status"] == "successful"
                for row in rows
            ),
            "neft_failed": sum(
                row["payment_mode"] == "NEFT" and row["status"] == "failed"
                for row in rows
            ),
            "rtgs_failed": sum(
                row["payment_mode"] == "RTGS" and row["status"] == "failed"
                for row in rows
            ),
            "processed": len(rows),
            "amount": str(
                sum(
                    (
                        Decimal(row["payment_amount"])
                        for row in rows
                        if row["status"] == "successful"
                    ),
                    Decimal("0.00"),
                )
            ),
            "neft_amount": str(
                sum(
                    (
                        Decimal(row["payment_amount"])
                        for row in rows
                        if row["payment_mode"] == "NEFT"
                        and row["status"] == "successful"
                    ),
                    Decimal("0.00"),
                )
            ),
            "rtgs_amount": str(
                sum(
                    (
                        Decimal(row["payment_amount"])
                        for row in rows
                        if row["payment_mode"] == "RTGS"
                        and row["status"] == "successful"
                    ),
                    Decimal("0.00"),
                )
            ),
        }
        return Response({"count": len(rows), "metrics": metrics, "results": rows})


class DemoPaymentRefresh(APIView):
    @transaction.atomic
    def post(self, request, payment_id):
        workspace, actor, role, branch = finance_identity(request)
        payment = (
            DemoDisbursementPayment.objects.select_for_update()
            .select_related("case", "beneficiary", "case__application")
            .filter(
                workspace=workspace,
                case__branch=branch,
                pk=payment_id,
            )
            .first()
        )
        domain.require(payment, "Demo payment not found.", 404)
        case = LoanDisbursement.objects.select_for_update().get(pk=payment.case_id)
        domain.require(payment.status == "pending", "Only pending demo payments can be refreshed.", 409)
        outcome = settings.DEMO_PAYMENT_REFRESH_OUTCOME
        domain.require(
            outcome in PAYMENT_OUTCOMES,
            "Demo payment refresh outcome must be SUCCESS, FAILED or PENDING.",
            503,
        )
        apply_simulator_outcome(payment, case, workspace, actor, outcome)
        payment.refresh_from_db()
        return payment_result(payment, workspace, 200)


class DemoPaymentApprove(APIView):
    @transaction.atomic
    def post(self, request, payment_id):
        workspace, actor, role, branch = finance_identity(request)
        payment = (
            DemoDisbursementPayment.objects.select_for_update()
            .filter(
                workspace=workspace,
                case__branch=branch,
                pk=payment_id,
            )
            .first()
        )
        domain.require(payment, "Demo payment not found.", 404)
        case = scoped_case(workspace, branch, payment.case_id, lock=True)
        domain.require(
            payment.status == "awaiting_approval",
            "Only demo payments awaiting checker authorization can be approved.",
            409,
        )
        domain.require(
            payment.processed_by != actor["id"],
            "The payment maker cannot authorize the same payment.",
            403,
        )
        remarks = str(request.data.get("remarks", "")).strip()[:1000]
        domain.require(
            payment.simulator_outcome in PAYMENT_OUTCOMES,
            "Demo payment simulator outcome is misconfigured.",
            503,
        )
        old_status = case.status
        payment.authorized_by = actor["id"]
        payment.authorized_at = timezone.now()
        payment.save(update_fields=["authorized_by", "authorized_at", "updated_at"])
        log(
            case,
            actor,
            role,
            "demo_payment_checker_approved",
            old_status,
            remarks or "Second-person demo checker authorization recorded.",
            payment.transaction_reference,
        )
        apply_simulator_outcome(
            payment, case, workspace, actor, payment.simulator_outcome
        )
        payment.refresh_from_db()
        return payment_result(payment, workspace, 200)


class DemoPaymentRetry(APIView):
    @transaction.atomic
    def post(self, request, payment_id):
        workspace, actor, role, branch = finance_identity(request)
        previous = (
            DemoDisbursementPayment.objects.select_for_update()
            .select_related("case")
            .filter(
                workspace=workspace,
                case__branch=branch,
                pk=payment_id,
            )
            .first()
        )
        domain.require(previous, "Demo payment not found.", 404)
        domain.require(
            previous.status == "failed",
            "Only failed demo payments can be retried.",
            409,
        )
        case = scoped_case(workspace, branch, previous.case_id, lock=True)
        return create_demo_payment(request, workspace, actor, case)


class DemoPaymentReceipt(APIView):
    def get(self, request, payment_id):
        workspace, actor, role, branch = finance_identity(request)
        payment = (
            DemoDisbursementPayment.objects.select_related(
                "case", "beneficiary", "case__application"
            )
            .filter(
                workspace=workspace,
                case__branch=branch,
                pk=payment_id,
                status="successful",
            )
            .first()
        )
        domain.require(payment, "Successful demo receipt not found.", 404)
        receipt = DemoDisbursementReceipt.objects.filter(payment=payment).first()
        domain.require(receipt, "Demo payment receipt is not available.", 404)
        data = payment_payload(payment, workspace)
        rows = [
            ["Receipt number", receipt.receipt_number],
            ["Payment status", "SUCCESSFUL · DEMO"],
            ["Transaction reference", payment.transaction_reference],
            ["Application number", payment.case.application_reference],
            ["Customer", data["customer_name"]],
            ["Dealer", data["dealer_name"]],
            ["Beneficiary", data["beneficiary_name"]],
            ["Bank", data["bank_name"]],
            ["Account", data["masked_account_number"]],
            ["IFSC", data["ifsc_code"]],
            ["Source Account", data["source_account"].get("account_reference", "")],
            ["Payment Rail", payment.payment_mode],
            ["Simulated UTR", payment.simulated_utr_reference],
            ["Payment amount", "INR " + data["payment_amount"]],
            ["Transaction charges", "INR " + data["transaction_charges"]],
            ["Total demo account debit", "INR " + data["total_debit"]],
            ["Payment date", payment.created_at.isoformat()],
            ["Processed by", data["processed_by_name"]],
            ["Funds transferred", "NO — simulated only"],
        ]
        return report_file(
            "DEMO NEFT / RTGS PAYMENT ADVICE",
            ["Field", "Value"],
            rows,
            "DEMO / SANDBOX only. This receipt is not proof of a real bank transfer.",
            "pdf",
            receipt.receipt_number,
        )


class DemoPaymentHistory(APIView):
    def get(self, request, payment_id=None):
        workspace, actor, role, branch = finance_identity(request)
        queryset = DisbursementHistory.objects.filter(
            case__workspace=workspace,
            case__branch=branch,
            action__startswith="demo_",
        ).select_related("case").order_by("-created_at")
        if payment_id is not None:
            payment = DemoDisbursementPayment.objects.filter(
                workspace=workspace, case__branch=branch, pk=payment_id
            ).first()
            domain.require(payment, "Demo payment not found.", 404)
            queryset = queryset.filter(case=payment.case)
        return Response(
            {
                "count": queryset.count(),
                "results": [
                    {
                        "application_reference": row.case.application_reference,
                        "branch": row.case.branch,
                        "action": row.action,
                        "actor": row.actor,
                        "actor_name": next(
                            (
                                profile.get("name", row.actor)
                                for profile in workspace.data.get("profiles", [])
                                if profile.get("id") == row.actor
                            ),
                            row.actor,
                        ),
                        "actor_role": row.actor_role,
                        "reference": row.transaction_reference or row.approval_reference,
                        "remarks": row.remarks,
                        "created_at": row.created_at.isoformat(),
                    }
                    for row in queryset[:200]
                ],
            }
        )
