import re
from decimal import Decimal

from django.db import transaction
from django.utils import timezone
from rest_framework.response import Response
from rest_framework.views import APIView

from .. import access, domain
from ..models import (
    AutoEMISchedule,
    AutoLoanAccount,
    AutoPayment,
    AutoPaymentAllocation,
    AutoPaymentAttempt,
    Workspace,
)
from ..payments import provider, razorpay_setting, signed
from .reports import report_file


def customer_identity(request):
    workspace_id, actor = request.lending_identity
    workspace = Workspace.objects.get(pk=workspace_id)
    profile = next(
        (
            item
            for item in workspace.data.get("profiles", [])
            if item.get("id") == actor
        ),
        None,
    )
    domain.require(
        not workspace.demo
        and profile
        and profile.get("role") == "Customer"
        and profile.get("active", True),
        "EMI payments require an active private customer account.",
        403,
    )
    access.authorize(workspace.data, actor, "payments.pay")
    return workspace, actor, profile


def test_checkout_ready():
    return (
        razorpay_setting("RAZORPAY_MODE").lower() == "test"
        and razorpay_setting("RAZORPAY_KEY_ID").startswith("rzp_test_")
        and bool(razorpay_setting("RAZORPAY_KEY_SECRET"))
    )


def payment_order_response(payment, allocation, profile, duplicate=False):
    return {
        "payment_id": payment.pk,
        "order_id": payment.provider_order_id,
        "amount": int(payment.amount * 100),
        "currency": "INR",
        "key": razorpay_setting("RAZORPAY_KEY_ID"),
        "customer": {
            "name": profile.get("name", ""),
            "email": profile.get("email", ""),
            "contact": profile.get("mobile", ""),
        },
        "loan_account": payment.account.account_number,
        "installment_number": allocation.installment.installment_number,
        "duplicate": duplicate,
    }


class CustomerEMIBase(APIView):
    def identity(self, request):
        return customer_identity(request)


class CustomerEMICreateOrder(CustomerEMIBase):
    @transaction.atomic
    def post(self, request):
        workspace, actor, profile = self.identity(request)
        domain.require(
            test_checkout_ready(),
            "Razorpay TEST MODE credentials are not configured.",
            503,
        )
        account_number = str(request.data.get("account_number", "")).strip()
        installment_number = request.data.get("installment_number")
        idempotency_key = str(request.data.get("idempotency_key", "")).strip()
        domain.require(
            isinstance(installment_number, int)
            and not isinstance(installment_number, bool)
            and installment_number > 0,
            "A valid EMI number is required.",
        )
        domain.require(
            re.fullmatch(r"[A-Za-z0-9._:-]{8,100}", idempotency_key or ""),
            "A valid idempotency key is required.",
        )

        account = (
            AutoLoanAccount.objects.select_for_update()
            .filter(
                workspace=workspace,
                application__owner=actor,
                application__status="disbursed",
                status__in=("active", "overdue"),
                account_number=account_number,
            )
            .first()
        )
        domain.require(account, "Active loan account not found.", 404)
        installment = (
            AutoEMISchedule.objects.select_for_update()
            .filter(
                account=account,
                installment_number=installment_number,
                status__in=("due", "partial", "overdue"),
            )
            .first()
        )
        domain.require(
            installment and installment.paid_amount < installment.emi_amount,
            "This EMI is no longer payable.",
            409,
        )
        amount = installment.emi_amount - installment.paid_amount
        domain.require(amount > 0, "This EMI has no remaining amount due.", 409)

        active_allocation = (
            AutoPaymentAllocation.objects.select_for_update()
            .filter(
                installment=installment,
                allocation_status="reserved",
                payment__payment_type="regular",
                payment__status="pending",
            )
            .select_related("payment", "payment__account", "installment")
            .first()
        )
        if active_allocation:
            payment = active_allocation.payment
            domain.require(
                payment.amount == amount and payment.provider_order_id,
                "A pending payment requires reconciliation before retrying.",
                409,
            )
            return Response(
                payment_order_response(
                    payment, active_allocation, profile, duplicate=True
                )
            )

        existing = AutoPayment.objects.select_for_update().filter(
            workspace=workspace, idempotency_key=idempotency_key
        ).first()
        if existing:
            allocation = existing.allocations.select_related("installment").first()
            domain.require(
                existing.account_id == account.pk
                and existing.payment_type == "regular"
                and allocation
                and allocation.installment_id == installment.pk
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
                payment_order_response(existing, allocation, profile, duplicate=True)
            )

        amount_paise = int(amount * 100)
        remote = provider(
            "orders",
            {
                "amount": amount_paise,
                "currency": "INR",
                "receipt": domain.ref("EMI"),
                "notes": {
                    "loan_account": account.account_number,
                    "installment_number": str(installment.installment_number),
                    "payment_type": "regular_emi",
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
            idempotency_key=idempotency_key,
            provider_order_id=remote["id"],
            amount=amount,
            method="gateway",
            payment_type="regular",
            status="pending",
        )
        allocation = AutoPaymentAllocation.objects.create(
            payment=payment,
            installment=installment,
            amount=amount,
            allocation_status="reserved",
        )
        from ..advance_emi import record_audit

        record_audit(
            workspace,
            actor,
            "regular_emi_payment_initiated",
            payment.pk,
            {"status": "not_created"},
            {
                "status": payment.status,
                "account": account.account_number,
                "installment": installment.installment_number,
                "amount": str(amount),
            },
        )
        return Response(payment_order_response(payment, allocation, profile), status=201)


@transaction.atomic
def settle_regular_emi_payment_if_present(paid):
    order_id = paid.get("order_id")
    payment = (
        AutoPayment.objects.select_for_update()
        .filter(provider_order_id=order_id, payment_type="regular")
        .first()
    )
    if not payment:
        return None
    domain.require(
        paid.get("status") == "captured"
        and paid.get("captured") is True
        and paid.get("currency") == "INR"
        and not paid.get("amount_refunded", 0),
        "Capture not confirmed. Check payment history before retrying.",
        409,
    )
    domain.require(
        paid.get("id")
        and payment.amount * 100 == paid.get("amount"),
        "Payment does not match the scheduled EMI amount.",
        409,
    )
    if payment.status == "settled":
        domain.require(
            payment.provider_payment_id == paid.get("id"),
            "EMI payment was already settled by a different payment.",
            409,
        )
        from ..customer_notifications import queue_emi_payment_email

        queue_emi_payment_email(payment)
        return {
            "payment_id": payment.pk,
            "receipt_number": payment.receipt_number,
            "status": "SUCCESS",
            "message": "Payment already recorded.",
        }
    domain.require(payment.status == "pending", "EMI payment is not pending.", 409)

    account = AutoLoanAccount.objects.select_for_update().get(pk=payment.account_id)
    allocations = list(
        AutoPaymentAllocation.objects.select_for_update()
        .filter(payment=payment)
        .select_related("installment")
    )
    domain.require(
        len(allocations) == 1
        and allocations[0].allocation_status == "reserved"
        and allocations[0].installment.account_id == account.pk,
        "EMI payment allocation requires reconciliation.",
        409,
    )
    allocation = allocations[0]
    installment = AutoEMISchedule.objects.select_for_update().get(
        pk=allocation.installment_id
    )
    domain.require(
        installment.status in ("due", "partial", "overdue")
        and installment.paid_amount + allocation.amount == installment.emi_amount
        and allocation.amount == payment.amount,
        "The repayment schedule changed. This payment requires reconciliation.",
        409,
    )

    existing_attempt = AutoPaymentAttempt.objects.select_for_update().filter(
        provider_payment_id=paid["id"]
    ).first()
    if existing_attempt:
        domain.require(
            existing_attempt.payment_id == payment.pk,
            "Provider payment is already linked to a different EMI order.",
            409,
        )

    before = {
        "payment_status": payment.status,
        "installment_status": installment.status,
        "paid_amount": str(installment.paid_amount),
        "outstanding_principal": str(account.outstanding_principal),
    }
    received_at = timezone.now()
    installment.paid_amount += allocation.amount
    installment.status = "paid"
    installment.actual_payment_date = received_at.date()
    installment.payment_type = "regular"
    installment.save(
        update_fields=[
            "paid_amount",
            "status",
            "actual_payment_date",
            "payment_type",
        ]
    )
    allocation.allocation_status = "settled"
    allocation.allocated_at = received_at
    allocation.save(update_fields=["allocation_status", "allocated_at"])

    principal_paid = (
        installment.principal_component
        * allocation.amount
        / installment.emi_amount
    ).quantize(Decimal("0.01"))
    account.outstanding_principal = max(
        Decimal("0.00"), account.outstanding_principal - principal_paid
    )
    update_fields = ["outstanding_principal"]
    if account.outstanding_principal == 0:
        account.status = "closed"
        update_fields.append("status")
    account.save(update_fields=update_fields)

    payment.status = "settled"
    payment.provider_payment_id = paid["id"]
    payment.bank_reference = paid["id"]
    payment.gateway_method = str(paid.get("method", "online"))[:32]
    payment.received_at = received_at
    payment.receipt_number = f"EMI-{payment.pk:08d}"
    payment.save(
        update_fields=[
            "status",
            "provider_payment_id",
            "bank_reference",
            "gateway_method",
            "received_at",
            "receipt_number",
        ]
    )
    if existing_attempt:
        existing_attempt.status = "captured"
        existing_attempt.method = str(paid.get("method", "online"))[:32]
        existing_attempt.failure_reason = ""
        existing_attempt.save(
            update_fields=["status", "method", "failure_reason", "updated_at"]
        )
    else:
        AutoPaymentAttempt.objects.create(
            payment=payment,
            provider_payment_id=paid["id"],
            amount=payment.amount,
            status="captured",
            method=str(paid.get("method", "online"))[:32],
        )

    from ..advance_emi import record_audit

    record_audit(
        payment.workspace,
        "razorpay",
        "regular_emi_payment_settled",
        payment.pk,
        before,
        {
            "payment_status": payment.status,
            "installment_status": installment.status,
            "paid_amount": str(installment.paid_amount),
            "outstanding_principal": str(account.outstanding_principal),
        },
    )
    from ..customer_notifications import queue_emi_payment_email

    queue_emi_payment_email(payment)
    return {
        "payment_id": payment.pk,
        "receipt_number": payment.receipt_number,
        "status": "SUCCESS",
        "message": "EMI payment confirmed.",
    }


@transaction.atomic
def record_regular_emi_failure(payment_entity):
    payment = (
        AutoPayment.objects.select_for_update()
        .filter(
            provider_order_id=payment_entity.get("order_id"),
            payment_type="regular",
        )
        .first()
    )
    if not payment:
        return None
    if payment.status == "settled":
        return {"message": "Payment has already been captured."}
    domain.require(payment.status == "pending", "Payment is no longer pending.", 409)
    domain.require(
        payment_entity.get("status") == "failed"
        and payment_entity.get("id")
        and payment_entity.get("currency") == "INR"
        and payment.amount * 100 == payment_entity.get("amount"),
        "Payment failure is not verified.",
        409,
    )
    attempt, created = AutoPaymentAttempt.objects.get_or_create(
        provider_payment_id=payment_entity["id"],
        defaults={
            "payment": payment,
            "amount": payment.amount,
            "status": "failed",
            "method": str(payment_entity.get("method", ""))[:32],
            "failure_reason": str(
                payment_entity.get("error_description", "")
            )[:200],
        },
    )
    domain.require(
        attempt.payment_id == payment.pk,
        "Provider payment is already linked to a different EMI order.",
        409,
    )
    return {"message": "Failed payment attempt recorded; the EMI remains unpaid."}


class CustomerEMIVerify(CustomerEMIBase):
    @transaction.atomic
    def post(self, request):
        workspace, actor, _profile = self.identity(request)
        order_id = str(request.data.get("razorpay_order_id", "")).strip()
        payment_id = str(request.data.get("razorpay_payment_id", "")).strip()
        payment = AutoPayment.objects.select_for_update().filter(
            provider_order_id=order_id,
            payment_type="regular",
            workspace=workspace,
            account__application__owner=actor,
        ).first()
        domain.require(payment, "EMI payment order not found.", 404)
        domain.require(
            test_checkout_ready(),
            "Razorpay TEST MODE credentials are not configured.",
            503,
        )
        domain.require(
            re.fullmatch(r"order_[A-Za-z0-9]+", order_id)
            and re.fullmatch(r"pay_[A-Za-z0-9]+", payment_id)
            and signed(
                f"{order_id}|{payment_id}".encode(),
                request.data.get("razorpay_signature"),
                razorpay_setting("RAZORPAY_KEY_SECRET"),
            ),
            "Payment signature verification failed.",
        )
        paid = provider("payments/" + payment_id)
        domain.require(
            paid.get("id") == payment_id
            and paid.get("order_id") == order_id
            and paid.get("currency") == "INR"
            and paid.get("amount") == int(payment.amount * 100),
            "Provider payment does not match this EMI order.",
            409,
        )
        if paid.get("status") in ("created", "authorized"):
            return Response(
                {
                    "payment_id": payment.pk,
                    "status": "PENDING",
                    "message": "Payment verification is still in progress.",
                }
            )
        if paid.get("status") == "failed":
            record_regular_emi_failure(paid)
            return Response(
                {
                    "payment_id": payment.pk,
                    "status": "FAILED",
                    "message": "Payment failed. The EMI remains unpaid.",
                }
            )
        result = settle_regular_emi_payment_if_present(paid)
        domain.require(result is not None, "EMI payment order not found.", 404)
        return Response(result)


class CustomerEMIRecordFailure(CustomerEMIBase):
    @transaction.atomic
    def post(self, request):
        workspace, actor, _profile = self.identity(request)
        order_id = str(request.data.get("razorpay_order_id", "")).strip()
        payment_id = str(request.data.get("razorpay_payment_id", "")).strip()
        payment = AutoPayment.objects.select_for_update().filter(
            provider_order_id=order_id,
            payment_type="regular",
            workspace=workspace,
            account__application__owner=actor,
        ).first()
        domain.require(payment, "EMI payment order not found.", 404)
        domain.require(
            test_checkout_ready(),
            "Razorpay TEST MODE credentials are not configured.",
            503,
        )
        domain.require(
            re.fullmatch(r"order_[A-Za-z0-9]+", order_id)
            and re.fullmatch(r"pay_[A-Za-z0-9]+", payment_id),
            "Invalid Razorpay payment reference.",
        )
        failed_payment = provider("payments/" + payment_id)
        domain.require(
            failed_payment.get("id") == payment_id
            and failed_payment.get("order_id") == order_id
            and failed_payment.get("status") == "failed"
            and failed_payment.get("currency") == "INR"
            and failed_payment.get("amount") == int(payment.amount * 100),
            "Payment failure could not be verified with Razorpay.",
            409,
        )
        result = record_regular_emi_failure(failed_payment)
        domain.require(result is not None, "EMI payment order not found.", 404)
        return Response({"status": "FAILED", **result})


class CustomerEMIPaymentHistory(CustomerEMIBase):
    def get(self, request):
        workspace, actor, _profile = self.identity(request)
        payments = (
            AutoPayment.objects.filter(
                workspace=workspace,
                payment_type="regular",
                account__application__owner=actor,
            )
            .select_related("account")
            .prefetch_related("allocations__installment", "attempts")
            .order_by("-created_at")
        )
        return Response(
            {
                "results": [
                    {
                        "payment_id": payment.pk,
                        "transaction_id": payment.receipt_number
                        or f"EMI-{payment.pk:08d}",
                        "receipt_number": payment.receipt_number or "",
                        "account_number": payment.account.account_number,
                        "installment_number": next(
                            (
                                allocation.installment.installment_number
                                for allocation in payment.allocations.all()
                            ),
                            None,
                        ),
                        "amount": str(payment.amount),
                        "payment_date": payment.received_at.isoformat()
                        if payment.received_at
                        else None,
                        "razorpay_payment_id": payment.provider_payment_id or "",
                        "status": payment.status.upper(),
                        "latest_attempt_status": (
                            payment.attempts.order_by("-created_at")
                            .values_list("status", flat=True)
                            .first()
                            or ""
                        ).upper(),
                        "created_at": payment.created_at.isoformat(),
                    }
                    for payment in payments
                ]
            }
        )


class CustomerEMIReceipt(CustomerEMIBase):
    def get(self, request, payment_id):
        workspace, actor, _profile = self.identity(request)
        payment = (
            AutoPayment.objects.filter(
                pk=payment_id,
                workspace=workspace,
                payment_type="regular",
                status="settled",
                account__application__owner=actor,
            )
            .select_related(
                "account", "account__application", "account__application__vehicle"
            )
            .prefetch_related("allocations__installment")
            .first()
        )
        domain.require(payment, "Payment receipt not found.", 404)
        allocation = payment.allocations.select_related("installment").first()
        domain.require(allocation, "Payment receipt allocation not found.", 404)
        installment = allocation.installment
        vehicle = payment.account.application.vehicle
        return report_file(
            "EMI Payment Receipt",
            ["Receipt detail", "Value"],
            [
                ["Receipt number", payment.receipt_number],
                ["Transaction ID", payment.provider_payment_id or ""],
                ["Loan account", payment.account.account_number],
                ["EMI number", installment.installment_number],
                ["Due date", installment.due_date.isoformat()],
                ["Customer", _profile.get("name", "Customer")],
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
                ["Payment date", payment.received_at.date().isoformat()],
                ["Principal", str(installment.principal_component)],
                ["Interest", str(installment.interest_component)],
                ["Late payment charges", "0.00"],
                ["Amount paid", str(payment.amount)],
                ["Currency", "INR"],
                ["Payment method", payment.gateway_method or "Razorpay"],
                ["Payment status", "SUCCESS"],
            ],
            f"Generated {timezone.localdate().isoformat()}",
            "pdf",
            payment.receipt_number or f"emi-payment-{payment.pk}",
            brand="POTLA FINANCE SOLUTIONS",
        )
