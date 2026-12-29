import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta

import pytest

from fluxtuner.core.podcast_playback import PodcastSession, completed_episode, persist_progress
from fluxtuner.core.podcast_status import refresh_is_stale, refresh_timestamp, request_reason


def session():
    return PodcastSession(1, 2, "Episode", "token", 1200.0, 1200.0)


@pytest.mark.parametrize("value", [None, True, float("nan"), float("inf"), -1, 30 * 86400 + 1])
def test_invalid_samples_do_not_confirm_progress(value):
    owner = session()
    owner.sample(position=1.0, duration=3600.0)
    assert owner.take_resume_target(position=1.0, seekable=True) == 1200.0
    owner.sample(position=value, duration=value)
    assert owner.position == 1200.0
    assert owner.last_sample is None
    assert owner.resume_floor == 1200.0
    assert owner.duration == 3600.0


def test_resume_is_consumed_before_mutation_and_clamped_to_duration():
    owner = session()
    owner.sample(position=1.0, duration=600.0)
    assert owner.take_resume_target(position=1.0, seekable=True) == 599.0
    assert owner.take_resume_target(position=1.0, seekable=True) is None
    owner.sample(position=1.0, duration=600.0)
    assert owner.position == 1.0
    assert owner.position_for_write() == 1200.0


def test_nonseekable_resume_is_abandoned_without_losing_bookmark():
    owner = session()
    owner.sample(position=4.0, duration=None)
    assert owner.take_resume_target(position=4.0, seekable=False) is None
    assert owner.resume == 1200.0
    assert owner.take_resume_target(position=5.0, seekable=False) is None
    owner.sample(position=6.0, duration=None)
    assert owner.resume is None
    assert owner.position_for_write() == 1200.0


@pytest.mark.parametrize("accepted,uncertain", [(True, False), (False, True)])
def test_manual_seek_requires_real_sample_within_tolerance(accepted, uncertain):
    owner = session()
    owner.sample(position=1.0, duration=3600.0)
    owner.take_resume_target(position=1.0, seekable=True)
    owner.begin_manual_seek()
    owner.note_manual_seek(300.0, accepted=accepted, uncertain=uncertain)
    assert owner.position_for_write() == 1200.0
    owner.sample(position=302.01, duration=3600.0)
    assert owner.position_for_write() == 1200.0
    owner.sample(position=302.0, duration=3600.0)
    assert owner.resume_floor is None
    assert owner.position_for_write() == 302.0


def test_rejected_new_seek_supersedes_previous_confirmation_target():
    owner = session()
    owner.sample(position=1.0, duration=3600.0)
    owner.take_resume_target(position=1.0, seekable=True)
    owner.begin_manual_seek()
    owner.note_manual_seek(300.0, accepted=True, uncertain=False)
    owner.begin_manual_seek()
    owner.note_manual_seek(400.0, accepted=False, uncertain=False)
    owner.sample(position=300.0, duration=3600.0)
    owner.sample(position=400.0, duration=3600.0)
    assert owner.position_for_write() == 1200.0


def test_progress_releases_floor_and_replay_starts_unprotected():
    owner = session()
    owner.sample(position=1.0, duration=3600.0)
    owner.take_resume_target(position=1.0, seekable=True)
    owner.sample(position=1200.0, duration=3600.0)
    owner.sample(position=4.0, duration=3600.0)
    assert owner.position_for_write() == 4.0
    replay = PodcastSession(1, 2, "Episode", "new-token", 1200.0, None)
    replay.sample(position=1.0, duration=3600.0)
    assert replay.position_for_write() == 1.0


def test_periodic_write_uses_committed_protected_position():
    owner = session()
    owner.sample(position=1.0, duration=3600.0)
    owner.take_resume_target(position=1.0, seekable=True)
    owner.sample(position=2.0, duration=3600.0)
    assert owner.checkpoint_due(10.0)
    owner.record_write(10.0, True)
    assert owner.last_saved_position == 1200.0
    assert not owner.checkpoint_due(19.99)
    assert owner.checkpoint_due(20.0)
    owner.record_write(20.0, False)
    assert owner.last_saved_position == 1200.0


def test_shorter_episode_completion_can_replace_protected_position():
    owner = session()
    owner.sample(position=1.0, duration=600.0)
    owner.take_resume_target(position=1.0, seekable=True)
    owner.sample(position=599.0, duration=600.0)
    assert owner.completed()
    assert owner.position_for_write() == 1200.0
    assert owner.position_for_write(listened=True) == 599.0
    assert not completed_episode(599.0, None)


def test_status_helpers_do_not_leak_urls_and_use_same_staleness_boundary():
    assert (
        request_reason(ValueError("https://example.invalid/private?token=secret")) == "ValueError"
    )
    now = datetime(2026, 12, 28, tzinfo=UTC)
    assert not refresh_is_stale(now - timedelta(seconds=3599), now)
    assert refresh_is_stale(now - timedelta(seconds=3600), now)
    assert refresh_is_stale(refresh_timestamp("invalid"), now)


def test_unverified_completion_cannot_bypass_common_writer():
    owner = session()
    owner.sample(position=1.0, duration=None)
    with closing(sqlite3.connect(":memory:")) as conn:
        with pytest.raises(ValueError, match="completion was not confirmed"):
            persist_progress(conn, owner, finish=True, listened=True)
        owner.take_resume_target(position=5.0, seekable=False)
        owner.sample(position=599.0, duration=600.0)
        with pytest.raises(ValueError, match="completion was not confirmed"):
            persist_progress(conn, owner, finish=False, listened=True)
