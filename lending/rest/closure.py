import os
import re
import secrets
import io
import hashlib
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.db.models import F, Q
from django.utils import timezone
from django.http import FileResponse
from xml.sax.saxutils import escape
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.permissions import AllowAny
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
from reportlab.graphics import renderPDF
from reportlab.graphics.barcode.qr import QrCodeWidget
from reportlab.graphics.shapes import Drawing

from .. import access, domain
from ..foreclosure import (
    audit,
    approve_foreclosure,
    calculate_foreclosure,
    money,
    next_foreclosure_number,
    outstanding_breakdown,
    policy_charges,
    verify_foreclosure,
)
from ..models import (
    AutoLoanApplication,
    AutoLoanAccount,
    AutoPaymentAllocation,
    ForeclosureRequest,
    ForeclosurePayment,
    LoanSettlement,
    LoanSettlementPayment,
    LoanClosure,
    LoanClosureApproval,
    LoanCertificate,
    CertificateAuditLog,
    Workspace,
    PrivateDocument,
    NOCRequest,
    LoanSanctionLetter,
    AutoSanction,
    AutoApproval,
    Branch,
)
from ..payments import configured, provider, signed


def profile_and_workspace(request):
    workspace_id, actor = request.lending_identity
    workspace = Workspace.objects.get(pk=workspace_id)
    profile = next(
        (item for item in workspace.data.get("profiles", []) if item.get("id") == actor),
        None,
    )
    domain.require(profile and profile.get("active", True), "Active account required.", 403)
    return workspace, actor, profile


def customer_account(workspace, actor, account_number):
    account = AutoLoanAccount.objects.filter(
        workspace=workspace,
        application__owner=actor,
        account_number=str(account_number).strip(),
    ).select_related("application", "application__vehicle", "application__product").first()
    domain.require(account, "Loan account not found.", 404)
    return account


def customer_document_identity(request):
    workspace, actor, profile = profile_and_workspace(request)
    domain.require(
        profile.get("role") == "Customer",
        "Customer portal access is required.",
        403,
    )
    access.authorize(workspace.data, actor, "accounts.read")
    return workspace, actor, profile


def customer_schedule_rows(account):
    today = timezone.localdate()
    rows = []
    reserved_installment_ids = set(
        AutoPaymentAllocation.objects.filter(
            installment__account=account,
            allocation_status="reserved",
            payment__payment_type="regular",
            payment__status="pending",
        ).values_list("installment_id", flat=True)
    )
    for item in account.schedule.all().order_by("installment_number"):
        bounced = AutoPaymentAllocation.objects.filter(
            installment=item,
            payment__attempts__status="failed",
            payment__attempts__failure_reason__icontains="bounce",
        ).exists()
        if item.paid_amount >= item.emi_amount:
            status = "Paid"
        elif bounced:
            status = "Bounced"
        elif item.paid_amount > 0 or item.status == "partial":
            status = "Partially Paid"
        elif item.status == "overdue" or item.due_date < today:
            status = "Overdue"
        elif item.due_date == today:
            status = "Due"
        else:
            status = "Upcoming"
        rows.append(
            {
                "installment_number": item.installment_number,
                "due_date": item.due_date.isoformat(),
                "opening_principal": str(item.opening_balance),
                "emi_amount": str(item.emi_amount),
                "principal_amount": str(item.principal_component),
                "interest_amount": str(item.interest_component),
                "closing_principal": str(item.closing_balance),
                "paid_amount": str(item.paid_amount),
                "status": status,
                "late_payment_charges": "0.00",
                "reserved": item.pk in reserved_installment_ids,
                "payable": (
                    account.status in ("active", "overdue")
                    and item.status in ("due", "partial", "overdue")
                    and item.paid_amount < item.emi_amount
                ),
            }
        )
    return rows


class CustomerSanctionLetters(APIView):
    def get(self, request):
        workspace, actor, _profile = customer_document_identity(request)
        applications = (
            AutoLoanApplication.objects.filter(
                workspace=workspace,
                owner=actor,
                status__in=("sanctioned", "accepted", "disbursed", "closed"),
                sanction__isnull=False,
            )
            .select_related("sanction", "vehicle", "product", "loan_account")
            .order_by("-created_at")
        )
        results = []
        for application in applications:
            sanction = application.sanction
            letter = (
                application.sanction_letters.filter(
                    status__in=("issued", "reissued")
                )
                .order_by("-issued_at")
                .first()
            )
            vehicle = application.vehicle
            results.append(
                {
                    "application_number": application.application_number,
                    "application_status": application.status,
                    "vehicle": " ".join(
                        part
                        for part in (
                            vehicle.manufacturer,
                            vehicle.model,
                            vehicle.variant,
                        )
                        if part
                    ),
                    "sanctioned_amount": str(sanction.approved_amount),
                    "interest_rate": str(sanction.interest_rate),
                    "tenure_months": sanction.tenure_months,
                    "emi_amount": str(
                        domain.emi(
                            float(sanction.approved_amount),
                            float(sanction.interest_rate),
                            sanction.tenure_months,
                        )
                    ),
                    "processing_fee_percent": str(
                        application.product.processing_fee_percent
                    ),
                    "terms": sanction.terms,
                    "expires_at": sanction.expires_at.isoformat(),
                    "letter_available": letter is not None,
                    "letter_status": letter.status if letter else "not_issued",
                    "sanction_letter_number": (
                        letter.sanction_letter_number if letter else ""
                    ),
                    "reference_number": letter.reference_number if letter else "",
                    "issued_at": (
                        letter.issued_at.isoformat() if letter and letter.issued_at else None
                    ),
                }
            )
        return Response({"count": len(results), "results": results})


class CustomerRepaymentSchedules(APIView):
    def get(self, request):
        workspace, actor, _profile = customer_document_identity(request)
        accounts = (
            AutoLoanAccount.objects.filter(
                workspace=workspace,
                application__owner=actor,
                application__status__in=("disbursed", "closed"),
            )
            .select_related("application", "application__vehicle")
            .prefetch_related("schedule")
            .order_by("account_number")
        )
        results = []
        for account in accounts:
            schedule = customer_schedule_rows(account)
            results.append({
                "account_number": account.account_number,
                "application_number": account.application.application_number,
                "customer_name": _profile.get("name", "Customer"),
                "vehicle": " ".join(
                    part
                    for part in (
                        account.application.vehicle.manufacturer,
                        account.application.vehicle.model,
                        account.application.vehicle.variant,
                    )
                    if part
                ),
                "principal": str(account.principal),
                "outstanding_principal": str(account.outstanding_principal),
                "interest_rate": str(account.interest_rate),
                "tenure_months": account.tenure_months,
                "emi_amount": schedule[0]["emi_amount"] if schedule else "0.00",
                "first_emi_date": account.first_emi_date.isoformat(),
                "status": account.status,
                "schedule": schedule,
            })
        return Response({"count": len(results), "results": results})


class CustomerRepaymentSchedulePDF(APIView):
    def get(self, request, account_number):
        workspace, actor, _profile = customer_document_identity(request)
        account = AutoLoanAccount.objects.filter(
            workspace=workspace,
            application__owner=actor,
            application__status__in=("disbursed", "closed"),
            account_number=account_number,
        ).select_related("application").first()
        domain.require(account, "Loan account not found.", 404)
        rows = customer_schedule_rows(account)
        domain.require(rows, "No repayment schedule is available for this account.", 404)
        from .reports import report_file

        return report_file(
            "EMI Repayment Schedule",
            [
                "EMI Number",
                "Due Date",
                "Opening Principal",
                "EMI Amount",
                "Principal Amount",
                "Interest Amount",
                "Closing Principal",
                "Payment Status",
            ],
            [
                [
                    item["installment_number"],
                    item["due_date"],
                    item["opening_principal"],
                    item["emi_amount"],
                    item["principal_amount"],
                    item["interest_amount"],
                    item["closing_principal"],
                    item["status"],
                ]
                for item in rows
            ],
            (
                f"Loan account {account.account_number} · "
                f"Outstanding principal INR {account.outstanding_principal}"
            ),
            "pdf",
            f"POTLA-EMI-Schedule-{account.account_number}",
            brand="POTLA FINANCE SOLUTIONS",
        )


def staff_identity(request, permission):
    workspace, actor, profile = profile_and_workspace(request)
    access.authorize(workspace.data, actor, permission)
    branch = str(profile.get("branch", "")).strip()
    broad = profile["role"] in ("Administrator", "Super Administrator", "System Administrator", "CFO")
    domain.require(broad or branch, "Assigned branch is required.", 403)
    return workspace, actor, profile, branch, broad


def branch_allowed(account, profile, broad, branch):
    if not broad:
        domain.require(account.application.branch == branch, "Loan is outside your assigned branch.", 403)


def dec(value):
    try:
        result = Decimal(str(value))
        return result if result.is_finite() else Decimal("0")
    except (InvalidOperation, ValueError, TypeError):
        return Decimal("0")


def document_company_details():
    fields = (
        ("Registered Office", "POTLA_REGISTERED_OFFICE", "[Company Registered Address]"),
        ("Corporate Office", "POTLA_CORPORATE_OFFICE", "[Corporate Office Address]"),
        ("CIN", "POTLA_CIN", "[If applicable and verified]"),
        ("RBI Registration Number", "POTLA_RBI_REGISTRATION_NUMBER", "[Only if applicable and verified]"),
        ("Email", "POTLA_OFFICIAL_EMAIL", "[Official Company Email]"),
        ("Website", "POTLA_WEBSITE", "[Official Website]"),
        ("Customer Support", "POTLA_CUSTOMER_SUPPORT", "[Official Phone Number]"),
    )
    return [
        (label, os.environ.get(key, "").strip() or placeholder)
        for label, key, placeholder in fields
    ]


def document_styles():
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(
        name="PFSBrand",
        parent=styles["Title"],
        fontName="Helvetica-Bold",
        fontSize=17,
        leading=20,
        textColor=colors.HexColor("#183153"),
        alignment=1,
        spaceAfter=2,
    ))
    styles.add(ParagraphStyle(
        name="PFSSection",
        parent=styles["Heading2"],
        fontName="Helvetica-Bold",
        fontSize=11,
        leading=14,
        textColor=colors.HexColor("#17634b"),
        spaceBefore=10,
        spaceAfter=6,
    ))
    styles.add(ParagraphStyle(
        name="PFSBody",
        parent=styles["BodyText"],
        fontSize=9,
        leading=13,
        textColor=colors.HexColor("#263449"),
        spaceAfter=6,
    ))
    styles.add(ParagraphStyle(
        name="PFSCell",
        parent=styles["BodyText"],
        fontSize=8,
        leading=10,
    ))
    styles.add(ParagraphStyle(
        name="PFSLabel",
        parent=styles["BodyText"],
        fontName="Helvetica-Bold",
        fontSize=8,
        leading=10,
        textColor=colors.HexColor("#183153"),
    ))
    styles.add(ParagraphStyle(
        name="PFSHeader",
        parent=styles["BodyText"],
        fontName="Helvetica-Bold",
        fontSize=8,
        leading=10,
        textColor=colors.white,
    ))
    return styles


def document_paragraph(value, style):
    return Paragraph(escape(str(value if value not in (None, "") else "Not available")), style)


def document_table(rows, styles, widths=(155, 325), header=False):
    converted = []
    for row_index, row in enumerate(rows):
        cell_style = styles["PFSHeader"] if header and row_index == 0 else styles["PFSCell"]
        converted.append([document_paragraph(value, cell_style) for value in row])
    table = Table(converted, colWidths=list(widths), repeatRows=1 if header else 0, hAlign="LEFT")
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#183153")) if header else
            ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#eaf0f6")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white) if header else
            ("TEXTCOLOR", (0, 0), (0, -1), colors.HexColor("#183153")),
        ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#cbd5e1")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))
    return table


def document_page(canvas, doc):
    canvas.saveState()
    page_width, _ = A4
    canvas.setFillColor(colors.HexColor("#e8edf3"))
    canvas.setFont("Helvetica-Bold", 27)
    canvas.translate(page_width / 2, A4[1] / 2)
    canvas.rotate(35)
    canvas.drawCentredString(0, 0, "POTLA FINANCE SOLUTIONS")
    canvas.restoreState()
    canvas.saveState()
    canvas.setStrokeColor(colors.HexColor("#cbd5e1"))
    canvas.line(42, 34, page_width - 42, 34)
    canvas.setFillColor(colors.HexColor("#183153"))
    canvas.setFont("Helvetica", 7)
    canvas.drawString(42, 22, "POTLA FINANCE SOLUTIONS · AUTO LOAN DIVISION")
    canvas.drawRightString(page_width - 42, 22, f"Page {doc.page}")
    canvas.restoreState()


def document_qr(url):
    qr = QrCodeWidget(url)
    bounds = qr.getBounds()
    qr_width = bounds[2] - bounds[0]
    qr_height = bounds[3] - bounds[1]
    drawing = Drawing(72, 72, transform=[72 / qr_width, 0, 0, 72 / qr_height, 0, 0])
    drawing.add(qr)
    return drawing


class ForeclosureRequestAPI(APIView):
    @transaction.atomic
    def post(self, request):
        workspace, actor, profile = profile_and_workspace(request)
        access.authorize(workspace.data, actor, "payments.pay")
        account = customer_account(workspace, actor, request.data.get("loan_account_number"))
        domain.require(account.status in ("active", "overdue"), "Loan is not eligible for foreclosure.", 409)
        domain.require(
            not ForeclosureRequest.objects.filter(
                loan_account=account,
                request_status__in=("requested","calculating","verified","approval_pending","approved","payment_pending"),
            ).exists(),
            "An active foreclosure request already exists for this loan.",
            409,
        )
        reason = str(request.data.get("foreclosure_reason", "")).strip()
        domain.require(10 <= len(reason) <= 500, "Provide a foreclosure reason between 10 and 500 characters.")
        preferred = request.data.get("preferred_payment_date")
        preferred_date = None
        if preferred:
            try:
                preferred_date = timezone.datetime.strptime(str(preferred), "%Y-%m-%d").date()
            except ValueError:
                domain.require(False, "Preferred payment date is invalid.")
        if preferred_date:
            domain.require(preferred_date >= timezone.localdate(), "Preferred payment date cannot be in the past.")
        count = ForeclosureRequest.objects.filter(workspace=workspace).count()
        foreclosure = ForeclosureRequest.objects.create(
            workspace=workspace,
            customer=actor,
            loan_account=account,
            request_number=f"FC/VMPL/{timezone.localdate().year}/{count + 1:06d}",
            preferred_payment_date=preferred_date,
            foreclosure_reason=reason,
            contact_number=str(request.data.get("contact_number", "")).strip(),
            email=str(request.data.get("email", "")).strip(),
            additional_remarks=str(request.data.get("additional_remarks", "")).strip(),
            request_status="requested",
        )
        audit(
            workspace,
            actor,
            "foreclosure_request_created",
            foreclosure.request_number,
            {"request_status": "none"},
            {"request_status": "requested", "loan_account": account.account_number},
        )
        return Response({"request_id": foreclosure.pk, "request_number": foreclosure.request_number, "status": "REQUESTED"}, status=201)

    def get(self, request):
        workspace, actor, profile = profile_and_workspace(request)
        access.authorize(workspace.data, actor, "accounts.read")
        requests = ForeclosureRequest.objects.filter(
            workspace=workspace,
            customer=actor,
        ).select_related("loan_account", "loan_account__application", "calculation").order_by("-created_at")
        results = []
        for item in requests:
            calculation = getattr(item, "calculation", None)
            results.append({
                "request_id": item.pk,
                "request_number": item.request_number,
                "account_number": item.loan_account.account_number,
                "status": item.request_status,
                "created_at": item.created_at.isoformat(),
                "statement_number": calculation.statement_number if calculation else None,
                "total_payable": str(calculation.total_payable) if calculation else None,
            })
        return Response({"count": len(results), "results": results})


class ForeclosureMyRequests(ForeclosureRequestAPI):
    pass


class ForeclosureStatement(APIView):
    def get(self, request, request_id):
        workspace, actor, profile = profile_and_workspace(request)
        access.authorize(workspace.data, actor, "accounts.read")
        foreclosure = ForeclosureRequest.objects.select_related(
            "loan_account",
            "loan_account__application",
            "loan_account__application__vehicle",
            "calculation",
        ).filter(pk=request_id, workspace=workspace, customer=actor).first()
        domain.require(foreclosure and hasattr(foreclosure, "calculation"), "Foreclosure statement not found.", 404)
        calculation = foreclosure.calculation
        account = foreclosure.loan_account
        application = account.application
        vehicle = application.vehicle
        customer = next(
            (item for item in workspace.data.get("profiles", []) if item.get("id") == actor),
            {},
        )
        return Response({
            "company": "POTLA FINANCE SOLUTIONS",
            "statement_number": calculation.statement_number,
            "request_number": foreclosure.request_number,
            "customer_name": customer.get("name", "Customer"),
            "customer_id": actor,
            "account_number": account.account_number,
            "vehicle": {
                "registration_number": vehicle.registration_number,
                "make": vehicle.manufacturer,
                "model": vehicle.model,
                "chassis_number": vehicle.vin,
                "engine_number": vehicle.engine_number,
            },
            "sanctioned_amount": str(account.principal),
            "outstanding_principal": str(calculation.outstanding_principal),
            "accrued_interest": str(calculation.accrued_interest),
            "overdue_dues": str(calculation.overdue_dues),
            "unpaid_interest": str(calculation.unpaid_interest),
            "foreclosure_charges": str(calculation.foreclosure_charges),
            "applicable_tax": str(calculation.applicable_tax),
            "late_payment_charges": str(calculation.late_payment_charges),
            "other_dues": str(calculation.other_dues),
            "eligible_credits": str(calculation.eligible_credits),
            "total_foreclosure_amount": str(calculation.total_payable),
            "calculation_date": calculation.calculation_date.isoformat(),
            "valid_until": calculation.quote_valid_until.isoformat(),
            "expired": calculation.quote_valid_until <= timezone.now(),
            "request_status": foreclosure.request_status,
        })


class FinanceForeclosureRequests(APIView):
    def get(self, request):
        workspace, actor, profile, branch, broad = staff_identity(request, "finance.records.read")
        queryset = ForeclosureRequest.objects.filter(workspace=workspace).select_related(
            "loan_account",
            "loan_account__application",
            "calculation",
        ).order_by("-created_at")
        if not broad:
            queryset = queryset.filter(loan_account__application__branch=branch)
        results = []
        for item in queryset:
            calculation = getattr(item, "calculation", None)
            results.append({
                "request_id": item.pk,
                "request_number": item.request_number,
                "customer_id": item.customer,
                "account_number": item.loan_account.account_number,
                "branch": item.loan_account.application.branch,
                "status": item.request_status,
                "foreclosure_reason": item.foreclosure_reason,
                "preferred_payment_date": item.preferred_payment_date.isoformat() if item.preferred_payment_date else None,
                "total_payable": str(calculation.total_payable) if calculation else None,
                "quote_valid_until": calculation.quote_valid_until.isoformat() if calculation else None,
            })
        return Response({"count": len(results), "results": results})


class FinanceForeclosureCalculate(APIView):
    def post(self, request):
        workspace, actor, profile, branch, broad = staff_identity(request, "finance.records.read")
        foreclosure = ForeclosureRequest.objects.select_related(
            "loan_account",
            "loan_account__application",
        ).filter(pk=request.data.get("request_id"), workspace=workspace).first()
        domain.require(foreclosure, "Foreclosure request not found.", 404)
        branch_allowed(foreclosure.loan_account, profile, broad, branch)
        calculation = calculate_foreclosure(foreclosure)
        return Response({"request_id": foreclosure.pk, "statement_number": calculation.statement_number, "total_payable": str(calculation.total_payable)})


class FinanceForeclosureVerify(APIView):
    def post(self, request):
        workspace, actor, profile, branch, broad = staff_identity(request, "finance.reconcile")
        foreclosure = ForeclosureRequest.objects.select_related("loan_account").filter(
            pk=request.data.get("request_id"), workspace=workspace
        ).first()
        domain.require(foreclosure, "Foreclosure request not found.", 404)
        branch_allowed(foreclosure.loan_account, profile, broad, branch)
        verify_foreclosure(foreclosure, actor, verified=bool(request.data.get("verified", True)), remarks=str(request.data.get("remarks", "")).strip())
        foreclosure.refresh_from_db()
        return Response({"request_id": foreclosure.pk, "status": foreclosure.request_status})


class FinanceForeclosureApprove(APIView):
    def post(self, request):
        workspace, actor, profile, branch, broad = staff_identity(request, "finance.post")
        foreclosure = ForeclosureRequest.objects.select_related("loan_account").filter(
            pk=request.data.get("request_id"), workspace=workspace
        ).first()
        domain.require(foreclosure, "Foreclosure request not found.", 404)
        branch_allowed(foreclosure.loan_account, profile, broad, branch)
        domain.require(profile["role"] in ("Branch Manager", "CFO", "Administrator", "Super Administrator", "System Administrator"), "Approval role required.", 403)
        approve_foreclosure(
            foreclosure,
            actor,
            profile.get("name", actor),
            profile.get("employee_id", ""),
            approved=bool(request.data.get("approved", True)),
            remarks=str(request.data.get("remarks", "")).strip(),
        )
        foreclosure.refresh_from_db()
        return Response({"request_id": foreclosure.pk, "status": foreclosure.request_status})


class ForeclosurePaymentInitiate(APIView):
    @transaction.atomic
    def post(self, request):
        workspace, actor, profile = profile_and_workspace(request)
        access.authorize(workspace.data, actor, "payments.pay")
        domain.require(configured(), "Online checkout is not configured.", 503)
        foreclosure = ForeclosureRequest.objects.select_for_update().select_related(
            "calculation",
            "loan_account",
        ).filter(pk=request.data.get("request_id"), workspace=workspace, customer=actor).first()
        domain.require(foreclosure, "Foreclosure request not found.", 404)
        domain.require(foreclosure.request_status == "approved", "Foreclosure is not approved.", 409)
        domain.require(foreclosure.calculation.quote_valid_until > timezone.now(), "Foreclosure quotation has expired. Recalculate it.", 409)
        key = str(request.data.get("idempotency_key", "")).strip()
        domain.require(re.fullmatch(r"[A-Za-z0-9._:-]{8,100}", key), "A valid idempotency key is required.")
        existing = ForeclosurePayment.objects.select_for_update().filter(
            foreclosure_request=foreclosure,
            idempotency_key=key,
        ).first()
        if existing:
            domain.require(existing.status == "pending", "This payment request has already been processed.", 409)
            return Response({"payment_id": existing.pk, "order_id": existing.provider_order_id, "amount": int(existing.amount * 100), "currency": "INR", "key": os.environ["RAZORPAY_KEY_ID"], "duplicate": True})
        amount = foreclosure.calculation.total_payable
        remote = provider("orders", {
            "amount": int(amount * 100),
            "currency": "INR",
            "receipt": str(foreclosure.request_number).replace("/", "-")[:40],
            "notes": {"loan_account": foreclosure.loan_account.account_number, "payment_type": "foreclosure"},
        })
        domain.require(re.fullmatch(r"order_[A-Za-z0-9]+", remote.get("id", "")) and remote.get("amount") == int(amount * 100) and remote.get("currency") == "INR", "Invalid payment provider order.", 502)
        payment = ForeclosurePayment.objects.create(
            foreclosure_request=foreclosure,
            provider_order_id=remote["id"],
            amount=amount,
            status="pending",
            idempotency_key=key,
        )
        foreclosure.request_status = "payment_pending"
        foreclosure.save(update_fields=["request_status", "updated_at"])
        audit(workspace, actor, "foreclosure_payment_initiated", foreclosure.request_number, {"status": "approved"}, {"status": "payment_pending", "amount": str(amount)})
        return Response({"payment_id": payment.pk, "order_id": payment.provider_order_id, "amount": int(amount * 100), "currency": "INR", "key": os.environ["RAZORPAY_KEY_ID"]}, status=201)


class ForeclosurePaymentConfirm(APIView):
    @transaction.atomic
    def post(self, request):
        workspace, actor, profile = profile_and_workspace(request)
        access.authorize(workspace.data, actor, "payments.pay")
        order_id = str(request.data.get("razorpay_order_id", "")).strip()
        payment_id = str(request.data.get("razorpay_payment_id", "")).strip()
        payment = ForeclosurePayment.objects.select_for_update().select_related(
            "foreclosure_request",
            "foreclosure_request__loan_account",
            "foreclosure_request__calculation",
        ).filter(
            provider_order_id=order_id,
            foreclosure_request__workspace=workspace,
            foreclosure_request__customer=actor,
        ).first()
        domain.require(payment, "Foreclosure order not found.", 404)
        domain.require(
            re.fullmatch(r"order_[A-Za-z0-9]+", order_id)
            and re.fullmatch(r"pay_[A-Za-z0-9]+", payment_id)
            and signed(
                f"{order_id}|{payment_id}".encode(),
                request.data.get("razorpay_signature"),
                os.environ.get("RAZORPAY_KEY_SECRET"),
            ),
            "Payment signature verification failed.",
        )
        paid = provider("payments/" + payment_id)
        domain.require(
            paid.get("id") == payment_id
            and paid.get("order_id") == order_id
            and paid.get("status") == "captured"
            and paid.get("captured") is True
            and paid.get("currency") == "INR"
            and paid.get("amount") == int(payment.amount * 100),
            "Verified capture does not match the foreclosure quote.",
            409,
        )
        if payment.status == "settled":
            domain.require(payment.provider_payment_id == payment_id, "Order was settled by a different payment.", 409)
            return Response({"payment_id": payment.pk, "receipt_number": payment.receipt_number, "duplicate": True})
        account = AutoLoanAccount.objects.select_for_update().get(pk=payment.foreclosure_request.loan_account_id)
        unresolved = account.payments.filter(status__in=("pending", "refund_initiated")).exists()
        domain.require(not unresolved, "The account has unresolved payments and cannot close.", 409)
        foreclosure = ForeclosureRequest.objects.select_for_update().get(pk=payment.foreclosure_request_id)
        domain.require(foreclosure.request_status == "payment_pending", "Foreclosure payment state changed.", 409)
        received_at = timezone.now()
        payment.provider_payment_id = payment_id
        payment.status = "settled"
        payment.gateway_method = str(paid.get("method", "gateway"))[:32]
        payment.receipt_number = f"FC-RCPT/{timezone.localdate().year}/{payment.pk:08d}"
        payment.received_at = received_at
        payment.save(update_fields=["provider_payment_id","status","gateway_method","receipt_number","received_at"])
        foreclosure.request_status = "paid"
        foreclosure.save(update_fields=["request_status", "updated_at"])
        audit(
            workspace,
            actor,
            "foreclosure_payment_verified",
            foreclosure.request_number,
            {"status": "payment_pending"},
            {"status": "paid", "provider_payment_id": payment_id, "receipt": payment.receipt_number},
        )
        return Response({"payment_id": payment.pk, "receipt_number": payment.receipt_number, "status": "paid"})


class FinanceSettlementRequests(APIView):
    def get(self, request):
        workspace, actor, profile, branch, broad = staff_identity(request, "finance.records.read")
        queryset = LoanSettlement.objects.filter(workspace=workspace).select_related("loan_account","loan_account__application").order_by("-created_at")
        if not broad:
            queryset = queryset.filter(loan_account__application__branch=branch)
        return Response({"count": queryset.count(), "results": [{
            "settlement_id": item.pk,
            "settlement_reference": item.settlement_reference,
            "account_number": item.loan_account.account_number,
            "customer_id": item.customer,
            "status": item.settlement_status,
            "original_outstanding": str(item.original_outstanding),
            "proposed_amount": str(item.proposed_amount),
            "approved_amount": str(item.approved_amount) if item.approved_amount is not None else None,
            "waiver_amount": str(item.waiver_amount),
            "validity_until": item.validity_until.isoformat() if item.validity_until else None,
        } for item in queryset]})

    @transaction.atomic
    def post(self, request):
        workspace, actor, profile, branch, broad = staff_identity(request, "finance.post")
        account = AutoLoanAccount.objects.select_for_update().select_related("application","application__product").filter(
            workspace=workspace,
            account_number=str(request.data.get("account_number", "")).strip(),
        ).first()
        domain.require(account, "Loan account not found.", 404)
        branch_allowed(account, profile, broad, branch)
        domain.require(account.status in ("active", "overdue"), "Loan is not eligible for settlement.", 409)
        principal, accrued, overdue, unpaid_interest = outstanding_breakdown(account)
        _, _, late = policy_charges(account, {"outstanding_principal": principal, "overdue_dues": overdue})
        original = principal + accrued + overdue + late
        proposed = dec(request.data.get("proposed_amount"))
        domain.require(proposed > 0 and proposed < original, "Approved settlement amount must be positive and below contractual outstanding.", 409)
        reason = str(request.data.get("settlement_reason", "")).strip()
        domain.require(len(reason) >= 10, "A settlement reason is required.", 400)
        count = LoanSettlement.objects.filter(workspace=workspace).count()
        waiver = (original - proposed).quantize(Decimal("0.01"))
        settlement = LoanSettlement.objects.create(
            workspace=workspace,
            customer=account.application.owner,
            loan_account=account,
            settlement_reference=f"SET/VMPL/{timezone.localdate().year}/{count + 1:06d}",
            original_outstanding=original,
            principal_outstanding=principal,
            interest_outstanding=accrued + unpaid_interest,
            overdue_dues=overdue,
            penal_charges=late,
            proposed_amount=proposed,
            approved_amount=proposed,
            waiver_amount=waiver,
            waiver_breakdown={"principal": str(principal), "interest": str(accrued + unpaid_interest), "overdue": str(overdue), "penal": str(late)},
            settlement_reason=reason,
            settlement_status="approval_pending",
            payment_deadline=request.data.get("payment_deadline") or None,
        )
        audit(workspace, actor, "settlement_proposed", settlement.settlement_reference, {"status": "none"}, {"status": "approval_pending", "original": str(original), "approved": str(proposed), "waiver": str(waiver)})
        return Response({"settlement_id": settlement.pk, "settlement_reference": settlement.settlement_reference, "status": settlement.settlement_status}, status=201)


class FinanceSettlementApprove(APIView):
    @transaction.atomic
    def post(self, request):
        workspace, actor, profile, branch, broad = staff_identity(request, "finance.post")
        settlement = LoanSettlement.objects.select_for_update().select_related("loan_account","loan_account__application").filter(pk=request.data.get("settlement_id"), workspace=workspace).first()
        domain.require(settlement, "Settlement not found.", 404)
        branch_allowed(settlement.loan_account, profile, broad, branch)
        domain.require(profile["role"] in ("Branch Manager","CFO","Administrator","Super Administrator","System Administrator"), "Settlement approval role required.", 403)
        approved = bool(request.data.get("approved", True))
        settlement.settlement_status = "approved" if approved else "rejected"
        settlement.approved_by = actor
        settlement.approved_at = timezone.now() if approved else None
        settlement.validity_until = timezone.now() + timedelta(days=7) if approved else None
        settlement.save(update_fields=["settlement_status","approved_by","approved_at","validity_until","updated_at"])
        audit(workspace, actor, "settlement_approved" if approved else "settlement_rejected", settlement.settlement_reference, {"status": "approval_pending"}, {"status": settlement.settlement_status})
        return Response({"settlement_id": settlement.pk, "status": settlement.settlement_status})


class LoanClosureVerify(APIView):
    @transaction.atomic
    def post(self, request):
        workspace, actor, profile, branch, broad = staff_identity(request, "accounts.read")
        account = AutoLoanAccount.objects.select_for_update().select_related("application","application__vehicle").filter(
            workspace=workspace,
            account_number=str(request.data.get("account_number", "")).strip(),
        ).first()
        domain.require(account, "Loan account not found.", 404)
        branch_allowed(account, profile, broad, branch)
        unresolved = account.payments.filter(status__in=("pending","refund_initiated","partially_refunded")).exists()
        unpaid = account.schedule.filter(paid_amount__lt=F("emi_amount")).exists()
        eligible = account.status != "closed" and not unresolved and not unpaid
        return Response({
            "account_number": account.account_number,
            "eligible": eligible,
            "unpaid_emis": unpaid,
            "unresolved_payments": unresolved,
            "account_status": account.status,
        })


class LoanClosureComplete(APIView):
    @transaction.atomic
    def post(self, request):
        workspace, actor, profile, branch, broad = staff_identity(request, "finance.post")
        account = AutoLoanAccount.objects.select_for_update().select_related("application").filter(
            workspace=workspace,
            account_number=str(request.data.get("account_number", "")).strip(),
        ).first()
        domain.require(account, "Loan account not found.", 404)
        branch_allowed(account, profile, broad, branch)
        unresolved = account.payments.filter(status__in=("pending","refund_initiated","partially_refunded")).exists()
        unpaid = account.schedule.filter(paid_amount__lt=F("emi_amount")).exists()
        domain.require(not unresolved and not unpaid, "Loan closure is blocked by outstanding dues or unresolved transactions.", 409)
        principal, accrued, overdue, unpaid_interest = outstanding_breakdown(account)
        final_outstanding = principal + accrued + overdue
        domain.require(final_outstanding == Decimal("0"), "Final balance must be zero before closure.", 409)
        domain.require(account.status != "closed", "Loan is already closed.", 409)
        closure_type = str(request.data.get("closure_type", "normal"))
        domain.require(closure_type in ("normal","foreclosure","settlement","special"), "Invalid closure type.", 400)
        count = LoanClosure.objects.filter(workspace=workspace).count()
        closure = LoanClosure.objects.create(
            workspace=workspace,
            loan_account=account,
            closure_reference=f"LC/VMPL/{timezone.localdate().year}/{count + 1:06d}",
            closure_type=closure_type,
            final_outstanding=Decimal("0"),
            closure_status="approval_pending",
        )
        account.status = "closed"
        account.save(update_fields=["status"])
        closure.closure_status = "closed"
        closure.approved_by = actor
        closure.approval_remarks = str(request.data.get("remarks", "")).strip()
        closure.closure_date = timezone.localdate()
        closure.save(update_fields=["closure_status","approved_by","approval_remarks","closure_date","updated_at"])
        audit(workspace, actor, "loan_closed", closure.closure_reference, {"account_status": "active"}, {"account_status": "closed","closure_type":closure_type,"final_outstanding":"0"})
        return Response({"closure_reference": closure.closure_reference, "status": "closed", "closure_date": closure.closure_date.isoformat()})


class LoanClosureHistory(APIView):
    def get(self, request):
        workspace, actor, profile = profile_and_workspace(request)
        if profile["role"] == "Customer":
            accounts = AutoLoanAccount.objects.filter(workspace=workspace, application__owner=actor)
            closures = LoanClosure.objects.filter(workspace=workspace, loan_account__in=accounts).select_related("loan_account").order_by("-created_at")
        else:
            workspace, actor, profile, branch, broad = staff_identity(request, "accounts.read")
            closures = LoanClosure.objects.filter(workspace=workspace).select_related("loan_account","loan_account__application").order_by("-created_at")
            if not broad:
                closures = closures.filter(loan_account__application__branch=branch)
        return Response({"count": closures.count(), "results": [{
            "closure_reference": item.closure_reference,
            "account_number": item.loan_account.account_number,
            "closure_type": item.closure_type,
            "status": item.closure_status,
            "closure_date": item.closure_date.isoformat() if item.closure_date else None,
        } for item in closures]})


class LoanClosureMyLoans(APIView):
    def get(self, request):
        workspace, actor, profile = profile_and_workspace(request)
        access.authorize(workspace.data, actor, "accounts.read")
        accounts = AutoLoanAccount.objects.filter(
            workspace=workspace,
            application__owner=actor,
        ).select_related(
            "application",
            "application__vehicle",
        ).prefetch_related("schedule", "certificates", "noc_requests")
        results = []
        for account in accounts:
            schedules = list(account.schedule.all())
            paid = sum(item.status in ("paid", "paid_advance") for item in schedules)
            future = [item for item in schedules if item.paid_amount < item.emi_amount]
            latest = account.payments.filter(status="settled", received_at__isnull=False).order_by("-received_at").values_list("received_at", flat=True).first()
            results.append({
                "account_number": account.account_number,
                "application_reference": account.application.application_number,
                "vehicle_registration": account.application.vehicle.registration_number,
                "vehicle": f"{account.application.vehicle.manufacturer} {account.application.vehicle.model}".strip(),
                "sanctioned_amount": str(account.principal),
                "outstanding_principal": str(account.outstanding_principal),
                "disbursed_on": account.disbursed_on.isoformat(),
                "tenure_months": account.tenure_months,
                "total_emis": len(schedules),
                "emis_paid": paid,
                "emis_pending": len(schedules) - paid,
                "next_emi_due_date": future[0].due_date.isoformat() if future else None,
                "last_payment_date": latest.date().isoformat() if latest else None,
                "status": account.status,
                "certificates": [
                    {
                        "id": certificate.pk,
                        "certificate_number": certificate.certificate_number,
                        "certificate_type": certificate.certificate_type,
                        "status": certificate.certificate_status,
                    }
                    for certificate in account.certificates.all()
                    if certificate.certificate_status in ("issued", "reissued")
                ],
                "noc_requests": [
                    {
                        "request_number": item.request_number,
                        "status": item.request_status,
                        "created_at": item.created_at.isoformat(),
                    }
                    for item in account.noc_requests.all()
                ],
            })
        return Response({"count": len(results), "results": results})


class SanctionLetterGenerate(APIView):
    @transaction.atomic
    def post(self, request, application_id):
        workspace, actor, profile, branch, broad = staff_identity(
            request, "applications.sanction"
        )
        application = AutoLoanApplication.objects.select_for_update().select_related(
            "product", "vehicle"
        ).filter(
            application_number=application_id,
            workspace=workspace,
        ).first()
        domain.require(application, "Loan application not found.", 404)
        if not broad:
            domain.require(
                not application.branch or application.branch == branch,
                "Application is outside your assigned branch.",
                403,
            )
        sanction = AutoSanction.objects.select_related("application").filter(
            application=application
        ).first()
        domain.require(
            sanction
            and application.status in ("sanctioned", "accepted", "disbursed", "closed"),
            "Only an approved and sanctioned application can receive a sanction letter.",
            409,
        )
        existing = LoanSanctionLetter.objects.select_for_update().filter(
            application=application,
            status__in=("issued", "reissued"),
        ).first()
        domain.require(
            not existing,
            "An active sanction letter already exists.",
            409,
        )
        Workspace.objects.select_for_update().get(pk=workspace.pk)
        count = LoanSanctionLetter.objects.filter(workspace=workspace).count()
        workspace_code = workspace.pk.hex[:6].upper()
        token = secrets.token_urlsafe(36).replace("-", "").replace("_", "")[:48]
        letter = LoanSanctionLetter.objects.create(
            workspace=workspace,
            application=application,
            reference_number=f"PFS-SL-REF/{timezone.localdate().year}/{workspace_code}/{count + 1:06d}",
            sanction_letter_number=f"PFS/SL/{timezone.localdate().year}/{workspace_code}/{count + 1:06d}",
            verification_token=token,
            issued_by=actor,
            expires_at=sanction.expires_at,
            approver_snapshot={
                "approvals": [
                    {
                        "level": approval.level,
                        "role": approval.role,
                        "actor": approval.actor,
                        "decision": approval.decision,
                        "remarks": approval.remarks,
                        "created_at": approval.created_at.isoformat(),
                    }
                    for approval in application.approvals.filter(
                        decision="approved"
                    ).order_by("level", "created_at")
                ]
            },
        )
        audit(
            workspace,
            actor,
            "sanction_letter_generated",
            letter.sanction_letter_number,
            {"application_status": application.status},
            {"letter_status": "issued", "application": application.application_number},
        )
        return Response({
            "letter_id": letter.pk,
            "reference_number": letter.reference_number,
            "sanction_letter_number": letter.sanction_letter_number,
            "verification_token": token,
            "status": letter.status,
        }, status=201)


class SanctionLetterVerify(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    def get(self, request, token):
        letter = LoanSanctionLetter.objects.select_related(
            "application", "application__vehicle"
        ).filter(verification_token=token).first()
        domain.require(letter, "Sanction letter not found.", 404)
        return Response({
            "valid": letter.status in ("issued", "reissued"),
            "status": "VALID" if letter.status in ("issued", "reissued") else letter.status.upper(),
            "reference_number": letter.reference_number,
            "sanction_letter_number": letter.sanction_letter_number,
            "issued_at": letter.issued_at.isoformat() if letter.issued_at else None,
            "expires_at": letter.expires_at.isoformat(),
        })


class SanctionLetterDownload(APIView):
    def get(self, request, application_id):
        workspace, actor, profile = profile_and_workspace(request)
        application = AutoLoanApplication.objects.select_related(
            "product", "vehicle", "sanction"
        ).filter(
            application_number=application_id,
            workspace=workspace,
        ).first()
        domain.require(application, "Loan application not found.", 404)
        if profile["role"] == "Customer":
            domain.require(
                application.owner == actor,
                "Sanction letter does not belong to this customer.",
                403,
            )
        else:
            access.authorize(workspace.data, actor, "reports.read")
        letter = LoanSanctionLetter.objects.filter(
            application=application,
            status__in=("issued", "reissued"),
        ).order_by("-issued_at").first()
        domain.require(letter, "Issued sanction letter not found.", 404)
        if letter.document_file:
            stored = PrivateDocument.objects.filter(
                workspace=workspace,
                reference=letter.document_file,
            ).first()
            if stored:
                document_hash = hashlib.sha256(bytes(stored.content)).hexdigest()
                domain.require(
                    document_hash == letter.document_hash,
                    "Stored sanction letter integrity check failed.",
                    409,
                )
                audit(
                    workspace,
                    actor,
                    "sanction_letter_downloaded",
                    letter.sanction_letter_number,
                    {},
                    {"document_hash": document_hash},
                )
                return FileResponse(
                    io.BytesIO(bytes(stored.content)),
                    as_attachment=True,
                    filename=stored.filename,
                    content_type="application/pdf",
                )
        sanction = application.sanction
        customer = next(
            (
                item
                for item in workspace.data.get("profiles", [])
                if item.get("id") == application.owner
            ),
            {},
        )
        vehicle = application.vehicle
        branch_record = Branch.objects.filter(workspace=workspace).filter(
            Q(branch_name=application.branch) | Q(branch_code=application.branch)
        ).first()
        emi_amount = domain.emi(
            float(sanction.approved_amount),
            float(sanction.interest_rate),
            sanction.tenure_months,
        )
        styles = document_styles()
        out = io.BytesIO()
        doc = SimpleDocTemplate(
            out,
            pagesize=A4,
            rightMargin=42,
            leftMargin=42,
            topMargin=42,
            bottomMargin=50,
        )
        doc.author = "POTLA FINANCE SOLUTIONS"
        doc.title = "Loan Sanction Letter"
        verification_url = request.build_absolute_uri(
            f"/api/documents/verify/{letter.verification_token}/"
        )
        drawing = document_qr(verification_url)
        on_road = vehicle.on_road_price or Decimal("0")
        ltv = (
            sanction.approved_amount * Decimal("100") / on_road
            if on_road
            else Decimal("0")
        ).quantize(Decimal("0.01"))
        pan_last4 = str(customer.get("panLast4", "")).strip()
        mobile = "".join(
            character
            for character in str(customer.get("mobile", ""))
            if character.isdigit()
        )
        masked_pan = f"******{pan_last4}" if pan_last4 else "Not available"
        masked_mobile = (
            f"{'*' * max(0, len(mobile) - 4)}{mobile[-4:]}"
            if mobile
            else "Not available"
        )
        company_rows = [
            [f"{label}:", value]
            for label, value in document_company_details()
        ]
        approval_rows = [["Stage", "Approver", "Employee ID", "Designation", "Approval Date"]]
        profile_by_id = {
            str(item.get("id")): item
            for item in workspace.data.get("profiles", [])
        }
        for approval in application.approvals.filter(
            decision="approved"
        ).order_by("level", "created_at"):
            approver_profile = profile_by_id.get(str(approval.actor), {})
            approval_rows.append([
                approval.role,
                approver_profile.get("name", approval.actor),
                approver_profile.get("employeeId", "Not recorded"),
                approval.role,
                approval.created_at.date().isoformat(),
            ])
        schedule = getattr(application, "loan_account", None)
        total_repayment = (
            sum(
                (item.emi_amount for item in schedule.schedule.all()),
                Decimal("0"),
            )
            if schedule
            else None
        )
        dealer = vehicle.dealer or application.dealer
        sanction_rows = [
            ["Sanctioned Loan Amount", f"INR {sanction.approved_amount:,.2f}"],
            ["Customer Down Payment", f"INR {application.down_payment:,.2f}"],
            ["Loan Tenure", f"{sanction.tenure_months} months"],
            ["Annual Interest Rate", f"{sanction.interest_rate}% ({application.product.get_interest_type_display()})"],
            ["Interest Calculation Method", "As recorded in the approved loan product and agreement"],
            ["Estimated EMI", f"INR {emi_amount:,.2f}"],
            ["EMI Start Date", schedule.first_emi_date.isoformat() if schedule else "To be set at disbursement"],
            ["Number of Instalments", str(sanction.tenure_months)],
            ["Processing Fee", f"{application.product.processing_fee_percent}% of sanctioned amount"],
            ["Documentation Charges", "Not recorded in the approved loan record"],
            ["Applicable Taxes", "As applicable under the approved product and agreement"],
            ["Insurance Charges", f"INR {vehicle.insurance_amount:,.2f}" if vehicle.insurance_amount else "Not recorded as financed"],
            ["Other Approved Charges", "As recorded in the final loan agreement"],
            ["Total Repayment Amount", f"INR {total_repayment:,.2f}" if total_repayment is not None else "Available after repayment schedule generation"],
            ["Repayment Frequency", "Monthly"],
            ["Loan-to-Value Ratio", f"{ltv}%"],
        ]
        terms = [
            "This sanction is valid until the expiry date shown above, subject to the final loan agreement.",
            "Disbursement is subject to completion of applicable KYC, document, vehicle and dealer-invoice verification.",
            "Any required customer margin or down payment must be evidenced before disbursement.",
            "The applicable interest rate and instalment obligations are those in the approved terms and executed loan agreement.",
            "Repayment mandate registration, including NACH where applicable, must be completed before disbursement.",
            "Required vehicle registration, hypothecation and ownership documents must be completed as applicable.",
            "Insurance requirements and any financed premium must follow the approved loan terms.",
            "Late-payment or penal charges apply only where contractually agreed and properly disclosed.",
            "Prepayment and foreclosure are subject to the executed agreement and applicable policy.",
            "Events of default and recovery action are governed by the executed agreement and applicable law.",
            "Changes to sanctioned terms require authorized written approval.",
            "For grievances, use the verified customer-support details shown in the company letterhead.",
        ]
        content = [
            Table([[
                Paragraph("LOGO<br/>PLACEHOLDER", styles["PFSCell"]),
                Paragraph("POTLA FINANCE SOLUTIONS", styles["PFSBrand"]),
                Paragraph("AUTO LOAN<br/>DIVISION", styles["PFSLabel"]),
            ]], colWidths=[72, 300, 108]),
            Spacer(1, 5),
            document_table(company_rows, styles, widths=(145, 335)),
            Spacer(1, 12),
            Paragraph("LOAN SANCTION LETTER", styles["Heading1"]),
            Paragraph("Document reference and approval particulars", styles["PFSSection"]),
            Spacer(1, 12),
            document_table([
                ["Reference Number", letter.reference_number],
                ["Sanction Letter Number", letter.sanction_letter_number],
                ["Issue Date", letter.issued_at.date().isoformat()],
                ["Branch", branch_record.branch_name if branch_record else application.branch or "[Branch Name]"],
                ["Branch Code", branch_record.branch_code if branch_record and branch_record.branch_code else "Not recorded"],
                ["Authorized Department", "Auto Loan Division"],
                ["Application Number", application.application_number],
                ["Customer Name", customer.get("name", "Customer")],
                ["Customer ID", application.owner],
                ["PAN", masked_pan],
                ["Mobile", masked_mobile],
                ["Email", customer.get("email", "Not available")],
                ["Residential Address", customer.get("address", "Not available")],
                ["Occupation / Business", application.employment_type],
                ["Customer Category", application.product.get_product_type_display()],
            ], styles),
            Paragraph("Vehicle details", styles["PFSSection"]),
            document_table([
                ["Vehicle", f"{vehicle.manufacturer} {vehicle.model} {vehicle.variant}"],
                ["Vehicle Type", application.product.get_product_type_display()],
                ["Vehicle Condition", vehicle.get_condition_display()],
                ["Registration Number", vehicle.registration_number or "-"],
                ["Chassis Number", vehicle.vin or "-"],
                ["Engine Number", vehicle.engine_number or "-"],
                ["Dealer / Showroom", dealer.name if dealer else "Not recorded"],
                ["Dealer Address", dealer.address if dealer else "Not recorded"],
                ["Dealer Contact", dealer.contact_phone if dealer else "Not recorded"],
                ["Invoice Price", f"INR {vehicle.invoice_value:,.2f}"],
                ["Ex-Showroom Price", f"INR {vehicle.ex_showroom_price:,.2f}"],
                ["On-Road Price", f"INR {vehicle.on_road_price:,.2f}"],
            ], styles),
            Paragraph("Sanction and repayment summary", styles["PFSSection"]),
            document_table(sanction_rows, styles),
            Paragraph("Sanction terms and conditions", styles["PFSSection"]),
            *[Paragraph(f"{number}. {escape(term)}", styles["PFSBody"]) for number, term in enumerate(terms, start=1)],
            Paragraph(
                "This sanction letter is subject to the terms and conditions of the final loan agreement and completion of all applicable verification and documentation requirements. Sanction does not by itself constitute disbursement.",
                styles["PFSBody"],
            ),
            Paragraph("Recorded approval history", styles["PFSSection"]),
            document_table(approval_rows, styles, widths=(74, 105, 78, 105, 118), header=True),
            Spacer(1, 12),
            Table([[
                drawing,
                Paragraph(
                    "Document authenticity QR<br/><br/>Authorized signature: recorded approvals only. No handwritten or digital signature is represented by this generated copy.",
                    styles["PFSCell"],
                ),
            ]], colWidths=[90, 390]),
            Spacer(1, 10),
            Paragraph(
                "Customer acknowledgement: I confirm that I have received and reviewed the sanction terms.",
                styles["PFSBody"],
            ),
            document_table([
                ["Customer Name", customer.get("name", "Customer")],
                ["Customer Signature", "________________________________"],
                ["Date", "________________________"],
                ["Place", "________________________"],
            ], styles),
        ]
        doc.build(content, onFirstPage=document_page, onLaterPages=document_page)
        pdf_bytes = out.getvalue()
        document_hash = hashlib.sha256(pdf_bytes).hexdigest()
        letter.document_hash = document_hash
        letter.document_file = f"sanctions/{letter.sanction_letter_number.replace('/', '-')}.pdf"
        letter.save(update_fields=["document_hash", "document_file"])
        PrivateDocument.objects.update_or_create(
            workspace=workspace,
            reference=letter.document_file,
            defaults={
                "owner": application.owner,
                "filename": letter.document_file.rsplit("/", 1)[-1],
                "content_type": "application/pdf",
                "content": pdf_bytes,
            },
        )
        audit(
            workspace,
            actor,
            "sanction_letter_downloaded",
            letter.sanction_letter_number,
            {},
            {"document_hash": document_hash},
        )
        return FileResponse(
            io.BytesIO(pdf_bytes),
            as_attachment=True,
            filename=letter.document_file.rsplit("/", 1)[-1],
            content_type="application/pdf",
        )


def noc_eligibility(account):
    unresolved = account.payments.filter(
        status__in=("pending", "refund_initiated", "partially_refunded")
    ).exists()
    unpaid = account.schedule.filter(paid_amount__lt=F("emi_amount")).exists()
    reversed_or_refunded = account.payments.filter(
        status__in=("refunded", "reversed")
    ).exists()
    principal, accrued, overdue, unpaid_interest = outstanding_breakdown(account)
    closure = getattr(account, "closure", None)
    settlement = bool(closure and closure.closure_type == "settlement")
    verified_payment = account.payments.filter(
        status="settled",
        received_at__isnull=False,
    ).filter(
        (
            Q(provider_payment_id__isnull=False)
            & ~Q(provider_payment_id="")
        )
        | ~Q(bank_reference="")
    ).exists()
    if closure and closure.closure_type == "foreclosure" and closure.source_foreclosure_id:
        foreclosure_payment = getattr(closure.source_foreclosure, "payment", None)
        verified_payment = verified_payment or bool(
            foreclosure_payment
            and foreclosure_payment.status == "settled"
            and foreclosure_payment.provider_payment_id
            and foreclosure_payment.received_at
        )
    eligible = (
        account.status == "closed"
        and closure is not None
        and closure.closure_status == "closed"
        and closure.final_outstanding == Decimal("0")
        and bool(closure.approved_by or closure.approvals.filter(approval_status="approved").exists())
        and principal + accrued + overdue == Decimal("0")
        and verified_payment
        and not unpaid
        and not unresolved
        and not reversed_or_refunded
        and not settlement
    )
    return {
        "eligible": eligible,
        "account_status": account.status,
        "closure_status": closure.closure_status if closure else None,
        "closure_type": closure.closure_type if closure else None,
        "unpaid_emis": unpaid,
        "unresolved_payments": unresolved,
        "reversed_or_refunded_payments": reversed_or_refunded,
        "verified_final_payment": verified_payment,
        "outstanding_principal": str(principal),
        "accrued_interest": str(accrued),
        "overdue_dues": str(overdue),
        "unpaid_interest": str(unpaid_interest),
        "settlement_requires_separate_review": settlement,
    }


class NOCEligibility(APIView):
    def get(self, request, account_id):
        workspace, actor, profile = profile_and_workspace(request)
        account = (
            customer_account(workspace, actor, account_id)
            if profile["role"] == "Customer"
            else None
        )
        if account is None:
            workspace, actor, profile, branch, broad = staff_identity(
                request, "accounts.read"
            )
            account = AutoLoanAccount.objects.select_related(
                "application", "application__vehicle"
            ).filter(workspace=workspace, account_number=account_id).first()
            domain.require(account, "Loan account not found.", 404)
            branch_allowed(account, profile, broad, branch)
        account = AutoLoanAccount.objects.select_for_update().select_related(
            "application", "application__vehicle"
        ).get(pk=account.pk)
        return Response(noc_eligibility(account))


class NOCRequestAPI(APIView):
    @transaction.atomic
    def post(self, request, account_id):
        workspace, actor, profile = profile_and_workspace(request)
        access.authorize(workspace.data, actor, "payments.pay")
        account = customer_account(workspace, actor, account_id)
        account = AutoLoanAccount.objects.select_for_update().get(pk=account.pk)
        eligibility = noc_eligibility(account)
        domain.require(
            eligibility["eligible"],
            "The loan is not eligible for an NOC. Review the closure and outstanding balances.",
            409,
        )
        remarks = str(request.data.get("remarks", "")).strip()
        domain.require(len(remarks) <= 500, "NOC remarks must not exceed 500 characters.", 400)
        active = NOCRequest.objects.filter(
            workspace=workspace,
            loan_account=account,
            request_status__in=("requested", "finance_verified", "approval_pending"),
        ).exists()
        domain.require(not active, "An NOC request is already pending.", 409)
        existing = NOCRequest.objects.filter(
            workspace=workspace,
            loan_account=account,
            request_status="issued",
        ).exists()
        domain.require(not existing, "An issued NOC already exists.", 409)
        Workspace.objects.select_for_update().get(pk=workspace.pk)
        count = NOCRequest.objects.filter(workspace=workspace).count()
        workspace_code = workspace.pk.hex[:6].upper()
        item = NOCRequest.objects.create(
            workspace=workspace,
            loan_account=account,
            customer=actor,
            request_number=f"PFS/NOC-RQ/{timezone.localdate().year}/{workspace_code}/{count + 1:06d}",
            request_status="requested",
            remarks=remarks,
        )
        audit(
            workspace,
            actor,
            "noc_request_created",
            item.request_number,
            {"request_status": "none"},
            {"request_status": "requested", "account_number": account.account_number},
        )
        return Response({
            "request_id": item.pk,
            "request_number": item.request_number,
            "status": item.request_status,
        }, status=201)

    def get(self, request, account_id):
        workspace, actor, profile = profile_and_workspace(request)
        account = customer_account(workspace, actor, account_id)
        items = NOCRequest.objects.filter(
            workspace=workspace,
            loan_account=account,
            customer=actor,
        ).order_by("-created_at")
        return Response({
            "count": items.count(),
            "results": [{
                "request_id": item.pk,
                "request_number": item.request_number,
                "status": item.request_status,
                "created_at": item.created_at.isoformat(),
                "approved_at": item.approved_at.isoformat() if item.approved_at else None,
                "remarks": item.remarks,
            } for item in items],
        })


class NOCRequestQueue(APIView):
    def get(self, request):
        workspace, actor, profile = profile_and_workspace(request)
        if profile["role"] == "Branch Manager":
            access.authorize(workspace.data, actor, "accounts.read")
            branch = str(profile.get("branch", "")).strip()
            domain.require(branch, "Assigned branch is required.", 403)
            broad = False
        else:
            workspace, actor, profile, branch, broad = staff_identity(
                request, "finance.records.read"
            )
        items = NOCRequest.objects.filter(
            workspace=workspace,
            request_status__in=(
                "requested",
                "finance_verified",
                "approved",
                "issued",
            ),
        ).select_related(
            "loan_account",
            "loan_account__application",
            "loan_account__closure",
        ).order_by("-created_at")
        if not broad:
            items = items.filter(loan_account__application__branch=branch)
        profiles = {
            str(item.get("id")): item
            for item in workspace.data.get("profiles", [])
        }
        results = []
        for item in items:
            closure = getattr(item.loan_account, "closure", None)
            customer = profiles.get(item.customer, {})
            results.append({
                "request_id": item.pk,
                "request_number": item.request_number,
                "account_number": item.loan_account.account_number,
                "customer_name": customer.get("name", item.customer),
                "branch": item.loan_account.application.branch,
                "status": item.request_status,
                "closure_id": closure.pk if closure else None,
                "finance_verified_at": (
                    item.finance_verified_at.isoformat()
                    if item.finance_verified_at
                    else None
                ),
                "approved_at": item.approved_at.isoformat() if item.approved_at else None,
                "certificate_id": (
                    item.loan_account.certificates.filter(
                        certificate_type="NOC",
                        certificate_status__in=("issued", "reissued"),
                    ).values_list("pk", flat=True).first()
                    if item.request_status == "issued"
                    else None
                ),
            })
        return Response({"count": len(results), "results": results})


class NOCRequestAction(APIView):
    @transaction.atomic
    def post(self, request, request_id, operation):
        _, _, preliminary_profile = profile_and_workspace(request)
        permission = (
            "finance.reconcile"
            if operation == "verify"
            else "accounts.read"
            if preliminary_profile["role"] == "Branch Manager"
            else "finance.records.read"
        )
        workspace, actor, profile, branch, broad = staff_identity(
            request, permission
        )
        item = NOCRequest.objects.select_for_update().select_related(
            "loan_account", "loan_account__application"
        ).filter(pk=request_id, workspace=workspace).first()
        domain.require(item, "NOC request not found.", 404)
        branch_allowed(item.loan_account, profile, broad, branch)
        if operation == "verify":
            domain.require(
                profile["role"] in (
                    "Finance Manager",
                    "CFO",
                    "Administrator",
                    "Super Administrator",
                    "System Administrator",
                ),
                "Finance verification role required.",
                403,
            )
            domain.require(
                item.request_status == "requested",
                "Only a newly requested NOC can be finance-verified.",
                409,
            )
            eligibility = noc_eligibility(item.loan_account)
            domain.require(eligibility["eligible"], "NOC eligibility checks failed.", 409)
            item.request_status = "finance_verified"
            item.finance_verified_by = actor
            item.finance_verified_at = timezone.now()
        elif operation == "approve":
            domain.require(
                profile["role"] in (
                    "Branch Manager",
                    "CFO",
                    "Administrator",
                    "Super Administrator",
                    "System Administrator",
                ),
                "Approval role required.",
                403,
            )
            domain.require(
                item.request_status == "finance_verified",
                "Finance verification is required before approval.",
                409,
            )
            domain.require(
                item.finance_verified_at is not None,
                "Finance verification record is missing.",
                409,
            )
            domain.require(
                item.finance_verified_by != actor,
                "The finance verifier cannot approve the same NOC request.",
                409,
            )
            eligibility = noc_eligibility(item.loan_account)
            domain.require(eligibility["eligible"], "NOC eligibility checks failed.", 409)
            item.request_status = "approved"
            item.approved_by = actor
            item.approved_at = timezone.now()
        else:
            domain.require(False, "Invalid NOC request operation.", 400)
        item.save(
            update_fields=[
                "request_status",
                "finance_verified_by",
                "finance_verified_at",
                "approved_by",
                "approved_at",
                "updated_at",
            ]
        )
        audit(
            workspace,
            actor,
            f"noc_request_{operation}",
            item.request_number,
            {},
            {"request_status": item.request_status},
        )
        return Response({
            "request_id": item.pk,
            "request_number": item.request_number,
            "status": item.request_status,
        })


class CertificateGenerate(APIView):
    @transaction.atomic
    def post(self, request):
        workspace, actor, profile, branch, broad = staff_identity(request, "finance.post")
        closure = LoanClosure.objects.select_for_update().select_related(
            "loan_account",
            "loan_account__application",
            "loan_account__application__vehicle",
        ).filter(pk=request.data.get("closure_id"), workspace=workspace).first()
        domain.require(closure, "Loan closure not found.", 404)
        branch_allowed(closure.loan_account, profile, broad, branch)
        domain.require(closure.closure_status == "closed", "Certificate can only be generated after authorized closure.", 409)
        domain.require(
            closure.closure_type != "settlement",
            "Settlement closures require separate approved settlement documentation.",
            409,
        )
        domain.require(
            closure.approved_by
            or closure.approvals.filter(approval_status="approved").exists(),
            "Closure approval is required before certificate issuance.",
            409,
        )
        account = closure.loan_account
        certificate_type = str(request.data.get("certificate_type", "")).strip().upper()
        if not certificate_type:
            if request.path.rstrip("/").endswith("/generate-noc"):
                certificate_type = "NOC"
            elif request.path.rstrip("/").endswith("/generate-ndc"):
                certificate_type = "NDC"
        domain.require(certificate_type in ("NDC", "NOC"), "Certificate type must be NDC or NOC.", 400)
        if certificate_type == "NOC":
            noc_request = NOCRequest.objects.filter(
                workspace=workspace,
                loan_account=account,
                request_status="approved",
            ).first()
            domain.require(
                noc_request
                and noc_request.finance_verified_at
                and noc_request.approved_at
                and noc_request.approved_by,
                "A finance-verified and authorized NOC approval is required.",
                409,
            )
        existing = LoanCertificate.objects.select_for_update().filter(
            closure=closure,
            certificate_type=certificate_type,
            certificate_status__in=("issued", "reissued"),
        ).first()
        domain.require(not existing, "An active certificate already exists. Use reissue instead.", 409)
        principal, accrued, overdue, unpaid_interest = outstanding_breakdown(account)
        domain.require(account.status == "closed" and principal + accrued + overdue == Decimal("0"), "No dues have not been verified.", 409)
        Workspace.objects.select_for_update().get(pk=workspace.pk)
        count = LoanCertificate.objects.filter(workspace=workspace, certificate_type=certificate_type).count()
        workspace_code = workspace.pk.hex[:6].upper()
        token = secrets.token_urlsafe(36).replace("-", "").replace("_", "")[:48]
        certificate_number = f"PFS/{certificate_type}/{timezone.localdate().year}/{workspace_code}/{count + 1:06d}"
        certificate = LoanCertificate.objects.create(
            workspace=workspace,
            loan_account=account,
            closure=closure,
            certificate_number=certificate_number,
            certificate_type=certificate_type,
            certificate_status="issued",
            verification_token=token,
            issued_by=actor,
            issued_at=timezone.now(),
        )
        if certificate_type == "NOC":
            noc_request.request_status = "issued"
            noc_request.save(update_fields=["request_status", "updated_at"])
        CertificateAuditLog.objects.create(certificate=certificate, action="issued", performed_by=actor, remarks="Generated after authorized closure.")
        audit(workspace, actor, "certificate_issued", certificate_number, {"closure_status": "closed"}, {"certificate_status": "issued","certificate_type":certificate_type})
        return Response(
            {
                "certificate_id": certificate.pk,
                "certificate_number": certificate_number,
                "verification_token": token,
            },
            status=201,
        )


class CertificateReissue(APIView):
    @transaction.atomic
    def post(self, request):
        workspace, actor, profile, branch, broad = staff_identity(request, "finance.post")
        original = LoanCertificate.objects.select_for_update().select_related("closure","loan_account","loan_account__application").filter(
            pk=request.data.get("certificate_id"), workspace=workspace
        ).first()
        domain.require(original, "Certificate not found.", 404)
        branch_allowed(original.loan_account, profile, broad, branch)
        domain.require(original.certificate_status in ("issued", "reissued"), "Certificate cannot be reissued.", 409)
        count = LoanCertificate.objects.filter(workspace=workspace, certificate_type=original.certificate_type).count()
        Workspace.objects.select_for_update().get(pk=workspace.pk)
        workspace_code = workspace.pk.hex[:6].upper()
        replacement = LoanCertificate.objects.create(
            workspace=workspace,
            loan_account=original.loan_account,
            closure=original.closure,
            certificate_number=f"PFS/{original.certificate_type}/{timezone.localdate().year}/{workspace_code}/{count + 1:06d}",
            certificate_type=original.certificate_type,
            certificate_status="reissued",
            verification_token=secrets.token_urlsafe(36).replace("-", "").replace("_", "")[:48],
            superseded_certificate=original,
            issued_by=actor,
            issued_at=timezone.now(),
        )
        original.certificate_status = "superseded"
        original.save(update_fields=["certificate_status"])
        CertificateAuditLog.objects.create(certificate=original, action="superseded", performed_by=actor, remarks=str(request.data.get("remarks","")).strip())
        CertificateAuditLog.objects.create(certificate=replacement, action="reissued", performed_by=actor, remarks=str(request.data.get("remarks","")).strip())
        audit(workspace, actor, "certificate_reissued", replacement.certificate_number, {"superseded": original.certificate_number}, {"replacement": replacement.certificate_number})
        return Response({"certificate_id": replacement.pk, "certificate_number": replacement.certificate_number, "verification_token": replacement.verification_token})


class CertificateVerify(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]
    def get(self, request, token):
        certificate = LoanCertificate.objects.select_related(
            "closure",
            "loan_account",
            "loan_account__application",
            "loan_account__application__vehicle",
        ).filter(verification_token=token).first()
        domain.require(certificate, "Certificate not found.", 404)
        return Response({
            "valid": certificate.certificate_status in ("issued", "reissued"),
            "status": "VALID" if certificate.certificate_status in ("issued", "reissued") else certificate.certificate_status.upper(),
            "certificate_number": certificate.certificate_number,
            "certificate_type": certificate.certificate_type,
            "issue_date": certificate.issue_date.isoformat(),
        })


class CertificateDownload(APIView):
    def get(self, request, certificate_id):
        workspace, actor, profile = profile_and_workspace(request)
        certificate = LoanCertificate.objects.select_related(
            "closure",
            "loan_account",
            "loan_account__application",
            "loan_account__application__vehicle",
        ).filter(pk=certificate_id, workspace=workspace).first()
        domain.require(certificate, "Certificate not found.", 404)
        if profile["role"] == "Customer":
            domain.require(certificate.loan_account.application.owner == actor, "Certificate does not belong to this customer.", 403)
        else:
            access.authorize(workspace.data, actor, "finance.records.read")
        domain.require(certificate.certificate_status in ("issued","reissued"), "Certificate is not active.", 409)
        account = certificate.loan_account
        application = account.application
        vehicle = application.vehicle
        customer = next((item for item in workspace.data.get("profiles",[]) if item.get("id")==application.owner), {})
        if certificate.document_file:
            stored = PrivateDocument.objects.filter(
                workspace=workspace,
                reference=certificate.document_file,
            ).first()
            if stored:
                document_hash = hashlib.sha256(bytes(stored.content)).hexdigest()
                domain.require(
                    document_hash == certificate.document_hash,
                    "Stored certificate integrity check failed.",
                    409,
                )
                CertificateAuditLog.objects.create(
                    certificate=certificate,
                    action="downloaded",
                    performed_by=actor,
                    remarks=f"SHA256 {document_hash}",
                )
                return FileResponse(
                    io.BytesIO(bytes(stored.content)),
                    as_attachment=True,
                    filename=stored.filename,
                    content_type="application/pdf",
                )
        out = io.BytesIO()
        title = (
            "NO DUES CERTIFICATE"
            if certificate.certificate_type == "NDC"
            else "NO OBJECTION CERTIFICATE (NOC)"
        )
        doc = SimpleDocTemplate(
            out,
            pagesize=A4,
            rightMargin=42,
            leftMargin=42,
            topMargin=42,
            bottomMargin=50,
        )
        doc.author = "POTLA FINANCE SOLUTIONS"
        doc.title = title
        styles = document_styles()
        verification_url = request.build_absolute_uri(
            f"/api/lms/certificates/verify/{certificate.verification_token}/"
        )
        drawing = document_qr(verification_url)
        closure = certificate.closure
        branch_record = Branch.objects.filter(workspace=workspace).filter(
            Q(branch_name=application.branch) | Q(branch_code=application.branch)
        ).first()
        branch_name = (
            branch_record.branch_name
            if branch_record
            else application.branch or "[Branch Name]"
        )
        pan_last4 = str(customer.get("panLast4", "")).strip()
        mobile = "".join(
            character
            for character in str(customer.get("mobile", ""))
            if character.isdigit()
        )
        masked_pan = f"******{pan_last4}" if pan_last4 else "Not available"
        masked_mobile = (
            f"{'*' * max(0, len(mobile) - 4)}{mobile[-4:]}"
            if mobile
            else "Not available"
        )
        schedules = list(account.schedule.all())
        total_principal_paid = Decimal("0")
        total_interest_paid = Decimal("0")
        for schedule_row in schedules:
            ratio = (
                min(schedule_row.paid_amount, schedule_row.emi_amount)
                / schedule_row.emi_amount
                if schedule_row.emi_amount
                else Decimal("0")
            )
            total_principal_paid += schedule_row.principal_component * ratio
            total_interest_paid += schedule_row.interest_component * ratio
        total_principal_paid = total_principal_paid.quantize(Decimal("0.01"))
        total_interest_paid = total_interest_paid.quantize(Decimal("0.01"))
        last_payment = account.payments.filter(
            status="settled",
            received_at__isnull=False,
        ).order_by("-received_at").first()
        if last_payment:
            last_payment_date = last_payment.received_at.date().isoformat()
        else:
            last_payment_date = "Not recorded"
        closure_amount = (
            "No separate closure amount; closed through scheduled repayments"
            if closure.closure_type == "normal"
            else "Not recorded"
        )
        foreclosure_payment = None
        if closure.closure_type == "foreclosure" and closure.source_foreclosure_id:
            foreclosure_payment = getattr(closure.source_foreclosure, "payment", None)
            if foreclosure_payment and foreclosure_payment.status == "settled":
                closure_amount = f"INR {foreclosure_payment.amount:,.2f}"
                last_payment_date = (
                    foreclosure_payment.received_at.date().isoformat()
                    if foreclosure_payment.received_at
                    else last_payment_date
                )
        noc_approval = (
            NOCRequest.objects.filter(
                loan_account=account,
                request_status="issued",
            ).order_by("-updated_at").first()
            if certificate.certificate_type == "NOC"
            else None
        )
        authorized_actor = (
            noc_approval.approved_by
            if noc_approval and noc_approval.approved_by
            else closure.approved_by
        )
        authorized_profile = next(
            (
                profile
                for profile in workspace.data.get("profiles", [])
                if profile.get("id") == authorized_actor
            ),
            {},
        )
        company_rows = [
            [f"{label}:", value]
            for label, value in document_company_details()
        ]
        customer_rows = [
            ["Customer Name", customer.get("name", "Customer")],
            ["Customer ID", application.owner],
            ["Loan Account Number", account.account_number],
            ["PAN (masked)", masked_pan],
            ["Registered Mobile (masked)", masked_mobile],
            ["Customer Address", customer.get("address", "Not available")],
        ]
        vehicle_rows = [
            ["Manufacturer", vehicle.manufacturer],
            ["Model", vehicle.model],
            ["Variant", vehicle.variant or "Not recorded"],
            ["Registration Number", vehicle.registration_number or "Not recorded"],
            ["Chassis Number", vehicle.vin or "Not recorded"],
            ["Engine Number", vehicle.engine_number or "Not recorded"],
            ["Registration Authority / RTO", "Not recorded in loan records"],
            ["Dealer Name", vehicle.dealer.name if vehicle.dealer_id else "Not recorded"],
        ]
        financial_rows = [
            ["Original Sanctioned Loan Amount", f"INR {account.principal:,.2f}"],
            ["Loan Disbursement Date", account.disbursed_on.isoformat()],
            ["Loan Start Date", account.first_emi_date.isoformat()],
            ["Original Tenure", f"{account.tenure_months} months"],
            ["Total Instalments", str(len(schedules))],
            ["Last EMI / Payment Date", last_payment_date],
            ["Total Principal Repaid", f"INR {total_principal_paid:,.2f}"],
            ["Total Interest Paid", f"INR {total_interest_paid:,.2f}"],
            ["Outstanding Principal", f"INR {account.outstanding_principal:,.2f}"],
            ["Overdue Amount", "INR 0.00 (verified at closure)"],
            ["Other Outstanding Charges", "INR 0.00 (verified at closure)"],
            ["Final Foreclosure / Closure Amount", closure_amount],
            ["Final Verified Payment Date", last_payment_date],
            ["Loan Closure Date", closure.closure_date.isoformat() if closure.closure_date else "Not recorded"],
            ["Loan Account Status", account.status.upper()],
        ]
        approver_name = authorized_profile.get("name", authorized_actor or "Not recorded")
        approver_role = authorized_profile.get("role", "Not recorded")
        approver_employee_id = authorized_profile.get("employeeId", "Not recorded")
        content = [
            Table([[
                Paragraph("LOGO<br/>PLACEHOLDER", styles["PFSCell"]),
                Paragraph("POTLA FINANCE SOLUTIONS", styles["PFSBrand"]),
                Paragraph("AUTO LOAN<br/>DIVISION", styles["PFSLabel"]),
            ]], colWidths=[72, 300, 108]),
            Spacer(1, 5),
            document_table(company_rows, styles, widths=(145, 335)),
            Spacer(1,12),
            Paragraph(title, styles["Heading1"]),
            Spacer(1,18),
            document_table([
                ["Certificate Number", certificate.certificate_number],
                ["Loan Account Number", account.account_number],
                ["Customer ID", application.owner],
                ["Issue Date", certificate.issue_date.isoformat()],
                ["Branch Name", branch_name],
            ], styles),
            Paragraph("Customer information", styles["PFSSection"]),
            document_table(customer_rows, styles),
            Paragraph("Vehicle details", styles["PFSSection"]),
            document_table(vehicle_rows, styles),
            Paragraph("Loan closure summary", styles["PFSSection"]),
            document_table(financial_rows, styles),
        ]
        if certificate.certificate_type == "NOC":
            content.extend([
                Paragraph("TO WHOMSOEVER IT MAY CONCERN", styles["Heading2"]),
                Paragraph(
                    f"This is to certify that {escape(str(customer.get('name', 'Customer')))}, "
                    f"bearing Customer ID {escape(str(application.owner))}, had availed an Auto Loan "
                    f"facility from POTLA FINANCE SOLUTIONS under Loan Account Number "
                    f"{escape(str(account.account_number))}.",
                    styles["PFSBody"],
                ),
                Paragraph(
                    "The loan was sanctioned for financing the purchase of the following vehicle:",
                    styles["PFSBody"],
                ),
                Paragraph(
                    f"Vehicle Manufacturer: {escape(str(vehicle.manufacturer))}<br/>"
                    f"Vehicle Model: {escape(str(vehicle.model))}<br/>"
                    f"Registration Number: {escape(str(vehicle.registration_number or 'Not recorded'))}<br/>"
                    f"Chassis Number: {escape(str(vehicle.vin or 'Not recorded'))}",
                    styles["PFSBody"],
                ),
                Paragraph(
                    f"We hereby confirm that the above-mentioned loan account has been fully repaid "
                    f"and formally closed in our records as of "
                    f"{escape(closure.closure_date.isoformat() if closure.closure_date else 'the recorded closure date')}, "
                    "and no further amount is outstanding under the said loan account, subject to the "
                    "records and scope of this certificate.",
                    styles["PFSBody"],
                ),
                Paragraph(
                    "Accordingly, POTLA FINANCE SOLUTIONS has no objection to the customer approaching "
                    "the concerned Regional Transport Office (RTO) for removal of the hypothecation "
                    "endorsement recorded in favour of the financier, subject to applicable RTO "
                    "procedures and requirements.",
                    styles["PFSBody"],
                ),
                Paragraph(
                    "This certificate is issued at the customer's request for submission to the "
                    "concerned RTO and other relevant authorities.",
                    styles["PFSBody"],
                ),
            ])
        else:
            content.append(Paragraph(
                "This certificate confirms that all dues under the specified loan account have been "
                "verified as discharged through the authorized closure process.",
                styles["PFSBody"],
            ))
        content.extend([
            Spacer(1, 10),
            Table([[
                drawing,
                Paragraph(
                    f"For POTLA FINANCE SOLUTIONS<br/><br/>Authorized Signatory<br/>"
                    f"Name: {escape(str(approver_name))}<br/>"
                    f"Designation: {escape(str(approver_role))}<br/>"
                    f"Employee ID: {escape(str(approver_employee_id))}<br/>"
                    f"Branch: {escape(str(branch_name))}<br/>"
                    f"Date: {certificate.issue_date.isoformat()}<br/><br/>"
                    "Company seal: [Authorized Seal Placeholder]<br/>"
                    "The QR code provides document status verification.",
                    styles["PFSCell"],
                ),
            ]], colWidths=[90, 390]),
        ])
        doc.build(content, onFirstPage=document_page, onLaterPages=document_page)
        pdf_bytes = out.getvalue()
        document_hash = hashlib.sha256(pdf_bytes).hexdigest()
        certificate.document_hash = document_hash
        certificate.document_file = f"certificates/{certificate.certificate_number.replace('/','-')}.pdf"
        certificate.save(update_fields=["document_hash", "document_file"])
        PrivateDocument.objects.update_or_create(
            workspace=workspace,
            reference=certificate.document_file,
            defaults={
                "owner": application.owner,
                "filename": certificate.document_file.rsplit("/", 1)[-1],
                "content_type": "application/pdf",
                "content": pdf_bytes,
            },
        )
        CertificateAuditLog.objects.create(
            certificate=certificate,
            action="downloaded",
            performed_by=actor,
            remarks=f"SHA256 {document_hash}",
        )
        return FileResponse(
            io.BytesIO(pdf_bytes),
            as_attachment=True,
            filename=certificate.document_file.rsplit("/", 1)[-1],
            content_type="application/pdf",
        )


@transaction.atomic
def settle_foreclosure_payment_if_present(paid):
    order_id = paid.get("order_id")
    payment = (
        ForeclosurePayment.objects.select_for_update()
        .select_related("foreclosure_request", "foreclosure_request__loan_account")
        .filter(provider_order_id=order_id)
        .first()
    )
    if not payment:
        return None
    require(
        paid.get("status") == "captured"
        and paid.get("captured") is True
        and paid.get("currency") == "INR"
        and paid.get("amount") == int(payment.amount * 100),
        "Capture does not match the foreclosure quote.",
        409,
    )
    provider_payment_id = paid.get("id")
    require(re.fullmatch(r"pay_[A-Za-z0-9]+", provider_payment_id or ""), "Invalid provider payment reference.", 409)
    foreclosure = ForeclosureRequest.objects.select_for_update().get(pk=payment.foreclosure_request_id)
    if payment.status == "settled":
        require(payment.provider_payment_id == provider_payment_id, "Foreclosure order was settled by a different payment.", 409)
        return {"payment_id": payment.pk, "receipt_number": payment.receipt_number, "duplicate": True}
    require(payment.status == "pending", "Foreclosure payment is not pending.", 409)
    require(foreclosure.request_status == "payment_pending", "Foreclosure payment state changed.", 409)
    account = AutoLoanAccount.objects.select_for_update().get(pk=foreclosure.loan_account_id)
    require(
        not account.payments.filter(status__in=("pending", "refund_initiated")).exists(),
        "The account has unresolved payments.",
        409,
    )
    received_at = timezone.now()
    payment.provider_payment_id = provider_payment_id
    payment.status = "settled"
    payment.gateway_method = str(paid.get("method", "gateway"))[:32]
    payment.receipt_number = f"FC-RCPT/{timezone.localdate().year}/{payment.pk:08d}"
    payment.received_at = received_at
    payment.save(update_fields=["provider_payment_id","status","gateway_method","receipt_number","received_at"])
    foreclosure.request_status = "paid"
    foreclosure.save(update_fields=["request_status","updated_at"])
    audit(
        payment.foreclosure_request.workspace,
        "razorpay",
        "foreclosure_payment_verified",
        foreclosure.request_number,
        {"status": "payment_pending"},
        {"status": "paid", "provider_payment_id": provider_payment_id, "receipt": payment.receipt_number},
    )
    return {"payment_id": payment.pk, "receipt_number": payment.receipt_number, "status": "paid"}
