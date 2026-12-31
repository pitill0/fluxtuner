# SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC
"""Transactional browser playback adapter. No media or network I/O here.

HTTP admission/CSRF, bounded media probing and source intent serialization are
caller responsibilities. Every operation rechecks live auth and profile inside
its own short SQLite transaction. One row per profile; no process-local state.
"""

from __future__ import annotations

import hashlib
import json
import math
import sqlite3
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from typing import Any

from fluxtuner.core import podcast_playback as core
from fluxtuner.core import podcast_store
from fluxtuner.web import auth
from fluxtuner.web.security import session_absolute_max_age

IDLE_SECONDS = 30 * 60
MAX_SEQUENCE = 2**53 - 1
MAX_POSITION = 30 * 86400
PREPARATION_SECONDS = 120


class PlaybackConflict(ValueError):
    """Caller must resynchronize or stop this generation."""


class PlaybackUnauthorized(ValueError):
    """No live authenticated owner for the requested profile."""


@contextmanager
def _transaction(conn: sqlite3.Connection) -> Iterator[None]:
    if conn.in_transaction:
        raise RuntimeError("Web podcast operation requires an idle connection.")
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield
        conn.commit()
    except BaseException:
        conn.rollback()
        raise


def _owner(conn: sqlite3.Connection, cookie: str | None, profile_id: int, now: datetime) -> int:
    session = auth.get_session(
        conn, cookie, now=now, absolute_max_age_seconds=session_absolute_max_age()
    )
    if session is None or auth.get_user_for_session(conn, session) is None:
        raise PlaybackUnauthorized("Authentication required.")
    if not conn.execute(
        "SELECT 1 FROM profiles WHERE id = ? AND user_id = ?",
        (profile_id, session["user_id"]),
    ).fetchone():
        raise PlaybackUnauthorized("Profile unavailable.")
    return int(session["id"])


def _active_token(conn: sqlite3.Connection, profile_id: int) -> str | None:
    row = conn.execute(
        "SELECT session_id FROM podcast_progress WHERE profile_id = ? AND session_id IS NOT NULL",
        (profile_id,),
    ).fetchone()
    return str(row[0]) if row is not None else None


def _row(conn: sqlite3.Connection, profile_id: int) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT * FROM web_podcast_sessions WHERE profile_id = ?", (profile_id,)
    ).fetchone()


def _expired(row: sqlite3.Row, now: float) -> bool:
    # Wall-clock rollback is treated as expiry, not a way to extend ownership.
    return not 0 <= now - float(row["last_activity"]) < IDLE_SECONDS


def _login_valid(conn: sqlite3.Connection, row: sqlite3.Row, now: datetime) -> bool:
    login = conn.execute(
        "SELECT * FROM web_sessions WHERE id = ?",
        (row["web_session_id"],),
    ).fetchone()
    return bool(
        login is not None
        and login["revoked_at"] is None
        and auth.get_user_for_session(conn, auth.session_from_row(login)) is not None
        and auth.parse_datetime(login["expires_at"]) > now
        and auth.parse_datetime(login["created_at"]) + timedelta(seconds=session_absolute_max_age())
        > now
    )


def _prune(conn: sqlite3.Connection, profile_id: int, now: datetime) -> None:
    row = _row(conn, profile_id)
    if row is None:
        return
    active = _active_token(conn, profile_id)
    replaced = active != (None if row["closed"] else row["token"])
    if replaced or _expired(row, now.timestamp()) or not _login_valid(conn, row, now):
        # The delete trigger clears only this exact old owner, never a new/native one.
        conn.execute("DELETE FROM web_podcast_sessions WHERE profile_id = ?", (profile_id,))


def prune_owned(
    conn: sqlite3.Connection, cookie: str | None, profile_id: int, *, now: datetime | None = None
) -> None:
    """Before active-owner checks (unfollow/listened), remove stale Web state."""
    with _transaction(conn):
        stamp = now or auth.utc_now()
        _owner(conn, cookie, profile_id, stamp)
        _prune(conn, profile_id, stamp)


def purge_stale(conn: sqlite3.Connection, *, now: datetime | None = None) -> None:
    """Existing auth maintenance owns the transaction; preserve replacement owners."""
    stamp = now or auth.utc_now()
    for row in conn.execute("SELECT profile_id FROM web_podcast_sessions").fetchall():
        _prune(conn, int(row[0]), stamp)


@dataclass(frozen=True)
class PlayPreparation:
    """Server-owned observation made before the bounded protected media probe."""

    profile_id: int
    episode_id: int
    owner_id: int
    url: str
    active_token: str | None
    web_token: str | None
    prepared_at: float


def _web_token(conn: sqlite3.Connection, profile_id: int) -> str | None:
    row = _row(conn, profile_id)
    return str(row["token"]) if row is not None else None


def prepare_play(
    conn: sqlite3.Connection,
    cookie: str | None,
    profile_id: int,
    episode_id: int,
    *,
    now: datetime | None = None,
) -> PlayPreparation:
    """Capture owned source and current generation before I/O, without replacing it."""
    with _transaction(conn):
        stamp = now or auth.utc_now()
        owner = _owner(conn, cookie, profile_id, stamp)
        episode = podcast_store.get_episode(conn, profile_id, episode_id)
        if not episode["present"]:
            raise PlaybackConflict("Podcast episode is unavailable.")
        _prune(conn, profile_id, stamp)
        return PlayPreparation(
            profile_id,
            episode_id,
            owner,
            str(episode["enclosure_url"]),
            _active_token(conn, profile_id),
            _web_token(conn, profile_id),
            stamp.timestamp(),
        )


def start_after_probe(
    conn: sqlite3.Connection,
    cookie: str | None,
    prepared: PlayPreparation,
    *,
    restart: bool = False,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Commit a successful protected probe, only if its generation is still current.

    The preparation is server-owned; never deserialize it from browser input.
    Caller still serializes its own browser start/stop intents and discards late
    responses. This CAS prevents a slow probe replacing an intervening owner.
    """
    if not isinstance(restart, bool):
        raise ValueError("Invalid restart option.")
    profile_id, episode_id = prepared.profile_id, prepared.episode_id
    with _transaction(conn):
        stamp = now or auth.utc_now()
        owner = _owner(conn, cookie, profile_id, stamp)
        if owner != prepared.owner_id:
            raise PlaybackUnauthorized("Playback login changed.")
        if (
            not 0 <= stamp.timestamp() - prepared.prepared_at < PREPARATION_SECONDS
            or _active_token(conn, profile_id) != prepared.active_token
            or _web_token(conn, profile_id) != prepared.web_token
        ):
            raise PlaybackConflict("Playback request superseded.")
        episode = core.validate_episode(conn, profile_id, episode_id, prepared.url)
        conn.execute("DELETE FROM web_podcast_sessions WHERE profile_id = ?", (profile_id,))
        state = core.begin_session(conn, profile_id, episode_id, episode["title"], restart=restart)
        conn.execute(
            """INSERT INTO web_podcast_sessions
               (profile_id, episode_id, web_session_id, token, position, resume, resume_floor,
                last_write, last_activity) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                profile_id,
                episode_id,
                owner,
                state.token,
                state.position,
                state.resume,
                state.resume_floor,
                state.last_write,
                stamp.timestamp(),
            ),
        )
        return {
            "token": state.token,
            "sequence": 0,
            "episode_id": episode_id,
            "resume": state.resume,
            "title": state.title,
            "url": prepared.url,
        }


@dataclass(frozen=True)
class Event:
    sequence: int
    kind: str
    position: float | None = None
    duration: float | None = None
    seekable: bool = False
    target: float | None = None
    command_sequence: int | None = None
    outcome: str | None = None


def _number(value: object, *, optional: bool = False) -> float | None:
    if value is None and optional:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("Invalid podcast measurement.")
    # Check bounds before float conversion (huge integers can overflow).
    if not 0 <= value <= MAX_POSITION or not math.isfinite(value):
        raise ValueError("Invalid podcast measurement.")
    return float(value)


def _sequence(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= MAX_SEQUENCE:
        raise ValueError("Invalid podcast sequence.")
    return value


_SAMPLE_KINDS = frozenset({"ready", "sample", "pause", "stop", "ended", "interrupted"})
_TERMINAL_KINDS = frozenset({"stop", "ended", "interrupted"})


def parse_event(payload: Mapping[str, object]) -> Event:
    sequence = _sequence(payload.get("sequence"))
    kind = payload.get("kind")
    if not isinstance(kind, str):
        raise ValueError("Invalid podcast event.")
    base = {"sequence", "kind"}
    if kind in _SAMPLE_KINDS:
        if set(payload) != base | {"position", "duration", "seekable"}:
            raise ValueError("Invalid podcast event fields.")
        seekable = payload["seekable"]
        if not isinstance(seekable, bool):
            raise ValueError("Invalid seekability.")
        return Event(
            sequence,
            kind,
            _number(payload["position"], optional=True),
            _number(payload["duration"], optional=True),
            seekable,
        )
    if kind == "seek" and set(payload) == base | {"target"}:
        return Event(sequence, kind, target=_number(payload["target"]))
    if kind == "seek_result" and set(payload) == base | {"command_sequence", "outcome"}:
        outcome = payload["outcome"]
        if not isinstance(outcome, str) or outcome not in {"accepted", "uncertain", "rejected"}:
            raise ValueError("Invalid seek outcome.")
        return Event(
            sequence, kind, command_sequence=_sequence(payload["command_sequence"]), outcome=outcome
        )
    raise ValueError("Invalid podcast event fields.")


def _rehydrate(row: sqlite3.Row) -> core.PodcastSession:
    state = core.PodcastSession(
        row["profile_id"],
        row["episode_id"],
        "",
        row["token"],
        row["position"],
        row["resume"],
        duration=row["duration"],
        last_sample=row["last_sample"],
        last_write=row["last_write"],
        last_saved_position=row["last_saved_position"],
        manual_seek_target=row["manual_seek_target"],
    )
    # __post_init__ initializes the floor for new native sessions; restore the
    # independently persisted floor after resume was consumed by a prior event.
    state.resume_floor = row["resume_floor"]
    return state


@dataclass
class _Transition:
    seekable: bool
    pending_seek: float | None
    pending_seq: int | None
    seek_to: float | None = None
    finish: bool = False
    listened: bool = False
    write: bool = False


def _apply_seek(state: core.PodcastSession, event: Event, change: _Transition) -> None:
    if event.kind == "seek":
        if (
            not change.seekable
            or state.duration is None
            or event.target is None
            or event.target > state.duration
        ):
            raise PlaybackConflict("Podcast seek unavailable.")
        state.begin_manual_seek()
        change.pending_seek = change.seek_to = event.target
        change.pending_seq = event.sequence
    else:
        if change.pending_seek is None or change.pending_seq != event.command_sequence:
            raise PlaybackConflict("Podcast seek was superseded.")
        state.note_manual_seek(
            change.pending_seek,
            accepted=event.outcome == "accepted",
            uncertain=event.outcome == "uncertain",
        )
        change.pending_seek = None
        change.pending_seq = None


def _transition(
    state: core.PodcastSession, row: sqlite3.Row, event: Event, now: float
) -> _Transition:
    change = _Transition(bool(row["seekable"]), row["pending_seek"], row["pending_seek_seq"])
    if event.kind in {"seek", "seek_result"}:
        _apply_seek(state, event, change)
        return change
    # A seek result is an acknowledgement, not an observed sample. A stop may
    # still save the last confirmed state while a manual seek is unresolved.
    if change.pending_seek is not None and event.kind not in _TERMINAL_KINDS:
        raise PlaybackConflict("Podcast seek result pending.")
    change.seekable = event.seekable
    if change.pending_seek is None:
        state.sample(position=event.position, duration=event.duration)
    if event.kind in {"ready", "sample"}:
        change.seek_to = state.take_resume_target(position=event.position, seekable=event.seekable)
    change.finish = event.kind in _TERMINAL_KINDS
    change.listened = (
        event.kind == "ended"
        and event.position is not None
        and change.pending_seek is None
        and state.resume is None
        and state.completed()
    )
    if change.finish:
        change.pending_seek = None
        change.pending_seq = None
    change.write = (
        change.finish
        or event.kind == "pause"
        or (change.seek_to is None and state.checkpoint_due(now))
    )
    return change


def _accept(
    conn: sqlite3.Connection, row: sqlite3.Row, event: Event, fingerprint: str, now: float
) -> dict[str, Any]:
    state = _rehydrate(row)
    change = _transition(state, row, event, now)
    if change.write:
        listened = True if change.listened else None
        if not core.persist_progress(conn, state, finish=change.finish, listened=listened):
            raise PlaybackConflict("Podcast session was replaced.")
        state.record_write(now, True, listened=listened)
    reply = {
        "sequence": event.sequence,
        "seek_to": change.seek_to,
        "closed": change.finish,
        "completed": change.listened,
        "position": state.position_for_write(listened=True if change.listened else None),
        "replayed": False,
    }
    conn.execute(
        """UPDATE web_podcast_sessions SET position=?, resume=?, duration=?, last_sample=?,
           resume_floor=?, manual_seek_target=?, last_saved_position=?, last_write=?,
           last_activity=?, seekable=?, pending_seek=?, pending_seek_seq=?, last_seq=?,
           last_event_hash=?, last_reply_json=?, closed=? WHERE profile_id=? AND token=?""",
        (
            state.position,
            state.resume,
            state.duration,
            state.last_sample,
            state.resume_floor,
            state.manual_seek_target,
            state.last_saved_position,
            state.last_write,
            now,
            int(change.seekable),
            change.pending_seek,
            change.pending_seq,
            event.sequence,
            fingerprint,
            json.dumps(reply, allow_nan=False, separators=(",", ":")),
            int(change.finish),
            state.profile_id,
            state.token,
        ),
    )
    return reply


def apply_event(
    conn: sqlite3.Connection,
    cookie: str | None,
    profile_id: int,
    token: str,
    payload: Mapping[str, object],
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Strictly ordered state transition with one bounded exact-retry receipt.

    A replayed seek command must be deduplicated by the browser's sequence;
    it is never applied twice merely because an HTTP response was repeated.
    """
    event = parse_event(payload)
    fingerprint = hashlib.sha256(
        json.dumps(asdict(event), sort_keys=True, allow_nan=False).encode()
    ).hexdigest()
    with _transaction(conn):
        stamp = now or auth.utc_now()
        owner = _owner(conn, cookie, profile_id, stamp)
        row = _row(conn, profile_id)
        if row is None or row["token"] != token or row["web_session_id"] != owner:
            raise PlaybackConflict("Podcast session unavailable.")
        if _expired(row, stamp.timestamp()):
            raise PlaybackConflict("Podcast session expired.")
        active = _active_token(conn, profile_id)
        if active != (None if row["closed"] else token):
            raise PlaybackConflict("Podcast session was replaced.")
        if event.sequence == row["last_seq"] and fingerprint == row["last_event_hash"]:
            reply: dict[str, Any] = json.loads(row["last_reply_json"])
            reply["replayed"] = True
            return reply
        if row["closed"] or event.sequence != row["last_seq"] + 1:
            raise PlaybackConflict("Podcast event out of sequence.")
        return _accept(conn, row, event, fingerprint, stamp.timestamp())
