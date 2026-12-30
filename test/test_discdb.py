"""Identifying a disc with TheDiscDB.

The fixtures in test/fixtures/thediscdb are TheDiscDB's real answers for
three discs, with each title's stream list left out:

- fallout-s1d1-uhd.discid.json: a TV disc whose three episodes sit on the
  disc in reverse order, with a commentary copy and three playlist copies.
- akira-uhd.discid.json: a film on a 4K disc, title 7 of 14.
- akira-bluray.dischash.json: the same film's Blu-ray, known by content hash only.

The data is TheDiscDB's (https://github.com/TheDiscDb/data, MIT licence).
"""
import hashlib
import json
import os
import struct
import unittest.mock

import pytest
import requests
import sqlalchemy as sa
from alembic import command
from alembic.config import Config as AlembicConfig

from arm.database import db
from arm.models.track import Track
from arm.ripper import identify as identify_mod
from arm.ripper import main as main_mod
from arm.services import discdb

FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures", "thediscdb")


def _fixture(name):
    with open(os.path.join(FIXTURES, name)) as handle:
        return json.load(handle)


FALLOUT = _fixture("fallout-s1d1-uhd.discid.json")
AKIRA = _fixture("akira-uhd.discid.json")
AKIRA_BLURAY = _fixture("akira-bluray.dischash.json")


def _write(root, relative, content=b""):
    path = os.path.join(root, *relative.split("/"))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as handle:
        handle.write(content)
    return path


# -- Fingerprints -----------------------------------------------------------

class TestContentHash:
    """The expected values are TheDiscDB's own frozen test vectors."""

    @pytest.mark.parametrize("sizes, expected", [
        ([0], "7DEA362B3FAC8E00956A4952A3D4F474"),
        ([1], "33CDECCCCEBE80329F1FDBEE7F5874CB"),
        ([1, 2], "CA57733A518406F3197F92EC197B0A0A"),
        ([2, 1], "B3FE775066BFA282320DDE52390FED36"),
    ])
    def test_small_files(self, tmp_path, sizes, expected):
        for number, size in enumerate(sizes):
            _write(tmp_path, f"BDMV/STREAM/{number:05d}.m2ts", b"x" * size)

        assert discdb.content_hash(str(tmp_path)) == expected

    def test_sizes_past_four_gigabytes(self, tmp_path):
        sizes = [0, 1, 2147483647, 2147483648, 4294967296, 9223372036854775807]
        for number in range(len(sizes)):
            _write(tmp_path, f"BDMV/STREAM/{number:05d}.m2ts")

        with unittest.mock.patch.object(
            discdb.os.path, "getsize", side_effect=lambda p: sizes[int(os.path.basename(p)[:5])],
        ):
            assert discdb.content_hash(str(tmp_path)) == "A4EFBA1C9ADD964CD6C64EA8B055CD47"

    def test_files_go_in_name_order_whatever_order_the_folder_lists_them(self, tmp_path):
        _write(tmp_path, "BDMV/STREAM/00002.m2ts", b"xx")
        _write(tmp_path, "BDMV/STREAM/00001.m2ts", b"x")

        real_listdir = os.listdir

        def backwards(folder):
            return sorted(real_listdir(folder), reverse=True)

        with unittest.mock.patch.object(discdb.os, "listdir", side_effect=backwards):
            assert discdb.content_hash(str(tmp_path)) == "CA57733A518406F3197F92EC197B0A0A"

    def test_only_stream_files_directly_in_the_stream_folder_count(self, tmp_path):
        _write(tmp_path, "BDMV/STREAM/00001.m2ts", b"x")
        _write(tmp_path, "BDMV/STREAM/00002.M2TS", b"xx")
        _write(tmp_path, "BDMV/STREAM/notes.txt", b"xxx")
        _write(tmp_path, "BDMV/STREAM/SSIF/00003.m2ts", b"xxxx")
        _write(tmp_path, "BDMV/PLAYLIST/00800.mpls", b"xxxxx")

        assert discdb.content_hash(str(tmp_path)) == "CA57733A518406F3197F92EC197B0A0A"

    def test_a_dvd_hashes_every_file_in_video_ts(self, tmp_path):
        _write(tmp_path, "VIDEO_TS/VIDEO_TS.IFO", b"x")
        _write(tmp_path, "VIDEO_TS/VTS_01_1.VOB", b"xx")

        assert discdb.content_hash(str(tmp_path)) == "CA57733A518406F3197F92EC197B0A0A"

    def test_a_folder_inside_video_ts_is_not_a_file(self, tmp_path):
        _write(tmp_path, "VIDEO_TS/VIDEO_TS.IFO", b"x")
        _write(tmp_path, "VIDEO_TS/VTS_01_1.VOB", b"xx")
        os.makedirs(tmp_path / "VIDEO_TS" / "EXTRA")

        assert discdb.content_hash(str(tmp_path)) == "CA57733A518406F3197F92EC197B0A0A"

    def test_a_stream_folder_with_no_stream_files_has_none(self, tmp_path):
        _write(tmp_path, "BDMV/STREAM/notes.txt", b"x")

        assert discdb.content_hash(str(tmp_path)) is None

    def test_a_folder_that_is_not_a_video_disc_has_none(self, tmp_path):
        _write(tmp_path, "photos/one.jpg", b"x")

        assert discdb.content_hash(str(tmp_path)) is None


class TestDiscId:
    def test_a_bluray_id_is_the_sha1_of_its_unit_key_file(self, tmp_path):
        _write(tmp_path, "AACS/Unit_Key_RO.inf", b"unit key bytes")

        assert discdb.aacs_disc_id(str(tmp_path)) == hashlib.sha1(b"unit key bytes").hexdigest().upper()

    def test_the_duplicate_copy_is_used_when_the_first_is_missing(self, tmp_path):
        _write(tmp_path, "AACS/DUPLICATE/Unit_Key_RO.inf", b"copy")

        assert discdb.aacs_disc_id(str(tmp_path)) == hashlib.sha1(b"copy").hexdigest().upper()

    def test_names_are_found_whatever_case_the_mount_shows(self, tmp_path):
        _write(tmp_path, "aacs/unit_key_ro.inf", b"lower")

        assert discdb.aacs_disc_id(str(tmp_path)) == hashlib.sha1(b"lower").hexdigest().upper()

    def test_a_disc_with_no_unit_key_file_has_no_bluray_id(self, tmp_path):
        _write(tmp_path, "BDMV/index.bdmv")

        assert discdb.aacs_disc_id(str(tmp_path)) is None

    @staticmethod
    def _video_ts_ifo(title_sets):
        return bytes(0x3E) + struct.pack(">H", title_sets) + b"rest of the file"

    def test_a_dvd_id_covers_the_main_ifo_and_one_per_title_set(self, tmp_path):
        main = self._video_ts_ifo(2)
        _write(tmp_path, "VIDEO_TS/VIDEO_TS.IFO", main)
        _write(tmp_path, "VIDEO_TS/VTS_01_0.IFO", b"one")
        _write(tmp_path, "VIDEO_TS/VTS_02_0.IFO", b"two")
        _write(tmp_path, "VIDEO_TS/VTS_03_0.IFO", b"not counted")

        assert discdb.dvd_disc_id(str(tmp_path)) == hashlib.md5(main + b"one" + b"two").hexdigest().upper()

    def test_a_missing_title_set_file_is_skipped(self, tmp_path):
        main = self._video_ts_ifo(3)
        _write(tmp_path, "VIDEO_TS/VIDEO_TS.IFO", main)
        _write(tmp_path, "VIDEO_TS/VTS_01_0.IFO", b"one")
        _write(tmp_path, "VIDEO_TS/VTS_03_0.IFO", b"three")

        assert discdb.dvd_disc_id(str(tmp_path)) == hashlib.md5(main + b"one" + b"three").hexdigest().upper()

    def test_at_most_ten_files_are_hashed(self, tmp_path):
        main = self._video_ts_ifo(40)
        _write(tmp_path, "VIDEO_TS/VIDEO_TS.IFO", main)
        for number in range(1, 13):
            _write(tmp_path, f"VIDEO_TS/VTS_{number:02d}_0.IFO", bytes([number]))

        expected = hashlib.md5(main + bytes(range(1, 10))).hexdigest().upper()
        assert discdb.dvd_disc_id(str(tmp_path)) == expected

    def test_the_disc_id_is_tried_before_the_content_hash(self, tmp_path):
        _write(tmp_path, "AACS/Unit_Key_RO.inf", b"k")
        _write(tmp_path, "BDMV/STREAM/00001.m2ts", b"x")

        assert discdb.fingerprints(str(tmp_path)) == [
            ("discid", hashlib.sha1(b"k").hexdigest().upper()),
            ("dischash", "33CDECCCCEBE80329F1FDBEE7F5874CB"),
        ]

    def test_a_disc_with_nothing_to_fingerprint_has_no_lookups(self, tmp_path):
        assert discdb.fingerprints(str(tmp_path)) == []


# -- Reading an answer ------------------------------------------------------

class TestParse:
    def test_a_series_disc(self):
        match = discdb.parse(FALLOUT)

        assert (match.title, match.year, match.video_type) == ("Fallout", "2024", "series")
        assert (match.imdb_id, match.tmdb_id) == ("tt12637874", "106379")
        assert (match.release, match.disc_name, match.disc_number) == ("Season One 4K", "Season 1, Disc 1", 1)
        assert len(match.titles) == 78
        assert match.season == 1
        episodes = {t.index: (t.season, t.episode, t.name, t.seconds, t.size)
                    for t in match.titles if t.kind == "Episode"}
        assert episodes == {
            2: (1, 3, "The Head", 3232, 26790211584),
            3: (1, 2, "The Target", 3756, 31082194944),
            4: (1, 1, "The End", 4293, 35646842880),
            11: (1, 1, "The End (With Commentary)", 4293, 35646842880),
        }

    def test_a_film_disc(self):
        match = discdb.parse(AKIRA)

        assert (match.title, match.year, match.video_type, match.imdb_id) == ("Akira", "1988", "movie", "tt0094625")
        assert [(t.index, t.seconds, t.size) for t in match.titles if t.kind == "MainMovie"] == [
            (7, 7459, 59606464512)]
        assert match.season is None

    def test_a_content_hash_answer_is_one_entry_not_a_list(self):
        match = discdb.parse(AKIRA_BLURAY)

        assert (match.title, match.year) == ("Akira", "1988")
        assert [t.index for t in match.titles if t.kind == "MainMovie"] == [2]

    @pytest.mark.parametrize("payload", [None, [], {}, "text", [{"media": {}}], {"media": {"title": " "}}])
    def test_an_answer_with_no_title_is_no_match(self, payload):
        assert discdb.parse(payload) is None

    def test_a_match_survives_being_stored_on_the_job(self):
        match = discdb.parse(FALLOUT)

        assert discdb.DiscMatch.from_json(match.to_json()) == match

    @pytest.mark.parametrize("stored", [None, "", "not json", "[]", '{"title": "x", "unknown": 1}'])
    def test_a_stored_match_that_cannot_be_read_is_no_match(self, stored):
        assert discdb.DiscMatch.from_json(stored) is None

    def test_episodes_from_two_seasons_give_no_single_season(self):
        match = discdb.parse(FALLOUT)
        match.titles[2].season = 2

        assert match.season is None


# -- Asking TheDiscDB -------------------------------------------------------

def _answer(status, payload=None):
    response = unittest.mock.MagicMock()
    response.status_code = status
    if payload is None:
        response.json.side_effect = ValueError("no body")
    else:
        response.json.return_value = payload
    return response


class TestFetch:
    def test_the_first_lookup_it_knows_is_used(self):
        with unittest.mock.patch.object(discdb.requests, "get", side_effect=[
                _answer(404), _answer(200, AKIRA_BLURAY)]) as get:
            match = discdb.fetch([("discid", "A" * 40), ("dischash", "B" * 32)])

        assert match.title == "Akira"
        assert [call.args[0] for call in get.call_args_list] == [
            "https://thediscdb.com/api/discid/" + "A" * 40,
            "https://thediscdb.com/api/dischash/" + "B" * 32,
        ]

    def test_the_request_has_a_time_limit_and_says_who_is_asking(self):
        with unittest.mock.patch.object(discdb.requests, "get", return_value=_answer(200, AKIRA)) as get:
            discdb.fetch([("discid", "A" * 40)])

        assert get.call_args.kwargs["timeout"] == discdb.LOOKUP_TIMEOUT
        assert get.call_args.kwargs["headers"]["User-Agent"].startswith("hexos-arm/")

    def test_a_disc_it_does_not_know_is_no_match(self):
        with unittest.mock.patch.object(discdb.requests, "get", return_value=_answer(404)):
            assert discdb.fetch([("discid", "A" * 40), ("dischash", "B" * 32)]) is None

    def test_a_network_problem_is_no_match_and_stops_asking(self):
        with unittest.mock.patch.object(
                discdb.requests, "get", side_effect=requests.ConnectionError("offline")) as get:
            assert discdb.fetch([("discid", "A" * 40), ("dischash", "B" * 32)]) is None

        assert get.call_count == 1

    def test_an_error_answer_is_not_read_even_when_it_has_a_body(self):
        with unittest.mock.patch.object(discdb.requests, "get", side_effect=[_answer(500, AKIRA), _answer(404)]):
            assert discdb.fetch([("discid", "A" * 40), ("dischash", "B" * 32)]) is None

    @pytest.mark.parametrize("bad", [_answer(500), _answer(200), _answer(200, {"media": {}})])
    def test_an_answer_that_is_no_use_moves_on_to_the_next_lookup(self, bad):
        with unittest.mock.patch.object(discdb.requests, "get", side_effect=[bad, _answer(200, AKIRA)]):
            assert discdb.fetch([("discid", "A" * 40), ("dischash", "B" * 32)]).title == "Akira"


# -- Identifying a job ------------------------------------------------------

@pytest.fixture
def mounted(sample_job, tmp_path):
    """A job whose disc is mounted and can be fingerprinted."""
    _write(tmp_path, "AACS/Unit_Key_RO.inf", b"k")
    _write(tmp_path, "BDMV/STREAM/00001.m2ts", b"x")
    sample_job.mountpoint = str(tmp_path)
    sample_job.title = sample_job.title_auto = "FALLOUT_S1_D1"
    sample_job.year = sample_job.year_auto = "2025"
    sample_job.video_type = sample_job.video_type_auto = "unknown"
    sample_job.hasnicetitle = False
    sample_job.imdb_id = ""
    db.session.commit()
    return sample_job


def _identify(job, answer):
    from arm.ripper import utils
    with unittest.mock.patch.object(discdb.requests, "get", return_value=answer) as get:
        result = discdb.identify(job, utils.database_updater)
    return result, get


class TestIdentify:
    def test_a_known_series_disc(self, mounted):
        result, _ = _identify(mounted, _answer(200, FALLOUT))

        assert result is True
        assert (mounted.title, mounted.year, mounted.video_type) == ("Fallout", "2024", "series")
        assert (mounted.title_auto, mounted.year_auto, mounted.video_type_auto) == ("Fallout", "2024", "series")
        assert mounted.imdb_id == "tt12637874"
        assert mounted.hasnicetitle is True
        assert mounted.multi_title is True
        assert (mounted.season, mounted.season_auto, mounted.disc_number) == ("1", "1", 1)
        assert mounted.media_metadata.title == "Fallout"
        assert discdb.DiscMatch.from_json(mounted.disc_match).titles[2].name == "The Head"

    def test_a_known_film_disc_gets_the_film_year_not_the_pressing_year(self, mounted):
        mounted.year = mounted.year_auto = "2021"

        _identify(mounted, _answer(200, AKIRA))

        assert (mounted.title, mounted.year, mounted.video_type) == ("Akira", "1988", "movie")
        assert not mounted.multi_title
        assert mounted.season is None

    def test_an_unknown_disc_leaves_the_job_alone(self, mounted):
        result, _ = _identify(mounted, _answer(404))

        assert result is False
        assert (mounted.title, mounted.year, mounted.hasnicetitle) == ("FALLOUT_S1_D1", "2025", False)
        assert mounted.disc_match is None

    @pytest.mark.parametrize("value", [False, "false", "False", "0", "no", "off"])
    def test_with_the_setting_off_nothing_is_asked(self, mounted, value):
        with unittest.mock.patch.dict(discdb.cfg.arm_config, {"DISCDB_LOOKUP": value}):
            result, get = _identify(mounted, _answer(200, FALLOUT))

        assert result is False
        get.assert_not_called()

    def test_the_setting_is_on_when_it_was_never_set(self, mounted):
        config = {k: v for k, v in discdb.cfg.arm_config.items() if k != "DISCDB_LOOKUP"}
        with unittest.mock.patch.dict(discdb.cfg.arm_config, config, clear=True):
            result, _ = _identify(mounted, _answer(200, FALLOUT))

        assert result is True

    def test_a_disc_that_is_not_mounted_is_not_looked_up(self, mounted, monkeypatch):
        # With no mount point, a path lookup would fall back to the current
        # folder. Make that folder look like a disc, so a slip shows.
        monkeypatch.chdir(mounted.mountpoint)
        mounted.mountpoint = None

        with unittest.mock.patch.object(discdb.logging, "warning") as warning:
            result, get = _identify(mounted, _answer(200, FALLOUT))

        assert result is False
        get.assert_not_called()
        warning.assert_not_called()

    def test_a_failure_inside_the_lookup_never_fails_the_job(self, mounted):
        from arm.ripper import utils
        with unittest.mock.patch.object(discdb, "lookup", side_effect=RuntimeError("boom")):
            assert discdb.identify(mounted, utils.database_updater) is False

    def test_only_the_fingerprints_leave_the_machine(self, mounted):
        _, get = _identify(mounted, _answer(200, FALLOUT))

        url = get.call_args.args[0]
        assert url == "https://thediscdb.com/api/discid/" + hashlib.sha1(b"k").hexdigest().upper()
        assert set(get.call_args.kwargs) == {"timeout", "headers"}
        assert set(get.call_args.kwargs["headers"]) == {"User-Agent"}


class TestDescribe:
    def test_a_known_disc_is_named_with_its_release_and_disc(self, mounted):
        _identify(mounted, _answer(200, FALLOUT))

        assert discdb.describe(mounted) == "Fallout (2024), Season One 4K, Season 1, Disc 1"

    def test_a_disc_that_was_not_found_has_nothing_to_say(self, mounted):
        _identify(mounted, _answer(404))

        assert discdb.describe(mounted) is None


class TestIdentifyVideoTitle:
    """Where the lookup sits in the identification of a video disc."""

    def _run(self, job, known):
        with unittest.mock.patch.object(identify_mod, "resolve_disc_label"), \
             unittest.mock.patch.object(identify_mod, "identify_bluray") as bluray, \
             unittest.mock.patch.object(identify_mod, "identify_dvd") as dvd, \
             unittest.mock.patch.object(identify_mod, "_search_metadata") as search, \
             unittest.mock.patch.object(discdb.requests, "get",
                                        return_value=_answer(200, FALLOUT) if known else _answer(404)):
            identify_mod._identify_video_title(job)
        return bluray, dvd, search

    def test_a_known_disc_is_not_guessed_at_from_its_label(self, mounted):
        mounted.disctype = "bluray4k"

        bluray, dvd, search = self._run(mounted, known=True)

        bluray.assert_not_called()
        dvd.assert_not_called()
        search.assert_not_called()
        assert mounted.title == "Fallout"

    def test_an_unknown_disc_is_identified_the_old_way(self, mounted):
        mounted.disctype = "bluray4k"

        bluray, _dvd, search = self._run(mounted, known=False)

        bluray.assert_called_once_with(mounted)
        search.assert_called_once_with(mounted)


# -- Naming the scanned titles ----------------------------------------------

def _scan(job, payload, shift=0, drop=()):
    """Scan the disc of ``payload`` into ``job``: one track per title, as MakeMKV lists them.

    ``drop`` leaves titles out and ``shift`` renumbers what is left, the way a
    scan with a different minimum length would.
    """
    entry = payload[0] if isinstance(payload, list) else payload
    number = 0
    for title in entry["titles"]:
        if title["index"] in drop:
            continue
        track = Track(job.job_id, str(number + shift), discdb._seconds(title["duration"]), "16:9", 23.976,
                      False, "MakeMKV", f"t{number}", f"Disc_t{number:02d}.mkv")
        track.filesize = title["size"]
        track.chapters = 1
        db.session.add(track)
        number += 1
    db.session.commit()
    return {int(t.track_number): t for t in job.tracks}


@pytest.fixture
def identified(app_context, sample_job):
    """Store a TheDiscDB answer on the job, as identification does."""
    def store(payload):
        from arm.ripper import utils
        utils.database_updater(discdb.job_values(discdb.parse(payload)), sample_job)
        sample_job.config.MINLENGTH = "600"
        sample_job.config.MAXLENGTH = "99999"
        sample_job.config.MAINFEATURE = 0
        db.session.commit()
        return sample_job
    return store


class TestApplyToTracks:
    def test_episodes_get_their_own_numbers_not_the_order_on_the_disc(self, identified):
        job = identified(FALLOUT)
        tracks = _scan(job, FALLOUT)

        discdb.apply_to_tracks(job)

        assert {n: (t.episode_number, t.episode_name) for n, t in tracks.items() if t.episode_number} == {
            2: ("3", "The Head"),
            3: ("2", "The Target"),
            4: ("1", "The End"),
        }
        assert tracks[4].title == "The End"

    def test_the_copies_are_returned_to_be_turned_off(self, identified):
        job = identified(FALLOUT)
        tracks = _scan(job, FALLOUT)

        copies = discdb.apply_to_tracks(job)

        assert sorted(int(t.track_number) for t in copies) == [11, 71, 73, 74]
        assert tracks[11].episode_number is None

    def test_a_named_extra_is_not_a_copy_even_at_an_episodes_size(self, identified):
        payload = json.loads(json.dumps(FALLOUT))
        payload[0]["titles"][71]["item"] = {"title": "Extended cut reel", "type": "Extra"}
        job = identified(payload)
        _scan(job, payload)

        copies = discdb.apply_to_tracks(job)

        assert sorted(int(t.track_number) for t in copies) == [11, 73, 74]

    def test_the_plain_episode_is_kept_when_the_commentary_copy_comes_first(self, identified):
        payload = json.loads(json.dumps(FALLOUT))
        titles = payload[0]["titles"]
        titles[4]["item"], titles[11]["item"] = titles[11]["item"], titles[4]["item"]
        job = identified(payload)
        tracks = _scan(job, payload)

        copies = discdb.apply_to_tracks(job)

        assert tracks[11].episode_name == "The End"
        assert 4 in [int(t.track_number) for t in copies]

    def test_the_film_is_marked_and_its_extras_are_left_alone(self, identified):
        job = identified(AKIRA_BLURAY)
        tracks = _scan(job, AKIRA_BLURAY)

        copies = discdb.apply_to_tracks(job)

        assert [n for n, t in tracks.items() if t.main_feature] == [2]
        assert copies == []
        assert all(t.episode_number is None for t in tracks.values())

    def test_titles_still_match_when_the_two_scans_number_them_differently(self, identified):
        """This scan dropped two short titles, so every number after them is two lower."""
        job = identified(FALLOUT)
        tracks = _scan(job, FALLOUT, drop=(0, 1))

        copies = discdb.apply_to_tracks(job)

        assert {n: t.episode_number for n, t in tracks.items() if t.episode_number} == {0: "3", 1: "2", 2: "1"}
        assert sorted(int(t.track_number) for t in copies) == [9, 69, 71, 72]

    def test_a_group_of_same_sized_titles_is_not_guessed_when_one_is_missing(self, identified):
        """Three titles share the first episode's size. With one missing from the scan,
        nothing says which two are left, so none of them is named."""
        job = identified(FALLOUT)
        tracks = _scan(job, FALLOUT, drop=(0, 1, 71))

        discdb.apply_to_tracks(job)

        assert {n: t.episode_number for n, t in tracks.items() if t.episode_number} == {0: "3", 1: "2"}

    def test_a_scan_that_is_not_this_disc_gets_no_names(self, identified):
        job = identified(FALLOUT)
        tracks = _scan(job, AKIRA)

        assert discdb.apply_to_tracks(job) == []
        assert all(t.episode_number is None and not t.main_feature for t in tracks.values())

    def test_a_title_of_another_size_is_not_named_by_its_number_alone(self, identified):
        job = identified(FALLOUT)
        tracks = _scan(job, FALLOUT)
        tracks[2].filesize += 1
        db.session.commit()

        discdb.apply_to_tracks(job)

        assert tracks[2].episode_number is None
        assert tracks[3].episode_number == "2"

    def test_a_job_with_no_match_is_left_alone(self, app_context, sample_job):
        tracks = _scan(sample_job, AKIRA)

        assert discdb.apply_to_tracks(sample_job) == []
        assert not any(t.main_feature for t in tracks.values())


class TestAfterTheScan:
    """The whole after-scan step, as the ripper runs it."""

    def test_a_series_disc_is_left_with_one_title_per_episode(self, identified):
        job = identified(FALLOUT)
        tracks = _scan(job, FALLOUT)

        main_mod.mark_scanned_tracks(job)
        db.session.commit()

        long_and_on = sorted(n for n, t in tracks.items() if t.enabled and t.process is not False)
        assert long_and_on == [2, 3, 4]
        assert all(not tracks[n].enabled for n in (11, 71, 73, 74))

    def test_the_main_feature_is_the_title_thediscdb_names(self, identified):
        """A decoy that is bigger and has more chapters would win on size and chapters."""
        job = identified(AKIRA)
        tracks = _scan(job, AKIRA)
        job.video_type = "movie"
        job.multi_title = False
        job.config.MAINFEATURE = 1
        tracks[3].filesize = tracks[7].filesize + 10
        tracks[3].chapters = 99
        tracks[3].length = 9000
        db.session.commit()

        main_mod.mark_scanned_tracks(job)

        assert [n for n, t in tracks.items() if t.enabled] == [7]

    def test_episode_files_are_named_from_the_episode_number(self, identified):
        from arm.ripper import naming
        job = identified(FALLOUT)
        _scan(job, FALLOUT)
        main_mod.mark_scanned_tracks(job)
        db.session.commit()

        rendered = {r["track_number"]: r["rendered_title"]
                    for r in naming.render_all_tracks(job, {"TV_TITLE_PATTERN": "{show} S{season}E{episode}"})}

        assert (rendered["2"], rendered["3"], rendered["4"]) == (
            "Fallout S01E03", "Fallout S01E02", "Fallout S01E01")

    def test_named_episodes_are_noticed(self, identified):
        job = identified(FALLOUT)
        _scan(job, FALLOUT)
        assert discdb.has_named_episodes(job) is False

        main_mod.mark_scanned_tracks(job)

        assert discdb.has_named_episodes(job) is True


class TestChangingTheMainFeatureSetting:
    """The API turns titles on and off again when the setting is changed on a job."""

    def test_the_copies_stay_off_and_the_names_are_not_written_again(self, identified):
        from arm.api.v1 import jobs as jobs_api
        job = identified(FALLOUT)
        tracks = _scan(job, FALLOUT)
        main_mod.mark_scanned_tracks(job)
        tracks[2].episode_name = "Renamed by hand"
        db.session.commit()

        jobs_api._auto_flag_tracks(job, mainfeature=False)

        assert all(not tracks[n].enabled for n in (11, 71, 73, 74))
        assert all(tracks[n].enabled for n in (2, 3, 4))
        assert tracks[2].episode_name == "Renamed by hand"


class TestMainLoop:
    def _run_main(self, named):
        """Run the main loop for a series disc with a TVDB key set."""
        job = unittest.mock.MagicMock()
        job.disctype = "bluray"
        job.video_type = "series"
        job.devpath = "/dev/sr0"
        job.job_id = 1
        job.drive = None
        job.tracks = [unittest.mock.MagicMock()]
        old_job = main_mod.job
        main_mod.job = job
        try:
            with unittest.mock.patch("arm.ripper.main.identify.identify"), \
                 unittest.mock.patch("arm.ripper.main.logger.setup_job_log", return_value="test.log"), \
                 unittest.mock.patch("arm.ripper.main.utils.job_dupe_check", return_value=False), \
                 unittest.mock.patch("arm.ripper.main.utils.notify_entry"), \
                 unittest.mock.patch("arm.ripper.main.utils.check_for_wait"), \
                 unittest.mock.patch("arm.ripper.main.log_arm_params"), \
                 unittest.mock.patch("arm.ripper.main.check_fstab"), \
                 unittest.mock.patch("arm.ripper.main.arm_ripper.rip_visual_media"), \
                 unittest.mock.patch("arm.ripper.main.makemkv.prep_mkv"), \
                 unittest.mock.patch("arm.ripper.main.makemkv.prescan_track_info"), \
                 unittest.mock.patch("arm.ripper.main.mark_scanned_tracks"), \
                 unittest.mock.patch("arm.ripper.identify._wait_for_drive_ready", return_value=True), \
                 unittest.mock.patch("pathlib.Path.exists", return_value=True), \
                 unittest.mock.patch.dict(main_mod.cfg.arm_config, {"TVDB_API_KEY": "key"}), \
                 unittest.mock.patch.object(discdb, "has_named_episodes", return_value=named), \
                 unittest.mock.patch("arm.services.tvdb_sync.match_episodes_sync") as tvdb, \
                 unittest.mock.patch("arm.ripper.main.db"):
                main_mod.main()
        finally:
            main_mod.job = old_job
        return tvdb

    def test_the_job_log_says_what_thediscdb_found(self):
        with unittest.mock.patch.object(discdb, "describe", return_value="Fallout (2024), Season One 4K"), \
             unittest.mock.patch.object(main_mod.logging, "info") as info:
            self._run_main(named=True)

        assert unittest.mock.call("Identified by TheDiscDB: %s", "Fallout (2024), Season One 4K") in info.call_args_list

    def test_tvdb_does_not_guess_episodes_thediscdb_already_named(self):
        self._run_main(named=True).assert_not_called()

    def test_tvdb_still_matches_a_disc_thediscdb_did_not_name(self):
        self._run_main(named=False).assert_called_once()


class TestMigration:
    @staticmethod
    def _alembic(db_path):
        config = AlembicConfig()
        config.set_main_option("script_location", os.path.join(
            os.path.dirname(os.path.dirname(__file__)), "arm", "migrations"))
        config.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")
        return config

    def test_an_existing_job_keeps_its_row_and_gets_an_empty_match(self, tmp_path):
        db_path = str(tmp_path / "arm.db")
        config = self._alembic(db_path)
        command.upgrade(config, "y0z1a2b3c4")
        engine = sa.create_engine(f"sqlite:///{db_path}")
        with engine.connect() as conn:
            conn.execute(sa.text(
                "INSERT INTO job (job_id, title, status, guid) VALUES (7, 'kept', 'success', 'guid-7')"))
            conn.commit()

        command.upgrade(config, "head")

        with engine.connect() as conn:
            assert conn.execute(sa.text("SELECT title, disc_match FROM job WHERE job_id = 7")).one() == ("kept", None)
        engine.dispose()

    def test_the_column_comes_off_again_on_the_way_down(self, tmp_path):
        db_path = str(tmp_path / "arm.db")
        config = self._alembic(db_path)
        command.upgrade(config, "head")
        command.downgrade(config, "y0z1a2b3c4")

        engine = sa.create_engine(f"sqlite:///{db_path}")
        assert "disc_match" not in {c["name"] for c in sa.inspect(engine).get_columns("job")}
        engine.dispose()

    def test_a_job_list_does_not_carry_the_match(self, identified):
        """It lists every title of the disc. A job turned into a dictionary leaves it out."""
        job = identified(FALLOUT)
        db.session.expire_all()
        assert job.title == "Fallout"  # loads the row again

        assert "disc_match" not in job.get_d()
        assert job.disc_match
