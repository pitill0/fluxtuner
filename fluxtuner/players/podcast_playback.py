# SPDX-License-Identifier: MIT
"""Native podcast playback orchestration, shared by GTK and Textual."""

from __future__ import annotations

import sqlite3
import time
from collections import OrderedDict
from collections.abc import Callable
from contextlib import closing, suppress
from dataclasses import dataclass
from typing import Any

from fluxtuner.core import db, podcast_playback
from fluxtuner.core.podcast_playback import PodcastSession
from fluxtuner.players.base import LocalIPCTimeout, PlayerError
from fluxtuner.players.mpv import MpvController

_OPERATION_ERRORS = (ValueError, RuntimeError, OSError, sqlite3.Error)


@dataclass(frozen=True)
class PodcastPollResult:
    active: bool
    message: str | None = None
    listened: bool = False


class NativePodcastPlayback:
    """One serialized interface owner, one existing mpv controller.

    The interface owns timers, source transitions, volume/mute, widgets and
    worker generations. It must consume terminal poll results before starting
    another session. No thread, new player or retry loop is created here.
    """

    def __init__(self, player: MpvController) -> None:
        self.player = player
        self.session: PodcastSession | None = None
        self.timed_out = False
        self._durations: OrderedDict[tuple[int, int], float] = OrderedDict()

    def start(
        self, profile_id: int, episode_id: int, title: str, url: str, demuxer: str, *, restart: bool
    ) -> None:
        with closing(db.connect()) as conn, conn:
            session = podcast_playback.begin_session(
                conn, profile_id, episode_id, title, restart=restart
            )
        self.session = session
        self.timed_out = False
        self.player.play_podcast(url, demuxer=demuxer)

    def persist(
        self, session: PodcastSession, *, finish: bool = False, listened: bool | None = None
    ) -> bool:
        with closing(db.connect()) as conn, conn:
            saved = podcast_playback.persist_progress(
                conn, session, finish=finish, listened=listened
            )
        session.record_write(time.monotonic(), saved, listened=listened)
        return saved

    def _sample(self, session: PodcastSession, state: dict[str, Any]) -> None:
        session.sample(position=state.get("position"), duration=state.get("duration"))
        if session.duration:
            key = (session.profile_id, session.episode_id)
            self._durations[key] = session.duration
            self._durations.move_to_end(key)
            if len(self._durations) > 128:
                self._durations.popitem(last=False)

    def episode_timing(
        self, profile_id: int, row: sqlite3.Row
    ) -> tuple[float | None, float | None, bool]:
        """Display-only projection; bookmarks and completion policy remain unchanged."""
        key = (profile_id, int(row["id"]))
        session = self.session
        active = session is not None and (session.profile_id, session.episode_id) == key
        duration = self._durations.get(key, row["duration_seconds"])
        position = row["position_seconds"]
        if active and session is not None:
            duration = session.duration or duration
            if session.last_sample is not None:
                position = session.last_sample
        return position, duration, active

    def _resume(
        self, session: PodcastSession, state: dict[str, Any], status: Callable[[str], None]
    ) -> bool:
        pending = session.resume is not None
        target = session.take_resume_target(
            position=state.get("position"), seekable=bool(state.get("seekable"))
        )
        if target is not None:
            try:
                self.player.seek_podcast(target)
            except LocalIPCTimeout:
                raise
            except PlayerError:
                if not self.player.is_playing():
                    raise
                status("Podcast resume failed; playing from the current position.")
            return True
        if pending and session.resume is None:
            status("Podcast is not seekable; resuming from the beginning.")
        return False

    def seek(self, expected: PodcastSession, target: float) -> bool:
        if self.session is not expected:
            return False
        expected.begin_manual_seek()
        try:
            self.player.seek_podcast(target)
        except _OPERATION_ERRORS as exc:
            expected.note_manual_seek(
                target, accepted=False, uncertain=isinstance(exc, LocalIPCTimeout)
            )
            return False
        expected.note_manual_seek(target, accepted=True, uncertain=False)
        return True

    def poll(
        self,
        render: Callable[[PodcastSession, dict[str, Any]], None],
        status: Callable[[str], None],
    ) -> PodcastPollResult:
        # Render the same sample before a periodic write, as in qualified M1.
        # UI callbacks are synchronous and must not schedule/reenter playback here.
        session = self.session
        if session is None:
            return PodcastPollResult(False)
        try:
            state = self.player.get_state()
            if not state.get("playing"):
                return PodcastPollResult(False, "Podcast interrupted.")
            self._sample(session, state)
            if state.get("eof"):
                listened = session.completed()
                return PodcastPollResult(
                    False, "Podcast ended." if listened else "Podcast interrupted.", listened
                )
            if self._resume(session, state, status):
                return PodcastPollResult(True)
            self.timed_out = False
            render(session, state)
            if session.checkpoint_due(time.monotonic()) and not self.persist(session):
                return PodcastPollResult(False, "Podcast session was replaced.")
            return PodcastPollResult(True)
        except LocalIPCTimeout:
            if not self.timed_out:
                self.timed_out = True
                return PodcastPollResult(True)
            return PodcastPollResult(False, "Podcast player timed out.")
        except _OPERATION_ERRORS:
            return PodcastPollResult(False, "Podcast playback interrupted.")

    def pause(self) -> bool:
        if self.session is None:
            return True
        try:
            self.player.toggle_pause()
            session = self.session
            if session is not None:
                self._sample(session, self.player.get_state())
                self.persist(session)
        except _OPERATION_ERRORS:
            return False
        return True

    def finish(self, *, sample: bool = True, listened: bool | None = None) -> bool | None:
        session, self.session = self.session, None
        self.timed_out = False
        if session is None:
            return None
        if sample:
            with suppress(*_OPERATION_ERRORS):
                self._sample(session, self.player.get_state())
        try:
            self.persist(session, finish=True, listened=listened)
        except _OPERATION_ERRORS:
            return False
        return True
