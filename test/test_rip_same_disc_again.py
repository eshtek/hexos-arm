"""A disc that was ripped before is put in again.

ARM reuses the title and year of the earlier successful rip. The earlier
rip is read as a dictionary of text, where a poster address is only present
when the rip had one, and an empty value reads as the text "None".
"""
import json
import logging
import sys
import unittest.mock

import pytest

from arm.database import db
from arm.models.job import Job
from arm.ripper import logger as arm_logger
from arm.ripper.utils import job_dupe_check


@pytest.fixture
def earlier_rip(app_context, sample_job):
    """A successful earlier rip of the disc in ``sample_job``. Call it with the fields to set."""
    def make(**fields):
        with unittest.mock.patch.object(Job, 'parse_udev'), \
             unittest.mock.patch.object(Job, 'get_pid'):
            old = Job('/dev/sr0')
        old.label = sample_job.label
        old.status = 'success'
        old.title = fields.pop('title', 'Akira')
        old.title_auto = old.title
        old.year = fields.pop('year', '2021')
        old.video_type = fields.pop('video_type', 'unknown')
        old.hasnicetitle = fields.pop('hasnicetitle', False)
        old.title_manual = fields.pop('title_manual', None)
        assert not fields
        db.session.add(old)
        db.session.commit()
        return old
    return make


def test_a_disc_ripped_before_with_no_poster_starts(earlier_rip, sample_job):
    """The real case: the first rip found no poster, and the second job stopped with KeyError('poster_url')."""
    earlier_rip()

    assert job_dupe_check(sample_job) is True


def test_the_earlier_title_and_year_are_reused(earlier_rip, sample_job):
    earlier_rip(title='Akira', year='2021-07-01', hasnicetitle=True)

    job_dupe_check(sample_job)

    assert sample_job.title == 'Akira'
    assert sample_job.year == '2021'
    assert sample_job.hasnicetitle is True


@pytest.fixture
def identified_by_thediscdb(sample_job):
    """The new job's disc was found in TheDiscDB."""
    sample_job.title = sample_job.title_auto = 'Akira'
    sample_job.year = sample_job.year_auto = '1988'
    sample_job.video_type = 'movie'
    sample_job.hasnicetitle = True
    sample_job.disc_match = json.dumps({"title": "Akira", "year": "1988", "titles": []})
    db.session.commit()
    return sample_job


def test_an_earlier_label_guess_does_not_replace_a_thediscdb_match(earlier_rip, identified_by_thediscdb):
    """The first rip, before the lookup existed, filed the film under the year the disc was made."""
    earlier_rip(title='AKIRA_UHD', year='2021', hasnicetitle=False)

    assert job_dupe_check(identified_by_thediscdb) is True

    job = identified_by_thediscdb
    assert (job.title, job.year, job.video_type, job.hasnicetitle) == ('Akira', '1988', 'movie', True)


def test_a_title_typed_in_for_the_earlier_rip_still_wins(earlier_rip, identified_by_thediscdb):
    earlier_rip(title='Akira (Remaster)', year='1988', hasnicetitle=True, title_manual='Akira (Remaster)')

    job_dupe_check(identified_by_thediscdb)

    assert identified_by_thediscdb.title == 'Akira (Remaster)'


def test_an_earlier_rip_with_no_title_or_year_gives_none_of_its_own(earlier_rip, sample_job):
    earlier_rip(title=None, year=None)

    job_dupe_check(sample_job)

    assert sample_job.title == sample_job.label
    assert sample_job.year == ''


@pytest.mark.parametrize('earlier_type', ['unknown', None])
def test_an_earlier_rip_of_unknown_type_does_not_wipe_the_type(earlier_rip, sample_job, earlier_type):
    """The new job may know more than the old one did: a session, or a lookup that now works."""
    sample_job.video_type = 'series'
    db.session.commit()
    earlier_rip(video_type=earlier_type)

    job_dupe_check(sample_job)

    assert sample_job.video_type == 'series'


def test_an_earlier_rip_of_known_type_sets_the_type(earlier_rip, sample_job):
    sample_job.video_type = 'unknown'
    db.session.commit()
    earlier_rip(video_type='movie', hasnicetitle=True)

    job_dupe_check(sample_job)

    assert sample_job.video_type == 'movie'


@pytest.mark.parametrize('formatter', ['_json_formatter', '_syslog_formatter'])
def test_a_logged_error_carries_its_traceback(formatter):
    """The fatal error above was logged as "<traceback object at 0x...>", with no way to find the line."""
    try:
        {}['poster_url']
    except KeyError as error:
        record = logging.LogRecord('root', logging.CRITICAL, __file__, 1, error, None, sys.exc_info())

    line = getattr(arm_logger, formatter)().format(record)

    assert 'traceback object at' not in line
    assert 'Traceback (most recent call last)' in line
    assert 'test_rip_same_disc_again.py' in line
    if formatter == '_json_formatter':
        assert "KeyError: 'poster_url'" in json.loads(line)['exception']
