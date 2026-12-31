from unittest.mock import Mock

from fluxtuner.core.podcast_playback import PodcastSession
from fluxtuner.players.base import LocalIPCTimeout, PlayerError
from fluxtuner.players.podcast_playback import NativePodcastPlayback


def native():
    backend = Mock()
    coordinator = NativePodcastPlayback(backend)
    owner = PodcastSession(1, 2, "Episode", "token", 1200.0, 1200.0)
    owner.last_write = -100.0
    coordinator.session = owner
    coordinator.persist = Mock(return_value=True)
    backend.get_state.return_value = {
        "playing": True,
        "position": 1.0,
        "duration": 3600.0,
        "seekable": True,
    }
    return coordinator, backend, owner


def test_native_consumers_receive_one_sample_and_no_retried_resume():
    coordinator, backend, owner = native()
    render, status = Mock(), Mock()
    backend.seek_podcast.side_effect = PlayerError("fixture")
    backend.is_playing.return_value = True
    assert coordinator.poll(render, status).active
    render.assert_not_called()
    assert owner.resume is None
    assert coordinator.poll(render, status).active
    assert backend.get_state.call_count == 2
    backend.seek_podcast.assert_called_once_with(1200.0)
    render.assert_called_once_with(owner, backend.get_state.return_value)
    assert owner.position_for_write() == 1200.0


def test_native_uncertain_manual_seek_requires_confirmation_and_stale_identity_is_rejected():
    coordinator, backend, owner = native()
    backend.seek_podcast.side_effect = LocalIPCTimeout("fixture")
    assert not coordinator.seek(owner, 300.0)
    assert owner.resume_floor == 1200.0
    assert owner.position_for_write() == 1200.0
    owner.sample(position=299.0, duration=3600.0)
    assert owner.position_for_write() == 299.0
    coordinator.session = PodcastSession(1, 3, "Next", "new-token", 0, None)
    assert not coordinator.seek(owner, 500.0)
    backend.seek_podcast.assert_called_once_with(300.0)


def test_native_read_timeout_is_bounded_and_terminal_result_preserves_owner_until_finish():
    coordinator, backend, owner = native()
    backend.get_state.side_effect = LocalIPCTimeout("fixture")
    render, status = Mock(), Mock()
    assert coordinator.poll(render, status).active
    result = coordinator.poll(render, status)
    assert not result.active and not result.listened
    assert coordinator.session is owner
    assert coordinator.finish(sample=False)
    assert coordinator.session is None
    coordinator.persist.assert_called_once_with(owner, finish=True, listened=None)
    assert backend.get_state.call_count == 2
    backend.stop.assert_not_called()  # source lifecycle belongs to the interface


def test_native_replaced_session_signals_terminal_without_touching_new_owner():
    coordinator, backend, owner = native()
    render, status = Mock(), Mock()
    assert coordinator.poll(render, status).active
    coordinator.persist.return_value = False
    result = coordinator.poll(render, status)
    assert not result.active and result.message == "Podcast session was replaced."
    assert not result.listened
    assert coordinator.session is owner
    assert coordinator.finish(sample=False)
    backend.stop.assert_not_called()


def test_episode_timing_uses_observed_duration_and_isolated_progress():
    coordinator, backend, owner = native()
    owner.resume = None
    row = {"id": 2, "duration_seconds": 4592, "position_seconds": 0}
    assert coordinator.episode_timing(1, row) == (0, 4592, True)
    backend.get_state.return_value.update(position=16.0, duration=4331.0)
    assert coordinator.poll(Mock(), Mock()).active
    assert coordinator.episode_timing(1, row) == (16.0, 4331.0, True)
    assert coordinator.episode_timing(2, row) == (0, 4592, False)
    assert coordinator.episode_timing(1, {**row, "id": 3}) == (0, 4592, False)
    assert coordinator.finish(sample=False)
    assert coordinator.episode_timing(1, {**row, "position_seconds": 16}) == (
        16,
        4331.0,
        False,
    )
    backend.get_state.assert_called_once_with()


def test_episode_timing_ignores_pending_resume_and_retains_duration_on_final_sample():
    coordinator, backend, owner = native()
    row = {"id": 2, "duration_seconds": 4592, "position_seconds": 1200}
    assert coordinator.poll(Mock(), Mock()).active
    assert coordinator.episode_timing(1, row) == (1200, 3600, True)
    backend.get_state.return_value.update(position=1205.0, duration=4331.0)
    assert coordinator.finish()
    assert coordinator.episode_timing(1, {**row, "position_seconds": 1205}) == (
        1205,
        4331.0,
        False,
    )


def test_episode_duration_cache_is_bounded():
    coordinator, backend, _owner = native()
    for episode_id in range(129):
        coordinator.session = PodcastSession(1, episode_id, "Episode", "token", 0, None)
        assert coordinator.poll(Mock(), Mock()).active
    coordinator.finish(sample=False)
    assert len(coordinator._durations) == 128
    assert coordinator.episode_timing(
        1, {"id": 0, "duration_seconds": 4592, "position_seconds": 0}
    ) == (0, 4592, False)
    assert backend.get_state.call_count == 129
