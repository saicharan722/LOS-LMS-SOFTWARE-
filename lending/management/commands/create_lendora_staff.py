from getpass import getpass
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from lending.models import Workspace
from lending.domain import LIVE_ID, fixture, profile, ref, DomainError
from lending.authentication import create_credentials
from lending.access import CAPS


class Command(BaseCommand):
    help = "Provision an authorized staff account in the live lending institution."

    def add_arguments(self, parser):
        parser.add_argument("--email", required=True)
        parser.add_argument("--name", required=True)
        parser.add_argument(
            "--role", choices=[r for r in CAPS if r != "Customer"], required=True
        )
        parser.add_argument("--branch", default="Hyderabad")

    @transaction.atomic
    def handle(self, *args, **opts):
        password = getpass("Password (10+ characters, letters and numbers): ")
        if password != getpass("Confirm password: "):
            raise CommandError("Passwords do not match.")
        w, _ = Workspace.objects.get_or_create(
            id=LIVE_ID, defaults={"data": fixture(False)}
        )
        w = Workspace.objects.select_for_update().get(pk=w.pk)
        p = profile(ref("EMP"), opts["name"], opts["email"].lower(), opts["role"])
        p["branch"] = opts["branch"]
        try:
            _, recovery = create_credentials(w, p, password)
        except DomainError as e:
            raise CommandError(str(e))
        w.data["profiles"].append(p)
        w.save(update_fields=["data"])
        self.stdout.write(
            self.style.SUCCESS(
                "Staff account created. Store this one-time recovery key securely: "
                + recovery
            )
        )
