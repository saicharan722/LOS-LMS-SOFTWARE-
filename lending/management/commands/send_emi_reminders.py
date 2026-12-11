"""Run from the institution scheduler; preview the number of notices with --dry-run."""

from django.core.management.base import BaseCommand
from django.db import transaction
from lending.domain import digest, now, ref
from lending.finance import ensure_book, run_alerts
from lending.models import Workspace, AuditEvent


class Command(BaseCommand):
    help = "Create deduplicated in-app instalment reminders. Live institutions only by default."

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Count prospective notices without saving any changes.",
        )
        parser.add_argument(
            "--include-demo",
            action="store_true",
            help="Also process isolated demonstration workspaces.",
        )

    def handle(self, *args, **options):
        ids = Workspace.objects.order_by("pk").values_list("pk", flat=True)
        if not options["include_demo"]:
            ids = ids.filter(demo=False)
        total = 0
        visited = 0
        for wid in ids.iterator(chunk_size=100):
            with transaction.atomic():
                w = Workspace.objects.select_for_update().get(pk=wid)
                before = digest(w.data)
                ensure_book(w.data, w.demo)
                count = run_alerts(w.data, "Scheduled reminder service")
                total += count
                visited += 1
                if count and not options["dry_run"]:
                    w.data["audit"].insert(
                        0,
                        dict(
                            id=ref("AUD"),
                            actor="Scheduled reminder service",
                            role="Finance Manager",
                            action="run aging alerts",
                            target="Collections",
                            date=now(),
                            detail=f"{count} scheduled in-app reminders delivered.",
                        ),
                    )
                    AuditEvent.objects.create(
                        workspace=w,
                        actor="reminder-service",
                        action="run_aging_alerts",
                        target="Collections",
                        before_hash=before,
                        after_hash=digest(w.data),
                    )
                    w.save(update_fields=["data"])
        self.stdout.write(
            self.style.SUCCESS(
                f"{'Dry run — would deliver' if options['dry_run'] else 'Delivered'} {total} reminders across {visited} workspaces."
            )
        )
