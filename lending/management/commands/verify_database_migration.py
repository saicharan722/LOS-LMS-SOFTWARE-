import sqlite3
from pathlib import Path

from django.conf import settings
from django.core.management import BaseCommand, CommandError
from django.db import DatabaseError, connections

from ._database_migration import (
    assert_postgresql_target_ready,
    assert_source_integrity,
    assert_source_tables_are_mapped,
    check_target_constraints,
    compare_table_counts,
    sqlite_source_connection,
    table_counts,
)


class Command(BaseCommand):
    help = "Compare SQLite source counts with the PostgreSQL database."

    def add_arguments(self, parser):
        parser.add_argument(
            "--sqlite-path",
            default=str(settings.BASE_DIR / "local.sqlite3"),
            help="SQLite database to compare against PostgreSQL.",
        )

    def handle(self, *args, **options):
        source_path = Path(options["sqlite_path"]).resolve()
        if not source_path.is_file():
            raise CommandError(f"SQLite source does not exist: {source_path}")

        target = connections["default"]
        try:
            assert_postgresql_target_ready(target)
            assert_source_integrity(source_path)
            check_target_constraints(target)
        except (DatabaseError, OSError, ValueError, sqlite3.Error) as exc:
            raise CommandError(str(exc)) from exc

        with sqlite_source_connection(source_path) as source:
            source_counts = table_counts(source)
            try:
                assert_source_tables_are_mapped(source_counts)
            except ValueError as exc:
                raise CommandError(str(exc)) from exc
            target_counts = table_counts(target)

        differences = compare_table_counts(source_counts, target_counts)
        self.stdout.write(
            f"SQLite: {len(source_counts)} tables, {sum(source_counts.values())} records"
        )
        self.stdout.write(
            f"PostgreSQL: {len(target_counts)} tables, {sum(target_counts.values())} records"
        )
        if differences:
            for table_name, (source_count, target_count) in differences.items():
                self.stderr.write(
                    f"{table_name}: SQLite={source_count}, PostgreSQL={target_count}"
                )
            raise CommandError(
                f"Migration verification failed for {len(differences)} table(s)."
            )
        self.stdout.write(self.style.SUCCESS("All table record counts match."))
