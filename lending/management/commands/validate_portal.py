from django.core.management.base import BaseCommand
from django.urls import resolve
from django.db import connection
from django.conf import settings


class Command(BaseCommand):
    help = "Check the unified native Django installation, database and REST routing."

    def handle(self, *args, **options):
        connection.ensure_connection()
        for path in [
            "/",
            "/api/v1/workspace/",
            "/api/v1/applications/",
            "/api/v1/payments/",
            "/api/v1/reports/portfolio/",
        ]:
            resolve(path)
        for f in [
            "vendor/bootstrap.min.css",
            "vendor/bootstrap.bundle.min.js",
            "workspace/app.js",
            "workspace/style.css",
        ]:
            assert (settings.BASE_DIR / "static" / f).is_file(), (
                f"Missing static asset: {f}"
            )
        self.stdout.write(
            self.style.SUCCESS(
                "Unified loan origination and servicing workspace is configured."
            )
        )
