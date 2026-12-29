"""The title pre-scan must not hold the database, and must stop when it is left early.

Both failures were seen on a real two-drive box: abandoning a job during its
scan answered "database is locked", and the scan's MakeMKV process was then
waited on with no limit.
"""
import sqlite3
import sys
import time
import unittest.mock

import psutil
import pytest

from arm.ripper import makemkv


@pytest.fixture
def file_db_job(tmp_path):
    """A job with one track, in a SQLite file that a second connection can open."""
    from arm.database import db
    from arm.models.config import Config
    from arm.models.job import Job
    from arm.models.system_drives import SystemDrives
    from arm.models.track import Track

    db_file = tmp_path / "arm.db"
    db.dispose()
    db.init_engine(f"sqlite:///{db_file}")
    db.create_all()

    with unittest.mock.patch.object(Job, 'parse_udev'), \
         unittest.mock.patch.object(Job, 'get_pid'):
        job = Job('/dev/sr0')
    job.arm_version = "test"
    job.status = 'ready'
    job.title = "TEST_DISC"
    job.devpath = "/dev/sr0"
    job.disctype = "bluray"
    job.label = "TEST_DISC"
    db.session.add(job)
    db.session.flush()
    db.session.add(Config({'MINLENGTH': '0', 'MAXLENGTH': '99999'}, job.job_id))
    drive = SystemDrives()
    drive.mount = "/dev/sr0"
    drive.job_id_current = job.job_id
    drive.mdisc = 0
    db.session.add(drive)
    db.session.add(Track(
        job_id=job.job_id, track_number="0", length=100, aspect_ratio="16:9", fps=23.976,
        main_feature=False, source="MakeMKV", basename="old", filename="old_t00.mkv",
    ))
    db.session.commit()
    db.session.refresh(job)

    yield job, db_file

    db.session.remove()
    db.dispose()


def test_another_writer_can_use_the_database_while_the_scan_runs(file_db_job):
    """The API abandons jobs, and other drives start jobs, while a scan is running."""
    job, db_file = file_db_job
    wrote = []

    def scan(*_args, **_kwargs):
        # What the API does when a job is abandoned mid-scan: its own
        # connection, a write, a commit. It gives up after half a second.
        other = sqlite3.connect(db_file, timeout=0.5)
        try:
            other.execute("UPDATE job SET stage = 'written during the scan'")
            other.commit()
            wrote.append(True)
        finally:
            other.close()
        return iter(())

    with unittest.mock.patch.object(makemkv, 'prescan_disc_info', side_effect=scan), \
         unittest.mock.patch.object(makemkv, 'prescan_resolve_mdisc', return_value=0):
        makemkv.prescan_track_info(job)

    assert wrote == [True]


def _scan_that_never_ends():
    return [
        sys.executable, "-c",
        "import time\nprint('TCOUNT:1', flush=True)\ntime.sleep(120)\n",
    ]


def test_leaving_the_scan_early_stops_makemkv():
    """A caller that returns after the line it wanted must not wait for the process."""
    started = time.monotonic()
    before = {p.pid for p in psutil.Process().children(recursive=True)}

    messages = makemkv._run_with_timeout(_scan_that_never_ends(), makemkv.OutputType.TCOUNT, timeout=60)
    next(messages)
    child = [p for p in psutil.Process().children(recursive=True) if p.pid not in before]
    assert len(child) == 1
    messages.close()

    assert time.monotonic() - started < 20
    assert not child[0].is_running() or child[0].status() == psutil.STATUS_ZOMBIE


def test_a_stop_request_during_the_scan_stops_makemkv():
    from arm.ripper.utils import RipperStopped

    started = time.monotonic()
    before = {p.pid for p in psutil.Process().children(recursive=True)}
    child = []

    with pytest.raises(RipperStopped):
        for _message in makemkv._run_with_timeout(
            _scan_that_never_ends(), makemkv.OutputType.TCOUNT, timeout=60,
        ):
            child = [p for p in psutil.Process().children(recursive=True) if p.pid not in before]
            raise RipperStopped("Received signal 15")

    assert len(child) == 1
    assert time.monotonic() - started < 20
    assert not child[0].is_running() or child[0].status() == psutil.STATUS_ZOMBIE


def test_a_scan_that_finishes_is_not_reported_as_timed_out():
    """MakeMKV closes its output a moment before it exits. Reading to the end
    of the output is a normal finish, so the process is waited for, not killed."""
    cmd = [
        sys.executable, "-c",
        "import os, time\nprint('TCOUNT:3', flush=True)\nos.close(1)\ntime.sleep(1)\nos._exit(0)\n",
    ]

    messages = list(makemkv._run_with_timeout(cmd, makemkv.OutputType.TCOUNT, timeout=30))

    assert len(messages) == 1
