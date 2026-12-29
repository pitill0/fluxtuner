# SPDX-License-Identifier: MIT
"""Podcast session policy, independent of player, interface and event loop."""

from __future__ import annotations

import math
import sqlite3
from dataclasses import dataclass, field

_SEEK_CONFIRM_TOLERANCE_SECONDS = 2.0


def _position(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if not math.isfinite(value) or not 0 <= value <= 30 * 86400:
        return None
    return float(value)


def completed_episode(position: float | None, duration: float | None) -> bool:
    # Without a known duration, a network disconnect and a real EOF cannot be
    # distinguished reliably. Keep progress rather than falsely mark listened.
    return (
        position is not None
        and duration is not None
        and duration > 0
        and position >= duration - min(3.0, duration * 0.02)
    )


@dataclass
class PodcastSession:
    """One profile-scoped owner; callers serialize events for this session.

    Samples describe observed media, never requested seek positions. Transport
    errors, scheduling, rendering and ownership of the player remain outside.
    """

    profile_id: int
    episode_id: int
    title: str
    token: str
    position: float
    resume: float | None
    duration: float | None = None
    last_sample: float | None = None
    last_write: float = 0.0
    last_saved_position: float | None = None
    resume_floor: float | None = field(init=False)
    manual_seek_target: float | None = None

    def __post_init__(self) -> None:
        # Explicit replay has no automatic-resume protection.
        self.resume_floor = self.resume

    def sample(self, *, position: object, duration: object) -> None:
        measured_duration = _position(duration)
        if measured_duration:
            self.duration = max(measured_duration, self.duration or 0)
        observed = _position(position)
        if observed is not None and self.resume is None:
            self.position = observed
            self.last_sample = observed
            if self.resume_floor is not None and (
                observed >= self.resume_floor
                or (
                    self.manual_seek_target is not None
                    and abs(observed - self.manual_seek_target) <= _SEEK_CONFIRM_TOLERANCE_SECONDS
                )
            ):
                self.resume_floor = None
                self.manual_seek_target = None

    def take_resume_target(self, *, position: object, seekable: bool) -> float | None:
        """Consume a pending seek before mutation; never retry an uncertain command."""
        observed = _position(position)
        if self.resume is None or observed is None:
            return None
        if seekable and self.duration:
            target = min(self.resume, max(0.0, self.duration - 1))
            self.resume = None
            return target
        if observed >= 5:
            self.resume = None
        return None

    def begin_manual_seek(self) -> None:
        # A newer request supersedes any previous confirmation target.
        self.manual_seek_target = None

    def note_manual_seek(self, target: float, *, accepted: bool, uncertain: bool) -> None:
        # Neither acceptance nor an uncertain mutation confirms a position.
        if accepted or (uncertain and self.resume_floor is not None):
            self.resume = None
            if self.resume_floor is not None:
                self.manual_seek_target = target

    def checkpoint_due(self, now: float) -> bool:
        return (
            self.last_sample is not None
            and now - self.last_write >= 10
            and (
                self.last_saved_position is None
                or abs(self.position - self.last_saved_position) >= 0.5
            )
        )

    def position_for_write(self, *, listened: bool | None = None) -> float:
        if self.resume_floor is not None and listened is not True:
            return max(self.position, self.resume_floor)
        return self.position

    def record_write(self, now: float, saved: bool, *, listened: bool | None = None) -> None:
        self.last_write = now
        if saved:
            self.last_saved_position = self.position_for_write(listened=listened)

    def completed(self) -> bool:
        return completed_episode(self.last_sample, self.duration)


def validate_episode(
    conn: sqlite3.Connection, profile_id: int, episode_id: int, expected_url: str
) -> sqlite3.Row:
    """Recheck an episode after asynchronous media probing, before source switch."""
    from fluxtuner.core import podcast_store

    episode = podcast_store.get_episode(conn, profile_id, episode_id)
    if not episode["present"] or episode["enclosure_url"] != expected_url:
        raise ValueError("Episode changed; select it again.")
    return episode


def begin_session(
    conn: sqlite3.Connection,
    profile_id: int,
    episode_id: int,
    title: str,
    *,
    restart: bool = False,
) -> PodcastSession:
    from fluxtuner.core import podcast_store

    token, resume = podcast_store.begin_session(conn, profile_id, episode_id)
    return PodcastSession(
        profile_id, episode_id, title, token, resume, None if restart else resume or None
    )


def persist_progress(
    conn: sqlite3.Connection,
    session: PodcastSession,
    *,
    finish: bool = False,
    listened: bool | None = None,
) -> bool:
    """One guarded write path. The caller owns the connection and transaction."""
    # Automatic listened state is only valid on terminal, confirmed completion.
    # The caller still owns validation of the actual EOF event (not a raw UI flag).
    if listened is True and (not finish or not session.completed()):
        raise ValueError("Podcast completion was not confirmed.")
    from fluxtuner.core import podcast_store

    position = session.position_for_write(listened=listened)
    return podcast_store.save_progress(
        conn,
        session.profile_id,
        session.episode_id,
        session.token,
        position,
        finish=finish,
        listened=listened,
    )
