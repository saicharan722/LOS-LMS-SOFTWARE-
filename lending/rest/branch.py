"""Enterprise branch-operations APIs for the existing LOS/LMS workspace."""

from datetime import date, timedelta
from decimal import Decimal

from django.db import transaction
from django.db.models import Q
from rest_framework.response import Response
from rest_framework.views import APIView

from .. import access, domain
from ..models import (
    AutoApproval,
    AutoDisbursement,
    AutoEMISchedule,
    AutoEligibilityResult,
    AutoLoanApplication,
    AutoLoanAccount,
    AutoPayment,
    AutoPaymentAllocation,
    BranchAttendance,
    BranchEmployeeRequest,
    BranchEscalation,
    BranchOperation,
    BranchTarget,
    Branch,
    CollectionTarget,
    Workspace,
)
from .collection import account_row, legacy_collection_rows
from .reports import report_file

BRANCH_PORTAL_EMPLOYEE_ROLES = {
    "Sales Officer",
    "Loan Officer",
    "Credit Manager",
    "Finance Manager",
    "Collection Manager",
}


def branch_identity(request, permission="applications.read"):
    wid, actor = request.lending_identity
    w = Workspace.objects.get(pk=wid)
    access.authorize(w.data, actor, permission)
    me = next(
        (profile for profile in w.data.get("profiles", []) if profile["id"] == actor),
        None,
    )
    domain.require(me, "Employee profile not found.", 403)
    role = access.template_role(w.data, me)
    branch = str(me.get("branch", "")).strip()
    broad = role in ("Administrator", "Super Administrator", "System Administrator")
    directory_id = me.get("branchDirectoryId")
    if role == "Branch Manager" and directory_id:
        directory_branch = Branch.objects.filter(
            workspace=w,
            pk=directory_id,
            verified=True,
            operational_status="Active",
        ).first()
        domain.require(
            directory_branch
            and str(actor)
            in {
                directory_branch.branch_manager,
                directory_branch.acting_manager,
            },
            "This account is not assigned to a verified, active branch.",
            403,
        )
        branch = directory_branch.branch_name
    if role == "Branch Manager" and not branch and me.get(
        "branchDirectoryUnassigned"
    ):
        domain.require(
            False,
            "This account has no assigned branch. Ask an administrator to assign one.",
            403,
        )
    if role == "Branch Manager" and not branch:
        with transaction.atomic():
            w = Workspace.objects.select_for_update().get(pk=wid)
            access.authorize(w.data, actor, permission)
            me = next(
                (profile for profile in w.data.get("profiles", []) if profile["id"] == actor),
                None,
            )
            domain.require(me, "Employee profile not found.", 403)
            access.ensure(w.data, w.demo)
            branch = access.default_branch(w.data, str(me.get("branch", "")).strip())
            domain.require(
                branch,
                "This account has no assigned active branch. Ask an administrator to assign one.",
                403,
            )
            me["branch"] = branch
            w.save(update_fields=["data"])
    return w, me, role, branch, broad


def branch_apps(w, branch, broad):
    owner_branches = {
        profile["id"]: profile.get("branch", "")
        for profile in w.data.get("profiles", [])
    }
    apps = [
        app for app in w.data.get("applications", [])
        if broad
        or app.get("branch") == branch
        or (
            not app.get("branch")
            and owner_branches.get(app.get("owner")) == branch
        )
    ]
    return apps


def branch_application_queryset(w, branch, broad):
    applications = AutoLoanApplication.objects.filter(workspace=w).select_related(
        "product", "vehicle", "dealer"
    ).prefetch_related("approvals")
    if not broad:
        owner_ids = [
            profile["id"]
            for profile in w.data.get("profiles", [])
            if profile.get("branch") == branch
        ]
        applications = applications.filter(
            Q(branch=branch) | (Q(branch="") & Q(owner__in=owner_ids))
        )
    return applications


def branch_sales_queryset(w, branch, broad):
    from ..models import SalesLead

    leads = SalesLead.objects.filter(workspace=w).select_related("dealer")
    if not broad:
        profiles = w.data.get("profiles", [])
        officer_ids = [
            profile["id"]
            for profile in profiles
            if profile.get("role") == "Sales Officer"
            and profile.get("branch") == branch
        ]
        leads = leads.filter(sales_officer__in=officer_ids)
    return leads


def branch_application_row(application, profiles):
    owner = next(
        (profile for profile in profiles if profile["id"] == application.owner),
        {},
    )
    statuses = {
        "draft": "Draft",
        "submitted": "Submitted",
        "document_review": "Document review",
        "credit_assessment": "Credit assessment",
        "awaiting_approval": "Awaiting approval",
        "approved": "Approved",
        "rejected": "Rejected",
        "sanctioned": "Sanctioned",
        "accepted": "Accepted",
        "disbursed": "Disbursed",
        "closed": "Closed",
    }
    return {
        "id": application.application_number,
        "owner": application.owner,
        "customer": owner.get("name", "Customer"),
        "product": application.product.name,
        "amount": str(application.requested_amount),
        "recommended": "",
        "tenure": application.requested_tenure_months,
        "stage": statuses.get(application.status, application.status),
        "date": application.created_at.isoformat(),
        "updated": application.updated_at.isoformat(),
        "officer": application.assigned_officer,
        "branch": application.branch or owner.get("branch", ""),
        "vehicleCategory": application.vehicle.category,
        "vehicleDetails": {
            "manufacturer": application.vehicle.manufacturer,
            "model": application.vehicle.model,
            "variant": application.vehicle.variant,
            "dealer": application.dealer.name if application.dealer_id else "",
        },
        "workflow_history": [
            {
                "date": approval.created_at.isoformat(),
                "actor": approval.actor,
                "role": approval.role,
                "action": approval.decision.replace("_", " ").title(),
            }
            for approval in application.approvals.all()
        ],
    }


def branch_application_data(w, branch, broad):
    profiles = w.data.get("profiles", [])
    applications = branch_apps(w, branch, broad)
    relational = branch_application_queryset(w, branch, broad)
    by_reference = {application["id"]: application for application in applications}
    for application in relational:
        by_reference.setdefault(
            application.application_number,
            branch_application_row(application, profiles),
        )
    return list(by_reference.values()), relational


def dec(value):
    try:
        result = Decimal(str(value if value not in (None, "") else "0"))
        return result if result.is_finite() else Decimal("0")
    except Exception:
        return Decimal("0")


def _dashboard_date_range(request):
    today = date.today()
    period = request.query_params.get("period", "30d")
    if period == "all":
        return period, None, today
    if period == "today":
        return period, today, today
    if period == "yesterday":
        yesterday = today - timedelta(days=1)
        return period, yesterday, yesterday
    if period == "7d":
        return period, today - timedelta(days=6), today
    if period == "30d":
        return period, today - timedelta(days=29), today
    if period == "month":
        return period, today.replace(day=1), today
    if period == "quarter":
        first_month = ((today.month - 1) // 3) * 3 + 1
        return period, today.replace(month=first_month, day=1), today
    if period == "year":
        return period, today.replace(month=1, day=1), today
    if period != "custom":
        raise domain.DomainError("Select a supported dashboard period.")
    try:
        start = date.fromisoformat(request.query_params.get("start", ""))
        end = date.fromisoformat(request.query_params.get("end", ""))
    except ValueError:
        raise domain.DomainError("Enter valid start and end dates.")
    domain.require(start <= end, "The start date must be on or before the end date.")
    return period, start, end


def _dashboard_row_date(value):
    try:
        return date.fromisoformat(str(value or "")[:10])
    except ValueError:
        return None


def _dashboard_key(value):
    return " ".join(str(value or "").replace("_", " ").casefold().split())


def branch_dashboard_analytics(
    request,
    w,
    branch,
    broad,
    applications,
    relational_applications,
    relational_accounts,
    legacy_accounts,
    relational_rows,
):
    period, start, end = _dashboard_date_range(request)
    status_filter = request.query_params.get("status", "").strip()
    employee_filter = request.query_params.get("employee", "").strip()
    dealer_filter = request.query_params.get("dealer", "").strip()
    vehicle_filter = request.query_params.get("vehicle_category", "").strip()

    def in_range(value):
        value_date = _dashboard_row_date(value)
        return value_date is not None and (
            start is None or value_date >= start
        ) and value_date <= end

    dimension_filtered_apps = [
        app for app in applications
        if (not status_filter or _dashboard_key(app.get("stage")) == _dashboard_key(status_filter))
        and (not employee_filter or str(app.get("officer", "")) == employee_filter)
        and (
            not dealer_filter
            or str((app.get("vehicleDetails") or {}).get("dealer", "")) == dealer_filter
        )
        and (
            not vehicle_filter
            or str(app.get("vehicleCategory", "")) == vehicle_filter
        )
    ]
    filtered_apps = [
        app for app in dimension_filtered_apps if in_range(app.get("date"))
    ]
    app_ids = {str(app.get("id", "")) for app in filtered_apps}
    portfolio_app_ids = {
        str(app.get("id", "")) for app in dimension_filtered_apps
    }
    filtered_relational_apps = [
        app for app in relational_applications if app.application_number in app_ids
    ]
    portfolio_relational_apps = [
        app for app in relational_applications
        if app.application_number in portfolio_app_ids
    ]
    scoped_accounts = [
        account for account in relational_accounts
        if account.application.application_number in portfolio_app_ids
        and account.status in ("active", "overdue")
    ]
    scoped_legacy_accounts = [
        row for row in legacy_accounts
        if str(row.get("id", "")) in portfolio_app_ids
        and str(row.get("collection_status", "")).casefold() != "closed"
    ]
    scoped_account_ids = {str(account.pk) for account in scoped_accounts}
    scoped_relational_rows = [
        row for row in relational_rows
        if str(row.get("id", "")) in scoped_account_ids
    ]
    collection_rows = scoped_legacy_accounts + scoped_relational_rows

    today = date.today()
    payment_queryset = AutoPayment.objects.filter(
        workspace=w,
        account__application__in=portfolio_relational_apps,
        status="settled",
    ).select_related("account__application")
    all_settled_payments = list(payment_queryset)
    payments = [
        payment for payment in all_settled_payments
        if in_range(payment.received_at or payment.created_at)
    ]
    all_legacy_payments = [
        payment for payment in w.data.get("payments", [])
        if str(payment.get("app", "")) in portfolio_app_ids
        and str(payment.get("status", "")).casefold() == "successful"
    ]
    legacy_payments = [
        payment for payment in all_legacy_payments
        if in_range(payment.get("date"))
    ]
    collected = sum((dec(payment.amount) for payment in payments), Decimal("0"))
    collected += sum((dec(payment.get("amount")) for payment in legacy_payments), Decimal("0"))
    collected_today = sum(
        (
            dec(payment.amount)
            for payment in all_settled_payments
            if _dashboard_row_date(payment.received_at or payment.created_at) == today
        ),
        Decimal("0"),
    ) + sum(
        (
            dec(payment.get("amount"))
            for payment in all_legacy_payments
            if _dashboard_row_date(payment.get("date")) == today
        ),
        Decimal("0"),
    )
    collected_last_7_days = sum(
        (
            dec(payment.amount)
            for payment in all_settled_payments
            if _dashboard_row_date(payment.received_at or payment.created_at)
            and today - timedelta(days=6)
            <= _dashboard_row_date(payment.received_at or payment.created_at)
            <= today
        ),
        Decimal("0"),
    ) + sum(
        (
            dec(payment.get("amount"))
            for payment in all_legacy_payments
            if _dashboard_row_date(payment.get("date"))
            and today - timedelta(days=6)
            <= _dashboard_row_date(payment.get("date"))
            <= today
        ),
        Decimal("0"),
    )
    collected_this_month = sum(
        (
            dec(payment.amount)
            for payment in all_settled_payments
            if _dashboard_row_date(payment.received_at or payment.created_at)
            and _dashboard_row_date(payment.received_at or payment.created_at)
            >= today.replace(day=1)
            and _dashboard_row_date(payment.received_at or payment.created_at)
            <= today
        ),
        Decimal("0"),
    ) + sum(
        (
            dec(payment.get("amount"))
            for payment in all_legacy_payments
            if _dashboard_row_date(payment.get("date"))
            and _dashboard_row_date(payment.get("date")) >= today.replace(day=1)
            and _dashboard_row_date(payment.get("date")) <= today
        ),
        Decimal("0"),
    )

    disbursement_queryset = AutoDisbursement.objects.filter(
        workspace=w, application__in=portfolio_relational_apps
    ).select_related("application")
    all_disbursements = list(disbursement_queryset)
    relational_disbursement_ids = {
        item.application.application_number for item in all_disbursements
    }
    disbursements = [
        item for item in all_disbursements
        if start is None or start <= item.settled_on <= end
    ]
    all_legacy_disbursements = [
        item
        for item in w.data.get("finance", {}).get("disbursements", [])
        if str(item.get("loan", "")) in portfolio_app_ids
        and str(item.get("loan", "")) not in relational_disbursement_ids
    ]
    legacy_disbursements = [
        item
        for item in all_legacy_disbursements
        if (start is None or (
            _dashboard_row_date(item.get("settledOn")) is not None
            and start <= _dashboard_row_date(item.get("settledOn")) <= end
        ))
    ]
    disbursed_amount = sum((dec(item.amount) for item in disbursements), Decimal("0"))
    disbursed_amount += sum(
        (dec(item.get("amount")) for item in legacy_disbursements), Decimal("0")
    )
    disbursed_ids = {
        item.application.application_number for item in disbursements
    } | {str(item.get("loan", "")) for item in legacy_disbursements}
    recorded_disbursement_ids = {
        item.application.application_number for item in all_disbursements
    } | {str(item.get("loan", "")) for item in all_legacy_disbursements}
    disbursed_ids.update(
        str(app.get("id", "")) for app in dimension_filtered_apps
        if app.get("stage") == "Disbursed"
        and str(app.get("id", "")) not in recorded_disbursement_ids
        and in_range(app.get("updated") or app.get("date"))
    )

    status_counts = {}
    for app in filtered_apps:
        label = app.get("stage") or "Unknown"
        status_counts[label] = status_counts.get(label, 0) + 1
    pending_stages = {"submitted", "new application", "document review"}
    credit_stages = {"credit assessment", "credit review"}
    approved_stages = {"approved", "sanctioned", "accepted", "disbursed", "repaid"}
    rejected_stages = {"rejected"}
    pending_apps = [
        app for app in filtered_apps
        if _dashboard_key(app.get("stage")) in pending_stages | credit_stages
    ]
    pending_dates = [
        app_date
        for app in pending_apps
        if (app_date := _dashboard_row_date(app.get("date"))) is not None
    ]
    average_decision_days = None
    final_approvals = AutoApproval.objects.filter(
        application__in=filtered_relational_apps,
        decision__in=("approved", "rejected"),
    ).select_related("application").order_by("created_at")
    activity_approvals = [
        approval for approval in final_approvals
        if in_range(approval.created_at)
    ]
    first_decisions = {}
    for approval in final_approvals:
        first_decisions.setdefault(approval.application_id, approval.created_at)
    decision_durations = [
        (first_decisions[app.pk].date() - app.created_at.date()).days
        for app in filtered_relational_apps
        if app.pk in first_decisions
        and first_decisions[app.pk].date() >= app.created_at.date()
    ]
    if decision_durations:
        average_decision_days = round(sum(decision_durations) / len(decision_durations), 1)

    active_accounts = len(scoped_accounts) + len(scoped_legacy_accounts)
    outstanding = sum(
        (dec(account.outstanding_principal) for account in scoped_accounts),
        Decimal("0"),
    ) + sum(
        (dec(row.get("outstanding_principal")) for row in scoped_legacy_accounts),
        Decimal("0"),
    )
    overdue_rows = [row for row in collection_rows if int(row.get("dpd", 0) or 0) > 0]
    overdue_amount = sum(
        (dec(row.get("overdue_amount")) for row in overdue_rows), Decimal("0")
    )
    dpd_buckets = {
        label: sum(row.get("dpd_bucket") == label for row in collection_rows)
        for label in ("0 DPD", "1-30 DPD", "31-60 DPD", "61-90 DPD", "Above 90 DPD")
    }

    today_target = BranchTarget.objects.filter(
        workspace=w,
        branch=branch,
        period_start__year=today.year,
        period_start__month=today.month,
    ).order_by("-period_start").first()
    target_achievement = None
    application_target_achievement = None
    collection_target_achievement = None
    month_branch_apps = [
        app for app in applications
        if (app_date := _dashboard_row_date(app.get("date"))) is not None
        and app_date.year == today.year
        and app_date.month == today.month
    ]
    if today_target and today_target.monthly_disbursement_target:
        month_disbursements = AutoDisbursement.objects.filter(
            workspace=w,
            application__in=portfolio_relational_apps,
            settled_on__year=today.year,
            settled_on__month=today.month,
        )
        month_amount = sum(
            (dec(item.amount) for item in month_disbursements), Decimal("0")
        )
        month_amount += sum(
            (
                dec(item.get("amount"))
                for item in all_legacy_disbursements
                if (
                    month_date := _dashboard_row_date(item.get("settledOn"))
                ) is not None
                and month_date.year == today.year
                and month_date.month == today.month
            ),
            Decimal("0"),
        )
        target_achievement = round(
            float(month_amount / today_target.monthly_disbursement_target * 100), 1
        )
    if today_target and today_target.monthly_application_target:
        application_target_achievement = round(
            len(month_branch_apps) / today_target.monthly_application_target * 100, 1
        )
    if today_target and today_target.monthly_collection_target:
        collection_target_achievement = round(
            float(collected_this_month / today_target.monthly_collection_target * 100), 1
        )

    team_profiles = [
        profile for profile in w.data.get("profiles", [])
        if profile.get("role") in BRANCH_PORTAL_EMPLOYEE_ROLES
        and (broad or profile.get("branch") == branch)
    ]
    sales_leads = [
        lead for lead in branch_sales_queryset(w, branch, broad)
        if in_range(lead.created_at)
        and (not employee_filter or lead.sales_officer == employee_filter)
    ]
    leads_by_employee = {}
    for lead in sales_leads:
        leads_by_employee[lead.sales_officer] = leads_by_employee.get(lead.sales_officer, 0) + 1
    applications_by_employee = {}
    for app in filtered_apps:
        officer = str(app.get("officer", ""))
        if officer:
            applications_by_employee[officer] = applications_by_employee.get(officer, 0) + 1
    approvals_by_employee = {}
    for approval in final_approvals:
        approvals_by_employee[approval.actor] = approvals_by_employee.get(approval.actor, 0) + 1
    employee_performance = [
        {
            "id": profile["id"],
            "name": profile.get("name", ""),
            "role": profile.get("role", ""),
            "leads": leads_by_employee.get(profile["id"], 0),
            "applications": applications_by_employee.get(profile["id"], 0),
            "decisions": approvals_by_employee.get(profile["id"], 0),
        }
        for profile in team_profiles
    ]
    employee_performance.sort(
        key=lambda item: (
            item["applications"] + item["leads"] + item["decisions"],
            item["name"].casefold(),
        ),
        reverse=True,
    )

    dealer_summary = {}
    category_summary = {}
    risk_summary = {}
    customer_applications = {}
    for app in filtered_apps:
        details = app.get("vehicleDetails") or {}
        dealer_name = details.get("dealer") or "Not recorded"
        dealer_row = dealer_summary.setdefault(
            dealer_name, {"name": dealer_name, "applications": 0, "requested_amount": Decimal("0")}
        )
        dealer_row["applications"] += 1
        dealer_row["requested_amount"] += dec(app.get("amount"))
        category = app.get("vehicleCategory") or "Not recorded"
        category_summary[category] = category_summary.get(category, 0) + 1
        owner_id = str(app.get("owner", ""))
        if owner_id:
            customer_applications[owner_id] = customer_applications.get(owner_id, 0) + 1
    for risk_grade in AutoEligibilityResult.objects.filter(
        application__in=filtered_relational_apps
    ).values_list("risk_grade", flat=True):
        risk_summary[risk_grade] = risk_summary.get(risk_grade, 0) + 1
    dealer_performance = sorted(
        [
            {
                **row,
                "requested_amount": str(row["requested_amount"]),
            }
            for row in dealer_summary.values()
        ],
        key=lambda item: (-item["applications"], item["name"].casefold()),
    )[:10]

    month_starts = []
    month_cursor = end.replace(day=1)
    for _ in range(6):
        month_starts.append(month_cursor)
        month_cursor = (month_cursor - timedelta(days=1)).replace(day=1)
    month_starts.reverse()
    application_trend = []
    collection_trend = []
    for month_start in month_starts:
        next_month = (month_start.replace(day=28) + timedelta(days=4)).replace(day=1)
        month_end = next_month - timedelta(days=1)
        month_apps = [
            app for app in filtered_apps
            if (app_date := _dashboard_row_date(app.get("date"))) is not None
            and month_start <= app_date <= month_end
        ]
        month_payments = [
            payment for payment in payments
            if _dashboard_row_date(payment.received_at or payment.created_at) is not None
            and _dashboard_row_date(payment.received_at or payment.created_at).replace(day=1) == month_start
        ]
        month_payments += [
            payment for payment in legacy_payments
            if _dashboard_row_date(payment.get("date")) is not None
            and _dashboard_row_date(payment.get("date")).replace(day=1) == month_start
        ]
        application_trend.append({
            "label": month_start.strftime("%b %Y"),
            "count": len(month_apps),
        })
        collection_trend.append({
            "label": month_start.strftime("%b %Y"),
            "amount": str(sum(
                (dec(payment.amount) if hasattr(payment, "amount") else dec(payment.get("amount")) for payment in month_payments),
                Decimal("0"),
            )),
        })

    schedules = AutoEMISchedule.objects.filter(account__in=scoped_accounts)
    if start is not None:
        schedules = schedules.filter(due_date__range=(start, end))
    else:
        schedules = schedules.filter(due_date__lte=end)
    expected_emi = sum((dec(item.emi_amount) for item in schedules), Decimal("0"))
    allocation_query = AutoPaymentAllocation.objects.filter(
        installment__in=schedules,
        payment__status="settled",
    )
    if start is not None:
        allocation_query = allocation_query.filter(
            payment__received_at__date__range=(start, end)
        )
    else:
        allocation_query = allocation_query.filter(payment__received_at__date__lte=end)
    allocated = sum((dec(item.amount) for item in allocation_query), Decimal("0"))
    collection_efficiency = (
        round(float(allocated / expected_emi * 100), 1)
        if expected_emi > 0
        else None
    )

    open_escalations = BranchEscalation.objects.filter(
        workspace=w,
        **({} if broad else {"branch": branch}),
    ).exclude(status__in=("resolved", "closed")).count()
    failed_payments = AutoPayment.objects.filter(
        workspace=w,
        account__application__in=portfolio_relational_apps,
        status="failed",
    ).select_related("account__application")
    failed_payments = sum(
        in_range(payment.received_at or payment.created_at)
        for payment in failed_payments
    )
    recent_activities = []
    for approval in sorted(
        activity_approvals, key=lambda item: item.created_at, reverse=True
    )[:8]:
        recent_activities.append({
            "type": "Credit decision",
            "reference": approval.application.application_number,
            "description": approval.decision.replace("_", " ").title(),
            "actor": approval.actor,
            "date": approval.created_at.isoformat(),
        })
    for disbursement in disbursements:
        recent_activities.append({
            "type": "Loan disbursement",
            "reference": disbursement.application.application_number,
            "description": str(disbursement.amount),
            "actor": disbursement.confirmed_by,
            "date": disbursement.settled_on.isoformat(),
        })
    for payment in payments:
        recent_activities.append({
            "type": "EMI collection",
            "reference": payment.account.application.application_number,
            "description": str(payment.amount),
            "actor": "",
            "date": (payment.received_at or payment.created_at).isoformat(),
        })
    escalation_queryset = BranchEscalation.objects.filter(
        workspace=w,
        **({} if broad else {"branch": branch}),
    ).order_by("-created_at")[:8]
    for escalation in escalation_queryset:
        recent_activities.append({
            "type": "Branch escalation",
            "reference": escalation.reference or escalation.category,
            "description": escalation.status.replace("_", " ").title(),
            "actor": escalation.raised_by,
            "date": escalation.created_at.isoformat(),
        })
    recent_activities.sort(key=lambda item: item["date"], reverse=True)

    status_options = sorted(
        {app.get("stage", "") for app in applications if app.get("stage")},
        key=str.casefold,
    )
    employee_options = [
        {"value": profile["id"], "label": profile.get("name", profile["id"])}
        for profile in team_profiles
    ]
    employee_option_ids = {option["value"] for option in employee_options}
    for app in applications:
        officer_id = str(app.get("officer", ""))
        if officer_id and officer_id not in employee_option_ids:
            employee_options.append({"value": officer_id, "label": officer_id})
            employee_option_ids.add(officer_id)
    dealer_options = sorted({
        (app.get("vehicleDetails") or {}).get("dealer", "")
        for app in applications
        if (app.get("vehicleDetails") or {}).get("dealer")
    }, key=str.casefold)
    vehicle_options = sorted({
        app.get("vehicleCategory", "")
        for app in applications
        if app.get("vehicleCategory")
    }, key=str.casefold)
    approved_count = sum(
        _dashboard_key(app.get("stage")) in approved_stages
        for app in filtered_apps
    )
    rejected_count = sum(
        _dashboard_key(app.get("stage")) in rejected_stages
        for app in filtered_apps
    )
    decided_count = approved_count + rejected_count
    requested_total = sum(
        (dec(app.get("amount")) for app in filtered_apps), Decimal("0")
    )
    return {
        "filters": {
            "period": period,
            "start": start.isoformat() if start else "",
            "end": end.isoformat(),
            "status": status_filter,
            "employee": employee_filter,
            "dealer": dealer_filter,
            "vehicle_category": vehicle_filter,
        },
        "filter_options": {
            "statuses": status_options,
            "employees": employee_options,
            "dealers": dealer_options,
            "vehicle_categories": vehicle_options,
        },
        "kpis": {
            "applications_received": len(filtered_apps),
            "pending_verification": sum(
                _dashboard_key(app.get("stage")) in pending_stages for app in filtered_apps
            ),
            "credit_review": sum(
                _dashboard_key(app.get("stage")) in credit_stages for app in filtered_apps
            ),
            "approved_applications": approved_count,
            "rejected_applications": rejected_count,
            "approval_rate_percent": (
                round(approved_count / decided_count * 100, 1)
                if decided_count else None
            ),
            "rejection_rate_percent": (
                round(rejected_count / decided_count * 100, 1)
                if decided_count else None
            ),
            "disbursed_loans": len(disbursed_ids),
            "disbursed_amount": str(disbursed_amount),
            "active_loan_accounts": active_accounts,
            "outstanding_principal": str(outstanding),
            "emi_collections": str(collected),
            "collections_today": str(collected_today),
            "collections_last_7_days": str(collected_last_7_days),
            "collections_this_month": str(collected_this_month),
            "overdue_accounts": len(overdue_rows),
            "overdue_amount": str(overdue_amount),
            "collection_efficiency_percent": collection_efficiency,
            "average_decision_days": average_decision_days,
            "monthly_disbursement_target_percent": target_achievement,
            "monthly_application_target_percent": application_target_achievement,
            "monthly_collection_target_percent": collection_target_achievement,
            "customers_served": len(customer_applications),
            "returning_customers": sum(count > 1 for count in customer_applications.values()),
            "average_requested_amount": (
                str(requested_total / len(filtered_apps))
                if filtered_apps else None
            ),
            "oldest_pending_age_days": (
                max((today - app_date).days for app_date in pending_dates)
                if pending_dates else None
            ),
        },
        "charts": {
            "application_trend": application_trend,
            "collection_trend": collection_trend,
            "application_status": [
                {"label": label, "value": value}
                for label, value in sorted(status_counts.items(), key=lambda item: item[0].casefold())
            ],
            "dpd_buckets": [
                {"label": label, "value": value}
                for label, value in dpd_buckets.items()
            ],
            "vehicle_categories": [
                {"label": label.replace("_", " ").title(), "value": value}
                for label, value in sorted(category_summary.items())
            ],
            "credit_risk": [
                {"label": label.title(), "value": value}
                for label, value in sorted(risk_summary.items())
            ],
        },
        "employee_performance": employee_performance[:10],
        "dealer_performance": dealer_performance,
        "alerts": {
            "pending_applications": len(pending_apps),
            "overdue_accounts": len(overdue_rows),
            "open_escalations": open_escalations,
            "failed_payments": failed_payments,
        },
        "recent_applications": sorted(
            filtered_apps,
            key=lambda app: app.get("date", ""),
            reverse=True,
        )[:8],
        "recent_activities": recent_activities[:12],
    }


class BranchResource(APIView):
    pass


class BranchDashboard(BranchResource):
    def get(self, request):
        w, me, role, branch, broad = branch_identity(request, "dashboard.read")
        directory_branch = None
        if role == "Branch Manager" and me.get("branchDirectoryId"):
            directory_branch = Branch.objects.select_related(
                "state_geo", "district_geo", "city_geo"
            ).get(workspace=w, pk=me["branchDirectoryId"])
        applications, relational_applications = branch_application_data(
            w, branch, broad
        )
        branches = w.data.get("branches", [])
        if broad:
            scoped_branches = branches
            profile_branch = "All branches"
        else:
            scoped_branches = [item for item in branches if item["name"] == branch]
            profile_branch = branch
        employees = [
            p for p in w.data.get("profiles", [])
            if broad or p.get("branch") == branch
        ]
        employees = [p for p in employees if p["role"] != "Customer"]
        all_relational_accounts = AutoLoanAccount.objects.filter(
            workspace=w,
            application__in=relational_applications,
        )
        relational_application_ids = set(
            all_relational_accounts.values_list(
                "application__application_number", flat=True
            )
        )
        relational_accounts = all_relational_accounts.filter(
            status__in=("active", "overdue")
        )
        repaid_application_ids = {
            str(app.get("id", ""))
            for app in w.data.get("applications", [])
            if app.get("stage") in ("Repaid", "Closed")
        }
        legacy_accounts = [
            row for row in legacy_collection_rows(w)
            if (broad or row["branch"] == branch)
            and str(row.get("id", "")) not in relational_application_ids
            and str(row.get("id", "")) not in repaid_application_ids
        ]
        relational_rows = [
            account_row(account)
            for account in relational_accounts.select_related("application")
            .prefetch_related("schedule", "payments", "collection_assignments")
        ]
        outstanding = sum(
            (dec(row.outstanding_principal) for row in relational_accounts),
            Decimal("0"),
        ) + sum((dec(row["outstanding_principal"]) for row in legacy_accounts), Decimal("0"))
        overdue_amount = sum(
            (dec(row["overdue_amount"]) for row in legacy_accounts + relational_rows),
            Decimal("0"),
        )
        overdue_accounts = sum(
            row["dpd"] > 0 for row in legacy_accounts + relational_rows
        )
        disbursed = [
            app for app in applications if app.get("stage") == "Disbursed"
        ]
        approved = [
            app for app in applications
            if app.get("stage") in ("Approved", "Sanctioned", "Accepted", "Disbursed", "Repaid")
        ]
        sales_leads = branch_sales_queryset(w, branch, broad)
        branch_info = scoped_branches[0] if len(scoped_branches) == 1 else {
            "name": profile_branch,
            "code": "",
            "id": "",
            "city": "",
            "state": "",
            "operationalStatus": "Active",
        }
        if directory_branch:
            branch_manager = next(
                (
                    profile
                    for profile in w.data.get("profiles", [])
                    if profile.get("id") == directory_branch.branch_manager
                ),
                {},
            )
            branch_info = {
                **branch_info,
                "id": directory_branch.pk,
                "name": directory_branch.branch_name,
                "code": directory_branch.branch_code,
                "state": (
                    directory_branch.state_geo.name
                    if directory_branch.state_geo_id
                    else directory_branch.state
                ),
                "district": (
                    directory_branch.district_geo.name
                    if directory_branch.district_geo_id
                    else directory_branch.district
                ),
                "city": (
                    directory_branch.city_geo.name
                    if directory_branch.city_geo_id
                    else directory_branch.city
                ),
                "address": directory_branch.address,
                "contactNumber": directory_branch.contact_number,
                "outletType": directory_branch.outlet_type,
                "operationalStatus": directory_branch.operational_status,
                "lendingEnabled": directory_branch.lending_enabled,
                "branchManager": branch_manager.get("name", ""),
                "managerEmployeeId": branch_manager.get("employeeId", ""),
                "managerContactNumber": branch_manager.get("mobile", ""),
            }
        analytics = branch_dashboard_analytics(
            request,
            w,
            branch,
            broad,
            applications,
            relational_applications,
            relational_accounts,
            legacy_accounts,
            relational_rows,
        )
        return Response({
            "branch": branch_info,
            "branches": scoped_branches,
            "analytics": analytics,
            "metrics": {
                "total_employees": len(employees),
                "active_employees": sum(p.get("active", True) for p in employees),
                "total_applications": len(applications),
                "new_applications": sum(app.get("stage") in ("Submitted", "New Application") for app in applications),
                "applications_under_processing": sum(app.get("stage") not in ("Rejected", "Disbursed", "Repaid", "Cancelled", "Closed") for app in applications),
                "approved_applications": len(approved),
                "rejected_applications": sum(app.get("stage") == "Rejected" for app in applications),
                "disbursed_applications": len(disbursed),
                "cancelled_applications": sum(app.get("stage") in ("Cancelled", "Closed") for app in applications),
                "total_applied_amount": str(sum((dec(app.get("amount", 0)) for app in applications), Decimal("0"))),
                "total_approved_amount": str(sum((dec(app.get("recommended") or app.get("amount", 0)) for app in approved), Decimal("0"))),
                "total_disbursed_amount": str(sum((dec(app.get("amount", 0)) for app in disbursed), Decimal("0"))),
                "pending_disbursement_amount": str(sum((dec(app.get("recommended") or app.get("amount", 0)) for app in applications if app.get("stage") in ("Accepted", "Approved", "Sanctioned")), Decimal("0"))),
                "active_loan_accounts": relational_accounts.count() + len([row for row in legacy_accounts if row["account_number"]]),
                "outstanding_amount": str(outstanding),
                "overdue_amount": str(overdue_amount),
                "overdue_accounts": overdue_accounts,
                "total_leads": sales_leads.count(),
                "converted_leads": sales_leads.filter(status__in=("application_created", "converted")).count(),
            },
        })


class BranchProfile(BranchResource):
    def get(self, request):
        w, me, role, branch, broad = branch_identity(request, "dashboard.read")
        if role == "Branch Manager" and me.get("branchDirectoryId"):
            directory_branch = Branch.objects.select_related(
                "state_geo", "district_geo", "city_geo"
            ).get(workspace=w, pk=me["branchDirectoryId"])
            result = {
                "id": directory_branch.pk,
                "branch_code": directory_branch.branch_code,
                "branch_name": directory_branch.branch_name,
                "state": (
                    directory_branch.state_geo.name
                    if directory_branch.state_geo_id
                    else directory_branch.state
                ),
                "district": (
                    directory_branch.district_geo.name
                    if directory_branch.district_geo_id
                    else directory_branch.district
                ),
                "city": (
                    directory_branch.city_geo.name
                    if directory_branch.city_geo_id
                    else directory_branch.city
                ),
                "address": directory_branch.address,
                "outlet_type": directory_branch.outlet_type,
                "operational_status": directory_branch.operational_status,
                "contact_number": directory_branch.contact_number,
                "branch_manager": directory_branch.branch_manager,
                "acting_manager": directory_branch.acting_manager,
                "manager_employee_id": me.get("employeeId", ""),
                "manager_name": me.get("name", ""),
                "manager_contact_number": me.get("mobile", ""),
            }
            return Response({"count": 1, "results": [result]})
        branches = w.data.get("branches", [])
        scoped = branches if broad else [item for item in branches if item["name"] == branch]
        return Response({"count": len(scoped), "results": scoped})


class BranchEmployees(BranchResource):
    def get(self, request, employee_id=None):
        w, me, role, branch, broad = branch_identity(request, "customers.read")
        domain.require(
            broad or role == "Branch Manager",
            "Branch employee directory access is restricted.",
            403,
        )
        qs = [
            p for p in w.data.get("profiles", [])
            if (
                broad
                and p.get("role") != "Customer"
                or role == "Branch Manager"
                and (
                    p.get("id") == me["id"]
                    or p.get("role") in BRANCH_PORTAL_EMPLOYEE_ROLES
                )
            )
        ]
        search = request.query_params.get("search", "").strip().lower()
        if search:
            qs = [
                p for p in qs
                if search in " ".join([
                    p.get("id", ""), p.get("name", ""), p.get("email", ""),
                    p.get("mobile", ""), p.get("employeeId", ""), p.get("role", ""),
                    p.get("department", ""), p.get("reportingManager", ""),
                ]).lower()
            ]
        if employee_id:
            employee = next((p for p in qs if p["id"] == employee_id), None)
            domain.require(employee, "Employee not found.", 404)
            return Response({
                "id": employee["id"],
                "name": employee.get("name", ""),
                "email": employee.get("email", ""),
                "employee_id": employee.get("employeeId", ""),
                "role": employee.get("role", ""),
                "branch": employee.get("branch") or (branch if not broad else ""),
                "department": employee.get("department", ""),
                "mobile": employee.get("mobile", ""),
                "active": employee.get("active", True),
                "joining_date": employee.get("joiningDate", ""),
                "reporting_manager": employee.get("reportingManager", ""),
            })
        return Response({
            "count": len(qs),
            "results": [
                {
                    "id": p["id"],
                    "name": p.get("name", ""),
                    "email": p.get("email", ""),
                    "employee_id": p.get("employeeId", ""),
                    "role": p.get("role", ""),
                    "branch": p.get("branch") or (branch if not broad else ""),
                    "department": p.get("department", ""),
                    "mobile": p.get("mobile", ""),
                    "active": p.get("active", True),
                    "joining_date": p.get("joiningDate", ""),
                    "reporting_manager": p.get("reportingManager", ""),
                }
                for p in qs
            ],
        })


class BranchCustomers(BranchResource):
    def get(self, request):
        w, me, role, branch, broad = branch_identity(request, "customers.read")
        applications, _ = branch_application_data(w, branch, broad)
        application_owners = {application.get("owner") for application in applications}
        profiles = [
            profile
            for profile in w.data.get("profiles", [])
            if profile.get("role") == "Customer"
            and (
                broad
                or profile.get("branch") == branch
                or profile.get("id") in application_owners
            )
        ]
        application_counts = {}
        for application in applications:
            owner_id = application.get("owner")
            application_counts[owner_id] = application_counts.get(owner_id, 0) + 1
        return Response({
            "count": len(profiles),
            "results": [
                {
                    "id": profile["id"],
                    "name": profile["name"],
                    "mobile": profile.get("mobile", ""),
                    "email": profile.get("email", ""),
                    "address": profile.get("address", ""),
                    "employment": profile.get("employment", ""),
                    "employer": profile.get("employer", ""),
                    "income": profile.get("income", 0),
                    "kyc": profile.get("kyc", "Not verified"),
                    "branch": profile.get("branch", ""),
                    "application_count": application_counts.get(profile["id"], 0),
                }
                for profile in profiles
            ],
        })


class BranchApplications(BranchResource):
    def get(self, request, application_id=None):
        w, me, role, branch, broad = branch_identity(request, "applications.read")
        apps, _ = branch_application_data(w, branch, broad)
        search = request.query_params.get("search", "").strip().lower()
        if search:
            apps = [
                app for app in apps
                if search in " ".join([
                    app.get("id", ""), app.get("product", ""),
                    app.get("customer", next((p["name"] for p in w.data.get("profiles", []) if p["id"] == app.get("owner")), "")),
                ]).lower()
            ]
        if application_id:
            app = next((item for item in apps if item["id"] == application_id), None)
            domain.require(app, "Application not found.", 404)
            owner = next((p for p in w.data.get("profiles", []) if p["id"] == app.get("owner")), {})
            return Response({
                "reference": app["id"],
                "customer": app.get("customer", owner.get("name", "Customer")),
                "mobile": owner.get("mobile", ""),
                "product": app.get("product", ""),
                "vehicle_category": app.get("vehicleCategory", ""),
                "vehicle": app.get("vehicleDetails", {}),
                "requested_amount": app.get("amount", 0),
                "approved_amount": app.get("recommended", 0),
                "tenure": app.get("tenure", 0),
                "sales_officer": app.get("salesOfficer", ""),
                "loan_officer": app.get("officer", ""),
                "submitted_at": app.get("date", ""),
                "status": app.get("stage", ""),
                "branch": app.get("branch", branch),
            })
        return Response({"count": len(apps), "results": apps})


class BranchSales(BranchResource):
    def get(self, request):
        w, me, role, branch, broad = branch_identity(request, "reports.read")
        qs = branch_sales_queryset(w, branch, broad)
        lead_counts = {
            officer: qs.filter(sales_officer=officer).count()
            for officer in qs.values_list("sales_officer", flat=True).distinct()
        }
        return Response({
            "total_leads": qs.count(),
            "qualified_leads": qs.filter(status__in=("interested","follow_up","documents_pending")).count(),
            "converted_leads": qs.filter(status__in=("application_created","converted")).count(),
            "officer_performance": [
                {
                    "sales_officer": next(
                        (
                            profile["name"]
                            for profile in w.data.get("profiles", [])
                            if profile["id"] == officer
                        ),
                        officer,
                    ),
                    "total_leads": count,
                    "converted_leads": qs.filter(sales_officer=officer, status__in=("application_created","converted")).count(),
                }
                for officer, count in lead_counts.items()
            ],
            "leads": [
                {
                    "id": lead.id,
                    "name": lead.name,
                    "mobile": lead.mobile,
                    "email": lead.email,
                    "vehicle": lead.vehicle_model or lead.get_vehicle_type_display(),
                    "status": lead.get_status_display(),
                    "follow_up_at": lead.follow_up_at.isoformat() if lead.follow_up_at else "",
                    "application_reference": lead.application_reference,
                    "sales_officer": next(
                        (
                            profile["name"]
                            for profile in w.data.get("profiles", [])
                            if profile["id"] == lead.sales_officer
                        ),
                        lead.sales_officer,
                    ),
                }
                for lead in qs
            ],
        })


class BranchDisbursements(BranchResource):
    def get(self, request):
        w, me, role, branch, broad = branch_identity(request, "applications.read")
        applications, relational = branch_application_data(w, branch, broad)
        by_reference = {application["id"]: application for application in applications}
        results = {}
        qs = AutoDisbursement.objects.filter(
            workspace=w, application__in=relational
        ).select_related("application", "application__vehicle", "application__dealer")
        for item in qs:
            reference = item.application.application_number
            results[reference] = {
                "application_reference": reference,
                "loan_account": getattr(
                    getattr(item.application, "loan_account", None),
                    "account_number",
                    "",
                ),
                "approved_amount": str(item.application.requested_amount),
                "disbursement_amount": str(item.amount),
                "disbursement_date": item.settled_on.isoformat(),
                "dealer": item.application.dealer.name if item.application.dealer_id else "",
                "vehicle": item.application.vehicle.model,
                "status": "Disbursed",
                "finance_reference": item.bank_reference,
            }

        profile_branches = {
            profile["id"]: profile.get("branch", "")
            for profile in w.data.get("profiles", [])
        }
        all_legacy_apps = {
            app["id"]: app for app in w.data.get("applications", [])
        }
        for item in w.data.get("finance", {}).get("disbursements", []):
            reference = item.get("loan", "")
            linked_application = all_legacy_apps.get(reference)
            if reference in by_reference:
                application = by_reference[reference]
            elif linked_application:
                continue
            elif not broad and profile_branches.get(item.get("owner")) != branch:
                continue
            else:
                application = {}
            results.setdefault(
                reference or item.get("id", ""),
                {
                    "application_reference": reference,
                    "loan_account": "",
                    "approved_amount": str(
                        application.get("recommended")
                        or application.get("amount")
                        or item.get("amount", 0)
                    ),
                    "disbursement_amount": str(item.get("amount", 0)),
                    "disbursement_date": item.get("settledOn", ""),
                    "dealer": (application.get("vehicleDetails") or {}).get("dealer", ""),
                    "vehicle": (application.get("vehicleDetails") or {}).get("model", ""),
                    "status": "Disbursed",
                    "finance_reference": item.get("reference", ""),
                },
            )
        disbursements = sorted(
            results.values(),
            key=lambda row: row["disbursement_date"],
            reverse=True,
        )
        return Response({"count": len(disbursements), "results": disbursements})


class BranchFinanceActivity(BranchResource):
    def get(self, request):
        w, me, role, branch, broad = branch_identity(request, "reports.read")
        applications, relational = branch_application_data(w, branch, broad)
        application_ids = {application["id"] for application in applications}
        activities = []
        scoped_receipts = {}
        for payment in w.data.get("payments", []):
            if payment.get("app") not in application_ids:
                continue
            scoped_receipts[payment["id"]] = payment
            activities.append({
                "type": "Customer payment",
                "reference": payment["id"],
                "application_reference": payment.get("app", ""),
                "amount": str(payment.get("amount", 0)),
                "date": payment.get("date", ""),
                "status": payment.get("status", ""),
                "description": payment.get("method", ""),
            })

        auto_payments = AutoPayment.objects.filter(
            workspace=w, account__application__in=relational
        ).select_related("account", "account__application")
        for payment in auto_payments:
            activities.append({
                "type": "Customer payment",
                "reference": payment.bank_reference or payment.idempotency_key,
                "application_reference": payment.account.application.application_number,
                "amount": str(payment.amount),
                "date": payment.received_at.isoformat() if payment.received_at else payment.created_at.isoformat(),
                "status": payment.status.title(),
                "description": payment.method.replace("_", " ").title(),
            })

        book = w.data.get("finance", {})
        for entry in book.get("entries", []):
            receipt = scoped_receipts.get(
                entry.get("receipt") or entry.get("originalReceipt")
            )
            if not receipt:
                continue
            activities.append({
                "type": "Bank reconciliation",
                "reference": entry.get("reference", ""),
                "application_reference": receipt.get("app", ""),
                "amount": str(entry.get("amount", 0)),
                "date": entry.get("settledOn") or entry.get("createdAt", ""),
                "status": entry.get("status", ""),
                "description": entry.get("reason", ""),
            })
        for event in book.get("events", []):
            if event.get("loan") not in application_ids:
                continue
            activities.append({
                "type": event.get("type", "Finance event"),
                "reference": event.get("id", ""),
                "application_reference": event.get("loan", ""),
                "amount": "",
                "date": event.get("date", ""),
                "status": "Recorded",
                "description": event.get("note", ""),
            })
        activities.sort(key=lambda activity: activity["date"], reverse=True)
        return Response({"count": len(activities), "results": activities})


class BranchCollections(BranchResource):
    def get(self, request):
        w, me, role, branch, broad = branch_identity(request, "reports.read")
        rows = [
            row for row in legacy_collection_rows(w)
            if broad or row["branch"] == branch
        ]
        branch_applications, applications = branch_application_data(
            w, branch, broad
        )
        application_ids = {application["id"] for application in branch_applications}
        accounts = AutoLoanAccount.objects.filter(
            workspace=w, application__in=applications
        ).select_related("application").prefetch_related(
            "schedule", "payments", "collection_assignments"
        )
        rows.extend(account_row(account) for account in accounts)
        legacy_payments = [
            payment
            for payment in w.data.get("payments", [])
            if payment.get("app") in application_ids
            and payment.get("status") == "Successful"
        ]
        auto_payments = AutoPayment.objects.filter(
            workspace=w,
            account__application__in=applications,
            status="settled",
        )
        collected = sum(
            (dec(payment.get("amount")) for payment in legacy_payments),
            Decimal("0"),
        ) + sum((dec(payment.amount) for payment in auto_payments), Decimal("0"))
        outstanding = sum((dec(row["outstanding_principal"]) for row in rows), Decimal("0"))
        overdue = sum((dec(row["overdue_amount"]) for row in rows), Decimal("0"))
        return Response({
            "active_accounts": len(rows),
            "emi_due": str(sum((dec(row["emi_amount"]) for row in rows), Decimal("0"))),
            "emi_collected": str(collected),
            "pending_emi": str(sum((dec(row["emi_amount"]) for row in rows if row["dpd"] <= 0), Decimal("0"))),
            "overdue_emi": str(overdue),
            "outstanding_amount": str(outstanding),
            "overdue_customers": sum(row["dpd"] > 0 for row in rows),
            "dpd_analysis": {
                bucket: sum(row["dpd_bucket"] == bucket for row in rows)
                for bucket in ("0 DPD","1-30 DPD","31-60 DPD","61-90 DPD","Above 90 DPD")
            },
        })


class BranchTargets(APIView):
    @transaction.atomic
    def get(self, request):
        w, me, role, branch, broad = branch_identity(request, "reports.read")
        qs = BranchTarget.objects.filter(workspace=w)
        if not broad:
            qs = qs.filter(branch=branch)
        return Response({
            "count": qs.count(),
            "results": [
                {
                    "id": item.id,
                    "branch": item.branch,
                    "period": item.period,
                    "period_start": item.period_start.isoformat(),
                    "daily_application_target": item.daily_application_target,
                    "monthly_application_target": item.monthly_application_target,
                    "monthly_disbursement_target": str(item.monthly_disbursement_target),
                    "monthly_sales_target": str(item.monthly_sales_target),
                    "monthly_collection_target": str(item.monthly_collection_target),
                    "monthly_recovery_target": str(item.monthly_recovery_target),
                }
                for item in qs
            ],
        })

    @transaction.atomic
    def post(self, request):
        w, me, role, branch, broad = branch_identity(request, "reports.read")
        domain.require(role == "Branch Manager", "Only assigned Branch Managers can set branch targets.", 403)
        try:
            period_start = date.fromisoformat(str(request.data.get("period_start", date.today().isoformat())))
        except ValueError:
            raise domain.DomainError("Enter a valid target period.")
        item = BranchTarget.objects.create(
            workspace=w,
            branch=branch,
            period=str(request.data.get("period", "monthly")),
            period_start=period_start,
            daily_application_target=int(request.data.get("daily_application_target", 0)),
            monthly_application_target=int(request.data.get("monthly_application_target", 0)),
            monthly_disbursement_target=dec(request.data.get("monthly_disbursement_target")),
            monthly_sales_target=dec(request.data.get("monthly_sales_target")),
            monthly_collection_target=dec(request.data.get("monthly_collection_target")),
            monthly_recovery_target=dec(request.data.get("monthly_recovery_target")),
            set_by=me["id"],
        )
        return Response({"id": item.id}, status=201)


class BranchAttendanceAPI(APIView):
    @transaction.atomic
    def get(self, request):
        w, me, role, branch, broad = branch_identity(request, "customers.read")
        qs = BranchAttendance.objects.filter(workspace=w)
        if not broad:
            qs = qs.filter(branch=branch)
        return Response({
            "count": qs.count(),
            "results": [
                {
                    "id": item.id,
                    "employee": item.employee,
                    "branch": item.branch,
                    "attendance_date": item.attendance_date.isoformat(),
                    "status": item.status,
                    "check_in": item.check_in.isoformat() if item.check_in else None,
                    "check_out": item.check_out.isoformat() if item.check_out else None,
                    "remarks": item.remarks,
                }
                for item in qs
            ],
        })

    @transaction.atomic
    def post(self, request):
        w, me, role, branch, broad = branch_identity(request, "customers.read")
        domain.require(role == "Branch Manager", "Only an assigned Branch Manager can record branch attendance.", 403)
        try:
            attendance_date = date.fromisoformat(str(request.data.get("attendance_date", date.today().isoformat())))
        except ValueError:
            raise domain.DomainError("Enter a valid attendance date.")
        employee = str(request.data.get("employee", "")).strip()
        domain.require(
            any(p["id"] == employee and p.get("branch") == branch for p in w.data.get("profiles", [])),
            "Employee is not assigned to this branch.",
            404,
        )
        item, _ = BranchAttendance.objects.update_or_create(
            workspace=w,
            branch=branch,
            employee=employee,
            attendance_date=attendance_date,
            defaults={
                "status": str(request.data.get("status", "present")),
                "remarks": domain.string(request.data.get("remarks"), 1000),
                "recorded_by": me["id"],
            },
        )
        return Response({"id": item.id}, status=201)


class BranchOperations(APIView):
    @transaction.atomic
    def get(self, request):
        w, me, role, branch, broad = branch_identity(request, "dashboard.read")
        qs = BranchOperation.objects.filter(workspace=w)
        if not broad:
            qs = qs.filter(branch=branch)
        return Response({
            "count": qs.count(),
            "results": [
                {
                    "id": item.id,
                    "branch": item.branch,
                    "operation_date": item.operation_date.isoformat(),
                    "operational_status": item.operational_status,
                    "checklist": item.checklist,
                    "pending_tasks": item.pending_tasks,
                    "issues": item.issues,
                    "maintenance_request": item.maintenance_request,
                }
                for item in qs
            ],
        })

    @transaction.atomic
    def post(self, request):
        w, me, role, branch, broad = branch_identity(request, "dashboard.read")
        domain.require(role == "Branch Manager", "Only an assigned Branch Manager can update branch operations.", 403)
        try:
            operation_date = date.fromisoformat(str(request.data.get("operation_date", date.today().isoformat())))
        except ValueError:
            raise domain.DomainError("Enter a valid operation date.")
        item, _ = BranchOperation.objects.update_or_create(
            workspace=w,
            branch=branch,
            operation_date=operation_date,
            defaults={
                "operational_status": str(request.data.get("operational_status", "open")),
                "checklist": request.data.get("checklist", []),
                "pending_tasks": domain.string(request.data.get("pending_tasks"), 3000),
                "issues": domain.string(request.data.get("issues"), 3000),
                "maintenance_request": domain.string(request.data.get("maintenance_request"), 3000),
                "recorded_by": me["id"],
            },
        )
        return Response({"id": item.id}, status=201)


class BranchEscalations(APIView):
    @transaction.atomic
    def get(self, request):
        w, me, role, branch, broad = branch_identity(request, "reports.read")
        qs = BranchEscalation.objects.filter(workspace=w)
        if not broad:
            qs = qs.filter(branch=branch)
        return Response({
            "count": qs.count(),
            "results": [
                {
                    "id": item.id,
                    "branch": item.branch,
                    "category": item.category,
                    "reference": item.reference,
                    "reason": item.reason,
                    "status": item.status,
                    "assigned_to": item.assigned_to,
                    "resolution": item.resolution,
                    "created_at": item.created_at.isoformat(),
                }
                for item in qs
            ],
        })

    @transaction.atomic
    def post(self, request):
        w, me, role, branch, broad = branch_identity(request, "reports.read")
        domain.require(role == "Branch Manager", "Only an assigned Branch Manager can create branch escalations.", 403)
        category = str(request.data.get("category", "")).strip()
        reason = domain.string(request.data.get("reason"), 3000)
        domain.require(category in ("application","kyc","credit","disbursement","collection","operations","employee"), "Choose a valid escalation category.")
        domain.require(len(reason) >= 5, "Enter an escalation reason.")
        item = BranchEscalation.objects.create(
            workspace=w,
            branch=branch,
            raised_by=me["id"],
            assigned_to=domain.string(request.data.get("assigned_to"), 80),
            category=category,
            reference=domain.string(request.data.get("reference"), 80),
            reason=reason,
        )
        return Response({"id": item.id}, status=201)


class BranchReports(BranchResource):
    def get(self, request):
        w, me, role, branch, broad = branch_identity(request, "reports.read")
        apps, _ = branch_application_data(w, branch, broad)
        start = None
        end = None
        if "period" in request.query_params:
            _, start, end = _dashboard_date_range(request)
        status_filter = request.query_params.get("status", "").strip()
        employee_filter = request.query_params.get("employee", "").strip()
        dealer_filter = request.query_params.get("dealer", "").strip()
        vehicle_filter = request.query_params.get("vehicle_category", "").strip()
        apps = [
            app for app in apps
            if (
                start is None
                or (
                    _dashboard_row_date(app.get("date")) is not None
                    and _dashboard_row_date(app.get("date")) >= start
                )
            )
            and (
                end is None
                or (
                    _dashboard_row_date(app.get("date")) is not None
                    and _dashboard_row_date(app.get("date")) <= end
                )
            )
            and (
                not status_filter
                or _dashboard_key(app.get("stage")) == _dashboard_key(status_filter)
            )
            and (
                not employee_filter
                or str(app.get("officer", "")) == employee_filter
            )
            and (
                not dealer_filter
                or str((app.get("vehicleDetails") or {}).get("dealer", ""))
                == dealer_filter
            )
            and (
                not vehicle_filter
                or str(app.get("vehicleCategory", "")) == vehicle_filter
            )
        ]
        fmt = request.query_params.get("format_file", "xlsx")
        columns = ["Reference", "Customer", "Product", "Requested", "Stage", "Submitted"]
        rows = [
            [
                app["id"],
                next((p["name"] for p in w.data.get("profiles", []) if p["id"] == app.get("owner")), "Customer"),
                app.get("product", ""),
                app.get("amount", 0),
                app.get("stage", ""),
                app.get("date", ""),
            ]
            for app in apps
        ]
        return report_file(
            "Branch performance report",
            columns,
            rows,
            "Generated " + date.today().isoformat(),
            fmt,
            "Varun-Motors-branch-performance",
        )
