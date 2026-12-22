from contextlib import closing
import sqlite3
import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock

from django.db import OperationalError

from .management.commands._database_migration import (
    assert_postgresql_target_ready,
    assert_source_integrity,
    assert_source_tables_are_mapped,
    compare_table_counts,
    create_sqlite_backup,
    sqlite_source_connection,
    sqlite_table_counts,
)


class DatabaseMigrationHelperTests(TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.source_path = Path(self.temp_dir.name) / "source.sqlite3"
        with closing(sqlite3.connect(self.source_path)) as connection:
            connection.execute(
                "CREATE TABLE lending_sample (id INTEGER PRIMARY KEY, label TEXT)"
            )
            connection.execute(
                "INSERT INTO lending_sample (id, label) VALUES (1, 'source row')"
            )
            connection.commit()

    def test_backup_is_verified_and_existing_file_is_not_overwritten(self):
        backup_path = Path(self.temp_dir.name) / "backup.sqlite3"

        created_path = create_sqlite_backup(self.source_path, backup_path)

        self.assertEqual(created_path, backup_path)
        self.assertEqual(sqlite_table_counts(self.source_path), {"lending_sample": 1})
        self.assertEqual(sqlite_table_counts(backup_path), {"lending_sample": 1})
        with self.assertRaises(FileExistsError):
            create_sqlite_backup(self.source_path, backup_path)
        self.assertEqual(sqlite_table_counts(backup_path), {"lending_sample": 1})

    def test_sqlite_source_connection_is_read_only(self):
        with sqlite_source_connection(self.source_path) as source:
            with source.cursor() as cursor:
                cursor.execute("SELECT label FROM lending_sample")
                self.assertEqual(cursor.fetchone()[0], "source row")
                with self.assertRaises(OperationalError):
                    cursor.execute(
                        "INSERT INTO lending_sample (label) VALUES ('changed')"
                    )

        self.assertEqual(sqlite_table_counts(self.source_path), {"lending_sample": 1})

    def test_source_integrity_rejects_foreign_key_violations(self):
        with closing(sqlite3.connect(self.source_path)) as connection:
            connection.execute("CREATE TABLE lending_parent (id INTEGER PRIMARY KEY)")
            connection.execute(
                "CREATE TABLE lending_child ("
                "parent_id INTEGER REFERENCES lending_parent(id))"
            )
            connection.execute("INSERT INTO lending_child VALUES (99)")
            connection.commit()

        with self.assertRaisesRegex(ValueError, "foreign-key check"):
            assert_source_integrity(self.source_path)

    def test_unmapped_nonempty_source_table_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "no Django model"):
            assert_source_tables_are_mapped({"unmodeled_table": 1})

        assert_source_tables_are_mapped({"unmodeled_empty_table": 0})

    def test_count_comparison_reports_only_differences(self):
        self.assertEqual(
            compare_table_counts(
                {"lending_a": 4, "lending_b": 0},
                {"lending_a": 4, "lending_b": 1, "lending_c": 0},
            ),
            {"lending_b": (0, 1)},
        )

    def test_non_postgresql_target_is_rejected_before_migration_work(self):
        with self.assertRaisesRegex(ValueError, "must be PostgreSQL"):
            assert_postgresql_target_ready(Mock(vendor="sqlite"))
