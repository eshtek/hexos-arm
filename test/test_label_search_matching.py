"""The label search: what ARM does for a disc TheDiscDB does not know.

The disc's label is cleaned up, searched for in OMDb or TMDb, and the
results are scored. These tests cover the ways that used to pick the wrong
title:

- The year on a Blu-ray is when the disc was made. It was used as the film's year.
- A series was never found when a movie of the same name existed.
- "Season One Disc 1" was sent to the search as part of the name.
"""
import asyncio
import unittest.mock

import pytest

from arm.ripper import arm_matcher, identify
from arm.services import metadata


def _result(title, year, kind="movie", popularity=None, imdb="tt0000001"):
    result = {"Title": title, "Year": year, "Type": kind, "imdbID": imdb, "Poster": "N/A"}
    if popularity is not None:
        result["Popularity"] = popularity
    return result


def _pick(label, results, **kwargs):
    best = arm_matcher.match_disc(label, {"Search": results}, **kwargs).best
    return (best.title, best.year, best.type) if best else None


class TestSeasonInTheLabel:
    @pytest.mark.parametrize("label, title, season, disc", [
        ("FALLOUT_SEASON_ONE_DISC_1", "fallout", 1, 1),
        ("Fallout Season One Disc 1", "fallout", 1, 1),
        ("BREAKING_BAD_SEASON_TWO", "breaking bad", 2, None),
        ("THE_OFFICE_SERIES_2_D1", "the office", 2, 1),
        ("LINE_OF_DUTY_SERIES_THREE", "line of duty", 3, None),
        ("THE_WIRE_SEASON_4", "the wire", 4, None),
        ("FARGO_S2_D3", "fargo", 2, 3),
    ])
    def test_a_season_marker_is_read_and_taken_off_the_name(self, label, title, season, disc):
        info = arm_matcher.parse_label(label)

        assert (info.title, info.season_number, info.disc_number) == (title, season, disc)

    @pytest.mark.parametrize("label, title", [
        ("A_SERIES_OF_UNFORTUNATE_EVENTS", "a series of unfortunate events"),
        ("OPEN_SEASON", "open season"),
        ("WORLD_SERIES", "world series"),
    ])
    def test_the_words_alone_are_part_of_the_name(self, label, title):
        info = arm_matcher.parse_label(label)

        assert (info.title, info.season_number) == (title, None)


class TestTheYearADiscWasMade:
    """A Blu-ray's year is when the disc was authored. It is an upper bound."""

    @pytest.mark.parametrize("disc, result, score", [
        ("2021", "1988", 1.0),
        ("2021", "2021", 1.0),
        ("2021", "2022", 0.5),
        ("2021", "2023", 0.0),
        ("2021", "", 0.5),
        ("", "1988", 0.5),
    ])
    def test_an_older_title_fits_as_well_as_one_from_the_same_year(self, disc, result, score):
        assert arm_matcher.year_not_after_disc(disc, result) == score

    def test_an_old_film_on_a_new_disc_beats_a_little_known_film_from_the_disc_year(self):
        results = [
            _result("Akira", "2021", popularity=1.2),
            _result("Akira", "1988", popularity=48.0),
            _result("Akira", "2016", popularity=9.0),
        ]

        assert _pick("AKIRA", results, disc_year="2021", year_is_upper_bound=True) == ("Akira", "1988", "movie")

    def test_a_better_name_match_beats_a_better_known_title(self):
        results = [_result("Akira 2", "2019", popularity=99.0), _result("Akira", "1988", popularity=1.0)]

        assert _pick("AKIRA", results, disc_year="2021", year_is_upper_bound=True) == ("Akira", "1988", "movie")

    def test_with_no_popularity_the_providers_first_result_wins_a_tie(self):
        results = [_result("Akira", "1988"), _result("Akira", "2021"), _result("Akira", "2016")]

        assert _pick("AKIRA", results, disc_year="2021", year_is_upper_bound=True) == ("Akira", "1988", "movie")

    def test_a_title_newer_than_the_disc_cannot_be_on_it(self):
        results = [_result("Dune", "2021", popularity=90.0), _result("Dune", "1984", popularity=20.0)]

        assert _pick("DUNE", results, disc_year="2010", year_is_upper_bound=True) == ("Dune", "1984", "movie")

    def test_only_newer_titles_is_no_match(self):
        results = [_result("Dune", "2021", popularity=90.0)]

        assert _pick("DUNE", results, disc_year="2010", year_is_upper_bound=True) is None

    def test_a_title_dated_one_year_after_the_disc_is_still_possible(self):
        results = [_result("Dune", "2021", popularity=90.0)]

        assert _pick("DUNE", results, disc_year="2020", year_is_upper_bound=True) == ("Dune", "2021", "movie")

    def test_an_older_title_is_not_enough_to_carry_a_poor_name_match(self):
        """The year lets a result through. It is not a point in its favour."""
        results = [_result("Blade", "1998")]

        assert _pick("BLADE_RUNNER", results, disc_year="2017", year_is_upper_bound=True) is None

    def test_a_year_that_is_the_films_own_still_has_to_be_close(self):
        """A DVD's year comes from a lookup of the film. A far year still counts against a result."""
        near = arm_matcher.score_results("dune", "1984", [_result("Dune", "1984")]).all_scored[0]
        far = arm_matcher.score_results("dune", "1984", [_result("Dune", "2021")]).all_scored[0]

        assert near.year_score == 1.0
        assert far.year_score == 0.0
        assert near.score - far.score == pytest.approx(0.25)


class TestMovieOrSeries:
    RESULTS = [
        _result("Fallout", "2008", "movie", popularity=80.0),
        _result("Fallout", "2024", "series", popularity=60.0),
    ]

    def test_a_series_hint_picks_the_series_over_a_better_known_movie(self):
        assert _pick("FALLOUT", self.RESULTS, type_hint="series") == ("Fallout", "2024", "series")

    def test_a_series_with_a_longer_name_still_beats_a_movie_with_the_exact_name(self):
        """The hint is somebody's choice. A closer name on the wrong kind does not outvote it."""
        results = [_result("Fallout", "2008", "movie"), _result("Fallout: Nuka Break", "2011", "series")]

        assert _pick("FALLOUT", results, type_hint="series") == ("Fallout: Nuka Break", "2011", "series")

    def test_a_movie_hint_picks_the_movie(self):
        assert _pick("FALLOUT", list(reversed(self.RESULTS)), type_hint="movie") == ("Fallout", "2008", "movie")

    def test_a_season_in_the_label_means_a_series(self):
        assert _pick("FALLOUT_SEASON_ONE_DISC_1", self.RESULTS) == ("Fallout", "2024", "series")

    def test_a_chosen_type_outranks_a_season_in_the_label(self):
        assert _pick("FALLOUT_S1_D1", self.RESULTS, type_hint="movie") == ("Fallout", "2008", "movie")

    @pytest.mark.parametrize("hint", [None, "", "auto", "unknown"])
    def test_with_no_hint_the_better_known_one_wins(self, hint):
        assert _pick("FALLOUT", self.RESULTS, type_hint=hint) == ("Fallout", "2008", "movie")

    def test_a_hint_with_nothing_of_that_kind_falls_back_to_what_there_is(self):
        results = [_result("Fallout", "2008", "movie")]

        assert _pick("FALLOUT", results, type_hint="series") == ("Fallout", "2008", "movie")

    def test_omdbs_long_type_names_count_as_a_series(self):
        results = [_result("Fallout", "2008", "movie"), _result("Fallout: Nuka Break", "2011", "TV Mini Series")]

        assert _pick("FALLOUT", results, type_hint="series") == ("Fallout: Nuka Break", "2011", "TV Mini Series")


def _job(disctype, title, year):
    job = unittest.mock.MagicMock()
    job.disctype = disctype
    job.title = title
    job.label = title
    job.year = job.year_auto = year
    job.video_type_auto = None
    job.hasnicetitle = False
    return job


class TestTheSearchItself:
    def _searched(self, job):
        with unittest.mock.patch.object(identify, "metadata_selector", return_value={"Search": []}) as selector, \
             unittest.mock.patch.object(identify, "identify_loop"):
            identify._search_metadata(job)
        return selector.call_args[0][1:]

    def test_season_and_disc_markers_are_not_searched_for(self):
        assert self._searched(_job("bluray4k", "Fallout Season One Disc 1", "2025")) == ("fallout", "")

    def test_a_bluray_is_not_searched_for_by_the_year_it_was_made(self):
        assert self._searched(_job("bluray", "Akira", "2021")) == ("akira", "")

    def test_a_dvd_keeps_its_year(self):
        assert self._searched(_job("dvd", "Serial Mom", "1994")) == ("serial+mom", "1994")

    def test_a_label_that_is_only_a_marker_is_searched_for_as_it_is(self):
        assert self._searched(_job("dvd", "_DISC_1", ""))[0] == "+DISC+1"

    def test_a_search_with_no_year_is_not_run_twice(self):
        job = _job("bluray", "Akira", "2021")
        with unittest.mock.patch.object(identify, "metadata_selector", return_value=None) as selector:
            identify.identify_loop(job, None, "akira", "")

        assert [call.args[1:] for call in selector.call_args_list] == []

    def test_a_search_with_a_year_still_tries_without_it(self):
        job = _job("dvd", "Serial Mom", "1994")
        with unittest.mock.patch.object(identify, "metadata_selector", return_value=None) as selector:
            identify.identify_loop(job, None, "serial", "1994")

        assert [call.args[1:] for call in selector.call_args_list] == [
            ("serial", "1994"), ("serial", "1993"), ("serial",)]

    def _matched(self, disctype):
        job = _job(disctype, "Dune", "2010")
        results = {"Search": [_result("Dune", "2021", popularity=90.0), _result("Dune", "1984", popularity=20.0)]}
        with unittest.mock.patch.object(identify.utils, "database_updater", return_value=True) as updater, \
             unittest.mock.patch.object(identify, "_write_movie_expected_title"):
            identify.update_job(job, results)
        return updater.call_args[0][0]["year"] if updater.called else None

    @pytest.mark.parametrize("disctype", ["bluray", "bluray4k"])
    def test_a_bluray_match_leaves_out_titles_newer_than_the_disc(self, disctype):
        assert self._matched(disctype) == "1984"

    def test_popularity_reaches_the_matcher(self):
        converted = identify._to_matcher_format([{"title": "Akira", "year": "1988", "popularity": 48.0}])

        assert converted[0]["Popularity"] == 48.0


class _FakeTmdb:
    """Stands in for the HTTP client. Answers each TMDb search from a table."""

    def __init__(self, movies, shows, status=200):
        self.answers = {"movie": movies, "tv": shows}
        self.status = status
        self.calls = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def get(self, url, params=None):
        self.calls.append((url.rsplit("/", 1)[-1], dict(params or {})))
        items = self.answers[url.rsplit("/", 1)[-1]]
        response = unittest.mock.MagicMock()
        response.status_code = self.status
        response.json.return_value = {"total_results": len(items), "results": items}
        return response


def _tmdb_search(movies, shows, year=None, status=200):
    client = _FakeTmdb(movies, shows, status)

    async def imdb(tmdb_id, media_type, api_key):
        return f"tt{tmdb_id}"

    with unittest.mock.patch.object(metadata, "_http_client", return_value=client), \
         unittest.mock.patch.object(metadata, "_tmdb_get_imdb", side_effect=imdb):
        results = asyncio.run(metadata._tmdb_search("fallout", year, "key"))
    return results, client


class TestTmdbSearch:
    MOVIES = [{"id": 1, "title": "Fallout", "release_date": "2008-01-01", "popularity": 5.0}]
    SHOWS = [{"id": 2, "name": "Fallout", "first_air_date": "2024-04-10", "popularity": 60.0}]

    def test_a_series_is_found_when_a_movie_has_the_same_name(self):
        results, _ = _tmdb_search(self.MOVIES, self.SHOWS)

        assert [(r["title"], r["year"], r["media_type"], r["imdb_id"]) for r in results] == [
            ("Fallout", "2024", "series", "tt2"),
            ("Fallout", "2008", "movie", "tt1"),
        ]

    def test_the_best_known_come_first_and_say_how_well_known(self):
        results, _ = _tmdb_search(self.MOVIES, self.SHOWS)

        assert [r["popularity"] for r in results] == [60.0, 5.0]

    def test_a_year_goes_to_each_search_under_its_own_name(self):
        _, client = _tmdb_search(self.MOVIES, self.SHOWS, year="2024")

        assert client.calls == [
            ("movie", {"api_key": "key", "query": "fallout", "year": "2024"}),
            ("tv", {"api_key": "key", "query": "fallout", "first_air_date_year": "2024"}),
        ]

    def test_no_year_sends_no_year(self):
        _, client = _tmdb_search(self.MOVIES, self.SHOWS)

        assert all(set(params) == {"api_key", "query"} for _, params in client.calls)

    def test_only_the_best_known_are_kept(self):
        movies = [{"id": n, "title": f"Fallout {n}", "release_date": "2000-01-01", "popularity": float(n)}
                  for n in range(1, 21)]
        shows = [{"id": 100 + n, "name": f"Fallout show {n}", "first_air_date": "2000-01-01",
                  "popularity": n + 0.5} for n in range(1, 21)]

        results, _ = _tmdb_search(movies, shows)

        assert len(results) == metadata.TMDB_SEARCH_KEEP == 20
        assert results[0]["title"] == "Fallout show 20"
        assert min(r["popularity"] for r in results) == 11.0

    def test_nothing_found_is_an_empty_list(self):
        assert _tmdb_search([], [])[0] == []

    def test_a_refused_key_is_reported(self):
        with pytest.raises(metadata.MetadataConfigError):
            _tmdb_search(self.MOVIES, self.SHOWS, status=401)
