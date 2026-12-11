import re
import secrets
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
import io
from xml.sax.saxutils import escape

from django.db import transaction
from django.utils import timezone
from django.http import FileResponse
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
from reportlab.graphics import renderPDF
from reportlab.graphics.barcode.qr import QrCodeWidget
from reportlab.graphics.shapes import Drawing

from .domain import digest, require
from .models import (
    AuditEvent,
    AutoLoanAccount,
    AutoPayment,
    ForeclosureApproval,
    ForeclosureCalculation,
    ForeclosurePayment,
    ForeclosureRequest,
    FinancePortalAuditEvent,
    LoanCertificate,
    LoanClosure,
    LoanClosureApproval,
    LoanSettlement,
    LoanSettlementPayment,
)


MONEY = Decimal("0.01")


def money(value):
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return Decimal("0.00")
    if not result.is_finite():
        return Decimal("0.00")
    return result.quantize(MONEY)


def next_foreclosure_number(workspace, prefix):
    today = timezone.localdate()
    count = ForeclosureRequest.objects.filter(
        workspace=workspace,
        created_at__date=today,
    ).count()
    return f"{prefix}/{prefix[:2]}-{today.year}/{count + 1:06d}"


def statement_number(workspace):
    count = ForeclosureCalculation.objects.filter(
        foreclosure_request__workspace=workspace
    ).count()
    return f"FC/VMPL/{timezone.localdate().year}/{count + 1:06d}"


def audit(workspace, actor, action, target, before, after):
    AuditEvent.objects.create(
        workspace=workspace,
        actor=actor,
        action=action,
        target=str(target),
        before_hash=digest(before),
        after_hash=digest(after),
    )
    FinancePortalAuditEvent.objects.create(
        workspace=workspace,
        actor=actor,
        event=action,
        target=str(target),
        details={"before": before, "after": after},
    )


def outstanding_breakdown(account, calculation_date=None):
    calculation_date = calculation_date or timezone.localdate()
    schedules = list(account.schedule.all())
    unpaid = [
        item
        for item in schedules
        if item.status not in ("paid", "paid_advance")
        and item.paid_amount < item.emi_amount
    ]
    overdue = [item for item in unpaid if item.due_date < calculation_date]

    outstanding_principal = max(money(account.outstanding_principal), Decimal("0"))
    accrued_interest = sum(
        (
            item.interest_component
            * (
                (item.emi_amount - item.paid_amount) / item.emi_amount
                if item.emi_amount
                else Decimal("0")
            )
            for item in unpaid
        ),
        Decimal("0"),
    ).quantize(MONEY)
    overdue_dues = sum(
        (item.emi_amount - item.paid_amount for item in overdue),
        Decimal("0"),
    ).quantize(MONEY)
    unpaid_interest = sum(
        (
            item.interest_component
            * (
                (item.emi_amount - item.paid_amount) / item.emi_amount
                if item.emi_amount
                else Decimal("0")
            )
            for item in overdue
        ),
        Decimal("0"),
    ).quantize(MONEY)
    return outstanding_principal, accrued_interest, overdue_dues, unpaid_interest


def policy_charges(account, breakdown):
    policy = account.application.product.foreclosure_charges or {}
    effective_from = policy.get("effective_from")
    effective_to = policy.get("effective_to")
    today = timezone.localdate()
    if effective_from:
        if today < date.fromisoformat(effective_from):
            policy = {}
    if effective_to and today > date.fromisoformat(effective_to):
        policy = {}

    charge_mode = str(policy.get("mode", "none")).lower()
    if charge_mode == "fixed":
        charges = money(policy.get("fixed_amount", 0))
    elif charge_mode == "percentage":
        charges = (
            breakdown["outstanding_principal"]
            * money(policy.get("percentage", 0))
            / Decimal("100")
        ).quantize(MONEY)
    else:
        charges = Decimal("0")
    minimum = money(policy.get("minimum_amount", 0))
    maximum = money(policy.get("maximum_amount", 0))
    if minimum and charges < minimum:
        charges = minimum
    if maximum and charges > maximum:
        charges = maximum

    late = money(policy.get("late_payment_charge", 0)) if breakdown["overdue_dues"] else Decimal("0")
    gst_percent = money(policy.get("gst_percent", 18)) if policy.get("gst_applicable", True) else Decimal("0")
    taxable = charges + late
    tax = (taxable * gst_percent / Decimal("100")).quantize(MONEY)
    return charges, tax, late


@transaction.atomic
def calculate_foreclosure(request):
    request = ForeclosureRequest.objects.select_for_update().select_related(
        "loan_account",
        "loan_account__application",
        "loan_account__application__product",
    ).get(pk=request.pk)
    require(
        request.request_status in ("requested", "calculating", "verified", "rejected"),
        "This request can no longer be recalculated.",
        409,
    )
    account = AutoLoanAccount.objects.select_for_update().get(pk=request.loan_account_id)
    require(account.status == "active", "The loan is not eligible for foreclosure.", 409)

    principal, accrued, overdue, unpaid_interest = outstanding_breakdown(account)
    breakdown = {
        "outstanding_principal": principal,
        "overdue_dues": overdue,
    }
    charges, tax, late = policy_charges(account, breakdown)
    other_dues = Decimal("0")
    eligible_credits = Decimal("0")
    total = (
        principal
        + accrued
        + charges
        + tax
        + late
        + other_dues
        - eligible_credits
    ).quantize(MONEY)
    require(total >= 0, "Foreclosure quote cannot be negative.", 409)

    statement = statement_number(request.workspace)
    valid_until = timezone.now() + timedelta(days=7)
    policy_snapshot = account.application.product.foreclosure_charges or {}
    defaults = {
        "outstanding_principal": principal,
        "accrued_interest": accrued,
        "overdue_dues": overdue,
        "unpaid_interest": unpaid_interest,
        "foreclosure_charges": charges,
        "applicable_tax": tax,
        "late_payment_charges": late,
        "other_dues": other_dues,
        "eligible_credits": eligible_credits,
        "total_payable": total,
        "statement_number": statement,
        "quote_valid_until": valid_until,
        "verified": False,
        "policy_snapshot": policy_snapshot,
        "breakdown": {
            "calculation_date": timezone.now().isoformat(),
            "unpaid_interest": str(unpaid_interest),
            "quote_validity_days": 7,
            "schedule_rows_used": account.schedule.filter(
                paid_amount__lt=1
            ).count(),
        },
    }
    calculation, created = ForeclosureCalculation.objects.update_or_create(
        foreclosure_request=request,
        defaults=defaults,
    )
    before = {"request_status": request.request_status}
    request.request_status = "calculating"
    request.save(update_fields=["request_status", "updated_at"])
    audit(
        request.workspace,
        "finance",
        "foreclosure_calculated",
        request.request_number,
        before,
        {
            "request_status": request.request_status,
            "statement_number": calculation.statement_number,
            "total_payable": str(total),
        },
    )
    return calculation


@transaction.atomic
def verify_foreclosure(request, actor, verified=True, remarks=""):
    request = ForeclosureRequest.objects.select_for_update().select_related(
        "calculation"
    ).get(pk=request.pk)
    calculation = request.calculation
    require(calculation.quote_valid_until > timezone.now(), "Foreclosure quotation has expired.", 409)
    before = {"request_status": request.request_status, "verified": calculation.verified}
    if not verified:
        request.request_status = "requested"
        calculation.verified = False
        calculation.save(update_fields=["verified"])
        request.save(update_fields=["request_status", "updated_at"])
        action = "foreclosure_correction_requested"
        updated_status = "requested"
    else:
        require(request.request_status in ("calculating", "verified"), "Foreclosure request is not awaiting verification.", 409)
        calculation.verified = True
        calculation.save(update_fields=["verified"])
        request.request_status = "verified"
        request.save(update_fields=["request_status", "updated_at"])
        action = "foreclosure_verified"
        updated_status = "verified"
    ForeclosureApproval.objects.create(
        foreclosure_request=request,
        approver=actor,
        approver_name=str(actor),
        employee_id="",
        approval_level=1,
        approval_status="approved" if verified else "correction",
        remarks=remarks,
        previous_status=before["request_status"],
        updated_status=updated_status,
    )
    audit(
        request.workspace,
        actor,
        action,
        request.request_number,
        before,
        {"request_status": updated_status, "verified": calculation.verified},
    )
    return request


@transaction.atomic
def approve_foreclosure(request, actor, approver_name, employee_id, approved=True, remarks=""):
    request = ForeclosureRequest.objects.select_for_update().select_related("calculation").get(pk=request.pk)
    require(request.calculation.verified, "Foreclosure calculation must be verified first.", 409)
    require(request.request_status in ("verified", "approval_pending"), "Foreclosure is not awaiting approval.", 409)
    require(
        not request.approvals.filter(
            approver=actor,
            approval_status="approved",
        ).exists(),
        "The maker cannot approve the same foreclosure transaction.",
        409,
    )
    maker = request.approvals.filter(approval_status="approved").values_list("approver", flat=True).first()
    require(not maker or maker != actor, "Dual approval requires a different approver.", 409)
    before = {"request_status": request.request_status}
    status = "approved" if approved else "rejected"
    request.request_status = status
    request.save(update_fields=["request_status", "updated_at"])
    ForeclosureApproval.objects.create(
        foreclosure_request=request,
        approver=actor,
        approver_name=approver_name,
        employee_id=employee_id,
        approval_level=2,
        approval_status=status,
        remarks=remarks,
        previous_status=before["request_status"],
        updated_status=status,
    )
    audit(
        request.workspace,
        actor,
        "foreclosure_approved" if approved else "foreclosure_rejected",
        request.request_number,
        before,
        {"request_status": status, "remarks": remarks},
    )
    return request
