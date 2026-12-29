"""ARM's database on a database server (MariaDB, MySQL, PostgreSQL).

These tests run against each server named in ARM_TEST_DATABASE_URLS, a list of
SQLAlchemy URLs separated by spaces. Without it they are skipped, so a plain
``pytest`` run needs no database server. Each URL must name a database the
tests may empty.
"""
import datetime
import os

import pytest
from sqlalchemy import MetaData, create_engine, inspect, select, text

URLS = os.environ.get("ARM_TEST_DATABASE_URLS", "").split()

pytestmark = pytest.mark.skipif(not URLS, reason="ARM_TEST_DATABASE_URLS is not set")


def _install_path():
    import arm.config.config as cfg
    return cfg.arm_config["INSTALLPATH"]


def _head():
    from arm.services.config import path_migrations
    from arm.services.database_setup import _head_revision
    return _head_revision(os.path.join(_install_path(), path_migrations))


def _drop_everything(url):
    engine = create_engine(url)
    try:
        meta = MetaData()
        meta.reflect(bind=engine)
        meta.drop_all(bind=engine)
    finally:
        engine.dispose()


def _scalar(url, sql, **params):
    engine = create_engine(url)
    try:
        with engine.connect() as conn:
            return conn.execute(text(sql), params).scalar()
    finally:
        engine.dispose()


@pytest.fixture(params=URLS or [None], ids=lambda u: (u or "none").split(":", 1)[0])
def server(request):
    """An empty database on one of the servers."""
    url = request.param
    _drop_everything(url)
    yield url
    _drop_everything(url)


@pytest.fixture
def sqlite_file(tmp_path):
    """A SQLite ARM database at the current revision, holding a job with two tracks."""
    from arm.database import db
    from arm_contracts.enums import JobState
    from arm.services.config import check_db_version

    path = str(tmp_path / "arm.db")
    url = "sqlite:///" + path
    check_db_version(_install_path(), url)

    tables = db.metadata.tables
    engine = create_engine(url)
    try:
        with engine.begin() as conn:
            conn.execute(tables["job"].insert(), [{
                "job_id": 41,
                "status": JobState.SUCCESS,
                "title": "Akira",
                "year": "1988",
                "devpath": "/dev/sr1",
                "start_time": datetime.datetime(2026, 12, 29, 20, 15, 30),
                "ejected": True,
            }])
            conn.execute(tables["track"].insert(), [
                {"track_id": 7, "job_id": 41, "track_number": "0", "length": 7464, "ripped": True},
                {"track_id": 9, "job_id": 41, "track_number": "1", "length": 120, "ripped": False},
            ])
            # SQLite keeps text longer than the column allows. A database server refuses it.
            conn.execute(
                text("UPDATE job SET job_length = :value WHERE job_id = 41"),
                {"value": "x" * 40},
            )
    finally:
        engine.dispose()
    return path


def test_a_new_server_database_gets_the_schema_and_its_default_rows(server):
    from arm.services import database_setup

    assert database_setup.needs_setup(server) is True
    counts = database_setup.setup_server_database(_install_path(), server)
    assert counts == {}

    engine = create_engine(server)
    try:
        tables = set(inspect(engine).get_table_names())
    finally:
        engine.dispose()
    assert {"job", "track", "config", "system_drives", "notification_channel"} <= tables
    assert _scalar(server, "SELECT version_num FROM alembic_version") == _head()
    assert _scalar(server, "SELECT COUNT(*) FROM ui_settings") == 1
    from arm.services.sessions import DEFAULT_SESSIONS
    assert _scalar(server, "SELECT COUNT(*) FROM rip_session") == len(DEFAULT_SESSIONS)
    assert _scalar(server, "SELECT kind FROM rip_session WHERE name = 'TV series'") == "series"
    assert database_setup.needs_setup(server) is False


def test_a_server_database_from_before_sessions_is_upgraded_in_place(server, tmp_path, monkeypatch):
    """From here on a server database moves forward through the migrations, so
    each new migration has to run on every server, not only on SQLite."""
    import arm.config.config as cfg
    from arm.services import database_setup
    from arm.services.config import check_db_version
    from arm.services.sessions import DEFAULT_SESSIONS

    monkeypatch.setitem(cfg.arm_config, "DBFILE", str(tmp_path / "no-such.db"))
    database_setup.setup_server_database(_install_path(), server)

    # Put the database back to how the release before sessions left it.
    engine = create_engine(server)
    try:
        with engine.begin() as conn:
            conn.execute(text("DROP TABLE rip_session"))
            conn.execute(text("ALTER TABLE job DROP COLUMN session_id"))
            conn.execute(text("ALTER TABLE system_drives DROP COLUMN session_id"))
            # Columns that later migrations add. The database above was built
            # from today's models, so it already has them.
            conn.execute(text("ALTER TABLE job DROP COLUMN disc_match"))
            conn.execute(text("UPDATE alembic_version SET version_num = 'x9y0z1a2b3'"))
            conn.execute(text(
                "INSERT INTO job (job_id, title, status, guid) VALUES (7, 'kept', 'success', 'guid-7')"))
            conn.execute(text(
                "INSERT INTO system_drives (drive_id, name, description, mount, drive_mode) "
                "VALUES (3, 'Drive', '', '/dev/sr0', 'auto')"))
    finally:
        engine.dispose()

    check_db_version(_install_path(), server)

    assert _scalar(server, "SELECT version_num FROM alembic_version") == _head()
    assert _scalar(server, "SELECT COUNT(*) FROM rip_session") == len(DEFAULT_SESSIONS)
    assert _scalar(server, "SELECT title FROM job WHERE job_id = 7") == "kept"
    assert _scalar(server, "SELECT session_id FROM job WHERE job_id = 7") is None
    assert _scalar(server, "SELECT disc_match FROM job WHERE job_id = 7") is None
    assert _scalar(server, "SELECT mount FROM system_drives WHERE drive_id = 3") == "/dev/sr0"
    assert _scalar(server, "SELECT session_id FROM system_drives WHERE drive_id = 3") is None

    # A session made after the upgrade gets an id after the starting ones.
    engine = create_engine(server)
    try:
        with engine.begin() as conn:
            conn.execute(text(
                "INSERT INTO rip_session (name, description, kind, overrides) VALUES ('Mine', '', 'movie', '{}')"))
    finally:
        engine.dispose()
    assert _scalar(server, "SELECT id FROM rip_session WHERE name = 'Mine'") == len(DEFAULT_SESSIONS) + 1


def test_the_start_up_check_sets_up_a_server_database_once(server, tmp_path, monkeypatch):
    import arm.config.config as cfg
    from arm.services.config import check_db_version

    monkeypatch.setitem(cfg.arm_config, "DBFILE", str(tmp_path / "no-such.db"))
    check_db_version(_install_path(), server)
    assert _scalar(server, "SELECT version_num FROM alembic_version") == _head()

    # A second start finds the database at the current revision and changes nothing.
    check_db_version(_install_path(), server)
    assert _scalar(server, "SELECT COUNT(*) FROM alembic_version") == 1
    assert _scalar(server, "SELECT COUNT(*) FROM ui_settings") == 1


def test_an_existing_sqlite_database_is_copied_across(server, sqlite_file):
    from arm.database import db
    from arm_contracts.enums import JobState
    from arm.services import database_setup

    counts = database_setup.setup_server_database(_install_path(), server, sqlite_file)
    assert counts["job"] == 1
    assert counts["track"] == 2

    tables = db.metadata.tables
    engine = create_engine(server)
    try:
        with engine.connect() as conn:
            job = conn.execute(select(tables["job"]).where(tables["job"].c.job_id == 41)).mappings().one()
            tracks = conn.execute(
                select(tables["track"]).order_by(tables["track"].c.track_id)
            ).mappings().all()
    finally:
        engine.dispose()

    assert job["title"] == "Akira"
    assert job["status"] == JobState.SUCCESS
    assert job["start_time"] == datetime.datetime(2026, 12, 29, 20, 15, 30)
    assert job["ejected"] is True
    assert job["job_length"] == "x" * 12, "text longer than the column is shortened to fit"
    assert [t["track_id"] for t in tracks] == [7, 9]
    assert [t["ripped"] for t in tracks] == [True, False]
    assert _scalar(server, "SELECT version_num FROM alembic_version") == _head()

    # The SQLite file is only read.
    assert _scalar("sqlite:///" + sqlite_file, "SELECT COUNT(*) FROM job") == 1
    assert _scalar("sqlite:///" + sqlite_file, "SELECT LENGTH(job_length) FROM job") == 40


def test_new_rows_get_ids_after_the_copied_ones(server, sqlite_file):
    from arm.database import db
    from arm_contracts.enums import JobState
    from arm.services import database_setup

    database_setup.setup_server_database(_install_path(), server, sqlite_file)

    tables = db.metadata.tables
    engine = create_engine(server)
    try:
        with engine.begin() as conn:
            job_id = conn.execute(
                tables["job"].insert().values(status=JobState.SUCCESS, title="Paprika")
            ).inserted_primary_key[0]
            track_id = conn.execute(
                tables["track"].insert().values(job_id=job_id, track_number="0")
            ).inserted_primary_key[0]
    finally:
        engine.dispose()

    assert job_id == 42
    assert track_id == 10


def test_a_copy_that_fails_leaves_the_server_empty_and_the_next_start_retries(
    server, sqlite_file, monkeypatch,
):
    from arm.services import database_setup

    def boom(*_args, **_kwargs):
        raise RuntimeError("the server went away")

    monkeypatch.setattr(database_setup, "_advance_sequences", boom)
    with pytest.raises(RuntimeError, match="went away"):
        database_setup.setup_server_database(_install_path(), server, sqlite_file)

    assert _scalar(server, "SELECT COUNT(*) FROM job") == 0
    assert _scalar(server, "SELECT COUNT(*) FROM alembic_version") == 0
    assert database_setup.needs_setup(server) is True

    monkeypatch.undo()
    counts = database_setup.setup_server_database(_install_path(), server, sqlite_file)
    assert counts["job"] == 1
    assert database_setup.needs_setup(server) is False


def test_a_database_that_is_not_arms_is_refused(server):
    from arm.services import database_setup

    engine = create_engine(server)
    try:
        with engine.begin() as conn:
            conn.execute(text("CREATE TABLE somebody_elses (id INTEGER PRIMARY KEY)"))
    finally:
        engine.dispose()

    with pytest.raises(database_setup.DatabaseSetupError, match="not ARM's"):
        database_setup.needs_setup(server)


def test_arm_tables_with_rows_but_no_revision_are_not_written_over(server):
    from arm.database import db
    from arm.services import database_setup

    engine = create_engine(server)
    try:
        db.metadata.create_all(bind=engine)
        with engine.begin() as conn:
            conn.execute(text("INSERT INTO ui_settings (id) VALUES (1)"))
    finally:
        engine.dispose()

    with pytest.raises(database_setup.DatabaseSetupError, match="won't write over"):
        database_setup.needs_setup(server)
    assert _scalar(server, "SELECT COUNT(*) FROM ui_settings") == 1
