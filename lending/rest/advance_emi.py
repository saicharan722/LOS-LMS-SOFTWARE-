import os
import re
from decimal import Decimal

from django.db import transaction
from django.utils import timezone
from rest_framework.response import Response
from rest_framework.views import APIView

from .. import access, domain
from ..advance_emi import (
    cancel_auto_payment,
    record_audit,
    settle_auto_payment_if_present,
)
from ..models import (
    AutoLoanAccount,
    AutoPayment,
    AutoPaymentAllocation,
    FinancePortalAuditEvent,
    Workspace,
)
from ..payments import configured, provider, signed
from .reports import report_file


def customer_identity(request):
    workspace_id, actor = request.lending_identity
    workspace = Workspace.objects.get(pk=workspace_id)
    profile = next(
        (item for item in workspace.data.get("profiles", []) if item.get("id") == actor),
        None,
    )
    domain.require(
        not workspace.demo
        and profile
        and profile.get("role") == "Customer"
        and profile.get("active", True),
        "Advance EMI payments require an active private customer account.",
        403,
    )
    access.authorize(workspace.data, actor, "payments.pay")
    return workspace, actor, profile


def customer_accounts(workspace, actor):
    return AutoLoanAccount.objects.filter(
        workspace=workspace,
        application__owner=actor,
        status="active",
        application__status="disbursed",
    ).select_related("application", "application__vehicle")


def get_customer_account(workspace, actor, account_number):
    account = customer_accounts(workspace, actor).filter(
        account_number=str(account_number).strip()
    ).first()
    domain.require(account, "Active loan account not found.", 404)
    return account


def selected_schedules(account, installment_numbers):
    domain.require(
        isinstance(installment_numbers, list) and installment_numbers,
        "Select at least one future EMI.",
    )
    domain.require(
        all(
            isinstance(number, int) and not isinstance(number, bool) and number > 0
            for number in installment_numbers
        )
        and len(set(installment_numbers)) == len(installment_numbers),
        "Selected EMI numbers are invalid.",
    )
    selected = list(
        account.schedule.filter(
            installment_number__in=installment_numbers,
            due_date__gt=timezone.localdate(),
            status__in=("due", "partial"),
        ).order_by("installment_number")
    )
    domain.require(
        len(selected) == len(installment_numbers)
        and all(item.paid_amount < item.emi_amount for item in selected),
        "One or more selected EMIs are no longer eligible.",
        409,
    )
    return selected


def amount_for(schedules):
    return sum(
        (item.emi_amount - item.paid_amount for item in schedules),
        Decimal("0.00"),
    )


def schedule_row(item, reserved_ids):
    eligible = (
        item.due_date > timezone.localdate()
        and item.status in ("due", "partial")
        and item.paid_amount < item.emi_amount
        and item.pk not in reserved_ids
    )
    return {
        "id": item.pk,
        "installment_number": item.installment_number,
        "due_date": item.due_date.isoformat(),
        "emi_amount": str(item.emi_amount),
        "paid_amount": str(item.paid_amount),
        "outstanding_amount": str(item.emi_amount - item.paid_amount),
        "status": item.status,
        "actual_payment_date": item.actual_payment_date.isoformat()
        if item.actual_payment_date
        else None,
        "payment_type": item.payment_type,
        "eligible": eligible,
        "reserved": item.pk in reserved_ids,
    }


class AdvanceEMIBase(APIView):
    def identity(self, request):
        return customer_identity(request)


class AdvanceEMIEligibleLoans(AdvanceEMIBase):
    def get(self, request):
        workspace, actor, profile = self.identity(request)
        results = []
        for account in customer_accounts(workspace, actor).order_by("account_number"):
            schedules = list(account.schedule.all())
            pending = {
                item.installment_id
                for item in AutoPaymentAllocation.objects.filter(
                    installment__account=account,
                    allocation_status="reserved",
                    payment__status="pending",
                )
            }
            future = [
                item
                for item in schedules
                if item.due_date > timezone.localdate()
                and item.status in ("due", "partial")
                and item.paid_amount < item.emi_amount
                and item.pk not in pending
            ]
            paid = [item for item in schedules if item.status in ("paid", "paid_advance")]
            vehicle = account.application.vehicle
            results.append(
                {
                    "account_number": account.account_number,
                    "application_reference": account.application.application_number,
                    "customer_name": profile.get("name", "Customer"),
                    "vehicle_registration_number": vehicle.registration_number,
                    "vehicle_model": " ".join(
                        part
                        for part in (vehicle.manufacturer, vehicle.model, vehicle.variant)
                        if part
                    ),
                    "sanctioned_amount": str(account.principal),
                    "outstanding_principal": str(account.outstanding_principal),
                    "emi_amount": str(future[0].emi_amount if future else Decimal("0")),
                    "total_emis": account.schedule.count(),
                    "emis_paid": len(paid),
                    "emis_pending": len(schedules) - len(paid),
                    "next_emi_due_date": future[0].due_date.isoformat()
                    if future
                    else None,
                    "advance_emi_eligible": bool(future),
                }
            )
        return Response({"count": len(results), "results": results})


class AdvanceEMISchedule(AdvanceEMIBase):
    def get(self, request, account_number):
        workspace, actor, _profile = self.identity(request)
        account = get_customer_account(workspace, actor, account_number)
        reserved_ids = set(
            AutoPaymentAllocation.objects.filter(
                installment__account=account,
                allocation_status="reserved",
                payment__status="pending",
            ).values_list("installment_id", flat=True)
        )
        return Response(
            {
                "account_number": account.account_number,
                "results": [
                    schedule_row(item, reserved_ids)
                    for item in account.schedule.all().order_by("installment_number")
                ],
            }
        )


class AdvanceEMICalculate(AdvanceEMIBase):
    def post(self, request):
        workspace, actor, _profile = self.identity(request)
        account = get_customer_account(
            workspace, actor, request.data.get("account_number", "")
        )
        schedules = selected_schedules(account, request.data.get("installment_numbers"))
        reserved_ids = set(
            AutoPaymentAllocation.objects.filter(
                installment__in=schedules,
                allocation_status="reserved",
                payment__status="pending",
            ).values_list("installment_id", flat=True)
        )
        domain.require(
            not reserved_ids,
            "A payment request is already pending for one or more selected EMIs.",
            409,
        )
        total = amount_for(schedules)
        return Response(
            {
                "account_number": account.account_number,
                "selected_emi_count": len(schedules),
                "selected_emis": [
                    {
                        "installment_number": item.installment_number,
                        "due_date": item.due_date.isoformat(),
                        "amount": str(item.emi_amount - item.paid_amount),
                    }
                    for item in schedules
                ],
                "emi_total": str(total),
                "charges": "0.00",
                "total_payable": str(total),
                "currency": "INR",
            }
        )


class AdvanceEMIInitiate(AdvanceEMIBase):
    @transaction.atomic
    def post(self, request):
        workspace, actor, _profile = self.identity(request)
        domain.require(configured(), "Online checkout is not configured.", 503)
        workspace = Workspace.objects.select_for_update().get(pk=workspace.pk)
        key = str(request.data.get("idempotency_key", "")).strip()
        domain.require(
            re.fullmatch(r"[A-Za-z0-9._:-]{8,100}", key or ""),
            "A valid idempotency key is required.",
        )
        account = AutoLoanAccount.objects.select_for_update().filter(
            workspace=workspace,
            application__owner=actor,
            status="active",
            application__status="disbursed",
            account_number=str(request.data.get("account_number", "")).strip(),
        ).first()
        domain.require(account, "Active loan account not found.", 404)
        schedules = selected_schedules(
            account, request.data.get("installment_numbers")
        )
        amount = amount_for(schedules)
        domain.require(amount > 0, "Selected EMI amount must be positive.")
        existing = AutoPayment.objects.select_for_update().filter(
            workspace=workspace, idempotency_key=key
        ).first()
        if existing:
            existing_ids = list(
                existing.allocations.order_by("installment__installment_number")
                .values_list("installment__installment_number", flat=True)
            )
            selected_ids = [item.installment_number for item in schedules]
            domain.require(
                existing.account_id == account.pk
                and existing.payment_type == "advance"
                and existing_ids == selected_ids
                and existing.amount == amount
                and existing.provider_order_id,
                "Idempotency key was already used for a different payment.",
                409,
            )
            domain.require(
                existing.status == "pending",
                "This payment request has already been processed.",
                409,
            )
            return Response(
                {
                    "payment_id": existing.pk,
                    "order_id": existing.provider_order_id,
                    "amount": int(existing.amount * 100),
                    "currency": "INR",
                    "key": os.environ["RAZORPAY_KEY_ID"],
                    "duplicate": True,
                }
            )

        pending = AutoPaymentAllocation.objects.filter(
            installment__in=schedules,
            allocation_status="reserved",
            payment__status="pending",
        ).exists()
        domain.require(
            not pending,
            "A payment request is already pending for one or more selected EMIs.",
            409,
        )
        amount_paise = int(amount * 100)
        remote = provider(
            "orders",
            {
                "amount": amount_paise,
                "currency": "INR",
                "receipt": domain.ref("ADV"),
                "notes": {
                    "loan_account": account.account_number,
                    "payment_type": "advance_emi",
                },
            },
        )
        domain.require(
            re.fullmatch(r"order_[A-Za-z0-9]+", remote.get("id", ""))
            and remote.get("amount") == amount_paise
            and remote.get("currency") == "INR",
            "Invalid payment provider order.",
            502,
        )
        payment = AutoPayment.objects.create(
            workspace=workspace,
            account=account,
            idempotency_key=key,
            provider_order_id=remote["id"],
            amount=amount,
            method="gateway",
            payment_type="advance",
            status="pending",
        )
        AutoPaymentAllocation.objects.bulk_create(
            [
                AutoPaymentAllocation(
                    payment=payment,
                    installment=item,
                    amount=item.emi_amount - item.paid_amount,
                    allocation_status="reserved",
                )
                for item in schedules
            ]
        )
        record_audit(
            workspace,
            actor,
            "advance_emi_payment_initiated",
            payment.pk,
            {"status": "not_created"},
            {
                "status": payment.status,
                "account": account.account_number,
                "installments": [item.installment_number for item in schedules],
                "amount": str(amount),
            },
        )
        return Response(
            {
                "payment_id": payment.pk,
                "order_id": remote["id"],
                "amount": amount_paise,
                "currency": "INR",
                "key": os.environ["RAZORPAY_KEY_ID"],
                "duplicate": False,
            },
            status=201,
        )


class AdvanceEMIConfirm(AdvanceEMIBase):
    @transaction.atomic
    def post(self, request):
        workspace, actor, _profile = self.identity(request)
        order_id = str(request.data.get("razorpay_order_id", "")).strip()
        payment_id = str(request.data.get("razorpay_payment_id", "")).strip()
        payment = AutoPayment.objects.select_for_update().filter(
            provider_order_id=order_id,
            payment_type="advance",
            workspace=workspace,
            account__application__owner=actor,
        ).first()
        domain.require(payment, "Advance EMI order not found.", 404)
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
            paid.get("id") == payment_id and paid.get("order_id") == order_id,
            "Provider payment did not match the advance EMI order.",
        )
        result = settle_auto_payment_if_present(paid)
        domain.require(result is not None, "Advance EMI order not found.", 404)
        return Response(result)


class AdvanceEMICancel(AdvanceEMIBase):
    @transaction.atomic
    def post(self, request):
        workspace, actor, _profile = self.identity(request)
        payment = AutoPayment.objects.select_for_update().filter(
            pk=request.data.get("payment_id"),
            workspace=workspace,
            payment_type="advance",
            account__application__owner=actor,
        ).first()
        domain.require(payment, "Advance EMI payment request not found.", 404)
        provider_order = provider("orders/" + str(payment.provider_order_id))
        return Response(cancel_auto_payment(payment, provider_order))


class AdvanceEMIHistory(AdvanceEMIBase):
    def get(self, request):
        workspace, actor, _profile = self.identity(request)
        payments = (
            AutoPayment.objects.filter(
                workspace=workspace,
                payment_type="advance",
                account__application__owner=actor,
            )
            .select_related("account")
            .prefetch_related("allocations__installment", "refunds")
            .order_by("-created_at")
        )
        return Response(
            {
                "results": [
                    {
                        "payment_id": item.pk,
                        "receipt_number": item.receipt_number or "",
                        "account_number": item.account.account_number,
                        "amount": str(item.amount),
                        "refunded_amount": str(item.refunded_amount),
                        "status": item.status,
                        "payment_method": item.gateway_method or item.method,
                        "gateway_reference": item.provider_payment_id or "",
                        "payment_date": item.received_at.isoformat()
                        if item.received_at
                        else None,
                        "installments": [
                            {
                                "installment_number": allocation.installment.installment_number,
                                "due_date": allocation.installment.due_date.isoformat(),
                                "amount": str(allocation.amount),
                                "allocation_status": allocation.allocation_status,
                            }
                            for allocation in item.allocations.all()
                        ],
                        "refunds": [
                            {
                                "reference": refund.provider_refund_id,
                                "amount": str(refund.amount),
                                "status": refund.status,
                            }
                            for refund in item.refunds.all()
                        ],
                    }
                    for item in payments
                ]
            }
        )


class AdvanceEMIReceipt(AdvanceEMIBase):
    def get(self, request, payment_id):
        workspace_id, actor = request.lending_identity
        workspace = Workspace.objects.get(pk=workspace_id)
        person = next(
            (item for item in workspace.data.get("profiles", []) if item.get("id") == actor),
            None,
        )
        payments = AutoPayment.objects.filter(
            pk=payment_id,
            workspace=workspace,
            payment_type="advance",
            status__in=("settled", "partially_refunded", "refunded", "reversed"),
        )
        if person and person.get("role") == "Customer":
            customer_identity(request)
            payments = payments.filter(account__application__owner=actor)
        else:
            from .finance_audit import finance_identity

            workspace, _profile, branch = finance_identity(
                request, "finance.records.read"
            )
            payments = payments.filter(workspace=workspace)
            if branch:
                payments = payments.filter(account__application__branch=branch)
        payment = payments.select_related(
            "account", "account__application", "account__application__vehicle"
        ).prefetch_related("allocations__installment").first()
        domain.require(payment, "Payment receipt not found.", 404)
        vehicle = payment.account.application.vehicle
        customer_name = next(
            (
                item.get("name", "Customer")
                for item in workspace.data.get("profiles", [])
                if item.get("id") == payment.account.application.owner
            ),
            "Customer",
        )
        columns = ["Receipt detail", "Value"]
        rows = [
            [
                f"EMI {allocation.installment.installment_number} · original due date",
                f"{allocation.installment.due_date.isoformat()} · INR {allocation.amount}",
            ]
            for allocation in payment.allocations.all()
        ]
        rows.extend(
            [
                ["Receipt number", payment.receipt_number or ""],
                ["Transaction ID", payment.provider_payment_id or ""],
                ["Customer", customer_name],
                ["Loan account", payment.account.account_number],
                [
                    "Vehicle",
                    " ".join(
                        part
                        for part in (
                            vehicle.manufacturer,
                            vehicle.model,
                            vehicle.registration_number,
                        )
                        if part
                    ),
                ],
                ["Advance payment date", payment.received_at.date().isoformat()],
                ["Total amount paid", str(payment.amount)],
                ["Refunded amount", str(payment.refunded_amount)],
                ["Payment method", payment.gateway_method or payment.method],
                ["Payment status", payment.status],
            ]
        )
        return report_file(
            "Advance EMI Payment Receipt",
            columns,
            rows,
            f"Generated {timezone.localdate().isoformat()}",
            "pdf",
            payment.receipt_number or f"advance-emi-{payment.pk}",
        )


class FinanceAdvanceEMITransactions(APIView):
    def get(self, request):
        from .finance_audit import (
            apply_date_range,
            finance_identity,
            validate_range,
        )

        workspace, _profile, branch = finance_identity(
            request, "finance.records.read"
        )
        start, end = validate_range(request.query_params)
        payments = AutoPayment.objects.filter(
            workspace=workspace, payment_type="advance"
        ).select_related("account", "account__application")
        if branch:
            payments = payments.filter(account__application__branch=branch)
        payments = apply_date_range(payments, "created_at__date", start, end)
        names = {
            profile["id"]: profile.get("name", "Customer")
            for profile in workspace.data.get("profiles", [])
            if profile.get("id")
        }
        results = []
        for payment in payments.prefetch_related(
            "allocations__installment", "refunds"
        ).order_by("-created_at")[:500]:
            results.append(
                {
                    "payment_id": payment.pk,
                    "receipt_number": payment.receipt_number or "",
                    "customer": names.get(
                        payment.account.application.owner, "Customer"
                    ),
                    "account_number": "••••" + payment.account.account_number[-4:],
                    "application_reference": payment.account.application.application_number,
                    "branch": payment.account.application.branch,
                    "installment_numbers": [
                        allocation.installment.installment_number
                        for allocation in payment.allocations.all()
                    ],
                    "amount": str(payment.amount),
                    "refunded_amount": str(payment.refunded_amount),
                    "payment_date": payment.received_at.isoformat()
                    if payment.received_at
                    else None,
                    "method": payment.gateway_method or payment.method,
                    "gateway_reference": payment.provider_payment_id or "",
                    "status": payment.status,
                    "refunds": [
                        {
                            "reference": refund.provider_refund_id,
                            "amount": str(refund.amount),
                            "status": refund.status,
                        }
                        for refund in payment.refunds.all()
                    ],
                }
            )
        return Response({"branch": branch or "All branches", "results": results})


class FinanceAdvanceEMIReconciliation(APIView):
    def get(self, request):
        from .finance_audit import (
            apply_date_range,
            finance_identity,
            validate_range,
        )

        workspace, _profile, branch = finance_identity(
            request, "finance.reconcile"
        )
        start, end = validate_range(request.query_params)
        payments = AutoPayment.objects.filter(
            workspace=workspace, payment_type="advance"
        )
        if branch:
            payments = payments.filter(account__application__branch=branch)
        payments = apply_date_range(payments, "created_at__date", start, end)
        amounts = {}
        counts = {}
        daily = {}
        monthly = {}
        by_branch = {}
        for item in payments:
            counts[item.status] = counts.get(item.status, 0) + 1
            amounts[item.status] = amounts.get(item.status, Decimal("0.00")) + item.amount
            day = (item.received_at or item.created_at).date().isoformat()
            month = day[:7]
            for bucket, key in ((daily, day), (monthly, month)):
                bucket.setdefault(key, {"count": 0, "amount": Decimal("0.00")})
                bucket[key]["count"] += 1
                bucket[key]["amount"] += item.amount
            branch_name = item.account.application.branch or "Unassigned"
            by_branch.setdefault(
                branch_name, {"count": 0, "amount": Decimal("0.00")}
            )
            by_branch[branch_name]["count"] += 1
            by_branch[branch_name]["amount"] += item.amount
        return Response(
            {
                "branch": branch or "All branches",
                "counts": counts,
                "amounts": {
                    status: str(amount) for status, amount in amounts.items()
                },
                "unsettled": payments.filter(
                    status__in=("pending", "refund_initiated")
                ).count(),
                "refunded_amount": str(
                    sum(
                        payments.values_list("refunded_amount", flat=True),
                        Decimal("0.00"),
                    )
                ),
                "daily": {
                    key: {"count": value["count"], "amount": str(value["amount"])}
                    for key, value in sorted(daily.items(), reverse=True)
                },
                "monthly": {
                    key: {"count": value["count"], "amount": str(value["amount"])}
                    for key, value in sorted(monthly.items(), reverse=True)
                },
                "branch_totals": {
                    key: {"count": value["count"], "amount": str(value["amount"])}
                    for key, value in sorted(by_branch.items())
                },
            }
        )


class AuditAdvanceEMILogs(APIView):
    def get(self, request):
        from .finance_audit import finance_identity

        workspace, _profile, branch = finance_identity(request, "audit.read")
        events = FinancePortalAuditEvent.objects.filter(
            workspace=workspace, event__startswith="advance_emi_"
        )
        if branch:
            payment_ids = AutoPayment.objects.filter(
                workspace=workspace,
                account__application__branch=branch,
            ).values_list("pk", flat=True)
            events = events.filter(target__in=[str(item) for item in payment_ids])
        return Response(
            {
                "branch": branch or "All branches",
                "results": [
                    {
                        "event": item.event,
                        "payment_id": item.target,
                        "actor": item.actor,
                        "timestamp": item.created_at.isoformat(),
                        "details": item.details,
                    }
                    for item in events.order_by("-created_at")[:500]
                ],
            }
        )