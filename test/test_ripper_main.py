"""Tests for arm/ripper/main.py — the main ripper entry point.

Covers: entry(), log_arm_params(), check_fstab(), main() branching,
and the __main__ exception/finally logic.
"""
import argparse
import datetime
import unittest.mock

import pytest


class TestEntry:
    """Test entry() argument parsing."""

    def test_parses_devpath(self):
        with unittest.mock.patch('sys.argv', ['main.py', '-d', 'sr0']):
            from arm.ripper.main import entry
            args = entry()
        assert args.devpath == 'sr0'

    def test_requires_devpath(self):
        with unittest.mock.patch('sys.argv', ['main.py']):
            from arm.ripper.main import entry
            with pytest.raises(SystemExit):
                entry()

    def test_syslog_default_true(self):
        with unittest.mock.patch('sys.argv', ['main.py', '-d', 'sr0']):
            from arm.ripper.main import entry
            args = entry()
        assert args.syslog is True

    def test_syslog_no_syslog(self):
        with unittest.mock.patch('sys.argv', ['main.py', '-d', 'sr0', '--no-syslog']):
            from arm.ripper.main import entry
            args = entry()
        assert args.syslog is False


class TestLogArmParams:
    """Test log_arm_params() logging of job and config parameters."""

    def test_logs_job_attributes(self):
        from arm.ripper.main import log_arm_params

        job = unittest.mock.MagicMock()
        job.devpath = '/dev/sr0'
        job.mountpoint = '/mnt/sr0'
        job.title = 'Test'
        job.year = '2024'
        job.video_type = 'movie'
        job.hasnicetitle = True
        job.label = 'TEST'
        job.disctype = 'dvd'
        job.manual_start = False

        with unittest.mock.patch('arm.ripper.main.logging') as mock_log:
            log_arm_params(job)
        # Should have logged multiple info calls for job params + config params
        assert mock_log.info.call_count >= 10


class TestCheckFstab:
    """Test check_fstab() fstab scanning logic."""

    def test_found_entry(self, tmp_path):
        import arm.ripper.main as main_mod

        fstab = tmp_path / "fstab"
        fstab.write_text("/dev/sr0 /mnt/sr0 udf defaults 0 0\n")

        # Set module-level job
        job = unittest.mock.MagicMock()
        job.devpath = '/dev/sr0'
        old_job = main_mod.job
        main_mod.job = job
        try:
            with unittest.mock.patch('builtins.open', unittest.mock.mock_open(
                read_data="/dev/sr0 /mnt/sr0 udf defaults 0 0\n"
            )):
                main_mod.check_fstab()
        finally:
            main_mod.job = old_job

    def test_no_entry_logs_error(self):
        import arm.ripper.main as main_mod

        job = unittest.mock.MagicMock()
        job.devpath = '/dev/sr0'
        old_job = main_mod.job
        main_mod.job = job
        try:
            with unittest.mock.patch('builtins.open', unittest.mock.mock_open(
                read_data="# empty fstab\n"
            )), unittest.mock.patch('arm.ripper.main.logging') as mock_log:
                main_mod.check_fstab()
            mock_log.error.assert_called_once()
        finally:
            main_mod.job = old_job

    def test_a_missing_fstab_is_skipped(self):
        """A container has no reason to carry an fstab. Its absence must not fail the rip."""
        import arm.ripper.main as main_mod

        job = unittest.mock.MagicMock()
        job.devpath = '/dev/sr0'
        old_job = main_mod.job
        main_mod.job = job
        try:
            with unittest.mock.patch('builtins.open', side_effect=FileNotFoundError("/etc/fstab")), \
                 unittest.mock.patch('arm.ripper.main.logging') as mock_log:
                main_mod.check_fstab()
            mock_log.warning.assert_called_once()
            mock_log.error.assert_not_called()
        finally:
            main_mod.job = old_job

    def test_the_device_path_is_matched_as_text_not_as_a_pattern(self):
        import arm.ripper.main as main_mod

        job = unittest.mock.MagicMock()
        job.devpath = '/dev/sr0.'
        old_job = main_mod.job
        main_mod.job = job
        try:
            with unittest.mock.patch('builtins.open', unittest.mock.mock_open(
                read_data="/dev/sr01 /mnt/sr01 udf defaults 0 0\n"
            )), unittest.mock.patch('arm.ripper.main.logging') as mock_log:
                main_mod.check_fstab()
            mock_log.error.assert_called_once()
        finally:
            main_mod.job = old_job


class TestMainBranching:
    """Test main() disc type routing."""

    def _make_job(self, disctype, video_type='movie'):
        job = unittest.mock.MagicMock()
        job.disctype = disctype
        job.video_type = video_type
        job.title = 'Test'
        job.label = 'TEST'
        job.has_track_99 = False
        # ``job.tracks`` is a SQLAlchemy lazy='dynamic' relation in
        # production, so callers do ``.count()`` on it. Mock that
        # explicitly so the test doesn't fall through to ``list.count``
        # which has a different signature.
        job.tracks = unittest.mock.MagicMock()
        job.tracks.count.return_value = 0
        job.tracks.__iter__ = lambda self: iter([])
        job.start_time = None
        job.imdb_id = None
        job.devpath = '/dev/sr0'
        job.job_id = 1
        return job

    def test_dvd_routes_to_visual_media(self):
        import arm.ripper.main as main_mod

        job = self._make_job('dvd')
        job.tracks = [unittest.mock.MagicMock()]
        old_job = main_mod.job
        main_mod.job = job
        try:
            with unittest.mock.patch('arm.ripper.main.identify.identify'), \
                 unittest.mock.patch('arm.ripper.main.logger.setup_job_log', return_value='test.log'), \
                 unittest.mock.patch('arm.ripper.main.utils.job_dupe_check', return_value=False), \
                 unittest.mock.patch('arm.ripper.main.utils.notify_entry'), \
                 unittest.mock.patch('arm.ripper.main.utils.check_for_wait'), \
                 unittest.mock.patch('arm.ripper.main.log_arm_params'), \
                 unittest.mock.patch('arm.ripper.main.check_fstab'), \
                 unittest.mock.patch('arm.ripper.main.arm_ripper.rip_visual_media') as mock_rip, \
                 unittest.mock.patch('arm.ripper.main.makemkv.prep_mkv'), \
                 unittest.mock.patch('arm.ripper.main.makemkv.prescan_track_info'), \
                 unittest.mock.patch('arm.ripper.identify._wait_for_drive_ready', return_value=True), \
                 unittest.mock.patch('pathlib.Path.exists', return_value=True), \
                 unittest.mock.patch('arm.ripper.main.db'):
                main_mod.main()
            mock_rip.assert_called_once()
        finally:
            main_mod.job = old_job

    def test_scanned_titles_are_set_up_for_review_before_the_rip(self):
        """The main feature setting and the length marks go on between the scan and the rip."""
        import arm.ripper.main as main_mod

        job = self._make_job('bluray')
        job.tracks = [unittest.mock.MagicMock()]
        # A mock drive would hand back a mock retry count, and the scan loop
        # would run zero times. With no drive the global settings are used.
        job.drive = None
        order = []
        old_job = main_mod.job
        main_mod.job = job
        try:
            with unittest.mock.patch('arm.ripper.main.identify.identify'), \
                 unittest.mock.patch('arm.ripper.main.logger.setup_job_log', return_value='test.log'), \
                 unittest.mock.patch('arm.ripper.main.utils.job_dupe_check', return_value=False), \
                 unittest.mock.patch('arm.ripper.main.utils.notify_entry'), \
                 unittest.mock.patch('arm.ripper.main.utils.check_for_wait'), \
                 unittest.mock.patch('arm.ripper.main.log_arm_params'), \
                 unittest.mock.patch('arm.ripper.main.check_fstab'), \
                 unittest.mock.patch('arm.ripper.main.arm_ripper.rip_visual_media',
                                     side_effect=lambda *_: order.append("rip")), \
                 unittest.mock.patch('arm.ripper.main.makemkv.prep_mkv'), \
                 unittest.mock.patch('arm.ripper.main.makemkv.prescan_track_info',
                                     side_effect=lambda *_a, **_k: order.append("scan")), \
                 unittest.mock.patch('arm.ripper.main.mark_scanned_tracks',
                                     side_effect=lambda marked: order.append(("mark", marked is job))), \
                 unittest.mock.patch('arm.ripper.identify._wait_for_drive_ready', return_value=True), \
                 unittest.mock.patch('pathlib.Path.exists', return_value=True), \
                 unittest.mock.patch('arm.ripper.main.db'):
                main_mod.main()
            assert order == ["scan", ("mark", True), "rip"]
        finally:
            main_mod.job = old_job

    def test_music_routes_to_music_brainz(self):
        import arm.ripper.main as main_mod

        job = self._make_job('music')
        job.build_final_path.return_value = '/home/arm/music/Test'
        old_job = main_mod.job
        main_mod.job = job
        try:
            with unittest.mock.patch('arm.ripper.main.identify.identify'), \
                 unittest.mock.patch('arm.ripper.main.logger.setup_job_log', return_value='test.log'), \
                 unittest.mock.patch('arm.ripper.main.utils.job_dupe_check', return_value=False), \
                 unittest.mock.patch('arm.ripper.main.utils.notify_entry'), \
                 unittest.mock.patch('arm.ripper.main.utils.check_for_wait'), \
                 unittest.mock.patch('arm.ripper.main.log_arm_params'), \
                 unittest.mock.patch('arm.ripper.main.check_fstab'), \
                 unittest.mock.patch('arm.ripper.main.music_brainz.main') as mock_mb, \
                 unittest.mock.patch('arm.ripper.main.utils.rip_music', return_value=True), \
                 unittest.mock.patch('arm.ripper.main.publish_event'), \
                 unittest.mock.patch('arm.ripper.main.utils.scan_emby'), \
                 unittest.mock.patch('arm.ripper.main.db'):
                main_mod.main()
            mock_mb.assert_called_once_with(job)
        finally:
            main_mod.job = old_job

    def test_data_disc_routes_to_rip_data(self):
        import arm.ripper.main as main_mod

        job = self._make_job('data')
        old_job = main_mod.job
        main_mod.job = job
        try:
            with unittest.mock.patch('arm.ripper.main.identify.identify'), \
                 unittest.mock.patch('arm.ripper.main.logger.setup_job_log', return_value='test.log'), \
                 unittest.mock.patch('arm.ripper.main.utils.job_dupe_check', return_value=False), \
                 unittest.mock.patch('arm.ripper.main.utils.notify_entry'), \
                 unittest.mock.patch('arm.ripper.main.utils.check_for_wait'), \
                 unittest.mock.patch('arm.ripper.main.log_arm_params'), \
                 unittest.mock.patch('arm.ripper.main.check_fstab'), \
                 unittest.mock.patch('arm.ripper.main.utils.rip_data', return_value=True) as mock_data, \
                 unittest.mock.patch('arm.ripper.main.publish_event'), \
                 unittest.mock.patch('arm.ripper.main.db'):
                main_mod.main()
            mock_data.assert_called_once_with(job)
            # rip_data only records failures, so main() has to record the success.
            assert job.status == main_mod.JobState.SUCCESS.value
        finally:
            main_mod.job = old_job

    def test_a_failed_data_disc_is_not_marked_as_a_success(self):
        import arm.ripper.main as main_mod

        job = self._make_job('data')
        old_job = main_mod.job
        main_mod.job = job
        try:
            with unittest.mock.patch('arm.ripper.main.identify.identify'), \
                 unittest.mock.patch('arm.ripper.main.logger.setup_job_log', return_value='test.log'), \
                 unittest.mock.patch('arm.ripper.main.utils.job_dupe_check', return_value=False), \
                 unittest.mock.patch('arm.ripper.main.utils.notify_entry'), \
                 unittest.mock.patch('arm.ripper.main.utils.check_for_wait'), \
                 unittest.mock.patch('arm.ripper.main.log_arm_params'), \
                 unittest.mock.patch('arm.ripper.main.check_fstab'), \
                 unittest.mock.patch('arm.ripper.main.utils.rip_data', return_value=False), \
                 unittest.mock.patch('arm.ripper.main.publish_event') as mock_publish, \
                 unittest.mock.patch('arm.ripper.main.db'):
                main_mod.main()
            # rip_data records the failure itself. main() must not write a success over it.
            assert job.status != main_mod.JobState.SUCCESS.value
            mock_publish.assert_not_called()
        finally:
            main_mod.job = old_job

    def test_the_drives_session_is_hinted_before_and_applied_after_identification(self):
        """A disc image session turns the disc into a data disc once its type
        is known, so it takes the data path and is never scanned for titles."""
        import arm.ripper.main as main_mod

        job = self._make_job('bluray')
        session = unittest.mock.MagicMock()
        order = []

        def apply(applied_job, applied_session, _updater):
            order.append("apply")
            assert applied_job is job and applied_session is session
            applied_job.disctype = "data"
            return True

        old_job = main_mod.job
        main_mod.job = job
        try:
            with unittest.mock.patch('arm.ripper.main.sessions.session_for_job', return_value=session), \
                 unittest.mock.patch('arm.ripper.main.sessions.hint_video_type',
                                     side_effect=lambda *_: order.append("hint")), \
                 unittest.mock.patch('arm.ripper.main.identify.identify',
                                     side_effect=lambda *_: order.append("identify")), \
                 unittest.mock.patch('arm.ripper.main.sessions.apply_to_job', side_effect=apply), \
                 unittest.mock.patch('arm.ripper.main.logger.setup_job_log', return_value='test.log'), \
                 unittest.mock.patch('arm.ripper.main.utils.job_dupe_check',
                                     side_effect=lambda *_: order.append("earlier rip")), \
                 unittest.mock.patch('arm.ripper.main.utils.notify_entry'), \
                 unittest.mock.patch('arm.ripper.main.utils.check_for_wait'), \
                 unittest.mock.patch('arm.ripper.main.log_arm_params'), \
                 unittest.mock.patch('arm.ripper.main.check_fstab'), \
                 unittest.mock.patch('arm.ripper.main.makemkv.prescan_track_info') as mock_prescan, \
                 unittest.mock.patch('arm.ripper.main.arm_ripper.rip_visual_media') as mock_video, \
                 unittest.mock.patch('arm.ripper.main.utils.rip_data', return_value=True) as mock_data, \
                 unittest.mock.patch('arm.ripper.main.publish_event'), \
                 unittest.mock.patch('arm.ripper.main.db'):
                main_mod.main()
            # An earlier rip of the same disc hands its type to the job. The
            # session is applied after that, so the session's type stands.
            assert order == ["hint", "identify", "earlier rip", "apply"]
            mock_data.assert_called_once_with(job)
            mock_prescan.assert_not_called()
            mock_video.assert_not_called()
        finally:
            main_mod.job = old_job

    def test_unknown_disc_logs_critical(self):
        import arm.ripper.main as main_mod

        job = self._make_job('unknown_type')
        old_job = main_mod.job
        main_mod.job = job
        try:
            with unittest.mock.patch('arm.ripper.main.identify.identify'), \
                 unittest.mock.patch('arm.ripper.main.logger.setup_job_log', return_value='test.log'), \
                 unittest.mock.patch('arm.ripper.main.utils.job_dupe_check', return_value=False), \
                 unittest.mock.patch('arm.ripper.main.utils.notify_entry'), \
                 unittest.mock.patch('arm.ripper.main.utils.check_for_wait'), \
                 unittest.mock.patch('arm.ripper.main.log_arm_params'), \
                 unittest.mock.patch('arm.ripper.main.check_fstab'), \
                 unittest.mock.patch('arm.ripper.main.logging') as mock_log, \
                 unittest.mock.patch('arm.ripper.main.db'):
                main_mod.main()
            mock_log.critical.assert_called()
        finally:
            main_mod.job = old_job

    def test_music_rip_failure(self):
        import arm.ripper.main as main_mod

        job = self._make_job('music')
        job.build_final_path.return_value = '/home/arm/music/Test'
        old_job = main_mod.job
        main_mod.job = job
        try:
            with unittest.mock.patch('arm.ripper.main.identify.identify'), \
                 unittest.mock.patch('arm.ripper.main.logger.setup_job_log', return_value='test.log'), \
                 unittest.mock.patch('arm.ripper.main.utils.job_dupe_check', return_value=False), \
                 unittest.mock.patch('arm.ripper.main.utils.notify_entry'), \
                 unittest.mock.patch('arm.ripper.main.utils.check_for_wait'), \
                 unittest.mock.patch('arm.ripper.main.log_arm_params'), \
                 unittest.mock.patch('arm.ripper.main.check_fstab'), \
                 unittest.mock.patch('arm.ripper.main.music_brainz.main'), \
                 unittest.mock.patch('arm.ripper.main.utils.rip_music', return_value=False), \
                 unittest.mock.patch('arm.ripper.main.logging') as mock_log, \
                 unittest.mock.patch('arm.ripper.main.db'):
                main_mod.main()
            mock_log.critical.assert_called()
        finally:
            main_mod.job = old_job

    def test_tvdb_matching_attempted_for_series(self):
        """TVDB matching is attempted when video_type=series and API key set."""
        import arm.ripper.main as main_mod
        import arm.config.config as cfg

        job = self._make_job('dvd', video_type='series')
        job.tracks = [unittest.mock.MagicMock(episode_number=None)]
        old_job = main_mod.job
        main_mod.job = job
        old_key = cfg.arm_config.get('TVDB_API_KEY')
        cfg.arm_config['TVDB_API_KEY'] = 'test-key'
        try:
            with unittest.mock.patch('arm.ripper.main.identify.identify'), \
                 unittest.mock.patch('arm.ripper.main.logger.setup_job_log', return_value='test.log'), \
                 unittest.mock.patch('arm.ripper.main.utils.job_dupe_check', return_value=False), \
                 unittest.mock.patch('arm.ripper.main.utils.notify_entry'), \
                 unittest.mock.patch('arm.ripper.main.utils.check_for_wait'), \
                 unittest.mock.patch('arm.ripper.main.log_arm_params'), \
                 unittest.mock.patch('arm.ripper.main.check_fstab'), \
                 unittest.mock.patch('arm.ripper.main.arm_ripper.rip_visual_media'), \
                 unittest.mock.patch('arm.ripper.main.makemkv.prep_mkv'), \
                 unittest.mock.patch('arm.ripper.main.makemkv.prescan_track_info'), \
                 unittest.mock.patch('arm.ripper.identify._wait_for_drive_ready', return_value=True), \
                 unittest.mock.patch('pathlib.Path.exists', return_value=True), \
                 unittest.mock.patch('arm.services.tvdb_sync.match_episodes_sync', return_value=True) as mock_tvdb, \
                 unittest.mock.patch('arm.ripper.main.db'):
                main_mod.main()
            mock_tvdb.assert_called_once()
        finally:
            main_mod.job = old_job
            if old_key is not None:
                cfg.arm_config['TVDB_API_KEY'] = old_key
            else:
                cfg.arm_config.pop('TVDB_API_KEY', None)


class TestPreScanRetry:
    """Test pre-scan retry logic in main()."""

    def test_prescan_retries_on_failure(self):
        """Pre-scan retries up to 3 times with increasing wait."""
        import arm.ripper.main as main_mod

        job = unittest.mock.MagicMock()
        job.disctype = 'bluray'
        job.video_type = 'movie'
        job.title = 'Test'
        job.label = 'TEST'
        job.has_track_99 = False
        job.devpath = '/dev/sr0'
        job.job_id = 1
        job.tracks = []  # Empty tracks to trigger pre-scan
        # Per-drive prescan overrides must be None so global fallbacks are used
        job.drive.prescan_timeout = None
        job.drive.prescan_retries = None
        job.drive.prescan_cache_mb = None
        job.drive.disc_enum_timeout = None

        old_job = main_mod.job
        main_mod.job = job
        try:
            # Use a side_effect for db.session.expire that does nothing
            mock_db = unittest.mock.MagicMock()
            with unittest.mock.patch('arm.ripper.main.identify.identify'), \
                 unittest.mock.patch('arm.ripper.main.logger.setup_job_log', return_value='test.log'), \
                 unittest.mock.patch('arm.ripper.main.utils.job_dupe_check', return_value=False), \
                 unittest.mock.patch('arm.ripper.main.utils.notify_entry'), \
                 unittest.mock.patch('arm.ripper.main.utils.check_for_wait'), \
                 unittest.mock.patch('arm.ripper.main.log_arm_params'), \
                 unittest.mock.patch('arm.ripper.main.check_fstab'), \
                 unittest.mock.patch('arm.ripper.main.arm_ripper.rip_visual_media'), \
                 unittest.mock.patch('arm.ripper.main.makemkv.prep_mkv'), \
                 unittest.mock.patch('arm.ripper.main.makemkv.prescan_track_info',
                                     side_effect=RuntimeError("scan failed")) as mock_prescan, \
                 unittest.mock.patch('arm.ripper.identify._wait_for_drive_ready', return_value=True), \
                 unittest.mock.patch('pathlib.Path.exists', return_value=True), \
                 unittest.mock.patch('arm.ripper.main.time.sleep'), \
                 unittest.mock.patch('arm.ripper.main.db'):
                main_mod.main()
            assert mock_prescan.call_count == 3
        finally:
            main_mod.job = old_job

    def test_a_stop_request_during_the_prescan_is_not_retried(self):
        """Abandoning a job sends SIGTERM. The pre-scan's retry loop must let
        that through, not count it as a failed scan and try again."""
        import arm.ripper.main as main_mod
        from arm.ripper.utils import RipperStopped

        job = unittest.mock.MagicMock()
        job.disctype = 'bluray'
        job.video_type = 'movie'
        job.title = 'Test'
        job.label = 'TEST'
        job.has_track_99 = False
        job.devpath = '/dev/sr0'
        job.job_id = 1
        job.tracks = []
        job.drive.prescan_timeout = None
        job.drive.prescan_retries = None
        job.drive.prescan_cache_mb = None
        job.drive.disc_enum_timeout = None

        old_job = main_mod.job
        main_mod.job = job
        try:
            with unittest.mock.patch('arm.ripper.main.identify.identify'), \
                 unittest.mock.patch('arm.ripper.main.logger.setup_job_log', return_value='test.log'), \
                 unittest.mock.patch('arm.ripper.main.utils.job_dupe_check', return_value=False), \
                 unittest.mock.patch('arm.ripper.main.utils.notify_entry'), \
                 unittest.mock.patch('arm.ripper.main.utils.check_for_wait'), \
                 unittest.mock.patch('arm.ripper.main.log_arm_params'), \
                 unittest.mock.patch('arm.ripper.main.check_fstab'), \
                 unittest.mock.patch('arm.ripper.main.arm_ripper.rip_visual_media') as mock_rip, \
                 unittest.mock.patch('arm.ripper.main.makemkv.prep_mkv'), \
                 unittest.mock.patch('arm.ripper.main.makemkv.prescan_track_info',
                                     side_effect=RipperStopped("Received signal 15")) as mock_prescan, \
                 unittest.mock.patch('arm.ripper.identify._wait_for_drive_ready', return_value=True), \
                 unittest.mock.patch('pathlib.Path.exists', return_value=True), \
                 unittest.mock.patch('arm.ripper.main.time.sleep'), \
                 unittest.mock.patch('arm.ripper.main.db'):
                with pytest.raises(RipperStopped):
                    main_mod.main()
            assert mock_prescan.call_count == 1
            mock_rip.assert_not_called()
        finally:
            main_mod.job = old_job

    def test_the_stop_signal_raises_a_stop_request(self):
        """setup() installs the handler. What it raises must not be an Exception,
        or any handler that catches Exception to retry would swallow it."""
        import signal as signal_mod
        import arm.ripper.main as main_mod
        from arm.ripper.utils import RipperStopped

        assert not issubclass(RipperStopped, Exception)

        installed = {}
        with unittest.mock.patch('arm.ripper.main.signal',
                                 side_effect=lambda number, handler: installed.__setitem__(number, handler)), \
             unittest.mock.patch('arm.ripper.main.entry', side_effect=SystemExit(0)):
            with pytest.raises(SystemExit):
                main_mod.setup()

        handler = installed[signal_mod.SIGTERM]
        frame = unittest.mock.MagicMock()
        frame.f_code.co_filename = "makemkv.py"
        frame.f_lineno = 1
        with unittest.mock.patch('traceback.format_stack', return_value=[]):
            with pytest.raises(RipperStopped, match="Received signal"):
                handler(signal_mod.SIGTERM, frame)
