import logging
from functools import partial

from django.conf import settings
from django.db import transaction
from django.template import TemplateDoesNotExist
from django.utils import timezone

from . import domain
from .models import CustomerEmailNotification

logger = logging.getLogger(__name__)


def queue_customer_email(
    workspace,
    recipient_actor,
    event_key,
    event_type,
    subject,
    template_name,
    context,
):
    if workspace.demo:
        return None

    notification, _created = CustomerEmailNotification.objects.get_or_create(
        event_key=event_key,
        defaults={
            "workspace": workspace,
            "event_type": event_type,
            "recipient_actor": recipient_actor,
            "subject": subject,
            "template_name": template_name,
            "context": context,
        },
    )
    domain.require(
        notification.workspace_id == workspace.pk
        and notification.event_type == event_type
        and notification.recipient_actor == recipient_actor,
        "Customer email event key conflicts with another notification.",
        409,
    )
    if notification.status == "sent":
        return notification

    notification.subject = subject
    notification.template_name = template_name
    notification.context = context
    notification.save(
        update_fields=["subject", "template_name", "context", "updated_at"]
    )
    transaction.on_commit(partial(deliver_customer_email, notification.pk))
    return notification


def queue_emi_payment_email(payment):
    allocations = list(
        payment.allocations.select_related("installment")
        .order_by("installment__installment_number")
    )
    application = payment.account.application
    received_at = payment.received_at or timezone.now()
    queue_customer_email(
        workspace=payment.workspace,
        recipient_actor=application.owner,
        event_key=f"emi-payment-{payment.pk}",
        event_type="emi_payment",
        subject="POTLA FINANCE SOLUTIONS – EMI Payment Received",
        template_name="emi_payment_received",
        context={
            "application_reference": application.application_number,
            "loan_account_number": payment.account.account_number,
            "installment_numbers": [
                allocation.installment.installment_number
                for allocation in allocations
            ],
            "payment_amount": str(payment.amount),
            "receipt_number": payment.receipt_number or "",
            "payment_id": payment.provider_payment_id or "",
            "transaction_id": payment.provider_payment_id or "",
            "payment_date": timezone.localtime(received_at).strftime(
                "%d %B %Y, %I:%M %p"
            ),
            "event_date": timezone.localtime(received_at).strftime(
                "%d %B %Y, %I:%M %p"
            ),
            "outstanding_principal": str(payment.account.outstanding_principal),
        },
    )


def deliver_customer_email(notification_id):
    with transaction.atomic():
        notification = (
            CustomerEmailNotification.objects.select_for_update()
            .select_related("workspace")
            .get(pk=notification_id)
        )
        if notification.status == "sent":
            return True

        profile = next(
            (
                person
                for person in notification.workspace.data.get("profiles", [])
                if person.get("id") == notification.recipient_actor
            ),
            {},
        )
        recipient = str(profile.get("email", "")).strip()
        notification.attempts += 1
        notification.recipient = recipient
        if not recipient:
            notification.status = "failed"
            notification.last_error = "missing_email"
            notification.save(
                update_fields=[
                    "attempts",
                    "recipient",
                    "status",
                    "last_error",
                    "updated_at",
                ]
            )
            logger.warning(
                "Customer email notification has no recipient; event_type=%s id=%s",
                notification.event_type,
                notification.pk,
            )
            return False

        notification.status = "sending"
        notification.last_error = ""
        notification.save(
            update_fields=[
                "attempts",
                "recipient",
                "status",
                "last_error",
                "updated_at",
            ]
        )
        context = {
            **notification.context,
            "customer_name": profile.get("name") or "Customer",
            "support_contact": settings.POTLA_CUSTOMER_SUPPORT,
            "support_email": settings.POTLA_OFFICIAL_EMAIL,
            "event_date": notification.context.get(
                "event_date",
                timezone.localtime().strftime("%d %B %Y, %I:%M %p"),
            ),
        }
        try:
            from .rest.application_otp import send_branded_email

            send_branded_email(
                recipient,
                notification.subject,
                notification.template_name,
                context,
                f"customer-event-{notification.pk}",
            )
        except (domain.DomainError, TemplateDoesNotExist, OSError) as exc:
            notification.status = "failed"
            notification.last_error = type(exc).__name__[:80]
            notification.save(
                update_fields=["status", "last_error", "updated_at"]
            )
            logger.warning(
                "Customer email delivery failed; event_type=%s id=%s error_type=%s",
                notification.event_type,
                notification.pk,
                type(exc).__name__,
            )
            return False

        notification.status = "sent"
        notification.sent_at = timezone.now()
        notification.last_error = ""
        notification.save(
            update_fields=["status", "sent_at", "last_error", "updated_at"]
        )
        return True