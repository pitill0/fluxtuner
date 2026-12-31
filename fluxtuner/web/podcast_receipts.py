# SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC
"""One-use server-owned RSS previews. Never deserialize a client snapshot."""

from __future__ import annotations

import hashlib
import json
import secrets
import sqlite3
from dataclasses import asdict

from fluxtuner.core.podcast_rss import MAX_ITEMS, PodcastEpisode, PodcastFeed
from fluxtuner.network.podcast_feed import PodcastSnapshot

LIFETIME_SECONDS = 900
MAX_SNAPSHOT_BYTES = 8 * 1024 * 1024


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def current(conn: sqlite3.Connection, profile_id: int) -> str | None:
    row = conn.execute(
        "SELECT token_hash FROM web_podcast_previews WHERE profile_id=?", (profile_id,)
    ).fetchone()
    return str(row[0]) if row is not None else None


def issue(
    conn: sqlite3.Connection,
    profile_id: int,
    owner: int,
    snapshot: PodcastSnapshot,
    *,
    expected: str | None,
    now: float,
) -> str:
    if not conn.in_transaction:
        raise RuntimeError("Podcast preview requires a transaction.")
    if current(conn, profile_id) != expected:
        raise ValueError("Podcast preview was superseded.")
    if snapshot.feed is None or len(snapshot.feed.episodes) > MAX_ITEMS:
        raise ValueError("A complete podcast preview is required.")
    data = json.dumps(
        asdict(snapshot), ensure_ascii=False, allow_nan=False, separators=(",", ":")
    ).encode()
    if len(data) > MAX_SNAPSHOT_BYTES:
        raise ValueError("Podcast preview exceeds the storage limit.")
    token = secrets.token_urlsafe(32)
    conn.execute("DELETE FROM web_podcast_previews WHERE profile_id=?", (profile_id,))
    conn.execute(
        """INSERT INTO web_podcast_previews(profile_id, web_session_id, token_hash, snapshot,
        created_at, expires_at) VALUES (?, ?, ?, ?, ?, ?)""",
        (profile_id, owner, _digest(token), data, now, now + LIFETIME_SECONDS),
    )
    return token


def consume(
    conn: sqlite3.Connection,
    profile_id: int,
    owner: int,
    token: str,
    *,
    now: float,
) -> PodcastSnapshot:
    if not conn.in_transaction:
        raise RuntimeError("Podcast confirmation requires a transaction.")
    if not isinstance(token, str) or len(token) != 43 or not token.isascii():
        raise ValueError("Invalid or expired podcast preview.")
    row = conn.execute(
        """SELECT snapshot FROM web_podcast_previews WHERE profile_id=? AND web_session_id=?
        AND token_hash=? AND created_at<=? AND expires_at>?""",
        (profile_id, owner, _digest(token), now, now),
    ).fetchone()
    if row is None:
        raise ValueError("Invalid or expired podcast preview.")
    data = json.loads(row["snapshot"])
    feed = data["feed"]
    snapshot = PodcastSnapshot(
        data["feed_url"],
        PodcastFeed(
            feed["title"],
            tuple(PodcastEpisode(**item) for item in feed["episodes"]),
            feed["unsupported_items"],
        ),
        data["etag"],
        data["last_modified"],
    )
    conn.execute("DELETE FROM web_podcast_previews WHERE profile_id=?", (profile_id,))
    return snapshot
