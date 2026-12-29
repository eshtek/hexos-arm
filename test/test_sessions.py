"""Ripping sessions: what they may set, when they apply, the API, and the migration."""
import json
import os
import unittest.mock

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config as AlembicConfig
from fastapi.testclient import TestClient

from arm.services import sessions

_MIGRATIONS_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'arm', 'migrations')


@pytest.fixture
def client(app_context):
    from arm.app import app
    with TestClient(app, raise_server_exceptions=True) as client:
        yield client


def _make_session(name="Films", kind="movie", overrides=None, description=""):
    from arm.database import db
    from arm.models.rip_session import RipSession

    session = RipSession(name=name, kind=kind, description=description, overrides=overrides or {})
    db.session.add(session)
    db.session.commit()
    return session


def _make_drive(mount="/dev/sr0", session_id=None):
    from arm.database import db
    from arm.models.system_drives import SystemDrives

    drive = SystemDrives()
    drive.mount = mount
    drive.stale = False
    drive.session_id = session_id
    db.session.add(drive)
    db.session.commit()
    return drive


# ---------------------------------------------------------------------------
# What a session may hold
# ---------------------------------------------------------------------------

class TestCleanSession:
    def test_a_full_session_is_cleaned(self):
        cleaned = sessions.clean_session({
            "name": "  Films  ", "kind": "MOVIE", "description": " main film only ",
            "overrides": {"MAINFEATURE": True, "MINLENGTH": "900", "RIPMETHOD": "MKV", "MAXLENGTH": None},
        })
        assert cleaned == {
            "name": "Films", "kind": "movie", "description": "main film only",
            "overrides": {"MAINFEATURE": True, "MINLENGTH": 900, "RIPMETHOD": "mkv"},
        }

    @pytest.mark.parametrize("body, message", [
        ({"kind": "movie"}, "needs a name"),
        ({"name": "   ", "kind": "movie"}, "needs a name"),
        ({"name": "x" * 101, "kind": "movie"}, "100 characters"),
        ({"name": "A", "kind": "movie", "description": "d" * 256}, "255 characters"),
        ({"name": "A"}, "kind must be one of"),
        ({"name": "A", "kind": "podcast"}, "kind must be one of"),
        ({"name": "A", "kind": "movie", "overrides": []}, "must be an object"),
        ({"name": "A", "kind": "movie", "overrides": {"DBFILE": "/tmp/x"}}, "not a setting a session can change"),
        ({"name": "A", "kind": "movie", "overrides": {"COMPLETED_PATH": "/"}}, "not a setting a session can change"),
        ({"name": "A", "kind": "music", "overrides": {"MAINFEATURE": True}}, "does not apply to a Music session"),
        ({"name": "A", "kind": "movie", "overrides": {"AUDIO_FORMAT": "flac"}}, "does not apply to a Movie session"),
        ({"name": "A", "kind": "movie", "overrides": {"MAINFEATURE": "yes"}}, "MAINFEATURE must be true or false"),
        ({"name": "A", "kind": "movie", "overrides": {"MAINFEATURE": 1}}, "MAINFEATURE must be true or false"),
        ({"name": "A", "kind": "movie", "overrides": {"MINLENGTH": -1}}, "MINLENGTH must be a whole number"),
        ({"name": "A", "kind": "movie", "overrides": {"MINLENGTH": "ten"}}, "MINLENGTH must be a whole number"),
        ({"name": "A", "kind": "movie", "overrides": {"MINLENGTH": True}}, "MINLENGTH must be a whole number"),
        ({"name": "A", "kind": "movie", "overrides": {"MINLENGTH": 1.5}}, "MINLENGTH must be a whole number"),
        ({"name": "A", "kind": "movie", "overrides": {"MAXLENGTH": 100000}}, "MAXLENGTH must be a whole number"),
        ({"name": "A", "kind": "movie", "overrides": {"MINLENGTH": 900, "MAXLENGTH": 600}}, "must not be greater"),
        ({"name": "A", "kind": "movie", "overrides": {"RIPMETHOD": "dd"}}, "RIPMETHOD must be one of"),
        ({"name": "A", "kind": "music", "overrides": {"AUDIO_FORMAT": "wma"}}, "AUDIO_FORMAT must be one of"),
        ("not an object", "Expected an object"),
    ])
    def test_a_bad_session_is_refused(self, body, message):
        with pytest.raises(sessions.SessionError, match=message):
            sessions.clean_session(body)

    def test_an_update_keeps_what_the_body_leaves_out(self):
        existing = {"name": "Films", "kind": "movie", "description": "old", "overrides": {"MAINFEATURE": True}}
        cleaned = sessions.clean_session({"description": "new"}, existing=existing)
        assert cleaned == {"name": "Films", "kind": "movie", "description": "new", "overrides": {"MAINFEATURE": True}}

    def test_changing_the_kind_rechecks_the_settings_already_saved(self):
        existing = {"name": "Films", "kind": "movie", "description": "", "overrides": {"MAINFEATURE": True}}
        with pytest.raises(sessions.SessionError, match="does not apply to a Music session"):
            sessions.clean_session({"kind": "music"}, existing=existing)

    def test_every_setting_is_a_column_the_job_config_has(self):
        from arm.models.config import Config
        for key in sessions.OVERRIDE_FIELDS:
            assert hasattr(Config, key), key

    def test_the_starting_sessions_are_all_valid(self):
        names = set()
        for row in sessions.DEFAULT_SESSIONS:
            cleaned = sessions.clean_session(row)
            assert cleaned["overrides"] == row["overrides"]
            names.add(cleaned["name"])
        assert len(names) == len(sessions.DEFAULT_SESSIONS)
        assert {row["kind"] for row in sessions.DEFAULT_SESSIONS} == set(sessions.ALL_KINDS)

    def test_options_describe_every_kind_and_setting(self):
        options = sessions.options()
        assert [k["kind"] for k in options["kinds"]] == list(sessions.ALL_KINDS)
        assert {f["key"] for f in options["fields"]} == set(sessions.OVERRIDE_FIELDS)
        for field in options["fields"]:
            assert "check" not in field
            assert field["label"]
            json.dumps(field)


# ---------------------------------------------------------------------------
# When a session applies
# ---------------------------------------------------------------------------

class TestSessionApplies:
    @pytest.mark.parametrize("kind, disctype, expected", [
        ("movie", "dvd", True), ("movie", "bluray", True), ("movie", "bluray4k", True),
        ("movie", "music", False), ("movie", "data", False), ("movie", "unknown", False), ("movie", None, False),
        ("series", "bluray", True), ("series", "music", False),
        ("home_movie", "dvd", True), ("home_movie", "data", False),
        ("music", "music", True), ("music", "dvd", False), ("music", "data", False),
        ("iso", "dvd", True), ("iso", "bluray4k", True), ("iso", "data", True), ("iso", "music", False),
        ("nonsense", "dvd", False),
    ])
    def test_by_kind_and_disc_type(self, kind, disctype, expected):
        assert sessions.session_applies(kind, disctype) is expected


class TestApplyToJob:
    def _apply(self, sample_job, kind, overrides=None, disctype="bluray"):
        from arm.ripper.utils import database_updater

        session = _make_session(kind=kind, overrides=overrides)
        sample_job.disctype = disctype
        sample_job.video_type = "unknown"
        sample_job.multi_title = False
        return sessions.apply_to_job(sample_job, session, database_updater), session

    def test_no_session_changes_nothing(self, sample_job):
        updater = unittest.mock.MagicMock()
        assert sessions.apply_to_job(sample_job, None, updater) is False
        updater.assert_not_called()

    def test_a_movie_session_makes_the_disc_a_movie_and_sets_its_settings(self, app_context, sample_job):
        applied, _ = self._apply(sample_job, "movie", {"MAINFEATURE": True, "MINLENGTH": 900})
        _, db = app_context
        db.session.refresh(sample_job)

        assert applied is True
        assert sample_job.video_type == "movie"
        assert sample_job.disctype == "bluray"
        assert sample_job.config.MAINFEATURE is True
        assert sample_job.config.MINLENGTH == "900"

    def test_a_series_session_rips_each_episode_as_its_own_title(self, app_context, sample_job):
        applied, _ = self._apply(sample_job, "series", {"GROUP_TV_DISCS_UNDER_SERIES": True})
        _, db = app_context
        db.session.refresh(sample_job)

        assert applied is True
        assert sample_job.video_type == "series"
        assert sample_job.multi_title is True
        assert sample_job.config.GROUP_TV_DISCS_UNDER_SERIES is True

    def test_a_disc_image_session_sends_a_video_disc_down_the_data_path(self, app_context, sample_job):
        applied, _ = self._apply(sample_job, "iso", disctype="bluray4k")
        _, db = app_context
        db.session.refresh(sample_job)

        assert applied is True
        assert sample_job.disctype == "data"

    def test_a_home_movie_session_leaves_the_type_alone(self, app_context, sample_job):
        applied, _ = self._apply(sample_job, "home_movie", {"MINLENGTH": 0}, disctype="dvd")
        _, db = app_context
        db.session.refresh(sample_job)

        assert applied is True
        assert sample_job.video_type == "unknown"
        assert sample_job.disctype == "dvd"
        assert sample_job.config.MINLENGTH == "0"

    @pytest.mark.parametrize("kind, overrides, disctype", [
        ("movie", {"MAINFEATURE": True, "MANUAL_WAIT": False}, "music"),
        ("movie", {"MAINFEATURE": True}, "data"),
        ("music", {"AUDIO_FORMAT": "mp3", "MANUAL_WAIT": False}, "bluray"),
        ("iso", {"MANUAL_WAIT": False}, "music"),
    ])
    def test_a_disc_the_session_is_not_for_is_left_to_rip_automatically(
        self, app_context, sample_job, kind, overrides, disctype,
    ):
        _, db = app_context
        sample_job.config.MAINFEATURE = False
        sample_job.config.MANUAL_WAIT = True
        sample_job.config.AUDIO_FORMAT = "flac"
        db.session.commit()

        applied, _ = self._apply(sample_job, kind, overrides, disctype=disctype)
        db.session.refresh(sample_job)

        assert applied is False
        assert sample_job.disctype == disctype
        assert sample_job.video_type == "unknown"
        assert sample_job.config.MAINFEATURE is False
        assert sample_job.config.MANUAL_WAIT is True
        assert sample_job.config.AUDIO_FORMAT == "flac"

    def test_lengths_are_handed_to_the_job_config_as_text(self, app_context):
        """Config keeps MINLENGTH and MAXLENGTH in text columns. Everything else keeps its type."""
        session = _make_session(kind="movie", overrides={"MINLENGTH": 900, "MAXLENGTH": 7200, "MAINFEATURE": True})
        assert sessions.config_values(session) == {"MINLENGTH": "900", "MAXLENGTH": "7200", "MAINFEATURE": True}

    def test_a_setting_this_version_does_not_know_is_left_out(self, app_context, sample_job):
        session = _make_session(kind="movie")
        session.overrides = json.dumps({"MAINFEATURE": True, "FROM_ANOTHER_VERSION": 1})
        assert sessions.config_values(session) == {"MAINFEATURE": True}

    def test_settings_that_are_not_json_count_as_none(self, app_context):
        session = _make_session(kind="movie")
        session.overrides = "not json"
        assert session.get_overrides() == {}
        session.overrides = "[1, 2]"
        assert session.get_overrides() == {}


class TestBeforeIdentification:
    @pytest.mark.parametrize("kind, disctype, expected", [
        ("movie", "bluray", "movie"), ("series", "dvd", "series"),
        ("movie", "unknown", "movie"), ("series", None, "series"),
        ("movie", "music", None), ("home_movie", "dvd", None), ("iso", "dvd", None), ("music", "music", None),
    ])
    def test_movie_and_series_sessions_tell_the_lookup_which_type_to_prefer(
        self, app_context, sample_job, kind, disctype, expected,
    ):
        session = _make_session(kind=kind)
        sample_job.disctype = disctype
        sample_job.video_type_auto = None

        sessions.hint_video_type(sample_job, session)

        assert sample_job.video_type_auto == expected

    @pytest.mark.parametrize("kind, disctype, expected", [
        ("home_movie", "dvd", True), ("iso", "bluray", True),
        ("home_movie", "music", False), ("movie", "dvd", False), ("series", "dvd", False),
    ])
    def test_which_sessions_skip_the_title_lookup(self, app_context, sample_job, kind, disctype, expected):
        session = _make_session(kind=kind)
        sample_job.disctype = disctype
        assert sessions.skips_title_lookup(sample_job, session) is expected

    def test_no_session_does_not_skip_the_lookup(self, sample_job):
        assert sessions.skips_title_lookup(sample_job, None) is False
        sessions.hint_video_type(sample_job, None)

    def test_the_job_remembers_its_session(self, app_context, sample_job):
        _, db = app_context
        session = _make_session(kind="series")
        assert sessions.session_for_job(sample_job) is None

        sample_job.session_id = session.id
        db.session.commit()
        assert sessions.session_for_job(sample_job).name == "Films"

    def test_a_deleted_session_is_no_session(self, app_context, sample_job):
        sample_job.session_id = 4242
        assert sessions.session_for_job(sample_job) is None

    @pytest.mark.parametrize("value", [True, "3", unittest.mock.MagicMock()])
    def test_a_session_id_that_is_not_a_number_is_no_session(self, sample_job, value):
        job = unittest.mock.MagicMock()
        job.session_id = value
        assert sessions.session_for_job(job) is None

    def test_identify_uses_the_label_and_skips_the_lookup_for_a_home_movie(self, app_context, sample_job):
        from arm.ripper import identify

        _, db = app_context
        session = _make_session(kind="home_movie")
        sample_job.session_id = session.id
        sample_job.disctype = "dvd"
        sample_job.label = "SUMMER_2009"
        sample_job.title = None
        sample_job.mountpoint = "/mnt/dev/sr0"
        db.session.commit()

        with unittest.mock.patch.object(identify, 'check_mount', return_value=True), \
             unittest.mock.patch.object(sample_job, 'get_disc_type'), \
             unittest.mock.patch.object(identify.utils, 'find_file', return_value=False), \
             unittest.mock.patch.object(identify, 'resolve_disc_label'), \
             unittest.mock.patch.object(identify, '_identify_video_title') as lookup, \
             unittest.mock.patch.object(identify.subprocess, 'run'), \
             unittest.mock.patch.dict(identify.cfg.arm_config, {"GET_VIDEO_TITLE": True}):
            identify.identify(sample_job)

        lookup.assert_not_called()
        assert sample_job.title == "Summer 2009"

    def test_identify_still_looks_up_a_disc_on_a_movie_session(self, app_context, sample_job):
        from arm.ripper import identify

        _, db = app_context
        session = _make_session(kind="movie")
        sample_job.session_id = session.id
        sample_job.disctype = "dvd"
        sample_job.mountpoint = "/mnt/dev/sr0"
        db.session.commit()

        with unittest.mock.patch.object(identify, 'check_mount', return_value=True), \
             unittest.mock.patch.object(sample_job, 'get_disc_type'), \
             unittest.mock.patch.object(identify.utils, 'find_file', return_value=False), \
             unittest.mock.patch.object(identify, '_identify_video_title') as lookup, \
             unittest.mock.patch.object(identify.subprocess, 'run'), \
             unittest.mock.patch.dict(identify.cfg.arm_config, {"GET_VIDEO_TITLE": True}):
            identify.identify(sample_job)

        lookup.assert_called_once_with(sample_job)


# ---------------------------------------------------------------------------
# API
# ---------------------------------------------------------------------------

class TestSessionsApi:
    def test_list_is_empty_on_a_database_built_from_the_models(self, client):
        assert client.get('/api/v1/sessions').json() == {"sessions": []}

    def test_options(self, client):
        data = client.get('/api/v1/sessions/options').json()
        assert [k["kind"] for k in data["kinds"]] == list(sessions.ALL_KINDS)
        assert any(f["key"] == "MAINFEATURE" for f in data["fields"])

    def test_create_list_update_delete(self, client):
        created = client.post('/api/v1/sessions', json={
            "name": "Films", "kind": "movie", "overrides": {"MAINFEATURE": True},
        })
        assert created.status_code == 200
        session = created.json()["session"]
        assert session["name"] == "Films"
        assert session["kind_label"] == "Movie"
        assert session["overrides"] == {"MAINFEATURE": True}

        listed = client.get('/api/v1/sessions').json()["sessions"]
        assert [s["name"] for s in listed] == ["Films"]
        assert listed[0]["drive_count"] == 0

        updated = client.patch(f"/api/v1/sessions/{session['id']}", json={"overrides": {"MINLENGTH": 1200}})
        assert updated.status_code == 200
        assert updated.json()["session"]["overrides"] == {"MINLENGTH": 1200}
        assert updated.json()["session"]["name"] == "Films"

        deleted = client.delete(f"/api/v1/sessions/{session['id']}")
        assert deleted.json() == {"success": True, "session_id": session["id"], "drives_reset": 0}
        assert client.get('/api/v1/sessions').json() == {"sessions": []}

    def test_a_bad_session_is_refused_with_the_reason(self, client):
        response = client.post(
            '/api/v1/sessions', json={"name": "A", "kind": "music", "overrides": {"MAINFEATURE": True}})
        assert response.status_code == 400
        assert "does not apply to a Music session" in response.json()["error"]
        assert client.get('/api/v1/sessions').json() == {"sessions": []}

    def test_two_sessions_cannot_share_a_name(self, client, app_context):
        first = _make_session(name="Films")
        second = _make_session(name="Shows", kind="series")

        assert client.post('/api/v1/sessions', json={"name": "films", "kind": "movie"}).status_code == 409
        assert client.patch(f'/api/v1/sessions/{second.id}', json={"name": "FILMS"}).status_code == 409
        # Saving a session under its own name is not a clash.
        same_name = client.patch(f'/api/v1/sessions/{first.id}', json={"name": "Films", "description": "x"})
        assert same_name.status_code == 200

    def test_unknown_session(self, client):
        assert client.patch('/api/v1/sessions/99', json={"name": "x"}).status_code == 404
        assert client.delete('/api/v1/sessions/99').status_code == 404

    def test_an_empty_update_is_refused(self, client, app_context):
        session = _make_session()
        assert client.patch(f'/api/v1/sessions/{session.id}', json={}).status_code == 400

    def test_a_drive_can_be_set_to_a_session_and_back_to_automatic(self, client, app_context):
        _, db = app_context
        session = _make_session(name="Shows", kind="series")
        drive = _make_drive()

        response = client.patch(f'/api/v1/drives/{drive.drive_id}', json={"session_id": session.id})
        assert response.status_code == 200
        db.session.refresh(drive)
        assert drive.session_id == session.id

        listed = client.get('/api/v1/drives').json()["drives"]
        assert listed[0]["session_id"] == session.id
        assert listed[0]["session_name"] == "Shows"
        assert client.get('/api/v1/sessions').json()["sessions"][0]["drive_count"] == 1

        response = client.patch(f'/api/v1/drives/{drive.drive_id}', json={"session_id": None})
        assert response.status_code == 200
        db.session.refresh(drive)
        assert drive.session_id is None
        assert client.get('/api/v1/drives').json()["drives"][0]["session_name"] is None

    @pytest.mark.parametrize("value", [9999, "1", True, 1.5])
    def test_a_drive_cannot_be_set_to_a_session_that_is_not_there(self, client, app_context, value):
        _, db = app_context
        _make_session()
        drive = _make_drive()

        response = client.patch(f'/api/v1/drives/{drive.drive_id}', json={"session_id": value})

        assert response.status_code == 400
        db.session.refresh(drive)
        assert drive.session_id is None

    def test_deleting_a_session_sets_its_drives_back_to_automatic(self, client, app_context):
        _, db = app_context
        session = _make_session()
        other = _make_session(name="Shows", kind="series")
        on_it = _make_drive("/dev/sr0", session.id)
        also_on_it = _make_drive("/dev/sr1", session.id)
        elsewhere = _make_drive("/dev/sr2", other.id)

        response = client.delete(f'/api/v1/sessions/{session.id}')

        assert response.json()["drives_reset"] == 2
        for drive in (on_it, also_on_it, elsewhere):
            db.session.refresh(drive)
        assert on_it.session_id is None
        assert also_on_it.session_id is None
        assert elsewhere.session_id == other.id


# ---------------------------------------------------------------------------
# Migration
# ---------------------------------------------------------------------------

def _alembic(db_path):
    cfg = AlembicConfig()
    cfg.set_main_option('script_location', _MIGRATIONS_DIR)
    cfg.set_main_option('sqlalchemy.url', f'sqlite:///{db_path}')
    return cfg


class TestMigration:
    def test_the_migration_adds_the_table_the_columns_and_the_starting_sessions(self, tmp_path):
        db_path = str(tmp_path / "arm.db")
        command.upgrade(_alembic(db_path), "head")

        engine = sa.create_engine(f"sqlite:///{db_path}")
        inspector = sa.inspect(engine)
        assert "session_id" in {c["name"] for c in inspector.get_columns("system_drives")}
        assert "session_id" in {c["name"] for c in inspector.get_columns("job")}
        with engine.connect() as conn:
            rows = conn.execute(sa.text("SELECT name, kind, description, overrides FROM rip_session ORDER BY id")).all()
        engine.dispose()

        migrated = [
            {"name": name, "kind": kind, "description": description, "overrides": json.loads(overrides)}
            for name, kind, description, overrides in rows
        ]
        assert migrated == [dict(row) for row in sessions.DEFAULT_SESSIONS]

    def test_a_drive_and_its_jobs_keep_their_rows_through_the_migration(self, tmp_path):
        db_path = str(tmp_path / "arm.db")
        cfg = _alembic(db_path)
        command.upgrade(cfg, "x9y0z1a2b3")
        engine = sa.create_engine(f"sqlite:///{db_path}")
        with engine.connect() as conn:
            conn.execute(sa.text(
                "INSERT INTO job (job_id, title, status, guid) VALUES (7, 'kept', 'success', 'guid-7')"))
            conn.execute(sa.text("INSERT INTO system_drives (drive_id, name, description, mount, drive_mode) "
                                 "VALUES (3, 'Drive', '', '/dev/sr0', 'auto')"))
            conn.commit()

        command.upgrade(cfg, "head")

        with engine.connect() as conn:
            assert conn.execute(sa.text("SELECT title, session_id FROM job WHERE job_id = 7")).one() == ("kept", None)
            assert conn.execute(
                sa.text("SELECT mount, session_id FROM system_drives WHERE drive_id = 3")).one() == ("/dev/sr0", None)
        engine.dispose()

    def test_the_migration_can_be_undone(self, tmp_path):
        db_path = str(tmp_path / "arm.db")
        cfg = _alembic(db_path)
        command.upgrade(cfg, "head")
        command.downgrade(cfg, "x9y0z1a2b3")

        engine = sa.create_engine(f"sqlite:///{db_path}")
        inspector = sa.inspect(engine)
        assert "rip_session" not in inspector.get_table_names()
        assert "session_id" not in {c["name"] for c in inspector.get_columns("job")}
        engine.dispose()

    def test_the_models_and_the_migrations_agree_on_the_new_columns(self, tmp_path):
        """A server database is built from the models, a SQLite one from the migrations."""
        from arm.database import db
        import arm.models  # noqa: F401

        db_path = str(tmp_path / "arm.db")
        command.upgrade(_alembic(db_path), "head")
        engine = sa.create_engine(f"sqlite:///{db_path}")
        migrated = {c["name"]: c for c in sa.inspect(engine).get_columns("rip_session")}
        engine.dispose()

        model = db.metadata.tables["rip_session"]
        assert set(migrated) == {c.name for c in model.columns}
        for column in model.columns:
            assert migrated[column.name]["nullable"] == column.nullable, column.name
