from django.core.management.base import BaseCommand, CommandError

from lending.customer_notifications import deliver_customer_email
from lending.models import CustomerEmailNotification


class Command(BaseCommand):
    help = "Retry pending or failed customer event emails."

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=100)

    def handle(self, *args, **options):
        limit = options["limit"]
        if limit < 1:
            raise CommandError("--limit must be a positive integer.")

        notification_ids = list(
            CustomerEmailNotification.objects.filter(
                status__in=("pending", "failed")
            )
            .order_by("created_at")
            .values_list("pk", flat=True)[:limit]
        )
        sent = sum(
            deliver_customer_email(notification_id)
            for notification_id in notification_ids
        )
        self.stdout.write(
            self.style.SUCCESS(
                f"Sent {sent} of {len(notification_ids)} customer email notifications."
            )
        )
