from contextlib import closing, contextmanager
import hashlib
from pathlib import Path
import sqlite3

from django.apps import apps
from django.db import connections
from django.db.migrations.executor import MigrationExecutor


SOURCE_ALIAS_PREFIX = "sqlite_migration_source_"
IGNORED_TABLES = {
    "auth_permission",
    "django_content_type",
    "django_migrations",
}


@contextmanager
def sqlite_source_connection(path):
    source_path = Path(path).resolve()
    uri = f"file:{source_path.as_posix()}?mode=ro"
    digest = hashlib.sha256(str(source_path).encode("utf-8")).hexdigest()[:12]
    source_alias = SOURCE_ALIAS_PREFIX + digest
    databases = connections.databases
    config = connections.databases["default"].copy()
    config.update(
        {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": uri,
            "OPTIONS": {"uri": True, "timeout": 10},
        }
    )
    if source_alias in databases and databases[source_alias] != config:
        raise ValueError("A different SQLite source is already configured.")
    databases[source_alias] = config
    try:
        yield connections[source_alias]
    finally:
        connections[source_alias].close()


def table_counts(connection, ignored_tables=IGNORED_TABLES):
    counts = {}
    with connection.cursor() as cursor:
        table_names = connection.introspection.table_names(cursor)
        for table_name in table_names:
            if table_name in ignored_tables:
                continue
            quoted_table = connection.ops.quote_name(table_name)
            cursor.execute(f"SELECT COUNT(*) FROM {quoted_table}")
            counts[table_name] = cursor.fetchone()[0]
    return counts


def assert_source_tables_are_mapped(source_counts):
    model_tables = {
        model._meta.db_table for model in apps.get_models(include_auto_created=True)
    }
    unknown_tables = sorted(
        table_name
        for table_name, count in source_counts.items()
        if count and table_name not in model_tables
    )
    if unknown_tables:
        raise ValueError(
            "SQLite contains non-empty tables with no Django model and cannot "
            "be safely serialized: " + ", ".join(unknown_tables)
        )


def assert_source_integrity(path):
    source_path = Path(path).resolve()
    uri = f"file:{source_path.as_posix()}?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as connection:
        integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
        if integrity != "ok":
            raise ValueError(f"SQLite integrity check failed: {integrity}")
        foreign_key_issues = connection.execute(
            "PRAGMA foreign_key_check"
        ).fetchmany(10)
        if foreign_key_issues:
            raise ValueError(
                "SQLite foreign-key check found violations; first rows: "
                + repr(foreign_key_issues)
            )


def sqlite_table_counts(path):
    source_path = Path(path).resolve()
    uri = f"file:{source_path.as_posix()}?mode=ro"
    counts = {}
    with closing(sqlite3.connect(uri, uri=True)) as connection:
        table_names = [
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master "
                "WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
            )
        ]
        for table_name in table_names:
            if table_name in IGNORED_TABLES:
                continue
            quoted_table = '"' + table_name.replace('"', '""') + '"'
            counts[table_name] = connection.execute(
                f"SELECT COUNT(*) FROM {quoted_table}"
            ).fetchone()[0]
    return counts


def create_sqlite_backup(source_path, backup_path):
    source = Path(source_path).resolve()
    backup = Path(backup_path).resolve()
    if source == backup:
        raise ValueError("The SQLite backup path must differ from the source.")
    if backup.exists():
        raise FileExistsError(f"Backup already exists: {backup}")
    backup.parent.mkdir(parents=True, exist_ok=True)
    source_uri = f"file:{source.as_posix()}?mode=ro"
    try:
        with closing(sqlite3.connect(source_uri, uri=True)) as source_connection:
            with closing(sqlite3.connect(backup)) as backup_connection:
                source_connection.backup(backup_connection)
                backup_connection.commit()
    except Exception:
        if backup.exists():
            backup.unlink()
        raise
    assert_source_integrity(backup)
    return backup


def assert_postgresql_target_ready(connection):
    if connection.vendor != "postgresql":
        raise ValueError(
            "The default Django database must be PostgreSQL for this operation."
        )
    executor = MigrationExecutor(connection)
    if executor.migration_plan(executor.loader.graph.leaf_nodes()):
        raise ValueError(
            "The PostgreSQL database has unapplied migrations. Run "
            "`python manage.py migrate` before importing data."
        )


def assert_target_is_empty(connection):
    seed_table_names = {
        model._meta.db_table
        for model in apps.get_models()
        if model.__name__
        in {"LenderProductCategory", "GeoState", "GeoDistrict", "GeoCity"}
    }
    existing_counts = {
        table_name: count
        for table_name, count in table_counts(connection).items()
        if count and table_name not in seed_table_names
    }
    if existing_counts:
        preview = ", ".join(
            f"{table_name}={count}"
            for table_name, count in sorted(existing_counts.items())[:10]
        )
        raise ValueError(
            "Refusing to import into a non-empty PostgreSQL database; "
            f"existing records include {preview}."
        )


def compare_table_counts(source_counts, target_counts):
    differences = {}
    for table_name in sorted(source_counts.keys() | target_counts.keys()):
        source_count = source_counts.get(table_name, 0)
        target_count = target_counts.get(table_name, 0)
        if source_count != target_count:
            differences[table_name] = (source_count, target_count)
    return differences


def check_target_constraints(connection):
    connection.check_constraints()
