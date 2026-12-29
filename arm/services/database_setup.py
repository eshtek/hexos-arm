"""Set up ARM's database on a database server (MariaDB, MySQL or PostgreSQL).

ARM keeps its data in a SQLite file unless ``ARM_DATABASE_URL`` (or the
``DATABASE_URL`` key in arm.yaml) names a database server. The first start
against an empty server database:

1. builds the tables from the models,
2. copies every row from the SQLite file, if that file holds an ARM database,
3. records the current migration revision.

Steps 2 and 3 run in one transaction, so a failed copy leaves the server
database empty and the next start tries again. The SQLite file is only read.
It is never changed or removed, so it stays as the copy to go back to.

The old migrations are not replayed on a server database. They were written
for SQLite and several do not run elsewhere. A server database starts at the
current revision, and migrations added from here on run on every backend.
"""
import json
import logging
import os

from sqlalchemy import Integer, String, create_engine, func, inspect, select, text

from arm.database import db

log = logging.getLogger(__name__)

_VERSION_TABLE = "alembic_version"
_CHUNK = 500


class DatabaseSetupError(RuntimeError):
    """The server database can't be set up as it stands."""


def is_sqlite(db_uri: str) -> bool:
    return db_uri.startswith("sqlite")


def _models_metadata():
    import arm.models  # noqa: F401  (fills db.metadata)
    return db.metadata


def _head_revision(mig_dir: str) -> str:
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    config = Config()
    config.set_main_option("script_location", mig_dir)
    return ScriptDirectory.from_config(config).get_current_head()


def _row_count(conn, table_name: str) -> int:
    quoted = conn.dialect.identifier_preparer.quote(table_name)
    return conn.execute(text(f"SELECT COUNT(*) FROM {quoted}")).scalar() or 0


def needs_setup(db_uri: str) -> bool:
    """True when the server database holds no ARM data yet.

    A database with ARM's tables and no rows counts as empty: that is what
    a start that failed half way leaves behind. A database that holds rows
    but no migration revision was not made by ARM, and is refused.
    """
    known = set(_models_metadata().tables)
    engine = create_engine(db_uri)
    try:
        tables = inspect(engine).get_table_names()
        if not tables:
            return True
        with engine.connect() as conn:
            if _VERSION_TABLE in tables and _row_count(conn, _VERSION_TABLE):
                return False
            foreign = sorted(set(tables) - known)
            if foreign:
                raise DatabaseSetupError(
                    "The database already holds tables that are not ARM's "
                    f"({', '.join(foreign[:5])}). Give ARM a database of its own."
                )
            filled = sorted(t for t in tables if _row_count(conn, t))
            if filled:
                raise DatabaseSetupError(
                    "The database holds ARM tables with rows but no migration "
                    f"revision ({', '.join(filled[:5])}). ARM won't write over it."
                )
        return True
    finally:
        engine.dispose()


def sqlite_source(db_file: str):
    """Return a URL for the SQLite file when it holds an ARM database, else None."""
    if not db_file or not os.path.isfile(db_file):
        return None
    url = "sqlite:///" + db_file
    engine = create_engine(url)
    try:
        tables = inspect(engine).get_table_names()
    finally:
        engine.dispose()
    return url if "job" in tables else None


def _fit(table, row: dict, trimmed: dict) -> dict:
    """Shorten text that is longer than its column.

    SQLite doesn't hold text to the column's length, and a database server does.
    """
    for column in table.columns:
        value = row.get(column.name)
        limit = getattr(column.type, "length", None)
        if isinstance(column.type, String) and limit and isinstance(value, str) and len(value) > limit:
            row[column.name] = value[:limit]
            key = f"{table.name}.{column.name}"
            trimmed[key] = trimmed.get(key, 0) + 1
    return row


def copy_rows(source_url: str, target_conn) -> dict:
    """Copy every row of every ARM table from the SQLite file. Returns rows per table."""
    metadata = _models_metadata()
    counts: dict = {}
    trimmed: dict = {}
    source = create_engine(source_url)
    try:
        source_inspector = inspect(source)
        source_tables = set(source_inspector.get_table_names())
        with source.connect() as source_conn:
            for table in metadata.sorted_tables:
                if table.name == _VERSION_TABLE or table.name not in source_tables:
                    continue
                present = {c["name"] for c in source_inspector.get_columns(table.name)}
                columns = [c for c in table.columns if c.name in present]
                result = source_conn.execute(select(*columns))
                copied = 0
                while True:
                    rows = result.fetchmany(_CHUNK)
                    if not rows:
                        break
                    target_conn.execute(
                        table.insert(),
                        [_fit(table, dict(row._mapping), trimmed) for row in rows],
                    )
                    copied += len(rows)
                counts[table.name] = copied
    finally:
        source.dispose()

    for key, count in sorted(trimmed.items()):
        log.warning(
            "Shortened %d value(s) in %s to fit the column. The SQLite file keeps the full text.",
            count, key,
        )
    _advance_sequences(target_conn, metadata)
    return counts


def _advance_sequences(conn, metadata) -> None:
    """PostgreSQL: move each id sequence past the copied rows.

    Rows copied with their ids don't advance a sequence, so the next
    insert would reuse id 1. MariaDB and MySQL advance by themselves.
    """
    if conn.dialect.name != "postgresql":
        return
    for table in metadata.sorted_tables:
        if table.name == _VERSION_TABLE:
            continue
        keys = list(table.primary_key.columns)
        if len(keys) != 1 or not isinstance(keys[0].type, Integer):
            continue
        key = keys[0]
        highest = conn.execute(select(func.max(key))).scalar()
        if highest is None:
            continue
        conn.execute(
            text("SELECT setval(pg_get_serial_sequence(:table, :column), :value)"),
            {"table": table.name, "column": key.name, "value": highest},
        )


def _seed_defaults(conn) -> None:
    """The rows the SQLite migrations insert into a new database."""
    ui_settings = _models_metadata().tables["ui_settings"]
    conn.execute(ui_settings.insert(), [{
        "id": 1,
        "use_icons": True,
        "save_remote_images": True,
        "bootstrap_skin": "spacelab",
        "language": "en",
        "index_refresh": 2000,
        "database_limit": 200,
        "notify_refresh": 6500,
    }])
    from arm.services.sessions import DEFAULT_SESSIONS
    rip_session = _models_metadata().tables["rip_session"]
    conn.execute(rip_session.insert(), [{
        "name": row["name"],
        "kind": row["kind"],
        "description": row["description"],
        "overrides": json.dumps(row["overrides"], sort_keys=True),
    } for row in DEFAULT_SESSIONS])
    _advance_sequences(conn, _models_metadata())


def setup_server_database(install_path: str, db_uri: str, sqlite_file: str = "") -> dict:
    """Build the schema on an empty server database and fill it.

    Returns the number of rows copied per table, empty when there was no
    SQLite database to copy.
    """
    if is_sqlite(db_uri):
        raise DatabaseSetupError("setup_server_database is for database servers, not SQLite")

    from arm.services.config import check_db_version, path_migrations

    metadata = _models_metadata()
    head = _head_revision(os.path.join(install_path, path_migrations))
    source_url = sqlite_source(sqlite_file)

    if source_url:
        # Bring the SQLite database to the current revision first, so its
        # columns match the models the copy reads with.
        check_db_version(install_path, source_url)

    engine = create_engine(db_uri)
    try:
        metadata.create_all(bind=engine)
        with engine.begin() as conn:
            if source_url:
                log.info("Copying the SQLite database at %s into the database server...", sqlite_file)
                counts = copy_rows(source_url, conn)
            else:
                counts = {}
                _seed_defaults(conn)
            conn.execute(
                metadata.tables[_VERSION_TABLE].insert(), [{"version_num": head}]
            )
    finally:
        engine.dispose()

    if source_url:
        total = sum(counts.values())
        log.info(
            "Copied %d row(s) from %s. The file is left as it was, and ARM no longer reads it.",
            total, sqlite_file,
        )
    else:
        log.info("Created a new ARM database at revision %s.", head)
    return counts


__all__ = [
    "DatabaseSetupError",
    "copy_rows",
    "is_sqlite",
    "needs_setup",
    "setup_server_database",
    "sqlite_source",
]
