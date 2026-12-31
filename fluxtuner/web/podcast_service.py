# SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC
"""Owned podcast HTTP operations; RSS/store/playback policy remains shared."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from contextlib import closing
from dataclasses import asdict, dataclass
from typing import Any, TypeVar

from fluxtuner.core import db, podcast_status, podcast_store
from fluxtuner.network import podcast_discovery
from fluxtuner.network.podcast_feed import PODCAST_POLICY, fetch_podcast_feed, probe_podcast_media
from fluxtuner.network.urls import normalize_stream_target
from fluxtuner.web import auth, podcast_admission, podcast_playback, podcast_receipts
from fluxtuner.web.m3u_import import _profile_id

_T = TypeVar("_T")


class NetworkFailure(ValueError):
    """Safe status only; never embed upstream exception data."""


@dataclass(frozen=True)
class Access:
    user_id: int
    cookie: str
    profile: str | None

    def scope(self, conn: sqlite3.Connection) -> tuple[int, int]:
        profile_id = _profile_id(conn, user_id=self.user_id, profile_name=self.profile)
        owner = podcast_playback._owner(conn, self.cookie, profile_id, auth.utc_now())
        return profile_id, owner


def _network(call: Callable[[], _T]) -> _T:
    try:
        return call()
    except (ValueError, RuntimeError, OSError) as exc:
        raise NetworkFailure(podcast_status.request_reason(exc)) from None


def _admit(access: Access) -> None:
    with closing(db.connect()) as conn, podcast_playback._transaction(conn):
        access.scope(conn)
        podcast_admission.admit(conn, access.user_id)


def subscriptions(access: Access, limit: int, offset: int) -> dict[str, Any]:
    with closing(db.connect()) as conn, conn:
        conn.execute("BEGIN")
        profile_id, _ = access.scope(conn)
        rows = podcast_store.list_subscriptions(conn, profile_id, limit=limit + 1, offset=offset)
        now = auth.utc_now()
        items = []
        for row in rows[:limit]:
            refreshed = podcast_status.refresh_timestamp(row["refreshed_at"])
            items.append(
                {
                    "id": row["id"],
                    "title": row["title"],
                    "revision": row["revision"],
                    "refreshed_at": refreshed.isoformat() if refreshed is not None else None,
                    "stale": podcast_status.refresh_is_stale(refreshed, now),
                    "unsupported_items": row["unsupported_items"],
                }
            )
        return {
            "subscriptions": items,
            "next_offset": offset + limit if len(rows) > limit else None,
        }


def episodes(access: Access, subscription_id: int, limit: int, offset: int) -> dict[str, Any]:
    with closing(db.connect()) as conn, conn:
        conn.execute("BEGIN")
        profile_id, _ = access.scope(conn)
        rows = podcast_store.list_episodes(
            conn, profile_id, subscription_id, limit=limit + 1, offset=offset
        )
        items = [
            {
                "id": row["id"],
                "title": row["title"],
                "published": row["published"],
                "duration_seconds": row["duration_seconds"],
                "position_seconds": row["position_seconds"],
                "listened": bool(row["listened"]),
                "present": bool(row["present"]),
            }
            for row in rows[:limit]
        ]
        return {"episodes": items, "next_offset": offset + limit if len(rows) > limit else None}


def preview(access: Access, url: str) -> dict[str, Any]:
    url = normalize_stream_target(url, PODCAST_POLICY).url
    with podcast_admission.physical_slot():
        with closing(db.connect()) as conn, podcast_playback._transaction(conn):
            profile_id, owner = access.scope(conn)
            if conn.execute(
                "SELECT 1 FROM podcast_subscriptions WHERE profile_id=? AND feed_url=?",
                (profile_id, url),
            ).fetchone():
                raise ValueError("Podcast is already followed.")
            expected = podcast_receipts.current(conn, profile_id)
            podcast_admission.admit(conn, access.user_id)
        snapshot = _network(lambda: fetch_podcast_feed(url))
        if snapshot.feed is None or snapshot.feed_url != url:
            raise NetworkFailure("A complete podcast preview is required.")
        with closing(db.connect()) as conn, podcast_playback._transaction(conn):
            if access.scope(conn) != (profile_id, owner):
                raise podcast_playback.PlaybackUnauthorized("Profile changed.")
            receipt = podcast_receipts.issue(
                conn, profile_id, owner, snapshot, expected=expected, now=auth.utc_now().timestamp()
            )
        return {
            "receipt": receipt,
            "title": snapshot.feed.title,
            "episode_count": len(snapshot.feed.episodes),
            "unsupported_items": snapshot.feed.unsupported_items,
            "episodes": [
                {"title": episode.title, "duration_seconds": episode.duration_seconds}
                for episode in snapshot.feed.episodes[:20]
            ],
        }


def follow(access: Access, receipt: str) -> dict[str, Any]:
    with closing(db.connect()) as conn, podcast_playback._transaction(conn):
        profile_id, owner = access.scope(conn)
        snapshot = podcast_receipts.consume(
            conn, profile_id, owner, receipt, now=auth.utc_now().timestamp()
        )
        subscription_id = podcast_store.follow(conn, profile_id, snapshot)
        return {"id": subscription_id, "status": "followed"}


def refresh(access: Access, subscription_id: int) -> dict[str, Any]:
    with podcast_admission.physical_slot():
        with closing(db.connect()) as conn, podcast_playback._transaction(conn):
            profile_id, owner = access.scope(conn)
            row = podcast_store.get_subscription(conn, profile_id, subscription_id)
            podcast_admission.admit(conn, access.user_id)
        snapshot = _network(
            lambda: fetch_podcast_feed(
                row["feed_url"], etag=row["etag"], last_modified=row["last_modified"]
            )
        )
        with closing(db.connect()) as conn, podcast_playback._transaction(conn):
            if access.scope(conn) != (profile_id, owner):
                raise podcast_playback.PlaybackUnauthorized("Profile changed.")
            podcast_store.refresh(conn, profile_id, subscription_id, row["revision"], snapshot)
        return {
            "id": subscription_id,
            "revision": row["revision"] + 1,
            "not_modified": snapshot.feed is None,
        }


def _require_inactive(conn: sqlite3.Connection, profile_id: int) -> None:
    podcast_playback._prune(conn, profile_id, auth.utc_now())
    if podcast_playback._active_token(conn, profile_id) is not None:
        raise podcast_playback.PlaybackConflict("Stop podcast playback first.")


def unfollow(access: Access, subscription_id: int) -> dict[str, str]:
    with closing(db.connect()) as conn, podcast_playback._transaction(conn):
        profile_id, _ = access.scope(conn)
        _require_inactive(conn, profile_id)
        if not podcast_store.unfollow(conn, profile_id, subscription_id):
            raise LookupError("Podcast subscription unavailable.")
        return {"status": "unfollowed"}


def listened(access: Access, episode_id: int, value: bool) -> dict[str, bool]:
    with closing(db.connect()) as conn, podcast_playback._transaction(conn):
        profile_id, _ = access.scope(conn)
        _require_inactive(conn, profile_id)
        podcast_store.set_listened(conn, profile_id, episode_id, value)
        return {"listened": value}


def play(access: Access, episode_id: int, restart: bool) -> dict[str, Any]:
    with podcast_admission.physical_slot():
        with closing(db.connect()) as conn:
            profile_id, _ = access.scope(conn)
            prepared = podcast_playback.prepare_play(conn, access.cookie, profile_id, episode_id)
        _admit(access)
        _network(lambda: probe_podcast_media(prepared.url))
        with closing(db.connect()) as conn:
            # prepare/start perform their own transactional auth and owner checks.
            if access.scope(conn)[0] != profile_id:
                raise podcast_playback.PlaybackUnauthorized("Profile changed.")
            return podcast_playback.start_after_probe(
                conn, access.cookie, prepared, restart=restart
            )


def event(access: Access, token: str, payload: dict[str, object]) -> dict[str, Any]:
    with closing(db.connect()) as conn:
        profile_id, _ = access.scope(conn)
        return podcast_playback.apply_event(conn, access.cookie, profile_id, token, payload)


def discovery_providers(access: Access) -> dict[str, Any]:
    with closing(db.connect()) as conn, conn:
        conn.execute("BEGIN")
        access.scope(conn)
        return {"providers": list(podcast_discovery.configured_provider_ids())}


def discover(
    access: Access, provider_id: str, query: str, country: str, limit: int
) -> dict[str, Any]:
    request = podcast_discovery.SearchRequest(query, country, limit)
    provider = podcast_discovery.configured_provider(provider_id)
    if provider is None:
        with closing(db.connect()) as conn, conn:
            conn.execute("BEGIN")
            access.scope(conn)
        return asdict(podcast_discovery.SearchResult((), podcast_discovery.SearchStatus.DISABLED))
    with podcast_admission.physical_slot():
        with closing(db.connect()) as conn, podcast_playback._transaction(conn):
            owner = access.scope(conn)
            podcast_admission.admit_catalog(conn, access.user_id, provider_id)
        result = podcast_discovery.search_podcasts(request, provider)
        with closing(db.connect()) as conn, conn:
            conn.execute("BEGIN")
            if access.scope(conn) != owner:
                raise podcast_playback.PlaybackUnauthorized("Profile changed.")
        return asdict(result)
