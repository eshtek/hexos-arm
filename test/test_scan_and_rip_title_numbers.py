"""The scan and the rip number a disc's titles differently.

The scan lists every title (``--minlength=0``) and numbers them 0, 1, 2...
A whole-disc rip runs with ``--minlength=MINLENGTH``. MakeMKV drops the
shorter titles first and numbers what is left from 0 again, so ``_t00.mkv``
holds the first title long enough to keep, not scanned title 0.

The first disc here is a real one: a 4K Blu-ray whose film is scanned title 7
and is saved as ``_t00.mkv``.
"""
import logging
import os
import unittest.mock

import pytest

from arm.database import db
from arm.models.system_drives import SystemDrives
from arm.models.track import Track
from arm.ripper import makemkv

# Scanned title lengths of the real disc, in seconds. Title 7 is the film.
FILM_DISC = [66, 20, 5, 5, 5, 5, 5, 7459, 5, 5, 7, 0, 4, 5]


def _message(text):
    msg = unittest.mock.MagicMock()
    msg.message = text
    del msg.code
    return msg


@pytest.fixture
def disc(app_context, sample_job, tmp_path):
    """A scanned disc. Call it with title lengths; it returns the tracks by number."""
    drive = SystemDrives()
    drive.mount = sample_job.devpath
    drive.job_id_current = sample_job.job_id
    drive.mdisc = 0
    db.session.add(drive)
    sample_job.config.MINLENGTH = "600"
    sample_job.config.MAXLENGTH = "99999"
    sample_job.config.MKV_ARGS = ""
    sample_job.config.RIPMETHOD = "mkv"
    db.session.commit()

    def scan(lengths, name="Disc"):
        sample_job.no_of_titles = len(lengths)
        for number, length in enumerate(lengths):
            db.session.add(Track(sample_job.job_id, str(number), length, "16:9", 23.976, False,
                                 "MakeMKV", f"{name}_t{number:02d}", f"{name}_t{number:02d}.mkv"))
        db.session.commit()
        return {int(t.track_number): t for t in sample_job.tracks}

    return scan


def _rip(job, rawpath, saved, messages=()):
    """Run the rip with a MakeMKV that saves ``saved`` and says ``messages``.

    Returns the commands MakeMKV was run with.
    """
    commands = []

    def fake_run(cmd, _select):
        commands.append(list(cmd))
        for name in saved:
            open(os.path.join(rawpath, name), "w").close()
        yield from (_message(text) for text in messages)

    with unittest.mock.patch.object(makemkv.utils, "get_drive_mode", return_value="auto"), \
         unittest.mock.patch("arm.ripper.identify._wait_for_drive_ready", return_value=True), \
         unittest.mock.patch.object(makemkv, "_apply_drive_rip_speed"), \
         unittest.mock.patch.object(makemkv, "prep_mkv"), \
         unittest.mock.patch.object(makemkv, "_resolve_mdisc"), \
         unittest.mock.patch.object(makemkv, "setup_rawpath", return_value=str(rawpath)), \
         unittest.mock.patch.object(type(job), "build_raw_path", return_value=str(rawpath)), \
         unittest.mock.patch.object(type(job), "eject"), \
         unittest.mock.patch.object(makemkv, "run", side_effect=fake_run):
        makemkv.makemkv(job)
    db.session.expire_all()
    return commands


def _owners(tracks, rawpath):
    """Which scanned title each saved file belongs to."""
    on_disk = set(os.listdir(rawpath))
    return {t.filename: number for number, t in tracks.items() if t.filename in on_disk}


class TestWholeDiscRip:
    def test_the_film_goes_to_the_title_that_is_the_film(self, disc, sample_job, tmp_path):
        tracks = disc(FILM_DISC, name="Akira")

        _rip(sample_job, tmp_path, saved=["Akira_t00.mkv"], messages=[
            "Title #00020.mpls has length of 66 seconds which is less than minimum title length"
            " of 600 seconds and was therefore skipped",
            "File 00800.mpls was added as title #0",
        ])

        assert _owners(tracks, tmp_path) == {"Akira_t00.mkv": 7}
        assert [n for n, t in tracks.items() if t.ripped] == [7]
        assert tracks[7].status == "success"
        assert tracks[7].process is True
        assert tracks[7].skip_reason is None

    def test_a_title_that_was_not_saved_is_marked_skipped_and_has_no_file(self, disc, sample_job, tmp_path):
        tracks = disc(FILM_DISC, name="Akira")

        _rip(sample_job, tmp_path, saved=["Akira_t00.mkv"])

        for number in (0, 1, 13):
            assert tracks[number].ripped is not True
            assert tracks[number].process is False
            assert tracks[number].skip_reason == "too_short"
            assert not tracks[number].filename
        # The name the scan gave is kept, so the title can still be told apart.
        assert tracks[0].orig_filename == "Akira_t00.mkv"
        assert tracks[7].orig_filename == "Akira_t07.mkv"

    def test_episodes_keep_their_order_when_short_titles_sit_between_them(self, disc, sample_job, tmp_path):
        tracks = disc([12, 2640, 2700, 2650, 30, 2710], name="Show")

        _rip(sample_job, tmp_path, saved=[f"Show_t{i:02d}.mkv" for i in range(4)])

        assert _owners(tracks, tmp_path) == {
            "Show_t00.mkv": 1, "Show_t01.mkv": 2, "Show_t02.mkv": 3, "Show_t03.mkv": 5,
        }
        assert [n for n, t in tracks.items() if t.ripped] == [1, 2, 3, 5]

    def test_a_title_that_failed_to_save_does_not_shift_the_ones_after_it(self, disc, sample_job, tmp_path):
        tracks = disc([12, 2640, 2700, 2650, 30, 2710], name="Show")

        _rip(sample_job, tmp_path, saved=["Show_t00.mkv", "Show_t01.mkv", "Show_t03.mkv"])

        assert _owners(tracks, tmp_path) == {"Show_t00.mkv": 1, "Show_t01.mkv": 2, "Show_t03.mkv": 5}
        assert tracks[3].ripped is not True
        assert not tracks[3].filename
        # It was long enough to keep, so it is not a skipped title.
        assert tracks[3].process is True
        assert tracks[3].skip_reason is None

    def test_titles_are_marked_before_the_rip_starts(self, disc, sample_job, tmp_path):
        """Mid-rip, the UI reads these marks to say which titles are being ripped."""
        tracks = disc(FILM_DISC, name="Akira")
        seen = {}

        def during_the_rip(_cmd, _select):
            db.session.expire_all()
            seen.update({n: (t.process, t.skip_reason) for n, t in tracks.items()})
            return iter(())

        with unittest.mock.patch.object(makemkv.utils, "get_drive_mode", return_value="auto"), \
             unittest.mock.patch.object(makemkv, "run", side_effect=during_the_rip):
            makemkv.makemkv_mkv(sample_job, str(tmp_path))

        assert seen[7] == (True, None)
        assert seen[0] == (False, "too_short")
        assert seen[13] == (False, "too_short")

    def test_a_dvd_with_two_long_titles_and_five_short_ones(self, disc, sample_job, tmp_path):
        """The shape of test/fixtures/makemkv_stdout/movie_dvd_5_skipped.txt, a real DVD log.

        MakeMKV calls its titles #1, #1/1 and #2 to #6 there. Those are the
        DVD's own numbers, a third numbering, so they are not read at all.
        """
        tracks = disc([4568, 4036, 21, 249, 188, 50, 60], name="Movie")

        _rip(sample_job, tmp_path, saved=["Movie_t00.mkv", "Movie_t01.mkv"], messages=[
            "Title #1 was added (6 cell(s), 1:16:08)",
            "Title #1/1 was added (6 cell(s), 1:07:16)",
            "Title #2 has length of 21 seconds which is less than minimum title length"
            " of 600 seconds and was therefore skipped",
        ])

        assert _owners(tracks, tmp_path) == {"Movie_t00.mkv": 0, "Movie_t01.mkv": 1}
        assert [n for n, t in tracks.items() if t.process is False] == [2, 3, 4, 5, 6]

    def test_a_title_exactly_as_long_as_the_minimum_is_kept(self, disc, sample_job, tmp_path):
        tracks = disc([600, 599, 601], name="Disc")

        _rip(sample_job, tmp_path, saved=["Disc_t00.mkv", "Disc_t01.mkv"])

        assert _owners(tracks, tmp_path) == {"Disc_t00.mkv": 0, "Disc_t01.mkv": 2}

    def test_titles_are_ordered_by_number_not_by_text(self, disc, sample_job, tmp_path):
        tracks = disc([700] * 12, name="Disc")

        _rip(sample_job, tmp_path, saved=[f"Disc_t{i:02d}.mkv" for i in range(12)])

        assert _owners(tracks, tmp_path) == {f"Disc_t{i:02d}.mkv": i for i in range(12)}

    def test_a_file_no_title_accounts_for_is_left_alone_and_logged(self, disc, sample_job, tmp_path, caplog):
        tracks = disc([700, 12, 800], name="Disc")

        with caplog.at_level(logging.WARNING):
            _rip(sample_job, tmp_path, saved=["Disc_t00.mkv", "Disc_t01.mkv", "Disc_t02.mkv"])

        assert _owners(tracks, tmp_path) == {"Disc_t00.mkv": 0, "Disc_t01.mkv": 2}
        assert "Disc_t02.mkv" in caplog.text
        assert (tmp_path / "Disc_t02.mkv").exists()

    def test_the_whole_disc_is_ripped_in_one_run_with_the_minimum_length(self, disc, sample_job, tmp_path):
        disc(FILM_DISC, name="Akira")

        commands = _rip(sample_job, tmp_path, saved=["Akira_t00.mkv"])

        assert len(commands) == 1
        assert "all" in commands[0]
        assert "--minlength=600" in commands[0]


class TestTitlesTurnedOff:
    """A whole-disc rip saves every title long enough to keep. It can't leave one out."""

    def test_a_title_turned_off_in_review_is_not_ripped(self, disc, sample_job, tmp_path):
        tracks = disc([12, 2640, 2700, 2650], name="Show")
        tracks[2].enabled = False
        db.session.commit()

        commands = _rip(sample_job, tmp_path, saved=[])

        assert [c[-2] for c in commands] == ["1", "3"]
        assert all("all" not in c for c in commands)
        assert tracks[2].ripped is not True
        assert tracks[2].skip_reason == "user_disabled"

    def test_a_short_title_turned_off_does_not_stop_the_whole_disc_rip(self, disc, sample_job, tmp_path):
        tracks = disc([12, 2640, 2700], name="Show")
        tracks[0].enabled = False
        db.session.commit()

        commands = _rip(sample_job, tmp_path, saved=["Show_t00.mkv", "Show_t01.mkv"])

        assert len(commands) == 1 and "all" in commands[0]
        assert _owners(tracks, tmp_path) == {"Show_t00.mkv": 1, "Show_t01.mkv": 2}


class TestOneTitleAtATime:
    def test_a_title_is_asked_for_by_the_number_the_scan_gave_it(self, disc, sample_job, tmp_path):
        """The rip must number titles the way the scan did, or title 7 is some other title."""
        tracks = disc(FILM_DISC, name="Akira")
        sample_job.config.MAXLENGTH = "9000"
        db.session.commit()

        commands = _rip(sample_job, tmp_path, saved=["Akira_t07.mkv"])

        assert len(commands) == 1
        assert commands[0][-2] == "7"
        assert f"--minlength={makemkv.SCAN_MINLENGTH}" in commands[0]
        assert "--minlength=600" not in commands[0]
        assert _owners(tracks, tmp_path) == {"Akira_t07.mkv": 7}
        assert [n for n, t in tracks.items() if t.ripped] == [7]

    def test_the_scan_uses_the_same_minimum_length(self, disc, sample_job):
        disc([700], name="Disc")
        seen = []

        def fake(cmd, _select, timeout=300):
            seen.append(list(cmd))
            return iter(())

        with unittest.mock.patch.object(makemkv, "_run_with_timeout", side_effect=fake):
            list(makemkv.prescan_disc_info(sample_job))

        assert f"--minlength={makemkv.SCAN_MINLENGTH}" in seen[0]
