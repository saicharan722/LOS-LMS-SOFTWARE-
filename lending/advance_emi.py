from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from .domain import digest, require
from .models import (
    AuditEvent,
    AutoLoanAccount,
    AutoPayment,
    AutoPaymentAllocation,
    AutoPaymentAttempt,
    AutoPaymentRefund,
    FinancePortalAuditEvent,
)


def record_audit(workspace, actor, action, target, before, after):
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


def _amount_from_minor(value):
    require(
        isinstance(value, int) and not isinstance(value, bool) and value > 0,
        "Invalid payment amount.",
        400,
    )
    return (Decimal(value) / Decimal("100")).quantize(Decimal("0.01"))


@transaction.atomic
def settle_auto_payment_if_present(paid):
    order_id = paid.get("order_id")
    payment = (
        AutoPayment.objects.select_for_update()
        .filter(provider_order_id=order_id, payment_type="advance")
        .first()
    )
    if not payment:
        return None

    require(
        paid.get("status") == "captured"
        and paid.get("captured") is True
        and paid.get("currency") == "INR",
        "Capture not confirmed. Check payment history before retrying.",
        409,
    )
    require(
        paid.get("id")
        and payment.amount == _amount_from_minor(paid.get("amount")),
        "Payment does not match the advance EMI order.",
        409,
    )
    existing_attempt = AutoPaymentAttempt.objects.select_for_update().filter(
        provider_payment_id=paid["id"]
    ).first()
    if existing_attempt:
        require(
            existing_attempt.payment_id == payment.pk,
            "Provider payment is already linked to a different advance EMI order.",
            409,
        )
        if existing_attempt.status == "captured":
            require(
                payment.provider_payment_id == paid["id"],
                "Captured provider payment is not linked to its advance EMI order.",
                409,
            )
            from .customer_notifications import queue_emi_payment_email

            queue_emi_payment_email(payment)
            return {
                "payment_id": payment.pk,
                "receipt_number": payment.receipt_number,
                "message": "Payment already recorded.",
            }
    if payment.status == "settled":
        require(
            payment.provider_payment_id == paid["id"],
            "Advance EMI order was settled by a different payment.",
            409,
        )
        from .customer_notifications import queue_emi_payment_email

        queue_emi_payment_email(payment)
        return {
            "payment_id": payment.pk,
            "receipt_number": payment.receipt_number,
            "message": "Payment already recorded.",
        }
    if payment.status in ("partially_refunded", "refund_initiated", "refunded", "reversed"):
        require(
            payment.provider_payment_id == paid["id"],
            "Advance EMI order was settled by a different payment.",
            409,
        )
        return {
            "payment_id": payment.pk,
            "receipt_number": payment.receipt_number,
            "message": "Payment already recorded.",
        }
    require(payment.status == "pending", "Advance EMI order is not pending.", 409)
    require(
        not paid.get("amount_refunded", 0),
        "Refunded payment cannot be allocated.",
        409,
    )

    account = AutoLoanAccount.objects.select_for_update().get(pk=payment.account_id)
    allocations = list(
        AutoPaymentAllocation.objects.select_for_update()
        .filter(payment=payment)
        .select_related("installment")
        .order_by("installment__installment_number")
    )
    require(allocations, "Advance EMI order has no installment allocation.", 409)
    require(
        all(
            allocation.allocation_status == "reserved"
            and allocation.installment.account_id == account.pk
            and allocation.installment.status in ("due", "partial")
            and allocation.installment.due_date > timezone.localdate()
            and allocation.installment.paid_amount + allocation.amount
            == allocation.installment.emi_amount
            for allocation in allocations
        ),
        "The repayment schedule changed. This payment requires reconciliation.",
        409,
    )
    require(
        sum((item.amount for item in allocations), Decimal("0.00"))
        == payment.amount,
        "Advance EMI allocations do not match the payment amount.",
        409,
    )

    before = {
        "payment_status": payment.status,
        "installments": [
            {
                "id": item.installment_id,
                "paid_amount": str(item.installment.paid_amount),
                "status": item.installment.status,
            }
            for item in allocations
        ],
    }
    received_at = timezone.now()
    for allocation in allocations:
        schedule = allocation.installment
        schedule.paid_amount += allocation.amount
        schedule.status = "paid_advance"
        schedule.actual_payment_date = received_at.date()
        schedule.payment_type = "advance"
        schedule.save(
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

    payment.status = "settled"
    payment.provider_payment_id = paid["id"]
    payment.bank_reference = paid["id"]
    payment.gateway_method = str(paid.get("method", "online"))[:32]
    payment.received_at = received_at
    payment.receipt_number = f"ADV-{payment.pk:08d}"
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
    after = {
        "payment_status": payment.status,
        "payment_id": payment.pk,
        "installments": [
            {
                "id": item.installment_id,
                "paid_amount": str(item.installment.emi_amount),
                "status": "paid_advance",
            }
            for item in allocations
        ],
    }
    record_audit(
        payment.workspace,
        "razorpay",
        "advance_emi_payment_allocated",
        payment.pk,
        before,
        after,
    )
    from .customer_notifications import queue_emi_payment_email

    queue_emi_payment_email(payment)
    return {
        "payment_id": payment.pk,
        "receipt_number": payment.receipt_number,
        "message": "Advance EMI payment confirmed.",
    }


@transaction.atomic
def fail_auto_payment_if_present(payment_entity):
    order_id = payment_entity.get("order_id")
    payment = (
        AutoPayment.objects.select_for_update()
        .filter(provider_order_id=order_id, payment_type="advance")
        .first()
    )
    if not payment:
        return None
    require(payment.status == "pending", "Payment is no longer pending.", 409)
    require(
        payment_entity.get("status") == "failed"
        and payment_entity.get("id")
        and payment_entity.get("currency") == "INR"
        and payment.amount == _amount_from_minor(payment_entity.get("amount")),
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
    require(
        attempt.payment_id == payment.pk,
        "Provider payment is already linked to a different advance EMI order.",
        409,
    )
    if not created:
        if attempt.status == "failed":
            return {"message": "Failed payment attempt already recorded."}
        require(attempt.status != "captured", "Payment was already captured.", 409)
    record_audit(
        payment.workspace,
        "razorpay",
        "advance_emi_payment_attempt_failed",
        payment.pk,
        {"payment_status": payment.status},
        {
            "payment_status": payment.status,
            "attempt_id": attempt.provider_payment_id,
            "attempt_status": attempt.status,
        },
    )
    return {"message": "Failed gateway attempt recorded; the schedule remains unpaid."}


@transaction.atomic
def cancel_auto_payment(payment, provider_order):
    payment = AutoPayment.objects.select_for_update().get(pk=payment.pk)
    if payment.status == "cancelled":
        return {"message": "Payment was already cancelled."}
    require(payment.status == "pending", "Only pending payments can be cancelled.", 409)
    require(
        provider_order.get("id") == payment.provider_order_id
        and provider_order.get("currency") == "INR"
        and provider_order.get("amount") == int(payment.amount * 100)
        and provider_order.get("amount_paid", 0) == 0
        and provider_order.get("status") in ("created", "attempted"),
        "The provider order cannot be cancelled safely. Check payment history.",
        409,
    )
    before = {"status": payment.status}
    payment.status = "cancelled"
    payment.save(update_fields=["status"])
    payment.allocations.filter(allocation_status="reserved").update(
        allocation_status="released"
    )
    record_audit(
        payment.workspace,
        payment.account.application.owner,
        "advance_emi_payment_cancelled",
        payment.pk,
        before,
        {"status": payment.status},
    )
    return {"message": "Payment request cancelled."}


@transaction.atomic
def record_refund_event(refund_entity, state):
    refund_id = refund_entity.get("id")
    provider_payment_id = refund_entity.get("payment_id")
    refund = (
        AutoPaymentRefund.objects.select_for_update()
        .filter(provider_refund_id=refund_id)
        .first()
    )
    if not refund:
        payment = (
            AutoPayment.objects.select_for_update()
            .filter(provider_payment_id=provider_payment_id, payment_type="advance")
            .first()
        )
        if not payment:
            return None
        require(
            payment.status in ("settled", "refund_initiated", "partially_refunded"),
            "Advance EMI payment is not refundable.",
            409,
        )
        amount = _amount_from_minor(refund_entity.get("amount"))
        require(
            payment.refunded_amount + amount <= payment.amount,
            "Refund exceeds the captured advance EMI payment.",
            409,
        )
        refund = AutoPaymentRefund.objects.create(
            payment=payment,
            provider_refund_id=refund_id,
            amount=amount,
            status=state,
            processed_at=timezone.now() if state == "processed" else None,
        )
    else:
        payment = AutoPayment.objects.select_for_update().get(pk=refund.payment_id)
        if refund.status == "processed" or state == "initiated":
            return {"message": "Refund event already recorded."}
        refund.status = state
        refund.processed_at = timezone.now() if state == "processed" else None
        refund.save(update_fields=["status", "processed_at"])

    require(
        refund.provider_refund_id == refund_id
        and refund.payment.provider_payment_id == provider_payment_id,
        "Refund does not match an advance EMI payment.",
        409,
    )
    require(
        refund_entity.get("currency") == "INR"
        and refund_entity.get("status") in ("created", "pending", "processed", "failed"),
        "Refund status is not verified.",
        409,
    )
    if state == "initiated":
        before = {"status": payment.status}
        payment.status = "refund_initiated"
        payment.save(update_fields=["status"])
        record_audit(
            payment.workspace,
            "razorpay",
            "advance_emi_refund_initiated",
            payment.pk,
            before,
            {
                "status": payment.status,
                "refund_id": refund.provider_refund_id,
                "amount": str(refund.amount),
            },
        )
        return {"message": "Refund initiation recorded."}
    if state == "failed":
        before = {"status": payment.status}
        refund.status = "failed"
        refund.save(update_fields=["status"])
        pending_refunds = payment.refunds.filter(status="initiated").exists()
        payment.status = "refund_initiated" if pending_refunds else (
            "partially_refunded" if payment.refunded_amount else "settled"
        )
        payment.save(update_fields=["status"])
        record_audit(
            payment.workspace,
            "razorpay",
            "advance_emi_refund_failed",
            payment.pk,
            before,
            {
                "status": payment.status,
                "refund_id": refund.provider_refund_id,
            },
        )
        return {"message": "Failed refund recorded."}
    require(
        payment.refunded_amount + refund.amount <= payment.amount,
        "Refunds exceed the captured advance EMI payment.",
        409,
    )

    account = AutoLoanAccount.objects.select_for_update().get(pk=payment.account_id)
    allocations = list(
        AutoPaymentAllocation.objects.select_for_update()
        .filter(payment=payment, allocation_status__in=("settled", "reversed"))
        .select_related("installment")
        .order_by("-installment__installment_number")
    )
    remaining = refund.amount
    before = {
        "payment_status": payment.status,
        "refunded_amount": str(payment.refunded_amount),
    }
    for allocation in allocations:
        refundable = allocation.amount - allocation.refunded_amount
        applied = min(refundable, remaining)
        if applied <= 0:
            continue
        schedule = allocation.installment
        require(schedule.account_id == account.pk and schedule.paid_amount >= applied, "Refund allocation is inconsistent.", 409)
        schedule.paid_amount -= applied
        schedule.status = (
            "paid_advance"
            if schedule.paid_amount == schedule.emi_amount
            else "partial"
            if schedule.paid_amount > 0
            else "overdue"
            if schedule.due_date < timezone.localdate()
            else "due"
        )
        if schedule.paid_amount == 0:
            schedule.actual_payment_date = None
            schedule.payment_type = ""
        else:
            schedule.payment_type = "advance"
        schedule.save(
            update_fields=[
                "paid_amount",
                "status",
                "actual_payment_date",
                "payment_type",
            ]
        )
        allocation.refunded_amount += applied
        if allocation.refunded_amount == allocation.amount:
            allocation.allocation_status = "reversed"
        allocation.save(update_fields=["refunded_amount", "allocation_status"])
        remaining -= applied
        if remaining == 0:
            break
    require(remaining == 0, "Refund does not match refundable EMI allocations.", 409)

    payment.refunded_amount += refund.amount
    pending_refunds = payment.refunds.exclude(pk=refund.pk).filter(status="initiated").exists()
    payment.status = "refund_initiated" if pending_refunds else (
        "refunded"
        if payment.refunded_amount == payment.amount
        else "partially_refunded"
    )
    payment.save(update_fields=["refunded_amount", "status"])
    record_audit(
        payment.workspace,
        "razorpay",
        "advance_emi_refund_processed",
        payment.pk,
        before,
        {
            "payment_status": payment.status,
            "refunded_amount": str(payment.refunded_amount),
            "refund_id": refund.provider_refund_id,
        },
    )
    return {"message": "Refund recorded and installment balances restored."}


@transaction.atomic
def reverse_auto_payment_if_present(payment_entity):
    provider_payment_id = payment_entity.get("id")
    payment = (
        AutoPayment.objects.select_for_update()
        .filter(provider_payment_id=provider_payment_id, payment_type="advance")
        .first()
    )
    if not payment:
        return None
    if payment.status == "reversed":
        return {"message": "Reversal already recorded."}
    require(
        payment.status in ("settled", "partially_refunded")
        and payment_entity.get("status") == "reversed"
        and payment_entity.get("currency") == "INR"
        and payment.amount == _amount_from_minor(payment_entity.get("amount")),
        "Payment reversal is not verified.",
        409,
    )
    account = AutoLoanAccount.objects.select_for_update().get(pk=payment.account_id)
    allocations = list(
        AutoPaymentAllocation.objects.select_for_update()
        .filter(payment=payment, allocation_status__in=("settled", "reversed"))
        .select_related("installment")
    )
    before = {"status": payment.status, "refunded_amount": str(payment.refunded_amount)}
    for allocation in allocations:
        remaining = allocation.amount - allocation.refunded_amount
        if remaining <= 0:
            continue
        schedule = allocation.installment
        require(schedule.account_id == account.pk and schedule.paid_amount >= remaining, "Reversal allocation is inconsistent.", 409)
        schedule.paid_amount -= remaining
        schedule.status = (
            "partial"
            if schedule.paid_amount > 0
            else "overdue"
            if schedule.due_date < timezone.localdate()
            else "due"
        )
        if schedule.paid_amount == 0:
            schedule.actual_payment_date = None
            schedule.payment_type = ""
        schedule.save(
            update_fields=[
                "paid_amount",
                "status",
                "actual_payment_date",
                "payment_type",
            ]
        )
        allocation.refunded_amount = allocation.amount
        allocation.allocation_status = "reversed"
        allocation.save(update_fields=["refunded_amount", "allocation_status"])
    payment.refunded_amount = payment.amount
    payment.status = "reversed"
    payment.save(update_fields=["refunded_amount", "status"])
    record_audit(
        payment.workspace,
        "razorpay",
        "advance_emi_payment_reversed",
        payment.pk,
        before,
        {"status": payment.status, "refunded_amount": str(payment.refunded_amount)},
    )
    return {"message": "Reversal recorded and installment balances restored."}
