"""Tests for prep_mkv() persisting key validity to AppState."""
import subprocess
import unittest.mock

import pytest

from arm.database import db
from arm.models.app_state import AppState


@pytest.fixture
def app_state(app_context):
    """Ensure AppState singleton exists."""
    state = AppState(id=1, ripping_paused=False, setup_complete=True)
    db.session.add(state)
    db.session.commit()
    return state


class TestPrepMkvPersistence:
    def test_success_persists_valid(self, app_state):
        """On successful key update, AppState.makemkv_key_valid is True."""
        with unittest.mock.patch("arm.ripper.makemkv.subprocess.run") as mock_run, \
             unittest.mock.patch("arm.ripper.makemkv.cfg.arm_config", {
                 "INSTALLPATH": "/opt/arm",
                 "MAKEMKV_PERMA_KEY": "",
             }):
            mock_run.return_value = subprocess.CompletedProcess(
                args=[], returncode=0, stdout=b"Key updated"
            )
            from arm.ripper.makemkv import prep_mkv
            prep_mkv()

        state = AppState.get()
        assert state.makemkv_key_valid is True
        assert state.makemkv_key_checked_at is not None

    def test_failure_persists_invalid(self, app_state):
        """On UpdateKeyRunTimeError, AppState.makemkv_key_valid is False."""
        from arm.ripper.makemkv import prep_mkv, UpdateKeyRunTimeError

        with unittest.mock.patch("arm.ripper.makemkv.subprocess.run") as mock_run, \
             unittest.mock.patch("arm.ripper.makemkv.cfg.arm_config", {
                 "INSTALLPATH": "/opt/arm",
                 "MAKEMKV_PERMA_KEY": "",
             }):
            mock_run.side_effect = subprocess.CalledProcessError(
                40, ["bash", "/opt/arm/scripts/update_key.sh"], output=b""
            )
            with pytest.raises(UpdateKeyRunTimeError):
                prep_mkv()

        state = AppState.get()
        assert state.makemkv_key_valid is False
        assert state.makemkv_key_checked_at is not None

    def _run_failing(self, returncode):
        from arm.ripper.makemkv import prep_mkv

        with unittest.mock.patch("arm.ripper.makemkv.subprocess.run") as mock_run, \
             unittest.mock.patch("arm.ripper.makemkv.cfg.arm_config", {
                 "INSTALLPATH": "/opt/arm",
                 "MAKEMKV_PERMA_KEY": "",
             }):
            mock_run.side_effect = subprocess.CalledProcessError(
                returncode, ["bash", "/opt/arm/scripts/update_key.sh"], output=b""
            )
            prep_mkv()

    def test_unreachable_key_source_continues_with_the_saved_key(self, app_state, tmp_path, monkeypatch):
        """forum.makemkv.com being down doesn't fail the job when a key is on disk,
        and it doesn't change what the last real check recorded."""
        from arm.ripper import makemkv

        settings = tmp_path / "settings.conf"
        settings.write_text('app_Key = "T-abcdefghijklmnopqrstuvwxyz0123456789"\n')
        monkeypatch.setattr(makemkv, "MAKEMKV_SETTINGS_FILE", str(settings))

        state = AppState.get()
        state.makemkv_key_valid = True
        state.makemkv_key_checked_at = None
        from arm.database import db
        db.session.commit()

        self._run_failing(makemkv.UpdateKeyErrorCodes.URL_ERROR)

        state = AppState.get()
        assert state.makemkv_key_valid is True
        assert state.makemkv_key_checked_at is None

    def test_unreachable_key_source_fails_when_no_key_is_saved(self, app_state, tmp_path, monkeypatch):
        from arm.ripper import makemkv

        settings = tmp_path / "settings.conf"
        settings.write_text('app_DefaultSelectionString = "-sel:all"\n')
        monkeypatch.setattr(makemkv, "MAKEMKV_SETTINGS_FILE", str(settings))

        with pytest.raises(makemkv.UpdateKeyRunTimeError):
            self._run_failing(makemkv.UpdateKeyErrorCodes.URL_ERROR)
        assert AppState.get().makemkv_key_valid is False

    def test_a_rejected_key_still_fails_with_a_key_saved(self, app_state, tmp_path, monkeypatch):
        """Only an unreachable source is forgiven. Any other failure of the update still stops the job."""
        from arm.ripper import makemkv

        settings = tmp_path / "settings.conf"
        settings.write_text('app_Key = "T-abcdefghijklmnopqrstuvwxyz0123456789"\n')
        monkeypatch.setattr(makemkv, "MAKEMKV_SETTINGS_FILE", str(settings))

        other = next(c for c in makemkv.UpdateKeyErrorCodes if c != makemkv.UpdateKeyErrorCodes.URL_ERROR)
        with pytest.raises(makemkv.UpdateKeyRunTimeError):
            self._run_failing(other)
        assert AppState.get().makemkv_key_valid is False
