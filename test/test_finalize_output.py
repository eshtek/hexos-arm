"""Tests for finalize_output() - moves files from GUID work dir to final library."""
import os
import unittest.mock

from arm.ripper.naming import finalize_output


class TestFinalizeOutput:
    """finalize_output moves ripped files from GUID raw dir to final named path."""

    def test_moves_single_movie(self, app_context, sample_job, tmp_path):
        """Single MKV file moved to completed path with rendered name."""
        from arm.database import db
        from arm.models.track import Track

        raw_dir = tmp_path / "raw" / "test-guid"
        raw_dir.mkdir(parents=True)
        (raw_dir / "B1_t00.mkv").write_bytes(b"fake mkv")

        sample_job.raw_path = str(raw_dir)
        sample_job.config.COMPLETED_PATH = str(tmp_path / "completed")
        sample_job.video_type = "movie"
        sample_job.title = "Serial Mom"
        sample_job.year = "1994"

        t1 = Track(
            job_id=sample_job.job_id, track_number="0", length=7200,
            aspect_ratio="16:9", fps=23.976, main_feature=True,
            source="MakeMKV", basename="B1_t00.mkv", filename="B1_t00.mkv",
        )
        t1.ripped = True
        db.session.add(t1)
        db.session.commit()

        finalize_output(sample_job)

        final_dir = tmp_path / "completed" / "movies"
        assert final_dir.exists()
        mkv_files = list(final_dir.rglob("*.mkv"))
        assert len(mkv_files) == 1

    def test_moves_multiple_tracks(self, app_context, sample_job, tmp_path):
        """Multi-title disc: each track file is moved."""
        from arm.database import db
        from arm.models.track import Track

        raw_dir = tmp_path / "raw" / "test-guid"
        raw_dir.mkdir(parents=True)
        (raw_dir / "B1_t00.mkv").write_bytes(b"fake")
        (raw_dir / "B1_t01.mkv").write_bytes(b"fake")

        sample_job.raw_path = str(raw_dir)
        sample_job.config.COMPLETED_PATH = str(tmp_path / "completed")
        sample_job.video_type = "movie"
        sample_job.title = "Serial Mom"
        sample_job.year = "1994"

        t1 = Track(
            job_id=sample_job.job_id, track_number="0", length=7200,
            aspect_ratio="16:9", fps=23.976, main_feature=True,
            source="MakeMKV", basename="B1_t00.mkv", filename="B1_t00.mkv",
        )
        t1.ripped = True
        t2 = Track(
            job_id=sample_job.job_id, track_number="1", length=3600,
            aspect_ratio="16:9", fps=23.976, main_feature=False,
            source="MakeMKV", basename="B1_t01.mkv", filename="B1_t01.mkv",
        )
        t2.ripped = True
        db.session.add_all([t1, t2])
        db.session.commit()

        finalize_output(sample_job)

        final_dir = tmp_path / "completed" / "movies"
        mkv_files = list(final_dir.rglob("*.mkv"))
        assert len(mkv_files) == 2

    def test_cleans_up_empty_raw_dir(self, app_context, sample_job, tmp_path):
        """After moving all files, empty GUID directory is removed."""
        from arm.database import db
        from arm.models.track import Track

        raw_dir = tmp_path / "raw" / "test-guid"
        raw_dir.mkdir(parents=True)
        (raw_dir / "B1_t00.mkv").write_bytes(b"fake")

        sample_job.raw_path = str(raw_dir)
        sample_job.config.COMPLETED_PATH = str(tmp_path / "completed")

        t1 = Track(
            job_id=sample_job.job_id, track_number="0", length=7200,
            aspect_ratio="16:9", fps=23.976, main_feature=True,
            source="MakeMKV", basename="B1_t00.mkv", filename="B1_t00.mkv",
        )
        t1.ripped = True
        db.session.add(t1)
        db.session.commit()

        finalize_output(sample_job)

        assert not raw_dir.exists()

    def test_updates_job_path(self, app_context, sample_job, tmp_path):
        """job.path is updated to the final directory after move."""
        from arm.database import db
        from arm.models.track import Track

        raw_dir = tmp_path / "raw" / "test-guid"
        raw_dir.mkdir(parents=True)
        (raw_dir / "B1_t00.mkv").write_bytes(b"fake")

        sample_job.raw_path = str(raw_dir)
        sample_job.config.COMPLETED_PATH = str(tmp_path / "completed")

        t1 = Track(
            job_id=sample_job.job_id, track_number="0", length=7200,
            aspect_ratio="16:9", fps=23.976, main_feature=True,
            source="MakeMKV", basename="B1_t00.mkv", filename="B1_t00.mkv",
        )
        t1.ripped = True
        db.session.add(t1)
        db.session.commit()

        finalize_output(sample_job)

        assert sample_job.path is not None
        assert "completed" in sample_job.path

    def test_noop_if_no_raw_path(self, app_context, sample_job):
        """No error if raw_path is not set."""
        sample_job.raw_path = None
        finalize_output(sample_job)  # should not raise

    def test_fallback_moves_mkv_without_tracks(self, app_context, sample_job, tmp_path):
        """If no track records exist, move all MKV files with fallback naming."""
        raw_dir = tmp_path / "raw" / "test-guid"
        raw_dir.mkdir(parents=True)
        (raw_dir / "B1_t00.mkv").write_bytes(b"fake")

        sample_job.raw_path = str(raw_dir)
        sample_job.config.COMPLETED_PATH = str(tmp_path / "completed")
        sample_job.video_type = "movie"
        sample_job.title = "Serial Mom"
        sample_job.year = "1994"

        finalize_output(sample_job)

        final_dir = tmp_path / "completed" / "movies"
        mkv_files = list(final_dir.rglob("*.mkv"))
        assert len(mkv_files) == 1

    def test_noop_if_raw_path_missing(self, app_context, sample_job, tmp_path):
        """No error if raw_path points to a non-existent directory."""
        sample_job.raw_path = str(tmp_path / "nonexistent")
        finalize_output(sample_job)  # should not raise

    def _movie(self, sample_job, tmp_path, title="Serial Mom", year="1994"):
        raw_dir = tmp_path / "raw" / "test-guid"
        raw_dir.mkdir(parents=True)
        sample_job.raw_path = str(raw_dir)
        sample_job.config.COMPLETED_PATH = str(tmp_path / "completed")
        sample_job.video_type = "movie"
        sample_job.title = title
        sample_job.year = year
        sample_job.path = None
        return raw_dir

    def _track(self, sample_job, number, filename, ripped=True):
        from arm.database import db
        from arm.models.track import Track

        track = Track(
            job_id=sample_job.job_id, track_number=str(number), length=7200,
            aspect_ratio="16:9", fps=23.976, main_feature=number == 0,
            source="MakeMKV", basename=filename or "", filename=filename,
        )
        track.ripped = ripped
        db.session.add(track)
        db.session.commit()
        return track

    def test_a_movie_is_filed_in_its_folder_not_one_folder_deeper(self, app_context, sample_job, tmp_path):
        raw_dir = self._movie(sample_job, tmp_path)
        (raw_dir / "B1_t00.mkv").write_bytes(b"fake")
        self._track(sample_job, 0, "B1_t00.mkv")

        finalize_output(sample_job)

        folder = tmp_path / "completed" / "movies" / "Serial Mom (1994)"
        assert [p.relative_to(folder) for p in folder.rglob("*.mkv")] == [
            type(folder)("Serial Mom (1994).mkv")
        ]
        assert sample_job.path == str(folder)

    def test_a_ripped_track_with_no_file_name_fails_and_keeps_the_raw_files(
        self, app_context, sample_job, tmp_path,
    ):
        """The other track is still filed. The job is not reported as a clean rip."""
        import pytest
        from arm.ripper.naming import FinalizeError

        raw_dir = self._movie(sample_job, tmp_path)
        (raw_dir / "B1_t00.mkv").write_bytes(b"fake")
        (raw_dir / "B1_t01.mkv").write_bytes(b"fake two")
        self._track(sample_job, 0, "B1_t00.mkv")
        self._track(sample_job, 1, None)

        with pytest.raises(FinalizeError, match="track 1 was ripped but has no file name"):
            finalize_output(sample_job)

        assert len(list((tmp_path / "completed").rglob("*.mkv"))) == 1
        assert (raw_dir / "B1_t01.mkv").read_bytes() == b"fake two"

    def test_a_track_whose_file_is_not_there_does_not_fail_the_job(self, app_context, sample_job, tmp_path):
        """One title MakeMKV could not save doesn't fail the disc."""
        raw_dir = self._movie(sample_job, tmp_path)
        (raw_dir / "B1_t00.mkv").write_bytes(b"fake")
        self._track(sample_job, 0, "B1_t00.mkv")
        self._track(sample_job, 1, "B1_t01.mkv")

        finalize_output(sample_job)

        assert len(list((tmp_path / "completed").rglob("*.mkv"))) == 1

    def test_an_existing_file_is_never_written_over(self, app_context, sample_job, tmp_path):
        import pytest
        from arm.ripper.naming import FinalizeError

        raw_dir = self._movie(sample_job, tmp_path)
        (raw_dir / "B1_t00.mkv").write_bytes(b"the new rip")
        self._track(sample_job, 0, "B1_t00.mkv")
        folder = tmp_path / "completed" / "movies" / "Serial Mom (1994)"
        folder.mkdir(parents=True)
        earlier = folder / "Serial Mom (1994).mkv"
        earlier.write_bytes(b"the earlier rip")

        with pytest.raises(FinalizeError, match="already exists") as error:
            finalize_output(sample_job)

        assert earlier.read_bytes() == b"the earlier rip"
        assert (raw_dir / "B1_t00.mkv").read_bytes() == b"the new rip"
        assert str(raw_dir) in str(error.value)

    def test_a_folder_or_a_broken_link_at_the_destination_also_counts_as_taken(
        self, app_context, sample_job, tmp_path,
    ):
        import pytest
        from arm.ripper.naming import FinalizeError

        raw_dir = self._movie(sample_job, tmp_path)
        (raw_dir / "B1_t00.mkv").write_bytes(b"one")
        (raw_dir / "B1_t01.mkv").write_bytes(b"two")
        self._track(sample_job, 0, "B1_t00.mkv")
        self._track(sample_job, 1, "B1_t01.mkv")

        from arm.ripper.naming import render_all_tracks
        import arm.config.config as cfg
        names = [r["rendered_title"] for r in render_all_tracks(sample_job, cfg.arm_config)]
        folder = tmp_path / "completed" / "movies" / "Serial Mom (1994)"
        folder.mkdir(parents=True)
        (folder / (names[0] + ".mkv")).mkdir()
        (folder / (names[1] + ".mkv")).symlink_to(tmp_path / "nowhere")

        with pytest.raises(FinalizeError):
            finalize_output(sample_job)

        assert sorted(p.name for p in raw_dir.iterdir()) == ["B1_t00.mkv", "B1_t01.mkv"]
        assert list((folder / (names[0] + ".mkv")).iterdir()) == []

    def test_nothing_to_move_is_a_failure(self, app_context, sample_job, tmp_path):
        import pytest
        from arm.ripper.naming import FinalizeError

        raw_dir = self._movie(sample_job, tmp_path)
        (raw_dir / "notes.txt").write_text("no video here")

        with pytest.raises(FinalizeError, match="no files were moved"):
            finalize_output(sample_job)

    def test_the_folder_the_rip_chose_is_kept(self, app_context, sample_job, tmp_path):
        """A second rip of a film gets a folder with a suffix. Its files go there,
        not into the first rip's folder."""
        raw_dir = self._movie(sample_job, tmp_path)
        (raw_dir / "B1_t00.mkv").write_bytes(b"the new rip")
        self._track(sample_job, 0, "B1_t00.mkv")
        first = tmp_path / "completed" / "movies" / "Serial Mom (1994)"
        first.mkdir(parents=True)
        (first / "Serial Mom (1994).mkv").write_bytes(b"the earlier rip")
        second = tmp_path / "completed" / "movies" / "Serial Mom (1994)_170750493000"
        second.mkdir()
        sample_job.path = str(second)

        finalize_output(sample_job)

        assert (second / "Serial Mom (1994).mkv").read_bytes() == b"the new rip"
        assert (first / "Serial Mom (1994).mkv").read_bytes() == b"the earlier rip"
        assert sample_job.path == str(second)

    def test_a_title_corrected_during_the_rip_files_under_the_new_title(self, app_context, sample_job, tmp_path):
        raw_dir = self._movie(sample_job, tmp_path, title="Akira", year="1988")
        (raw_dir / "B1_t00.mkv").write_bytes(b"fake")
        self._track(sample_job, 0, "B1_t00.mkv")
        guessed = tmp_path / "completed" / "movies" / "Arika (1988)"
        guessed.mkdir(parents=True)
        sample_job.path = str(guessed)

        finalize_output(sample_job)

        assert (tmp_path / "completed" / "movies" / "Akira (1988)" / "Akira (1988).mkv").is_file()
        assert list(guessed.iterdir()) == []
