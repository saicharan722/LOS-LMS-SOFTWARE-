import hashlib
import re
import secrets
from datetime import date, timedelta
from decimal import Decimal

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import make_password
from django.core.mail import send_mail
from django.db import transaction
from django.db.models import Count, Q, Sum
from django.db.models.functions import TruncMonth
from django.utils import timezone
from rest_framework.response import Response
from rest_framework.views import APIView

from .. import access, authentication, domain
from ..authentication import password_policy
from ..models import (
    AutoDealer,
    AutoDisbursement,
    AutoLoanAccount,
    AutoLoanApplication,
    AutoLoanProduct,
    AutoEMISchedule,
    AutoPayment,
    AutoPaymentAllocation,
    AutoVehicle,
    DisbursementApproval,
    DisbursementTransaction,
    FinanceEmployee,
    FinancePortalAuditEvent,
    FinanceRegistrationInvitation,
    FinanceRegistrationRequest,
    LoanDisbursement,
    Membership,
    Workspace,
)
from .api import PublicAuth


GLOBAL_ROLES = {
    "CFO",
    "Audit Manager",
    "Administrator",
    "Super Administrator",
    "System Administrator",
}


def live_workspace(lock=False):
    workspace, _ = Workspace.objects.get_or_create(
        id=domain.LIVE_ID, defaults={"data": domain.fixture(False)}
    )
    if lock:
        workspace = Workspace.objects.select_for_update().get(pk=workspace.pk)
    access.ensure(workspace.data, workspace.demo)
    return workspace


def finance_identity(request, permission):
    workspace_id, actor = request.lending_identity
    workspace = Workspace.objects.get(pk=workspace_id)
    profile = access.authorize(workspace.data, actor, permission)
    if workspace.demo:
        seed_demo_finance_data(workspace)
    branch = str(profile.get("branch", "")).strip()
    broad = profile["role"] in GLOBAL_ROLES
    requested_branch = str(request.query_params.get("branch", "")).strip()
    if not broad:
        domain.require(branch, "Your account must be assigned to a branch.", 403)
        domain.require(
            not requested_branch or requested_branch == branch,
            "This record is outside your assigned branch.",
            403,
        )
        return workspace, profile, branch
    return workspace, profile, requested_branch or None


def branch_names(workspace):
    names = {
        str(branch.get("name", "")).strip()
        for branch in workspace.data.get("branches", [])
        if branch.get("name")
        and branch.get("active", True)
        and branch.get("operationalStatus", "Active") == "Active"
    }
    return names


def seed_demo_finance_data(workspace):
    if not workspace.demo:
        return
    sample_prefix = "FDA-DEMO-"
    with transaction.atomic():
        Workspace.objects.select_for_update().get(pk=workspace.pk)
        if AutoLoanApplication.objects.filter(
            workspace=workspace, application_number__startswith=sample_prefix
        ).exists():
            seed_demo_advance_emi_data(workspace)
            return

        customers = [
            profile
            for profile in workspace.data.get("profiles", [])
            if profile.get("role") == "Customer"
        ]
        branches = sorted(branch_names(workspace))
        finance_branch = next(
            (
                profile.get("branch")
                for profile in workspace.data.get("profiles", [])
                if profile.get("role") == "Finance Manager"
                and profile.get("branch") in branches
            ),
            "",
        )
        domain.require(
            customers and branches,
            "The demo workspace is missing sample customers or active branches.",
            500,
        )
        demo_branch = finance_branch or branches[0]

        today = timezone.localdate()
        now = timezone.now()
        product, _ = AutoLoanProduct.objects.get_or_create(
            workspace=workspace,
            code="fda-demo-auto-loan",
            defaults={
                "name": "Demo Vehicle Loan",
                "product_type": "new_car",
                "description": "Synthetic Finance & Audit portal sample data.",
                "minimum_amount": Decimal("100000.00"),
                "maximum_amount": Decimal("2000000.00"),
                "interest_rate": Decimal("9.000"),
                "minimum_tenure_months": 12,
                "maximum_tenure_months": 84,
                "processing_fee_percent": Decimal("1.00"),
            },
        )
        samples = (
            ("disbursed", Decimal("900000.00")),
            ("ready_for_branch", Decimal("780000.00")),
            ("finance_review", Decimal("640000.00")),
            ("approved", Decimal("520000.00")),
        )
        for index, (case_status, amount) in enumerate(samples, start=1):
            owner_profile = customers[(index - 1) % len(customers)]
            branch = demo_branch
            owner = owner_profile["id"]
            dealer, _ = AutoDealer.objects.get_or_create(
                workspace=workspace,
                code=f"fda-demo-dealer-{index:02d}",
                defaults={
                    "name": f"Demo Motors - {branch}",
                    "status": "verified",
                    "contact_name": "Demo Contact",
                    "contact_phone": "9000000000",
                    "branch": branch,
                },
            )
            vehicle = AutoVehicle.objects.create(
                workspace=workspace,
                owner=owner,
                category="new_car",
                manufacturer="Demo Motors",
                model=("Aster", "Comet", "Nova", "Summit")[index - 1],
                manufacturing_year=today.year,
                condition="new",
                fuel_type="petrol",
                on_road_price=amount + Decimal("300000.00"),
                invoice_value=amount + Decimal("250000.00"),
                dealer=dealer,
            )
            reference = f"{sample_prefix}{today.year}-{index:03d}"
            application_status = "disbursed" if case_status == "disbursed" else "accepted"
            application = AutoLoanApplication.objects.create(
                workspace=workspace,
                product=product,
                vehicle=vehicle,
                dealer=dealer,
                application_number=reference,
                owner=owner,
                branch=branch,
                employment_type="salaried",
                monthly_net_income=Decimal("95000.00"),
                requested_amount=amount,
                requested_tenure_months=60,
                down_payment=Decimal("300000.00"),
                credit_score=755 + index,
                status=application_status,
            )
            verified_at = now - timedelta(days=90 - index * 10)
            case = LoanDisbursement.objects.create(
                workspace=workspace,
                application=application,
                application_reference=reference,
                branch=branch,
                owner=owner,
                status=case_status,
                approved_amount=amount,
                final_disbursement_amount=amount
                if case_status in ("approved", "disbursed")
                else None,
                finance_verified_by="DEMO-FINANCE-MANAGER"
                if case_status != "finance_review"
                else "",
                finance_verified_at=verified_at
                if case_status != "finance_review"
                else None,
                finance_remarks="Synthetic demo verification."
                if case_status != "finance_review"
                else "",
            )
            if case_status in ("approved", "disbursed"):
                DisbursementApproval.objects.create(
                    case=case,
                    actor="DEMO-BRANCH-MANAGER",
                    role="Branch Manager",
                    decision="approved",
                    amount=amount,
                    reference=f"DEMO-BR-{index:03d}",
                    remarks="Synthetic demo branch approval.",
                )
            if case_status == "disbursed":
                disbursed_on = today - timedelta(days=60)
                AutoLoanAccount.objects.create(
                    workspace=workspace,
                    application=application,
                    principal=amount,
                    outstanding_principal=Decimal("883000.00"),
                    interest_rate=Decimal("9.000"),
                    tenure_months=60,
                    disbursed_on=disbursed_on,
                    first_emi_date=disbursed_on + timedelta(days=30),
                    maturity_date=disbursed_on + timedelta(days=60 * 30),
                )
                AutoDisbursement.objects.create(
                    workspace=workspace,
                    application=application,
                    amount=amount,
                    bank_reference=f"DEMO-FDA-SETTLEMENT-{index:03d}",
                    settled_on=disbursed_on,
                    confirmed_by="DEMO-FINANCE-MANAGER",
                )
                DisbursementTransaction.objects.create(
                    case=case,
                    idempotency_key=f"fda-demo-transfer-{index:03d}",
                    amount=amount,
                    status="succeeded",
                    is_sandbox=True,
                    provider_reference=f"DEMO-FDA-TRANSFER-{index:03d}",
                    created_by="DEMO-FINANCE-MANAGER",
                    created_at=now - timedelta(days=60),
                    confirmed_at=now - timedelta(days=60),
                )
                account = application.loan_account
                AutoEMISchedule.objects.create(
                    account=account,
                    installment_number=1,
                    due_date=today - timedelta(days=30),
                    opening_balance=amount,
                    emi_amount=Decimal("20000.00"),
                    principal_component=Decimal("17000.00"),
                    interest_component=Decimal("3000.00"),
                    closing_balance=amount - Decimal("17000.00"),
                    paid_amount=Decimal("20000.00"),
                    status="paid",
                )
                AutoEMISchedule.objects.create(
                    account=account,
                    installment_number=2,
                    due_date=today - timedelta(days=1),
                    opening_balance=amount - Decimal("17000.00"),
                    emi_amount=Decimal("20000.00"),
                    principal_component=Decimal("17500.00"),
                    interest_component=Decimal("2500.00"),
                    closing_balance=amount - Decimal("34500.00"),
                    status="overdue",
                )
                AutoPayment.objects.create(
                    workspace=workspace,
                    account=account,
                    idempotency_key="fda-demo-emi-payment-001",
                    bank_reference="DEMO-FDA-EMI-UTR-001",
                    amount=Decimal("20000.00"),
                    method="nach",
                    status="settled",
                    received_at=now - timedelta(days=30),
                    created_at=now - timedelta(days=30),
                )
            elif case_status == "approved":
                DisbursementTransaction.objects.create(
                    case=case,
                    idempotency_key=f"fda-demo-transfer-{index:03d}",
                    amount=amount,
                    status="failed",
                    is_sandbox=True,
                    failure_reason="Simulated failure in the demo payment provider.",
                    created_by="DEMO-FINANCE-MANAGER",
                )
        seed_demo_advance_emi_data(workspace)


def seed_demo_advance_emi_data(workspace):
    if not workspace.demo:
        return

    account = AutoLoanAccount.objects.filter(
        workspace=workspace,
        application__application_number__startswith="FDA-DEMO-",
        status="active",
    ).first()
    if not account or AutoPayment.objects.filter(
        workspace=workspace,
        idempotency_key="fda-demo-advance-payment-001",
    ).exists():
        return

    from ..advance_emi import record_audit

    today = timezone.localdate()
    now = timezone.now()
    last_schedule = account.schedule.order_by("-installment_number").first()
    if not last_schedule:
        return

    opening_balance = last_schedule.closing_balance
    schedules = []
    for installment_number in (3, 4):
        principal_component = Decimal("17500.00")
        interest_component = Decimal("2500.00")
        closing_balance = opening_balance - principal_component
        installment = AutoEMISchedule.objects.create(
            account=account,
            installment_number=installment_number,
            due_date=today + timedelta(days=29 + (installment_number - 3) * 30),
            opening_balance=opening_balance,
            emi_amount=Decimal("20000.00"),
            principal_component=principal_component,
            interest_component=interest_component,
            closing_balance=closing_balance,
            paid_amount=Decimal("20000.00"),
            status="paid_advance",
            actual_payment_date=today - timedelta(days=3),
            payment_type="advance",
        )
        schedules.append(installment)
        opening_balance = closing_balance

    payment = AutoPayment.objects.create(
        workspace=workspace,
        account=account,
        idempotency_key="fda-demo-advance-payment-001",
        bank_reference="DEMO-FDA-ADVANCE-UTR-001",
        receipt_number="FDA-DEMO-ADV-0001",
        amount=Decimal("40000.00"),
        method="gateway",
        gateway_method="Demo sandbox",
        status="settled",
        payment_type="advance",
        received_at=now - timedelta(days=3),
        created_at=now - timedelta(days=3),
    )
    AutoPaymentAllocation.objects.bulk_create(
        [
            AutoPaymentAllocation(
                payment=payment,
                installment=installment,
                amount=installment.emi_amount,
                allocation_status="settled",
                allocated_at=now - timedelta(days=3),
            )
            for installment in schedules
        ]
    )
    record_audit(
        workspace,
        "DEMO-FINANCE-MANAGER",
        "advance_emi_payment_initiated",
        payment.pk,
        {"status": "not_created"},
        {
            "status": payment.status,
            "installments": [item.installment_number for item in schedules],
            "amount": str(payment.amount),
        },
    )
    record_audit(
        workspace,
        "DEMO-FINANCE-MANAGER",
        "advance_emi_payment_settled",
        payment.pk,
        {"status": "pending"},
        {
            "status": payment.status,
            "installments": [item.installment_number for item in schedules],
            "amount": str(payment.amount),
        },
    )


def validate_range(params):
    start = str(params.get("date_from", "")).strip()
    end = str(params.get("date_to", "")).strip()
    try:
        start_day = date.fromisoformat(start) if start else None
        end_day = date.fromisoformat(end) if end else None
    except ValueError:
        raise domain.DomainError("Use YYYY-MM-DD for date filters.")
    domain.require(
        not start_day or not end_day or start_day <= end_day,
        "The start date must not be after the end date.",
    )
    return start_day, end_day


def apply_date_range(queryset, field, start, end):
    if start:
        queryset = queryset.filter(**{field + "__gte": start})
    if end:
        queryset = queryset.filter(**{field + "__lte": end})
    return queryset


def page_slice(request):
    try:
        page = max(1, int(request.query_params.get("page", "1")))
        size = min(100, max(1, int(request.query_params.get("page_size", "25"))))
    except ValueError:
        raise domain.DomainError("Page and page size must be integers.")
    return page, size


def paged(results, page, size):
    start = (page - 1) * size
    return {
        "count": len(results),
        "page": page,
        "page_size": size,
        "results": results[start : start + size],
    }


def profile_name_map(workspace):
    return {
        profile["id"]: profile.get("name", "Customer")
        for profile in workspace.data.get("profiles", [])
    }


def amount_total(queryset, field):
    value = queryset.aggregate(value=Sum(field))["value"] or Decimal("0.00")
    return value.quantize(Decimal("0.01"))


class FinanceAuditPortalAccess(APIView):
    def get(self, request):
        workspace_id, actor = request.lending_identity
        workspace = Workspace.objects.get(pk=workspace_id)
        profile = access.authorize(workspace.data, actor, "finance.dashboard.read")
        domain.require(
            authentication.role_matches_portal(profile["role"], "finance_audit"),
            "Access denied for this portal.",
            403,
        )
        return Response(
            {
                "role": profile["role"],
                "role_code": authentication.profile_role_code(profile["role"]),
                "branch": profile.get("branch", ""),
                "capabilities": sorted(access.definition(workspace.data, profile["role"])[1]),
                "active": True,
            }
        )


class FinanceAuditRegistrationSubmit(PublicAuth):
    @transaction.atomic
    def post(self, request):
        data = request.data
        name = str(data.get("full_name", "")).strip()
        employee_id = str(data.get("employee_id", "")).strip().upper()
        email = str(data.get("email", "")).strip().lower()
        mobile = str(data.get("mobile", "")).strip()
        department = str(data.get("department", "")).strip()
        designation = str(data.get("designation", "")).strip()
        branch = str(data.get("branch", "")).strip()
        reporting_manager = str(data.get("reporting_manager", "")).strip()
        password = str(data.get("password", ""))
        confirmation = str(data.get("confirm_password", ""))

        domain.require(2 <= len(name) <= 120, "Enter your full name.")
        domain.require(
            re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]{1,79}", employee_id),
            "Enter a valid employee ID.",
        )
        domain.require(
            re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email),
            "Enter a valid official email address.",
        )
        domain.require(
            re.fullmatch(r"[6-9][0-9]{9}", mobile),
            "Enter a valid 10-digit mobile number.",
        )
        domain.require(
            department in dict(FinanceRegistrationRequest.DEPARTMENTS),
            "Choose a valid department.",
        )
        domain.require(
            designation in dict(FinanceRegistrationRequest.DESIGNATIONS),
            "Choose a valid designation.",
        )
        domain.require(
            2 <= len(reporting_manager) <= 120,
            "Enter your reporting manager.",
        )
        domain.require(branch, "Choose your assigned branch.")
        domain.require(
            data.get("terms_accepted") is True
            or str(data.get("terms_accepted", "")).lower() in ("true", "on", "1"),
            "Accept the terms and conditions to submit your request.",
        )
        domain.require(password == confirmation, "Passwords do not match.")
        password_policy(password)

        workspace = live_workspace(lock=True)
        domain.require(
            branch in branch_names(workspace),
            "Choose an active branch from the organization directory.",
        )
        user_model = get_user_model()
        domain.require(
            not user_model.objects.filter(username=email).exists()
            and not FinanceEmployee.objects.filter(workspace=workspace, email=email).exists(),
            "An account already exists for this email.",
            409,
        )
        domain.require(
            not FinanceEmployee.objects.filter(
                workspace=workspace, employee_id__iexact=employee_id
            ).exists(),
            "This employee ID is already registered.",
            409,
        )
        domain.require(
            not any(
                str(profile.get("employeeId", "")).strip().casefold()
                == employee_id.casefold()
                for profile in workspace.data.get("profiles", [])
            ),
            "This employee ID is already registered.",
            409,
        )
        domain.require(
            not FinanceRegistrationRequest.objects.filter(
                workspace=workspace, status="pending"
            ).filter(
                Q(email__iexact=email) | Q(employee_id__iexact=employee_id)
            ).exists(),
            "A pending request already exists for this email or employee ID.",
            409,
        )

        recovery_key = secrets.token_hex(16)
        registration = FinanceRegistrationRequest.objects.create(
            workspace=workspace,
            full_name=name,
            employee_id=employee_id,
            email=email,
            mobile=mobile,
            department=department,
            designation=designation,
            branch=branch,
            reporting_manager=reporting_manager[:120],
            password_hash=make_password(password),
            recovery_hash=make_password(recovery_key),
        )
        FinancePortalAuditEvent.objects.create(
            workspace=workspace,
            actor="public",
            event="registration_submitted",
            target=str(registration.pk),
            details={"department": department, "designation": designation},
        )
        return Response(
            {
                "request_id": registration.pk,
                "status": registration.status,
                "message": "Your Finance & Audit Portal registration is pending approval.",
                "recovery_key": recovery_key,
            },
            status=201,
        )
class FinanceAuditRegistrationReview(APIView):
    def get(self, request):
        workspace, profile, branch = finance_identity(request, "users.manage")
        domain.require(
            not workspace.demo,
            "Finance & Audit registration requests are available only in the live institution workspace.",
            403,
        )
        queryset = FinanceRegistrationRequest.objects.filter(workspace=workspace)
        status_filter = str(request.query_params.get("status", "pending")).strip()
        if status_filter:
            domain.require(
                status_filter in dict(FinanceRegistrationRequest.STATUSES),
                "Choose a valid registration status.",
            )
            queryset = queryset.filter(status=status_filter)
        try:
            page, size = page_slice(request)
        except domain.DomainError:
            raise
        rows = [
            {
                "id": item.pk,
                "full_name": item.full_name,
                "employee_id": item.employee_id,
                "email": item.email,
                "mobile": item.mobile,
                "department": item.department,
                "designation": item.designation,
                "branch": item.branch,
                "reporting_manager": item.reporting_manager,
                "status": item.status,
                "review_notes": item.review_notes,
                "created_at": item.created_at.isoformat(),
                "reviewed_at": item.reviewed_at.isoformat() if item.reviewed_at else "",
            }
            for item in queryset.order_by("created_at", "pk")
        ]
        return Response(paged(rows, page, size))

    @transaction.atomic
    def post(self, request, request_id=None, operation=None):
        workspace_id, actor = request.lending_identity
        workspace = Workspace.objects.select_for_update().get(pk=workspace_id)
        domain.require(
            not workspace.demo,
            "Finance & Audit registration actions are unavailable in a demo workspace.",
            403,
        )
        reviewer = access.authorize(workspace.data, actor, "users.manage")
        domain.require(
            operation in ("approve", "reject", "invite"),
            "Choose approve, reject, or invite.",
            404,
        )
        registration = (
            FinanceRegistrationRequest.objects.select_for_update()
            .filter(workspace=workspace, pk=request_id)
            .first()
        )
        domain.require(registration, "Registration request not found.", 404)
        domain.require(
            registration.status == "pending",
            "This registration request has already been reviewed.",
            409,
        )
        if operation == "invite":
            domain.require(
                registration.branch in branch_names(workspace),
                "The requested branch is no longer active.",
                409,
            )
            now = timezone.now()
            FinanceRegistrationInvitation.objects.filter(
                registration=registration,
                used_at__isnull=True,
                expires_at__gt=now,
            ).update(expires_at=now)
            token = secrets.token_urlsafe(32)
            invitation = FinanceRegistrationInvitation.objects.create(
                registration=registration,
                issued_by=reviewer["id"],
                token_hash=hashlib.sha256(token.encode("ascii")).hexdigest(),
                expires_at=now + timedelta(hours=48),
            )
            FinancePortalAuditEvent.objects.create(
                workspace=workspace,
                actor=actor,
                event="registration_invitation_issued",
                target=str(registration.pk),
                details={"invitation_id": invitation.pk},
            )
            invitation_url = (
                request.build_absolute_uri("/finance-audit/register/")
                + "#invite="
                + token
            )
            return Response(
                {
                    "status": registration.status,
                    "message": "A one-time invitation link was issued. Share it only with the employee at the registered email address.",
                    "invitation_url": invitation_url,
                    "expires_at": invitation.expires_at.isoformat(),
                },
                status=201,
            )
        notes = str(request.data.get("review_notes", "")).strip()[:2000]
        registration.reviewed_by = reviewer["id"]
        registration.review_notes = notes
        registration.reviewed_at = timezone.now()

        if operation == "approve":
            activate_finance_registration_account(
                workspace, registration, reviewer["id"]
            )
            registration.status = "approved"
            registration.password_hash = ""
            registration.recovery_hash = ""
            message = "Registration approved; the employee account is active."
            if settings.EMAIL_HOST:
                send_mail(
                    "Finance & Audit Portal registration approved",
                    "Your employee registration was approved. You can now sign in with the password you selected.",
                    settings.DEFAULT_FROM_EMAIL,
                    [registration.email],
                    fail_silently=False,
                )
                message += " Approval email sent."
            else:
                message += " SMTP is not configured, so no email was sent."
        else:
            registration.status = "rejected"
            registration.password_hash = ""
            registration.recovery_hash = ""
            message = "Registration request rejected."

        registration.save(
            update_fields=[
                "status",
                "reviewed_by",
                "review_notes",
                "reviewed_at",
                "password_hash",
                "recovery_hash",
                "updated_at",
            ]
        )
        FinancePortalAuditEvent.objects.create(
            workspace=workspace,
            actor=actor,
            event="registration_" + operation,
            target=str(registration.pk),
            details={"status": registration.status},
        )
        return Response({"status": registration.status, "message": message})


def activate_finance_registration_account(workspace, registration, approved_by):
    user_model = get_user_model()
    domain.require(
        not user_model.objects.filter(username=registration.email).exists(),
        "An account already exists for this email.",
        409,
    )
    domain.require(
        registration.branch in branch_names(workspace),
        "The requested branch is no longer active.",
        409,
    )
    actor_id = domain.ref("EMP")
    profile = domain.profile(
        actor_id,
        registration.full_name,
        registration.email,
        registration.designation,
    )
    profile.update(
        employeeId=registration.employee_id,
        institutionCode="POTLA-DEMO-001",
        mobile=registration.mobile,
        branch=registration.branch,
        department=registration.department,
        designation=registration.designation,
        reportingManager=registration.reporting_manager,
        active=True,
        verified=True,
    )
    user = user_model.objects.create(
        username=registration.email,
        email=registration.email,
        first_name=registration.full_name,
        password=registration.password_hash,
        is_active=True,
    )
    membership = Membership.objects.create(
        user=user,
        workspace=workspace,
        actor=actor_id,
        recovery_hash=registration.recovery_hash,
    )
    FinanceEmployee.objects.create(
        workspace=workspace,
        membership=membership,
        employee_id=registration.employee_id,
        email=registration.email,
        department=registration.department,
        designation=registration.designation,
        branch=registration.branch,
        reporting_manager=registration.reporting_manager,
        approved_by=approved_by,
    )
    workspace.data.setdefault("profiles", []).append(profile)
    workspace.data.setdefault("notices", []).insert(
        0,
        {
            "id": domain.ref("NT"),
            "owner": actor_id,
            "title": "Finance & Audit registration approved",
            "text": "Your employee account is active. Sign in to the Finance & Audit Portal.",
            "date": timezone.now().isoformat(),
            "read": False,
            "page": "Dashboard",
        },
    )
    workspace.save(update_fields=["data"])


class FinanceAuditInvitationAccept(PublicAuth):
    @transaction.atomic
    def post(self, request):
        token = str(request.data.get("token", "")).strip()
        domain.require(
            re.fullmatch(r"[A-Za-z0-9_-]{20,128}", token),
            "This invitation link is invalid.",
            400,
        )
        token_hash = hashlib.sha256(token.encode("ascii")).hexdigest()
        invitation_ref = (
            FinanceRegistrationInvitation.objects.filter(token_hash=token_hash)
            .values("pk", "registration_id", "registration__workspace_id")
            .first()
        )
        domain.require(
            invitation_ref,
            "This invitation link is invalid, expired, or already used.",
            400,
        )
        workspace = Workspace.objects.select_for_update().get(
            pk=invitation_ref["registration__workspace_id"]
        )
        registration = FinanceRegistrationRequest.objects.select_for_update().get(
            pk=invitation_ref["registration_id"], workspace=workspace
        )
        invitation = FinanceRegistrationInvitation.objects.select_for_update().get(
            pk=invitation_ref["pk"], registration=registration
        )
        now = timezone.now()
        domain.require(
            invitation.token_hash == token_hash
            and invitation.used_at is None
            and invitation.expires_at > now,
            "This invitation link is invalid, expired, or already used.",
            400,
        )
        domain.require(
            registration.status == "pending",
            "This registration request is no longer pending.",
            409,
        )
        registration.reviewed_by = invitation.issued_by
        registration.review_notes = "Activated using an administrator-issued invitation."
        registration.reviewed_at = now
        activate_finance_registration_account(
            workspace, registration, invitation.issued_by
        )
        registration.status = "approved"
        registration.password_hash = ""
        registration.recovery_hash = ""
        registration.save(
            update_fields=[
                "status",
                "reviewed_by",
                "review_notes",
                "reviewed_at",
                "password_hash",
                "recovery_hash",
                "updated_at",
            ]
        )
        invitation.used_at = now
        invitation.save(update_fields=["used_at"])
        FinancePortalAuditEvent.objects.create(
            workspace=workspace,
            actor=f"invitation:{invitation.pk}",
            event="registration_invitation_accepted",
            target=str(registration.pk),
            details={"issued_by": invitation.issued_by},
        )
        return Response(
            {
                "activated": True,
                "email": registration.email,
                "message": "Your Finance & Audit account is active. Sign in with your assigned Employee ID, official email, and registration password.",
            }
        )


class FinanceAuditDashboard(APIView):
    def get(self, request):
        workspace, profile, branch = finance_identity(
            request, "finance.dashboard.read"
        )
        start, end = validate_range(request.query_params)
        disbursements = AutoDisbursement.objects.filter(workspace=workspace)
        payments = AutoPayment.objects.filter(workspace=workspace)
        cases = LoanDisbursement.objects.filter(workspace=workspace)
        transactions = DisbursementTransaction.objects.filter(
            case__workspace=workspace, is_sandbox=workspace.demo
        )
        schedules = AutoEMISchedule.objects.filter(account__workspace=workspace)
        if branch:
            disbursements = disbursements.filter(application__branch=branch)
            payments = payments.filter(account__application__branch=branch)
            cases = cases.filter(branch=branch)
            transactions = transactions.filter(case__branch=branch)
            schedules = schedules.filter(account__application__branch=branch)
        disbursements = apply_date_range(disbursements, "settled_on", start, end)
        payments = apply_date_range(payments, "received_at__date", start, end)
        transactions = apply_date_range(transactions, "created_at__date", start, end)
        cases = apply_date_range(cases, "created_at__date", start, end)

        settled_payments = payments.filter(status="settled")
        due_schedules = schedules.filter(
            due_date__lte=timezone.localdate(),
            status__in=("due", "partial", "overdue"),
        )
        pending_cases = cases.filter(status__in=("approved", "processing"))
        finance_approval_cases = cases.filter(
            status__in=("finance_review", "ready_for_branch", "awaiting_head_office")
        )
        monthly_disbursements = list(
            disbursements.annotate(month=TruncMonth("settled_on"))
            .values("month")
            .annotate(count=Count("pk"), amount=Sum("amount"))
            .order_by("month")
        )
        monthly_collections = list(
            settled_payments.annotate(month=TruncMonth("received_at"))
            .values("month")
            .annotate(count=Count("pk"), amount=Sum("amount"))
            .order_by("month")
        )
        return Response(
            {
                "mode": "DEMO" if workspace.demo else "LIVE",
                "branch": branch or "All branches",
                "filters": {
                    "date_from": start.isoformat() if start else "",
                    "date_to": end.isoformat() if end else "",
                },
                "kpis": {
                    "successful_disbursements": disbursements.count(),
                    "total_disbursed_amount": str(amount_total(disbursements, "amount")),
                    "pending_disbursement_payments": pending_cases.count(),
                    "failed_transactions": transactions.filter(status="failed").count(),
                    "pending_financial_approvals": finance_approval_cases.count(),
                    "total_emi_collections": str(amount_total(settled_payments, "amount")),
                    "settled_emi_payments": settled_payments.count(),
                    "pending_emi_installments": due_schedules.count(),
                    "pending_emi_amount": str(
                        sum(
                            (
                                max(
                                    Decimal("0.00"),
                                    item.emi_amount - item.paid_amount,
                                )
                                for item in due_schedules.only("emi_amount", "paid_amount")
                            ),
                            Decimal("0.00"),
                        )
                    ),
                    "pending_registration_requests": (
                        FinanceRegistrationRequest.objects.filter(
                            workspace=workspace, status="pending"
                        ).count()
                        if profile["role"]
                        in ("CFO", "Audit Manager", "Administrator", "Super Administrator", "System Administrator")
                        else None
                    ),
                },
                "charts": {
                    "monthly_disbursements": [
                        {
                            "month": item["month"].strftime("%Y-%m") if item["month"] else "",
                            "count": item["count"],
                            "amount": str(item["amount"] or Decimal("0.00")),
                        }
                        for item in monthly_disbursements
                    ],
                    "monthly_emi_collections": [
                        {
                            "month": timezone.localtime(item["month"]).strftime("%Y-%m")
                            if item["month"]
                            else "",
                            "count": item["count"],
                            "amount": str(item["amount"] or Decimal("0.00")),
                        }
                        for item in monthly_collections
                    ],
                },
                "not_yet_onboarded": [
                    "Accounts Payable",
                    "Accounts Receivable",
                    "Expense Management",
                    "Audit Assignments and Findings",
                ],
            }
        )


class FinanceAuditDisbursements(APIView):
    def get(self, request):
        workspace, profile, branch = finance_identity(
            request, "finance.records.read"
        )
        start, end = validate_range(request.query_params)
        page, size = page_slice(request)
        cases = LoanDisbursement.objects.filter(workspace=workspace).select_related(
            "application"
        ).prefetch_related("transactions", "approvals")
        disbursed = AutoDisbursement.objects.filter(workspace=workspace).select_related(
            "application"
        )
        if branch:
            cases = cases.filter(branch=branch)
            disbursed = disbursed.filter(application__branch=branch)
        cases = apply_date_range(cases, "created_at__date", start, end)
        disbursed = apply_date_range(disbursed, "settled_on", start, end)
        names = profile_name_map(workspace)
        results = []
        seen_applications = set()
        for case in cases.order_by("-updated_at"):
            app = case.application
            seen_applications.add(app.pk if app else None)
            successful = next(
                (
                    row
                    for row in case.transactions.all()
                    if row.status == "succeeded" and row.is_sandbox == workspace.demo
                ),
                None,
            )
            results.append(
                {
                    "id": case.pk,
                    "application_reference": case.application_reference,
                    "customer": names.get(case.owner, "Customer"),
                    "branch": case.branch,
                    "approved_amount": str(case.final_disbursement_amount or case.approved_amount),
                    "status": case.status,
                    "finance_verified_at": case.finance_verified_at.isoformat()
                    if case.finance_verified_at
                    else "",
                    "branch_approval_status": "approved"
                    if case.approvals.filter(role="Branch Manager", decision="approved").exists()
                    else "pending",
                    "transaction_reference": successful.provider_reference
                    if successful
                    else "",
                    "demo_only": workspace.demo,
                }
            )
        for record in disbursed.order_by("-settled_on"):
            if record.application_id in seen_applications:
                continue
            results.append(
                {
                    "id": "settled-" + str(record.pk),
                    "application_reference": record.application.application_number,
                    "customer": names.get(record.application.owner, "Customer"),
                    "branch": record.application.branch,
                    "approved_amount": str(record.amount),
                    "status": "disbursed",
                    "finance_verified_at": "",
                    "branch_approval_status": "approved",
                    "transaction_reference": record.bank_reference,
                    "settled_on": record.settled_on.isoformat(),
                    "demo_only": workspace.demo,
                }
            )
        results.sort(key=lambda item: (item.get("settled_on", ""), item["application_reference"]), reverse=True)
        return Response({"branch": branch or "All branches", **paged(results, page, size)})


class FinanceAuditEMICollections(APIView):
    def get(self, request):
        workspace, profile, branch = finance_identity(
            request, "finance.records.read"
        )
        start, end = validate_range(request.query_params)
        page, size = page_slice(request)
        payments = AutoPayment.objects.filter(workspace=workspace).select_related(
            "account", "account__application"
        ).prefetch_related("allocations__installment")
        schedules = AutoEMISchedule.objects.filter(
            account__workspace=workspace
        ).select_related("account", "account__application")
        if branch:
            payments = payments.filter(account__application__branch=branch)
            schedules = schedules.filter(account__application__branch=branch)
        payments = apply_date_range(payments, "created_at__date", start, end)
        schedules = apply_date_range(schedules, "due_date", start, end)
        names = profile_name_map(workspace)
        payment_rows = [
            {
                "id": payment.pk,
                "account_number": "••••" + payment.account.account_number[-4:],
                "application_reference": payment.account.application.application_number,
                "customer": names.get(payment.account.application.owner, "Customer"),
                "branch": payment.account.application.branch,
                "amount": str(payment.amount),
                "status": payment.status,
                "method": payment.method,
                "payment_type": payment.payment_type,
                "installment_numbers": [
                    allocation.installment.installment_number
                    for allocation in payment.allocations.all()
                ],
                "receipt_number": payment.receipt_number or "",
                "bank_reference": payment.bank_reference,
                "received_at": payment.received_at.isoformat()
                if payment.received_at
                else "",
            }
            for payment in payments.order_by("-created_at")
        ]
        due_rows = [
            {
                "id": item.pk,
                "account_number": "••••" + item.account.account_number[-4:],
                "application_reference": item.account.application.application_number,
                "customer": names.get(item.account.application.owner, "Customer"),
                "branch": item.account.application.branch,
                "installment_number": item.installment_number,
                "due_date": item.due_date.isoformat(),
                "emi_amount": str(item.emi_amount),
                "paid_amount": str(item.paid_amount),
                "outstanding_amount": str(
                    max(Decimal("0.00"), item.emi_amount - item.paid_amount)
                ),
                "status": item.status,
                "actual_payment_date": item.actual_payment_date.isoformat()
                if item.actual_payment_date
                else None,
                "payment_type": item.payment_type,
            }
            for item in schedules.filter(status__in=("due", "partial", "overdue"))
            .order_by("due_date", "account_id", "installment_number")
        ]
        return Response(
            {
                "branch": branch or "All branches",
                "payments": paged(payment_rows, page, size),
                "due_installments": paged(due_rows, page, size),
            }
        )
