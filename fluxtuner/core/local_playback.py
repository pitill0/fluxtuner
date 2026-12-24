"""Shared local session decisions, independent of GTK, Textual and timers."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any, Protocol

from fluxtuner.core.local_queue import LocalQueue, RepeatMode
from fluxtuner.players.base import LocalIPCTimeout

_EXITED = "Local player exited before confirmed EOF; check the file and audio output."


class LocalPollBackend(Protocol):
    """Only the read-only backend operations used by a local session tick."""

    def is_playing(self) -> bool: ...

    def local_eof_reached(self) -> bool: ...

    def get_state(self) -> dict[str, Any]: ...


class LocalPollStatus(Enum):
    STALE = "stale"
    PLAYING = "playing"
    RETRY = "retry"
    ADVANCE = "advance"
    ENDED = "ended"
    FAILED = "failed"


@dataclass(frozen=True, eq=False)
class LocalPlaybackSession:
    """Identity token for a committed playback or mode change."""

    queue: LocalQueue


@dataclass(frozen=True)
class LocalPollResult:
    status: LocalPollStatus
    snapshot: dict[str, Any] | None = None
    next_queue: LocalQueue | None = None
    error: str | None = None


class LocalPlaybackCoordinator:
    """Own the local queue and timeout allowance, not the backend lifecycle.

    A single serialized interface owner must consume each result before the
    next operation. The owner validates paths, starts/stops the player, applies
    volume/mute, renders state and manages timers. Activate only after a
    successful start; clear before stopping or switching sources. There are no
    threads, tasks, callbacks, persistence, station events or mutating IPC here.
    """

    def __init__(self) -> None:
        self._session: LocalPlaybackSession | None = None
        self._timed_out = False

    @property
    def session(self) -> LocalPlaybackSession | None:
        return self._session

    @property
    def queue(self) -> LocalQueue | None:
        return self._session.queue if self._session is not None else None

    def activate(self, queue: LocalQueue) -> None:
        self._session = LocalPlaybackSession(queue)
        self._timed_out = False

    def clear(self) -> None:
        self._session = None
        self._timed_out = False

    def set_modes(self, shuffle: bool, repeat: RepeatMode) -> None:
        if self._session is not None:
            self._session = LocalPlaybackSession(self._session.queue.with_modes(shuffle, repeat))

    def navigation_target(self, direction: int) -> LocalQueue | None:
        """Plan manual navigation without changing the active session."""
        queue = self.queue
        if queue is None:
            return None
        return queue.previous() if direction < 0 else queue.next()

    def poll(self, expected: LocalPlaybackSession, backend: LocalPollBackend) -> LocalPollResult:
        """Poll once; do not retry an IPC exchange or start/stop a process.

        The session identity guards obsolete ticks, including repeat-one. EOF and
        fatal results consume the session; the caller must stop or switch before scheduling a new tick.
        A tolerated timeout preserves the queue and previous rendered snapshot.
        """
        if self._session is not expected:
            return LocalPollResult(LocalPollStatus.STALE)
        try:
            if not backend.is_playing():
                raise RuntimeError(_EXITED)
            if backend.local_eof_reached():
                target = expected.queue.next(automatic=True)
                self.clear()
                if target is None:
                    return LocalPollResult(LocalPollStatus.ENDED)
                return LocalPollResult(LocalPollStatus.ADVANCE, next_queue=target)
            state = backend.get_state()
            if not state.get("playing"):
                raise RuntimeError(_EXITED)
        except Exception as exc:  # noqa: BLE001 - report backend failure to lifecycle owner.
            return self._poll_failure(backend, exc)
        self._timed_out = False
        return LocalPollResult(LocalPollStatus.PLAYING, snapshot=dict(state))

    def _poll_failure(self, backend: LocalPollBackend, exc: Exception) -> LocalPollResult:
        if isinstance(exc, LocalIPCTimeout) and not self._timed_out:
            try:
                alive = backend.is_playing()
            except Exception as check_exc:  # noqa: BLE001 - liveness failure is terminal.
                return self._fail(check_exc)
            if alive:
                self._timed_out = True
                return LocalPollResult(LocalPollStatus.RETRY)
        return self._fail(exc)

    def _fail(self, exc: Exception) -> LocalPollResult:
        self.clear()
        return LocalPollResult(LocalPollStatus.FAILED, error=f"Local playback failed: {exc}")
