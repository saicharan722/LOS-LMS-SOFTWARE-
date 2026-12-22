import sqlite3
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from django.conf import settings
from django.core.management import BaseCommand, CommandError, call_command
from django.db import DatabaseError, connections, transaction

from ._database_migration import (
    assert_postgresql_target_ready,
    assert_source_integrity,
    assert_source_tables_are_mapped,
    assert_target_is_empty,
    check_target_constraints,
    compare_table_counts,
    create_sqlite_backup,
    sqlite_table_counts,
    sqlite_source_connection,
    table_counts,
)


class Command(BaseCommand):
    help = (
        "Back up and copy all modeled records from SQLite into an empty, "
        "migrated PostgreSQL database."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--sqlite-path",
            default=str(settings.BASE_DIR / "local.sqlite3"),
            help="Existing SQLite database to preserve and copy.",
        )
        parser.add_argument(
            "--backup-dir",
            default=str(settings.BASE_DIR / "backups"),
            help="Directory for a new, verified SQLite backup.",
        )
        parser.add_argument(
            "--backup-path",
            help="Optional exact backup path. Existing files are never overwritten.",
        )

    def handle(self, *args, **options):
        source_path = Path(options["sqlite_path"]).resolve()
        if not source_path.is_file():
            raise CommandError(f"SQLite source does not exist: {source_path}")

        target = connections["default"]
        try:
            assert_postgresql_target_ready(target)
            assert_target_is_empty(target)
            assert_source_integrity(source_path)
        except (DatabaseError, OSError, ValueError, sqlite3.Error) as exc:
            raise CommandError(str(exc)) from exc

        with sqlite_source_connection(source_path) as source:
            source_counts = table_counts(source)
            try:
                assert_source_tables_are_mapped(source_counts)
            except ValueError as exc:
                raise CommandError(str(exc)) from exc

            backup_path = self._backup_path(options, source_path)
            try:
                backup_path = create_sqlite_backup(source_path, backup_path)
                backup_counts = sqlite_table_counts(backup_path)
            except (OSError, sqlite3.Error, ValueError) as exc:
                raise CommandError(f"Could not create a verified SQLite backup: {exc}") from exc
            backup_differences = compare_table_counts(source_counts, backup_counts)
            if backup_differences:
                raise CommandError(
                    "The SQLite backup did not match the source record counts; "
                    "the PostgreSQL import was not started."
                )

            try:
                self._load_fixture(source.alias, source_counts)
            except (DatabaseError, CommandError, OSError) as exc:
                raise CommandError(
                    "SQLite import failed; PostgreSQL changes were rolled back. "
                    f"The source and verified backup were preserved. Details: {exc}"
                ) from exc

        total_rows = sum(source_counts.values())
        self.stdout.write(
            self.style.SUCCESS(
                "SQLite data copied and verified: "
                f"{len(source_counts)} tables, {total_rows} records. "
                f"Source preserved; backup: {backup_path}"
            )
        )

    def _backup_path(self, options, source_path):
        if options["backup_path"]:
            return Path(options["backup_path"]).resolve()
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        return (
            Path(options["backup_dir"]).resolve()
            / f"{source_path.stem}-before-postgres-{timestamp}.sqlite3"
        )

    def _load_fixture(self, source_alias, source_counts):
        with tempfile.TemporaryDirectory(prefix="potla-pg-migration-") as temp_dir:
            fixture_path = Path(temp_dir) / "sqlite-data.json"
            with fixture_path.open("w", encoding="utf-8") as fixture:
                call_command(
                    "dumpdata",
                    database=source_alias,
                    natural_foreign=True,
                    exclude=["contenttypes", "auth.permission"],
                    verbosity=0,
                    stdout=fixture,
                )

            target = connections["default"]
            with transaction.atomic(using="default"):
                call_command(
                    "loaddata",
                    str(fixture_path),
                    database="default",
                    verbosity=0,
                )
                check_target_constraints(target)
                target_counts = table_counts(target)
                differences = compare_table_counts(source_counts, target_counts)
                if differences:
                    summary = ", ".join(
                        f"{name}: SQLite={source_count}, PostgreSQL={target_count}"
                        for name, (source_count, target_count) in list(
                            differences.items()
                        )[:20]
                    )
                    raise CommandError(
                        "Record counts do not match; the import was rolled back. "
                        + summary
                    )
