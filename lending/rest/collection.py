"""Collection Manager APIs using existing loan accounts and repayment schedules."""

from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework.response import Response
from rest_framework.views import APIView

from .. import access, domain
from ..models import (
    AutoLoanAccount,
    AutoEMISchedule,
    AutoPayment,
    CollectionAssignment,
    CollectionEscalation,
    CollectionFollowUp,
    CollectionTarget,
    FieldVisit,
    Workspace,
)
from .reports import report_file


def authorized(request, permission="collection.manage"):
    wid, actor = request.lending_identity
    w = Workspace.objects.get(pk=wid)
    access.authorize(w.data, actor, permission)
    person = next(
        (p for p in w.data.get("profiles", []) if p["id"] == actor),
        None,
    )
    if not person or person["role"] != "Collection Manager":
        raise domain.DomainError("Collection portal access is required.", 403)
    return w, actor, person


def dec(value, default="0"):
    try:
        result = Decimal(str(value if value not in (None, "") else default))
        return result if result.is_finite() else Decimal(default)
    except (InvalidOperation, ValueError, TypeError):
        return Decimal(default)


def dpd(due_date):
    if due_date >= date.today():
        return 0
    return (date.today() - due_date).days


def bucket(dpd_value):
    if dpd_value <= 0:
        return "0 DPD"
    if dpd_value <= 30:
        return "1-30 DPD"
    if dpd_value <= 60:
        return "31-60 DPD"
    if dpd_value <= 90:
        return "61-90 DPD"
    return "Above 90 DPD"


def account_row(account):
    schedules = list(account.schedule.all())
    unpaid = [s for s in schedules if s.status not in ("paid", "paid_advance")]
    due = [s for s in unpaid if s.due_date <= date.today()]
    overdue_amount = sum((s.emi_amount - s.paid_amount for s in due), Decimal("0"))
    overdue_interest = sum(
        (s.interest_component * (s.paid_amount / s.emi_amount if s.emi_amount else Decimal("0")) for s in []),
        Decimal("0"),
    )
    next_due = min((s.due_date for s in unpaid), default=None)
    overdue = due[-1].due_date if due else None
    dpd_value = dpd(overdue) if overdue else 0
    active_assignment = account.collection_assignments.filter(status="active").first()
    customer_id = account.application.owner
    application = account.application
    return {
        "id": account.id,
        "account_number": account.account_number,
        "application_reference": application.application_number,
        "customer_id": customer_id,
        "loan_amount": str(application.requested_amount),
        "disbursed_amount": str(account.principal),
        "outstanding_principal": str(account.outstanding_principal),
        "interest_rate": str(account.interest_rate),
        "emi_amount": str(unpaid[0].emi_amount if unpaid else Decimal("0")),
        "emi_due_date": next_due.isoformat() if next_due else None,
        "last_payment_date": account.payments.filter(status="settled").order_by("-received_at").values_list("received_at", flat=True).first().isoformat() if account.payments.filter(status="settled").exclude(received_at=None).exists() else None,
        "overdue_amount": str(overdue_amount),
        "overdue_interest": str(overdue_interest),
        "dpd": dpd_value,
        "dpd_bucket": bucket(dpd_value),
        "collection_status": "Overdue" if dpd_value > 0 else "Current",
        "collection_officer": active_assignment.collection_officer if active_assignment else "",
        "branch": application.branch,
        "principal_outstanding": str(account.outstanding_principal),
    }


def legacy_collection_rows(w):
    rows = []
    for app in w.data.get("applications", []):
        if app.get("stage") not in ("Disbursed", "Repaid", "Accepted"):
            continue
        due_raw = str(app.get("due", "") or "")
        try:
            due_date = date.fromisoformat(due_raw[:10])
        except (ValueError, TypeError):
            due_date = date.today()
        dpd_value = dpd(due_date)
        outstanding = dec(app.get("outstanding", 0))
        emi_amount = dec(app.get("emi", 0))
        customer = next(
            (p for p in w.data.get("profiles", []) if p["id"] == app.get("owner")),
            None,
        )
        rows.append({
            "id": app["id"],
            "account_number": app["id"],
            "application_reference": app["id"],
            "customer_id": app.get("owner", ""),
            "customer_name": customer["name"] if customer else "Customer",
            "loan_amount": str(app.get("amount", 0)),
            "disbursed_amount": str(app.get("amount", 0)),
            "outstanding_principal": str(outstanding),
            "interest_rate": str(app.get("rate", 0)),
            "emi_amount": str(emi_amount),
            "emi_due_date": due_raw[:10] if due_raw else None,
            "last_payment_date": None,
            "overdue_amount": str(emi_amount if dpd_value > 0 else Decimal("0")),
            "overdue_interest": "0",
            "dpd": dpd_value,
            "dpd_bucket": bucket(dpd_value),
            "collection_status": "Overdue" if dpd_value > 0 else "Current",
            "collection_officer": app.get("collectionOfficer", ""),
            "branch": app.get("branch") or (customer.get("branch", "") if customer else ""),
            "principal_outstanding": str(outstanding),
        })
    return rows


class CollectionResource(APIView):
    def account_queryset(self, w):
        return AutoLoanAccount.objects.filter(workspace=w).select_related(
            "application"
        ).prefetch_related(
            "schedule",
            "payments",
            "collection_assignments",
        )


class CollectionDashboard(CollectionResource):
    def get(self, request):
        w, actor, person = authorized(request)
        qs = self.account_queryset(w)
        if person["role"] == "Collection Officer":
            assigned = CollectionAssignment.objects.filter(
                workspace=w,
                collection_officer=actor,
                status="active",
            ).values_list("account_id", flat=True)
            qs = qs.filter(id__in=assigned)
        rows = [account_row(account) for account in qs]
        rows.extend(legacy_collection_rows(w))
        today = date.today()
        today_target = CollectionTarget.objects.filter(
            workspace=w,
            period_start=today,
            collection_officer="" if person["role"] == "Collection Manager" else actor,
        ).first()
        month_start = today.replace(day=1)
        monthly_target = CollectionTarget.objects.filter(
            workspace=w,
            period="monthly",
            period_start=month_start,
            collection_officer="" if person["role"] == "Collection Manager" else actor,
        ).first()
        outstanding = sum((dec(row["outstanding_principal"]) for row in rows), Decimal("0"))
        overdue = sum((dec(row["overdue_amount"]) for row in rows), Decimal("0"))
        overdue_accounts = sum(row["dpd"] > 0 for row in rows)
        settled_today = sum(
            (
                dec(payment.amount)
                for account in qs
                for payment in account.payments.filter(
                    status="settled",
                    received_at__date=today,
                )
            ),
            Decimal("0"),
        )
        settled_month = sum(
            (
                dec(payment.amount)
                for account in qs
                for payment in account.payments.filter(
                    status="settled",
                    received_at__date__gte=month_start,
                )
            ),
            Decimal("0"),
        )
        settled = settled_month
        dpd_buckets = {
            bucket_name: sum(row["dpd_bucket"] == bucket_name for row in rows)
            for bucket_name in ("0 DPD", "1-30 DPD", "31-60 DPD", "61-90 DPD", "Above 90 DPD")
        }
        return Response({
            "metrics": {
                "active_accounts": len(rows),
                "customers_assigned": len({row["customer_id"] for row in rows}),
                "outstanding_amount": str(outstanding),
                "overdue_amount": str(overdue),
                "overdue_accounts": overdue_accounts,
                "today_collection_target": str(today_target.daily_target if today_target else Decimal("0")),
                "today_collection_achieved": str(settled_today),
                "monthly_collection_target": str(monthly_target.monthly_target if monthly_target else Decimal("0")),
                "monthly_collection_achieved": str(settled_month),
                "total_amount_collected": str(settled),
                "pending_collections": str(sum((dec(row["emi_amount"]) for row in rows if row["emi_due_date"]), Decimal("0"))),
                "npa_accounts": sum(row["dpd"] > 90 for row in rows),
            },
            "dpd_buckets": dpd_buckets,
            "daily_collection": [],
            "monthly_collection": [],
            "target_vs_achievement": [],
            "overdue_analysis": [],
            "branch_performance": [],
            "recovery_performance": [],
        })


class CollectionCustomers(CollectionResource):
    def get(self, request, account_id=None):
        w, actor, person = authorized(request)
        qs = self.account_queryset(w)
        if person["role"] == "Collection Officer":
            assigned = CollectionAssignment.objects.filter(
                workspace=w, collection_officer=actor, status="active"
            ).values_list("account_id", flat=True)
            qs = qs.filter(id__in=assigned)
        search = request.query_params.get("search", "").strip()
        if search:
            qs = qs.filter(
                Q(account_number__icontains=search)
                | Q(application__application_number__icontains=search)
            )
        rows = [account_row(account) for account in qs]
        rows.extend(legacy_collection_rows(w))
        if account_id:
            account = qs.filter(account_number=account_id).first()
            if not account:
                raise domain.DomainError("Collection account not found.", 404)
            row = account_row(account)
            customer = next(
                (p for p in w.data.get("profiles", []) if p["id"] == account.application.owner),
                None,
            )
            row["customer"] = {
                "name": customer["name"] if customer else "Customer",
                "email": customer.get("email", "") if customer else "",
                "mobile": customer.get("mobile", "") if customer else "",
            }
            row["schedule"] = [
                {
                    "installment": s.installment_number,
                    "due_date": s.due_date.isoformat(),
                    "emi_amount": str(s.emi_amount),
                    "paid_amount": str(s.paid_amount),
                    "status": s.status,
                    "actual_payment_date": s.actual_payment_date.isoformat()
                    if s.actual_payment_date
                    else None,
                    "payment_type": s.payment_type,
                    "allocation_references": list(
                        s.allocations.filter(
                            allocation_status__in=("settled", "reversed")
                        ).values_list("payment__receipt_number", flat=True)
                    ),
                }
                for s in account.schedule.all()
            ]
            row["payments"] = [
                {
                    "id": p.id,
                    "reference": p.bank_reference,
                    "amount": str(p.amount),
                    "status": p.status,
                    "method": p.method,
                    "received_at": p.received_at.isoformat() if p.received_at else None,
                }
                for p in account.payments.all()
            ]
            return Response(row)
        return Response({"count": len(rows), "results": rows})


class CollectionEMI(CollectionResource):
    def get(self, request):
        w, actor, person = authorized(request)
        qs = self.account_queryset(w)
        if person["role"] == "Collection Officer":
            assigned = CollectionAssignment.objects.filter(
                workspace=w, collection_officer=actor, status="active"
            ).values_list("account_id", flat=True)
            qs = qs.filter(id__in=assigned)
        status = request.query_params.get("status", "all")
        rows = []
        for account in qs:
            for schedule in account.schedule.all():
                if status == "overdue" and not (schedule.due_date < date.today() and schedule.status not in ("paid", "paid_advance")):
                    continue
                if status == "upcoming" and not (schedule.due_date >= date.today() and schedule.status not in ("paid", "paid_advance")):
                    continue
                if status == "paid" and schedule.status not in (
                    "paid",
                    "paid_advance",
                ):
                    continue
                if status == "advance" and schedule.status != "paid_advance":
                    continue
                if status == "partial" and schedule.status != "partial":
                    continue
                if status == "unpaid" and schedule.status != "due":
                    continue
                rows.append({
                    "account_number": account.account_number,
                    "application_reference": account.application.application_number,
                    "installment": schedule.installment_number,
                    "due_date": schedule.due_date.isoformat(),
                    "emi_amount": str(schedule.emi_amount),
                    "paid_amount": str(schedule.paid_amount),
                    "balance": str(schedule.closing_balance),
                    "status": schedule.status,
                    "dpd": dpd(schedule.due_date),
                    "actual_payment_date": schedule.actual_payment_date.isoformat()
                    if schedule.actual_payment_date
                    else None,
                    "payment_type": schedule.payment_type,
                    "allocation_references": list(
                        schedule.allocations.filter(
                            allocation_status__in=("settled", "reversed")
                        ).values_list("payment__receipt_number", flat=True)
                    ),
                })
        for legacy in legacy_collection_rows(w):
            if status in ("all", "overdue") and legacy["dpd"] > 0:
                rows.append({
                    "account_number": legacy["account_number"],
                    "application_reference": legacy["application_reference"],
                    "installment": 1,
                    "due_date": legacy["emi_due_date"],
                    "emi_amount": legacy["emi_amount"],
                    "paid_amount": "0",
                    "balance": legacy["principal_outstanding"],
                    "status": "overdue" if legacy["dpd"] > 0 else "due",
                    "dpd": legacy["dpd"],
                })
            elif status in ("all", "upcoming") and legacy["dpd"] <= 0:
                rows.append({
                    "account_number": legacy["account_number"],
                    "application_reference": legacy["application_reference"],
                    "installment": 1,
                    "due_date": legacy["emi_due_date"],
                    "emi_amount": legacy["emi_amount"],
                    "paid_amount": "0",
                    "balance": legacy["principal_outstanding"],
                    "status": "due",
                    "dpd": legacy["dpd"],
                })
        return Response({"count": len(rows), "results": rows})


class AdvancePaidInstallments(CollectionResource):
    def get(self, request):
        w, actor, person = authorized(request)
        qs = self.account_queryset(w).filter(schedule__status="paid_advance").distinct()
        if person["role"] == "Collection Officer":
            assigned = CollectionAssignment.objects.filter(
                workspace=w,
                collection_officer=actor,
                status="active",
            ).values_list("account_id", flat=True)
            qs = qs.filter(pk__in=assigned)
        rows = []
        for account in qs:
            for schedule in account.schedule.filter(status="paid_advance").order_by(
                "installment_number"
            ):
                rows.append(
                    {
                        "customer_id": account.application.owner,
                        "account_number": account.account_number,
                        "installment_number": schedule.installment_number,
                        "original_due_date": schedule.due_date.isoformat(),
                        "advance_payment_date": schedule.actual_payment_date.isoformat()
                        if schedule.actual_payment_date
                        else None,
                        "advance_payment_amount": str(schedule.paid_amount),
                        "payment_status": schedule.status,
                        "allocation_references": list(
                            schedule.allocations.filter(
                                allocation_status="settled"
                            ).values_list("payment__receipt_number", flat=True)
                        ),
                    }
                )
        return Response({"count": len(rows), "results": rows})


class LoanRepaymentStatus(CollectionResource):
    def get(self, request, account_number):
        w, actor, person = authorized(request)
        account = self.account_queryset(w).filter(
            account_number=account_number
        ).first()
        if (
            account
            and person["role"] == "Collection Officer"
            and not CollectionAssignment.objects.filter(
                workspace=w,
                account=account,
                collection_officer=actor,
                status="active",
            ).exists()
        ):
            account = None
        domain.require(account, "Collection account not found.", 404)
        return Response(
            {
                "account_number": account.account_number,
                "results": [
                    {
                        "installment_number": schedule.installment_number,
                        "original_due_date": schedule.due_date.isoformat(),
                        "emi_amount": str(schedule.emi_amount),
                        "paid_amount": str(schedule.paid_amount),
                        "outstanding_amount": str(
                            max(Decimal("0.00"), schedule.emi_amount - schedule.paid_amount)
                        ),
                        "status": schedule.status,
                        "actual_payment_date": schedule.actual_payment_date.isoformat()
                        if schedule.actual_payment_date
                        else None,
                        "payment_type": schedule.payment_type,
                        "allocation_references": list(
                            schedule.allocations.filter(
                                allocation_status__in=("settled", "reversed")
                            ).values_list("payment__receipt_number", flat=True)
                        ),
                    }
                    for schedule in account.schedule.all().order_by(
                        "installment_number"
                    )
                ],
            }
        )


class CollectionOverdue(CollectionResource):
    def get(self, request):
        w, actor, person = authorized(request)
        qs = self.account_queryset(w)
        if person["role"] == "Collection Officer":
            assigned = CollectionAssignment.objects.filter(
                workspace=w, collection_officer=actor, status="active"
            ).values_list("account_id", flat=True)
            qs = qs.filter(id__in=assigned)
        rows = [account_row(account) for account in qs if account_row(account)["dpd"] > 0]
        rows.extend([row for row in legacy_collection_rows(w) if row["dpd"] > 0])
        return Response({"count": len(rows), "results": rows})


class CollectionAssignments(APIView):
    @transaction.atomic
    def get(self, request, assignment_id=None):
        w, actor, person = authorized(request, "collection.assign")
        qs = CollectionAssignment.objects.filter(workspace=w).select_related("account")
        if person["role"] == "Collection Officer":
            qs = qs.filter(collection_officer=actor)
        if assignment_id:
            item = qs.filter(pk=assignment_id).first()
            if not item:
                raise domain.DomainError("Assignment not found.", 404)
            return Response({
                "id": item.id,
                "account_number": item.account.account_number,
                "collection_officer": item.collection_officer,
                "status": item.status,
                "notes": item.notes,
            })
        return Response({
            "count": qs.count(),
            "results": [
                {
                    "id": item.id,
                    "account_number": item.account.account_number,
                    "collection_officer": item.collection_officer,
                    "status": item.status,
                    "assigned_at": item.assigned_at.isoformat(),
                }
                for item in qs
            ],
        })

    @transaction.atomic
    def post(self, request):
        w, actor, person = authorized(request, "collection.assign")
        account = AutoLoanAccount.objects.select_for_update().filter(
            workspace=w, account_number=str(request.data.get("account_number", "")).strip()
        ).first()
        domain.require(account, "Loan account not found.", 404)
        officer = str(request.data.get("collection_officer", "")).strip()
        domain.require(officer, "Select a collection officer.")
        domain.require(
            any(p["id"] == officer or p.get("email") == officer for p in w.data.get("profiles", [])),
            "Collection officer not found.",
            404,
        )
        old = account.collection_assignments.filter(status="active").first()
        if old:
            old.status = "reassigned"
            old.reassigned_at = timezone.now()
            old.save(update_fields=["status", "reassigned_at"])
        item = CollectionAssignment.objects.create(
            workspace=w,
            account=account,
            collection_officer=officer,
            collection_manager=actor,
            notes=domain.string(request.data.get("notes"), 2000),
        )
        domain.log if False else None
        return Response({"id": item.id, "account_number": account.account_number}, status=201)


class CollectionFollowUps(APIView):
    @transaction.atomic
    def get(self, request):
        w, actor, person = authorized(request, "collection.followup")
        qs = CollectionFollowUp.objects.filter(workspace=w).select_related("account")
        if person["role"] == "Collection Officer":
            qs = qs.filter(actor=actor)
        return Response({
            "count": qs.count(),
            "results": [
                {
                    "id": item.id,
                    "account_number": item.account.account_number,
                    "channel": item.channel,
                    "status": item.status,
                    "remarks": item.remarks,
                    "promised_amount": str(item.promised_amount) if item.promised_amount is not None else None,
                    "promised_date": item.promised_date.isoformat() if item.promised_date else None,
                    "next_follow_up_at": item.next_follow_up_at.isoformat() if item.next_follow_up_at else None,
                    "created_at": item.created_at.isoformat(),
                }
                for item in qs
            ],
        })

    @transaction.atomic
    def post(self, request):
        w, actor, person = authorized(request, "collection.followup")
        account = AutoLoanAccount.objects.filter(
            workspace=w, account_number=str(request.data.get("account_number", "")).strip()
        ).first()
        domain.require(account, "Loan account not found.", 404)
        channel = str(request.data.get("channel", ""))
        status = str(request.data.get("status", "pending"))
        remarks = domain.string(request.data.get("remarks"), 3000)
        domain.require(channel in ("call","email","visit","sms","note"), "Choose a valid contact channel.")
        domain.require(status in ("pending","contacted","promised","received","no_response","required","escalated"), "Choose a valid follow-up status.")
        domain.require(len(remarks) >= 3, "Enter collection remarks.")
        promised_amount = dec(request.data.get("promised_amount")) if request.data.get("promised_amount") not in (None, "") else None
        promised_date = None
        if request.data.get("promised_date"):
            try:
                promised_date = date.fromisoformat(str(request.data["promised_date"]))
            except ValueError:
                raise domain.DomainError("Enter a valid promised payment date.")
        next_follow_up = None
        if request.data.get("next_follow_up_at"):
            try:
                next_follow_up = datetime.fromisoformat(str(request.data["next_follow_up_at"]).replace("Z", "+00:00"))
                if timezone.is_naive(next_follow_up):
                    next_follow_up = timezone.make_aware(next_follow_up)
            except ValueError:
                raise domain.DomainError("Enter a valid follow-up date.")
        item = CollectionFollowUp.objects.create(
            workspace=w,
            account=account,
            actor=actor,
            channel=channel,
            status=status,
            remarks=remarks,
            promised_amount=promised_amount,
            promised_date=promised_date,
            next_follow_up_at=next_follow_up,
        )
        return Response({"id": item.id}, status=201)


class CollectionFieldVisits(APIView):
    @transaction.atomic
    def get(self, request):
        w, actor, person = authorized(request, "collection.visit")
        qs = FieldVisit.objects.filter(workspace=w).select_related("account")
        if person["role"] == "Collection Officer":
            qs = qs.filter(collection_officer=actor)
        return Response({
            "count": qs.count(),
            "results": [
                {
                    "id": item.id,
                    "account_number": item.account.account_number,
                    "collection_officer": item.collection_officer,
                    "scheduled_at": item.scheduled_at.isoformat(),
                    "outcome": item.outcome,
                    "remarks": item.remarks,
                    "evidence_reference": item.evidence_reference,
                }
                for item in qs
            ],
        })

    @transaction.atomic
    def post(self, request):
        w, actor, person = authorized(request, "collection.visit")
        account = AutoLoanAccount.objects.filter(
            workspace=w, account_number=str(request.data.get("account_number", "")).strip()
        ).first()
        domain.require(account, "Loan account not found.", 404)
        try:
            scheduled = datetime.fromisoformat(
                str(request.data.get("scheduled_at", "")).replace("Z", "+00:00")
            )
            if timezone.is_naive(scheduled):
                scheduled = timezone.make_aware(scheduled)
        except ValueError:
            raise domain.DomainError("Enter a valid field visit date and time.")
        officer = actor if person["role"] == "Collection Officer" else str(request.data.get("collection_officer", "")).strip()
        domain.require(officer, "Assign a collection officer.")
        item = FieldVisit.objects.create(
            workspace=w,
            account=account,
            collection_officer=officer,
            scheduled_at=scheduled,
            outcome=str(request.data.get("outcome", "pending")),
            remarks=domain.string(request.data.get("remarks"), 3000),
            evidence_reference=domain.string(request.data.get("evidence_reference"), 80),
        )
        return Response({"id": item.id}, status=201)


class CollectionTargets(APIView):
    @transaction.atomic
    def get(self, request):
        w, actor, person = authorized(request, "collection.target")
        qs = CollectionTarget.objects.filter(workspace=w)
        if person["role"] == "Collection Officer":
            qs = qs.filter(collection_officer=actor)
        return Response({
            "count": qs.count(),
            "results": [
                {
                    "id": item.id,
                    "collection_officer": item.collection_officer,
                    "branch": item.branch,
                    "period": item.period,
                    "period_start": item.period_start.isoformat(),
                    "daily_target": str(item.daily_target),
                    "weekly_target": str(item.weekly_target),
                    "monthly_target": str(item.monthly_target),
                }
                for item in qs
            ],
        })

    @transaction.atomic
    def post(self, request):
        w, actor, person = authorized(request, "collection.target")
        period = str(request.data.get("period", "monthly"))
        domain.require(period in ("daily", "weekly", "monthly"), "Choose a valid target period.")
        try:
            period_start = date.fromisoformat(str(request.data.get("period_start", date.today().isoformat())))
        except ValueError:
            raise domain.DomainError("Enter a valid target period start.")
        item = CollectionTarget.objects.create(
            workspace=w,
            collection_officer=str(request.data.get("collection_officer", "")).strip(),
            branch=domain.string(request.data.get("branch"), 80),
            period=period,
            period_start=period_start,
            daily_target=dec(request.data.get("daily_target")),
            weekly_target=dec(request.data.get("weekly_target")),
            monthly_target=dec(request.data.get("monthly_target")),
            created_by=actor,
        )
        return Response({"id": item.id}, status=201)


class CollectionEscalations(APIView):
    @transaction.atomic
    def get(self, request):
        w, actor, person = authorized(request, "collection.escalate")
        qs = CollectionEscalation.objects.filter(workspace=w).select_related("account")
        if person["role"] == "Collection Officer":
            qs = qs.filter(assigned_to=actor)
        return Response({
            "count": qs.count(),
            "results": [
                {
                    "id": item.id,
                    "account_number": item.account.account_number,
                    "raised_by": item.raised_by,
                    "assigned_to": item.assigned_to,
                    "reason": item.reason,
                    "status": item.status,
                    "resolution": item.resolution,
                    "created_at": item.created_at.isoformat(),
                }
                for item in qs
            ],
        })

    @transaction.atomic
    def post(self, request):
        w, actor, person = authorized(request, "collection.escalate")
        account = AutoLoanAccount.objects.filter(
            workspace=w, account_number=str(request.data.get("account_number", "")).strip()
        ).first()
        domain.require(account, "Loan account not found.", 404)
        reason = domain.string(request.data.get("reason"), 3000)
        domain.require(len(reason) >= 5, "Enter an escalation reason.")
        item = CollectionEscalation.objects.create(
            workspace=w,
            account=account,
            raised_by=actor,
            assigned_to=domain.string(request.data.get("assigned_to"), 80),
            reason=reason,
        )
        return Response({"id": item.id}, status=201)


class CollectionReports(CollectionResource):
    def get(self, request, kind):
        w, actor, person = authorized(request, "reports.read")
        qs = self.account_queryset(w)
        if person["role"] == "Collection Officer":
            assigned = CollectionAssignment.objects.filter(
                workspace=w, collection_officer=actor, status="active"
            ).values_list("account_id", flat=True)
            qs = qs.filter(id__in=assigned)
        rows = [account_row(account) for account in qs]
        rows.extend(legacy_collection_rows(w))
        fmt = request.query_params.get("format_file", "xlsx")
        if kind == "daily":
            columns = ["Account", "Customer", "EMI", "Overdue", "DPD", "Status"]
            data = [[r["account_number"], r["customer_id"], r["emi_amount"], r["overdue_amount"], r["dpd"], r["collection_status"]] for r in rows]
        elif kind == "overdue":
            columns = ["Account", "Outstanding principal", "Overdue amount", "DPD", "DPD bucket", "Officer"]
            data = [[r["account_number"], r["outstanding_principal"], r["overdue_amount"], r["dpd"], r["dpd_bucket"], r["collection_officer"]] for r in rows if r["dpd"] > 0]
        elif kind == "dpd":
            columns = ["Bucket", "Accounts"]
            data = [[bucket_name, sum(r["dpd_bucket"] == bucket_name for r in rows)] for bucket_name in ("0 DPD","1-30 DPD","31-60 DPD","61-90 DPD","Above 90 DPD")]
        elif kind in ("monthly", "performance", "target"):
            columns = ["Account", "Outstanding", "Overdue", "DPD", "Status"]
            data = [[r["account_number"], r["outstanding_principal"], r["overdue_amount"], r["dpd"], r["collection_status"]] for r in rows]
        else:
            raise domain.DomainError("Unknown collection report.", 404)
        return report_file(
            "Collection " + kind.capitalize(),
            columns,
            data,
            "Generated " + date.today().isoformat(),
            fmt,
            "Potla-collection-" + kind,
        )
