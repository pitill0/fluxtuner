"""Contracts for shared local session decisions, no real player or UI."""

from pathlib import Path
from unittest.mock import Mock, call

import pytest

from fluxtuner.core.local_audio import LocalTrack
from fluxtuner.core.local_playback import LocalPlaybackCoordinator, LocalPollStatus
from fluxtuner.core.local_queue import LocalQueue
from fluxtuner.players.base import LocalIPCTimeout, PlayerAdapter, PlayerError


def queue_at(index=0, **modes):
    root = Path("/music")
    tracks = tuple(LocalTrack(root / f"{i}.mp3", str(i)) for i in range(3))
    return LocalQueue.start(root, tracks, index, **modes)


@pytest.fixture
def session():
    coordinator = LocalPlaybackCoordinator()
    queue = queue_at()
    coordinator.activate(queue)
    backend = Mock(spec=PlayerAdapter)
    backend.is_playing.return_value = True
    backend.local_eof_reached.return_value = False
    backend.get_state.return_value = {"playing": True, "paused": True, "volume": 45}
    yield coordinator, queue, backend
    assert {entry[0] for entry in backend.mock_calls} <= {
        "is_playing",
        "local_eof_reached",
        "get_state",
    }


def test_read_only_snapshot(session):
    coordinator, queue, backend = session
    token = coordinator.session
    assert token is not None
    result = coordinator.poll(token, backend)
    assert result.status is LocalPollStatus.PLAYING
    assert result.snapshot == backend.get_state.return_value
    assert result.snapshot is not backend.get_state.return_value
    assert coordinator.queue is queue
    assert backend.mock_calls == [call.is_playing(), call.local_eof_reached(), call.get_state()]


def test_stale_after_clear_or_replacement(session):
    coordinator, _, backend = session
    token = coordinator.session
    assert token is not None
    coordinator.clear()
    assert coordinator.poll(token, backend).status is LocalPollStatus.STALE
    coordinator.activate(queue_at())
    assert coordinator.poll(token, backend).status is LocalPollStatus.STALE
    assert backend.mock_calls == []


@pytest.mark.parametrize("operation", ["local_eof_reached", "get_state"])
def test_isolated_timeout_resets_after_complete_poll(session, operation):
    coordinator, queue, backend = session
    token = coordinator.session
    assert token is not None
    method = getattr(backend, operation)
    value = method.return_value
    method.side_effect = [LocalIPCTimeout("deadline"), value, LocalIPCTimeout("deadline"), value]
    for status in (LocalPollStatus.RETRY, LocalPollStatus.PLAYING) * 2:
        result = coordinator.poll(token, backend)
        assert result.status is status
        if status is LocalPollStatus.RETRY:
            assert result.snapshot is None
        assert coordinator.queue is queue
    assert method.call_count == 4
    backend.stop.assert_not_called()
    backend.play_queued_file.assert_not_called()


def test_two_consecutive_timeouts_across_operations(session):
    coordinator, queue, backend = session
    token = coordinator.session
    assert token is not None
    backend.local_eof_reached.side_effect = [LocalIPCTimeout("first"), False]
    backend.get_state.side_effect = LocalIPCTimeout("second")
    assert coordinator.poll(token, backend).status is LocalPollStatus.RETRY
    result = coordinator.poll(token, backend)
    assert result.status is LocalPollStatus.FAILED
    assert result.error == "Local playback failed: second"
    assert coordinator.queue is None
    assert backend.local_eof_reached.call_count == 2
    assert backend.get_state.call_count == 1
    assert coordinator.poll(token, backend).status is LocalPollStatus.STALE
    backend.stop.assert_not_called()


@pytest.mark.parametrize("after_timeout", [False, True])
@pytest.mark.parametrize("failure", ["dead", "socket", "state", "liveness"])
def test_fatal_without_retry(session, after_timeout, failure):
    coordinator, queue, backend = session
    token = coordinator.session
    assert token is not None
    if after_timeout:
        backend.local_eof_reached.side_effect = LocalIPCTimeout("first")
        assert coordinator.poll(token, backend).status is LocalPollStatus.RETRY
        backend.local_eof_reached.side_effect = None
    if failure == "dead":
        backend.is_playing.return_value = False
    elif failure == "socket":
        backend.local_eof_reached.side_effect = PlayerError("socket disconnected")
    elif failure == "state":
        backend.get_state.return_value = {"playing": False}
    else:
        backend.is_playing.side_effect = OSError("liveness failed")
    result = coordinator.poll(token, backend)
    assert result.status is LocalPollStatus.FAILED
    assert result.error and result.error.startswith("Local playback failed: ")
    assert coordinator.queue is None
    backend.stop.assert_not_called()


@pytest.mark.parametrize("liveness", [False, OSError("probe failed")])
def test_timeout_requires_live_backend(session, liveness):
    coordinator, queue, backend = session
    token = coordinator.session
    assert token is not None
    backend.is_playing.side_effect = [True, liveness]
    backend.local_eof_reached.side_effect = LocalIPCTimeout("deadline")
    assert coordinator.poll(token, backend).status is LocalPollStatus.FAILED
    assert coordinator.queue is None


@pytest.mark.parametrize(
    "index,repeat,status,target",
    [
        (0, "off", LocalPollStatus.ADVANCE, 1),
        (2, "off", LocalPollStatus.ENDED, None),
        (2, "all", LocalPollStatus.ADVANCE, 0),
        (1, "one", LocalPollStatus.ADVANCE, 1),
    ],
)
def test_explicit_eof_consumes_session(session, index, repeat, status, target):
    coordinator, _, backend = session
    queue = queue_at(index, repeat=repeat)
    coordinator.activate(queue)
    token = coordinator.session
    assert token is not None
    backend.local_eof_reached.return_value = True
    result = coordinator.poll(token, backend)
    assert result.status is status
    assert coordinator.queue is None
    if target is None:
        assert result.next_queue is None
    else:
        assert result.next_queue is not None
        assert result.next_queue.current == queue.tracks[target]
    assert coordinator.poll(token, backend).status is LocalPollStatus.STALE
    backend.get_state.assert_not_called()
    backend.play_queued_file.assert_not_called()


def test_new_activation_resets_timeout_even_repeat_one(session):
    coordinator, queue, backend = session
    token = coordinator.session
    assert token is not None
    backend.local_eof_reached.side_effect = LocalIPCTimeout("deadline")
    assert coordinator.poll(token, backend).status is LocalPollStatus.RETRY
    coordinator.clear()
    coordinator.activate(queue)
    assert coordinator.poll(token, backend).status is LocalPollStatus.STALE
    new_token = coordinator.session
    assert new_token is not None
    assert coordinator.poll(new_token, backend).status is LocalPollStatus.RETRY


def test_modes_preserve_timeout_and_invalidate_old_queue(session):
    coordinator, queue, backend = session
    token = coordinator.session
    assert token is not None
    backend.local_eof_reached.side_effect = LocalIPCTimeout("deadline")
    assert coordinator.poll(token, backend).status is LocalPollStatus.RETRY
    coordinator.set_modes(True, "one")
    updated = coordinator.queue
    assert updated is not None and updated.shuffle and updated.repeat == "one"
    assert updated.current == queue.current
    assert coordinator.poll(token, backend).status is LocalPollStatus.STALE
    new_token = coordinator.session
    assert new_token is not None
    assert coordinator.poll(new_token, backend).status is LocalPollStatus.FAILED


def test_manual_navigation_does_not_consume_or_repeat_one(session):
    coordinator, _, backend = session
    queue = queue_at(1, repeat="one")
    coordinator.activate(queue)
    previous = coordinator.navigation_target(-1)
    following = coordinator.navigation_target(1)
    assert previous is not None and previous.current == queue.tracks[0]
    assert following is not None and following.current == queue.tracks[2]
    assert coordinator.queue is queue
    assert backend.mock_calls == []
    coordinator.activate(queue_at(2))
    assert coordinator.navigation_target(1) is None
    coordinator.clear()
    coordinator.set_modes(True, "all")
    assert coordinator.navigation_target(-1) is None


def test_eof_after_timeout_advances_only_once(session):
    coordinator, queue, backend = session
    token = coordinator.session
    assert token is not None
    backend.local_eof_reached.side_effect = [LocalIPCTimeout("deadline"), True]
    assert coordinator.poll(token, backend).status is LocalPollStatus.RETRY
    result = coordinator.poll(token, backend)
    assert result.status is LocalPollStatus.ADVANCE
    assert result.next_queue is not None and result.next_queue.current == queue.tracks[1]
    coordinator.activate(result.next_queue)
    assert coordinator.poll(token, backend).status is LocalPollStatus.STALE
    assert backend.local_eof_reached.call_count == 2


def test_coordinators_do_not_share_state(session):
    coordinator, queue, backend = session
    other = LocalPlaybackCoordinator()
    other.activate(queue)
    token = coordinator.session
    other_token = other.session
    assert token is not None and other_token is not None
    assert other.poll(token, backend).status is LocalPollStatus.STALE
    backend.local_eof_reached.side_effect = [LocalIPCTimeout("first"), LocalIPCTimeout("second")]
    assert coordinator.poll(token, backend).status is LocalPollStatus.RETRY
    assert other.poll(other_token, backend).status is LocalPollStatus.RETRY
    coordinator.clear()
    assert other.queue is queue
