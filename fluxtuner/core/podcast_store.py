# SPDX-License-Identifier: MIT
"""Profile-scoped podcast storage. Callers own connections and commits."""

from __future__ import annotations

import math
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from typing import TYPE_CHECKING
from uuid import uuid4

from fluxtuner.core.db import utc_now
from fluxtuner.core.podcast_rss import MAX_ITEMS, PodcastFeed

if TYPE_CHECKING:
    from fluxtuner.network.podcast_feed import PodcastSnapshot


@contextmanager
def _atomic(conn: sqlite3.Connection) -> Iterator[None]:
    # Match the existing remote subscription store: never commit caller work.
    if not conn.in_transaction:
        conn.execute("BEGIN")
    conn.execute("SAVEPOINT podcast_store")
    try:
        yield
    except BaseException:
        conn.execute("ROLLBACK TO SAVEPOINT podcast_store")
        conn.execute("RELEASE SAVEPOINT podcast_store")
        raise
    else:
        conn.execute("RELEASE SAVEPOINT podcast_store")


def get_subscription(
    conn: sqlite3.Connection, profile_id: int, subscription_id: int
) -> sqlite3.Row:
    row = conn.execute(
        "SELECT * FROM podcast_subscriptions WHERE profile_id = ? AND id = ?",
        (profile_id, subscription_id),
    ).fetchone()
    if row is None:
        raise ValueError("Podcast subscription unavailable for this profile.")
    return row


def list_subscriptions(
    conn: sqlite3.Connection, profile_id: int, *, limit: int = -1, offset: int = 0
) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT * FROM podcast_subscriptions WHERE profile_id = ? ORDER BY title, id LIMIT ? OFFSET ?",
        (profile_id, limit, offset),
    ).fetchall()


def _replace_episodes(
    conn: sqlite3.Connection, profile_id: int, subscription_id: int, feed: PodcastFeed
) -> None:
    if len(feed.episodes) > MAX_ITEMS or len({e.identity for e in feed.episodes}) != len(
        feed.episodes
    ):
        raise ValueError("Invalid or ambiguous podcast snapshot.")
    # Missing items remain available as history; identities and progress survive refresh.
    conn.execute(
        "UPDATE podcast_episodes SET present = 0 WHERE profile_id = ? AND subscription_id = ?",
        (profile_id, subscription_id),
    )
    conn.executemany(
        """
        INSERT INTO podcast_episodes (
            profile_id, subscription_id, identity, guid, title, enclosure_url,
            mime_type, published, duration_seconds, present, feed_position
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
        ON CONFLICT(profile_id, subscription_id, identity) DO UPDATE SET
            guid = excluded.guid, title = excluded.title,
            enclosure_url = excluded.enclosure_url, mime_type = excluded.mime_type,
            published = excluded.published, duration_seconds = excluded.duration_seconds,
            present = 1, feed_position = excluded.feed_position
        """,
        [
            (
                profile_id,
                subscription_id,
                e.identity,
                e.guid,
                e.title,
                e.enclosure_url,
                e.mime_type,
                e.published,
                e.duration_seconds,
                i,
            )
            for i, e in enumerate(feed.episodes)
        ],
    )


def follow(conn: sqlite3.Connection, profile_id: int, snapshot: PodcastSnapshot) -> int:
    """Persist a previously fetched and validated preview, without another download."""
    feed = snapshot.feed
    if feed is None:
        raise ValueError("A new subscription requires a complete RSS snapshot.")
    with _atomic(conn):
        cursor = conn.execute(
            """
            INSERT INTO podcast_subscriptions
                (profile_id, feed_url, title, etag, last_modified, unsupported_items, refreshed_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(profile_id, feed_url) DO NOTHING
            """,
            (
                profile_id,
                snapshot.feed_url,
                feed.title,
                snapshot.etag,
                snapshot.last_modified,
                feed.unsupported_items,
                utc_now(),
            ),
        )
        if cursor.rowcount != 1:
            raise ValueError("Podcast is already followed.")
        subscription_id = cursor.lastrowid
        if subscription_id is None:
            raise RuntimeError("Podcast subscription insert did not return an ID.")
        _replace_episodes(conn, profile_id, subscription_id, feed)
    return subscription_id


def refresh(
    conn: sqlite3.Connection,
    profile_id: int,
    subscription_id: int,
    expected_revision: int,
    snapshot: PodcastSnapshot,
) -> None:
    """Apply a complete refresh or validated 304 only to the fetched revision."""
    with _atomic(conn):
        row = get_subscription(conn, profile_id, subscription_id)
        if row["feed_url"] != snapshot.feed_url or row["revision"] != expected_revision:
            raise ValueError("Stale or mismatched podcast refresh.")
        feed = snapshot.feed
        if feed is None and not (row["etag"] or row["last_modified"]):
            raise ValueError("Not-modified result without stored validators.")
        cursor = conn.execute(
            """
            UPDATE podcast_subscriptions SET title = ?, etag = ?, last_modified = ?,
                unsupported_items = ?, refreshed_at = ?, revision = revision + 1
            WHERE profile_id = ? AND id = ? AND revision = ?
            """,
            (
                row["title"] if feed is None else feed.title,
                row["etag"] if feed is None else snapshot.etag,
                row["last_modified"] if feed is None else snapshot.last_modified,
                row["unsupported_items"] if feed is None else feed.unsupported_items,
                utc_now(),
                profile_id,
                subscription_id,
                expected_revision,
            ),
        )
        if cursor.rowcount != 1:
            raise ValueError("Stale podcast refresh.")
        if feed is not None:
            _replace_episodes(conn, profile_id, subscription_id, feed)


def unfollow(conn: sqlite3.Connection, profile_id: int, subscription_id: int) -> bool:
    return (
        conn.execute(
            "DELETE FROM podcast_subscriptions WHERE profile_id = ? AND id = ?",
            (profile_id, subscription_id),
        ).rowcount
        == 1
    )


def list_episodes(
    conn: sqlite3.Connection,
    profile_id: int,
    subscription_id: int,
    *,
    limit: int = -1,
    offset: int = 0,
) -> list[sqlite3.Row]:
    get_subscription(conn, profile_id, subscription_id)
    return conn.execute(
        """
        SELECT e.*, COALESCE(p.position_seconds, 0) AS position_seconds,
            COALESCE(p.listened, 0) AS listened
        FROM podcast_episodes AS e LEFT JOIN podcast_progress AS p
            ON p.profile_id = e.profile_id AND p.episode_id = e.id
        WHERE e.profile_id = ? AND e.subscription_id = ?
        ORDER BY e.present DESC, e.feed_position, e.id
        LIMIT ? OFFSET ?
        """,
        (profile_id, subscription_id, limit, offset),
    ).fetchall()


def get_episode(conn: sqlite3.Connection, profile_id: int, episode_id: int) -> sqlite3.Row:
    row = conn.execute(
        "SELECT * FROM podcast_episodes WHERE profile_id = ? AND id = ?", (profile_id, episode_id)
    ).fetchone()
    if row is None:
        raise ValueError("Podcast episode unavailable for this profile.")
    return row


def begin_session(conn: sqlite3.Connection, profile_id: int, episode_id: int) -> tuple[str, float]:
    """Start a new owner generation; revoke all old playback writers for this profile."""
    session_id = uuid4().hex
    with _atomic(conn):
        episode = get_episode(conn, profile_id, episode_id)
        if not episode["present"]:
            raise ValueError("Podcast episode is no longer present in the feed.")
        conn.execute(
            "UPDATE podcast_progress SET session_id = NULL WHERE profile_id = ? AND session_id IS NOT NULL",
            (profile_id,),
        )
        conn.execute(
            """
            INSERT INTO podcast_progress (profile_id, episode_id, session_id, updated_at)
            VALUES (?, ?, ?, ?) ON CONFLICT(profile_id, episode_id) DO UPDATE SET
                session_id = excluded.session_id, updated_at = excluded.updated_at
            """,
            (profile_id, episode_id, session_id, utc_now()),
        )
        position = conn.execute(
            "SELECT position_seconds FROM podcast_progress WHERE profile_id = ? AND episode_id = ?",
            (profile_id, episode_id),
        ).fetchone()[0]
    return session_id, float(position)


def save_progress(
    conn: sqlite3.Connection,
    profile_id: int,
    episode_id: int,
    session_id: str,
    position: float,
    *,
    finish: bool = False,
    listened: bool | None = None,
) -> bool:
    """Reject stale sessions atomically; EOF policy belongs to the playback owner."""
    if not math.isfinite(position) or position < 0 or position > 30 * 86400:
        raise ValueError("Invalid podcast position.")
    if not session_id:
        raise ValueError("Playback session is required.")
    return (
        conn.execute(
            """
        UPDATE podcast_progress SET position_seconds = ?,
            listened = COALESCE(?, listened), session_id = ?, updated_at = ?
        WHERE profile_id = ? AND episode_id = ? AND session_id = ?
        """,
            (
                position,
                listened,
                None if finish else session_id,
                utc_now(),
                profile_id,
                episode_id,
                session_id,
            ),
        ).rowcount
        == 1
    )


def set_listened(
    conn: sqlite3.Connection, profile_id: int, episode_id: int, listened: bool
) -> None:
    get_episode(conn, profile_id, episode_id)
    conn.execute(
        """
        INSERT INTO podcast_progress (profile_id, episode_id, listened, updated_at)
        VALUES (?, ?, ?, ?) ON CONFLICT(profile_id, episode_id) DO UPDATE SET
            listened = excluded.listened, updated_at = excluded.updated_at
        """,
        (profile_id, episode_id, listened, utc_now()),
    )
