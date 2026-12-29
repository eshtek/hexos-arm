"""The main feature setting on a disc whose titles were scanned for review.

The rip skips its own scan when the titles are already there, and keeps the
on and off marks as it finds them. Every video disc is scanned for review
first, so the setting has to be applied when that scan ends.
"""
import unittest.mock

import pytest

from arm.database import db
from arm.models.track import Track
from arm.ripper import main as main_mod

# number, seconds, chapters: a film, a longer cut with fewer chapters, and extras.
TITLES = [("0", 90, 1), ("1", 7200, 28), ("2", 7350, 12), ("3", 1500, 6), ("4", 20, 1)]


@pytest.fixture
def scanned(app_context, sample_job):
    """A job whose titles have just been scanned. Returns them by number."""
    sample_job.video_type = "movie"
    sample_job.multi_title = False
    sample_job.config.MAINFEATURE = 1
    sample_job.config.MINLENGTH = "600"
    sample_job.config.MAXLENGTH = "99999"
    for number, seconds, chapters in TITLES:
        track = Track(sample_job.job_id, number, seconds, "16:9", 23.976, False,
                      "MakeMKV", f"t{number}", f"Film_t{int(number):02d}.mkv")
        track.chapters = chapters
        track.filesize = seconds * 5_000_000
        db.session.add(track)
    db.session.commit()
    return {t.track_number: t for t in sample_job.tracks}


def _on(tracks):
    return sorted(number for number, t in tracks.items() if t.enabled)


def test_only_the_main_feature_is_left_on(scanned, sample_job):
    main_mod.mark_scanned_tracks(sample_job)
    db.session.commit()

    assert _on(scanned) == ["1"]


def test_with_the_setting_off_every_title_is_on(scanned, sample_job):
    sample_job.config.MAINFEATURE = 0
    for track in scanned.values():
        track.enabled = False

    main_mod.mark_scanned_tracks(sample_job)

    assert _on(scanned) == ["0", "1", "2", "3", "4"]


@pytest.mark.parametrize("video_type, multi_title", [("series", False), ("unknown", False), ("movie", True)])
def test_a_disc_that_is_not_one_film_keeps_every_title(scanned, sample_job, video_type, multi_title):
    sample_job.video_type = video_type
    sample_job.multi_title = multi_title

    main_mod.mark_scanned_tracks(sample_job)

    assert _on(scanned) == ["0", "1", "2", "3", "4"]


def test_short_titles_are_still_marked_as_skipped(scanned, sample_job):
    main_mod.mark_scanned_tracks(sample_job)

    assert scanned["0"].process is False and scanned["0"].skip_reason == "too_short"
    assert scanned["4"].process is False and scanned["4"].skip_reason == "too_short"
    assert scanned["1"].process is not False


def test_a_setting_that_was_never_set_counts_as_off(scanned, sample_job):
    sample_job.config.MAINFEATURE = None

    main_mod.mark_scanned_tracks(sample_job)

    assert _on(scanned) == ["0", "1", "2", "3", "4"]


def test_the_rip_then_takes_only_the_main_feature(scanned, sample_job, tmp_path):
    """End to end with the rip: the other long titles are not ripped."""
    from arm.models.system_drives import SystemDrives
    from arm.ripper import makemkv

    drive = SystemDrives()
    drive.mount = sample_job.devpath
    drive.job_id_current = sample_job.job_id
    drive.mdisc = 0
    db.session.add(drive)
    sample_job.config.MKV_ARGS = ""
    main_mod.mark_scanned_tracks(sample_job)
    db.session.commit()
    commands = []

    def fake_run(cmd, _select):
        commands.append(list(cmd))
        return iter(())

    with unittest.mock.patch.object(makemkv.utils, "get_drive_mode", return_value="auto"), \
         unittest.mock.patch.object(makemkv, "run", side_effect=fake_run):
        makemkv.makemkv_mkv(sample_job, str(tmp_path))

    assert [c[-2] for c in commands] == ["1"]
