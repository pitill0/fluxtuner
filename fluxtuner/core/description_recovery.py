# SPDX-License-Identifier: MIT
"""Explicit, owner-scoped bulk review of missing legacy station descriptions.

Shared stations and historical observations are not proof of ownership. Preview
never writes, and applying a review accepts only names explicitly supplied by
its owner. Never copy other fields from an observation or publish on their behalf.
"""

from __future__ import annotations

import sqlite3
from itertools import groupby
from typing import Any

from fluxtuner.core import db
from fluxtuner.core.custom_stations import validate_name
from fluxtuner.core.discovery_provenance import verified_catalog_station
from fluxtuner.core.stations import (
    favorite_station_snapshot,
    has_station_description,
    read_station_snapshot,
)

MAX_REVIEW_ENTRIES = 100


class InvalidReviewEntry(ValueError):
    def __init__(self, index: int) -> None:
        super().__init__("Invalid description recovery request.")
        self.index = index


class UnavailableReviewEntry(LookupError):
    def __init__(self, index: int) -> None:
        super().__init__("Station unavailable.")
        self.index = index


def _name(value: Any) -> str | None:
    try:
        name = validate_name(value)
    except ValueError:
        return None
    folded = name.casefold()
    if folded in {"unknown", "unknown station", "unnamed station", "untitled station", "n/a"}:
        return None
    if folded.startswith(("http:", "https:")):
        return None
    return name


def _history_snapshot_name(row: sqlite3.Row | None, key: str) -> str | None:
    snapshot = read_station_snapshot(row[0], key) if row else None
    return _name((snapshot or {}).get("name"))


def history_name(
    conn: sqlite3.Connection, profile_id: int, station_id: int, key: str
) -> str | None:
    """Return only a validated, exact-identity observation from this profile."""
    row = conn.execute(
        "SELECT station_snapshot_json FROM history_entries WHERE profile_id=? AND station_id=?",
        (profile_id, station_id),
    ).fetchone()
    return _history_snapshot_name(row, key)


def history_names_for_keys(
    conn: sqlite3.Connection, profile_id: int, keys: set[str]
) -> dict[str, str]:
    """Indexed lookups for the requested identities, independent of history age."""
    names: dict[str, str] = {}
    for key in keys:
        row = conn.execute(
            """SELECT h.station_snapshot_json FROM stations s
            JOIN history_entries h ON h.station_id=s.id
            WHERE s.station_key=? AND h.profile_id=?""",
            (key, profile_id),
        ).fetchone()
        if (name := _history_snapshot_name(row, key)) is not None:
            names[key] = name
    return names


def _snapshot(row: sqlite3.Row) -> dict[str, Any] | None:
    return read_station_snapshot(row["station_snapshot_json"], row["station_key"])


def _missing(row: sqlite3.Row) -> bool:
    # A corrupt/non-matching non-null snapshot needs separate investigation.
    # Do not silently replace it or discard fields during this recovery.
    if row["station_snapshot_json"] is None:
        return True
    snapshot = _snapshot(row)
    return snapshot is not None and not has_station_description(snapshot)


def _owned_links(
    conn: sqlite3.Connection, profile_id: int, *, after: int = 0, station_id: int | None = None
) -> sqlite3.Cursor:
    lower, upper = (after, 2**63 - 1) if station_id is None else (station_id - 1, station_id)
    return conn.execute(
        """
        SELECT 'favorite' AS kind, f.id AS link_id, f.station_id, s.station_key,
               f.station_snapshot_json, f.custom_name
        FROM favorites f JOIN stations s ON s.id=f.station_id
        WHERE f.profile_id=? AND f.station_id>? AND f.station_id<=?
        UNION ALL
        SELECT 'playlist', ps.id, ps.station_id, s.station_key,
               ps.station_snapshot_json, NULL
        FROM playlist_stations ps JOIN playlists p ON p.id=ps.playlist_id
        JOIN stations s ON s.id=ps.station_id
        WHERE p.profile_id=? AND ps.station_id>? AND ps.station_id<=?
        ORDER BY station_id, kind, link_id
        """,
        (profile_id, lower, upper, profile_id, lower, upper),
    )


def _suggestion(
    conn: sqlite3.Connection, profile_id: int, station_id: int, key: str, rows: list[sqlite3.Row]
) -> tuple[str | None, str | None]:
    # An existing description from this profile is attributable; conflicting
    # owner names are not collapsed to an arbitrary first-writer result.
    owner_names = {
        name
        for row in rows
        for value in (row["custom_name"], (_snapshot(row) or {}).get("name"))
        if (name := _name(value)) is not None
    }
    if len(owner_names) == 1:
        return next(iter(owner_names)), "owner"
    if len(owner_names) > 1:
        return None, None
    catalog = verified_catalog_station(key)
    if catalog and (name := _name(catalog.get("name"))) is not None:
        return name, "public_catalog"
    # This lookup uses only this profile's subscribed catalog and exact stream
    # identity. It does not retrieve the catalog or contact a remote service.
    remote_names = {
        name
        for row in conn.execute(
            """SELECT e.name FROM remote_catalog_entries e
            JOIN remote_catalog_subscriptions sub ON sub.source_id=e.source_id
            JOIN station_sources src ON src.id=sub.source_id AND src.profile_id=sub.profile_id
            WHERE sub.profile_id=? AND e.stream_url=?""",
            (profile_id, key),
        )
        if (name := _name(row["name"])) is not None
    }
    if len(remote_names) == 1:
        return next(iter(remote_names)), "own_catalog"
    if len(remote_names) > 1:
        return None, None
    name = history_name(conn, profile_id, station_id, key)
    # History may contain a legacy shared-description echo. It is a hint from
    # this profile's own history, not verified owner metadata.
    return (name, "history") if name is not None else (None, None)


def preview_description_recovery(
    conn: sqlite3.Connection, profile_id: int, *, after: int = 0
) -> dict[str, Any]:
    """List at most one page of distinct owned stations needing review."""
    entries: list[dict[str, Any]] = []
    next_after = None
    for station_id, group in groupby(
        _owned_links(conn, profile_id, after=after), lambda row: row["station_id"]
    ):
        rows = list(group)
        missing = [row for row in rows if _missing(row)]
        if not missing:
            continue
        if len(entries) == MAX_REVIEW_ENTRIES:
            next_after = entries[-1]["station_id"]
            break
        key = str(rows[0]["station_key"])
        name, source = _suggestion(conn, profile_id, station_id, key, rows)
        entries.append(
            {
                "station_id": station_id,
                "station_key": key,
                "favorite": any(row["kind"] == "favorite" for row in missing),
                "playlist_entries": sum(row["kind"] == "playlist" for row in missing),
                "suggested_name": name,
                "suggestion_source": source,
            }
        )
    return {"profile_id": profile_id, "entries": entries, "next_after": next_after}


def _validated_entries(entries: Any) -> list[tuple[int, str, str]]:
    if not isinstance(entries, list) or not 1 <= len(entries) <= MAX_REVIEW_ENTRIES:
        raise ValueError("Invalid description recovery request.")
    result = []
    seen = set()
    for index, entry in enumerate(entries):
        if not isinstance(entry, dict) or set(entry) != {"station_id", "station_key", "name"}:
            raise InvalidReviewEntry(index)
        station_id, key, name = entry["station_id"], entry["station_key"], _name(entry["name"])
        if (
            type(station_id) is not int
            or not 0 < station_id <= 2**63 - 1
            or station_id in seen
            or not isinstance(key, str)
            or not key
            or len(key) > 4096
            or name is None
        ):
            raise InvalidReviewEntry(index)
        seen.add(station_id)
        result.append((station_id, key, name))
    return result


def _restore_link(conn: sqlite3.Connection, row: sqlite3.Row, name: str) -> None:
    key = str(row["station_key"])
    # Preserve fields from an existing, identity-matching owner snapshot.
    # For missing legacy snapshots start only with the known stream identity.
    owner = _snapshot(row) or {"url": key, "url_resolved": key}
    snapshot = favorite_station_snapshot({**owner, "name": name})
    if row["kind"] == "favorite":
        conn.execute(
            "UPDATE favorites SET station_snapshot_json=?, updated_at=? WHERE id=?",
            (snapshot, db.utc_now(), row["link_id"]),
        )
        conn.execute(
            "UPDATE favorites SET publication_revoked=1 WHERE id=? "
            "AND id IN (SELECT favorite_id FROM public_station_opt_ins)",
            (row["link_id"],),
        )
        conn.execute("DELETE FROM public_station_opt_ins WHERE favorite_id=?", (row["link_id"],))
    else:
        conn.execute(
            "UPDATE playlist_stations SET station_snapshot_json=? WHERE id=?",
            (snapshot, row["link_id"]),
        )


def _relation_counts(rows: list[sqlite3.Row]) -> dict[str, int]:
    favorites = sum(row["kind"] == "favorite" for row in rows)
    return {"favorites": favorites, "playlist_entries": len(rows) - favorites}


def apply_description_recovery(
    conn: sqlite3.Connection, profile_id: int, entries: Any
) -> dict[str, Any]:
    """Apply explicit names, inside the caller's single IMMEDIATE transaction.

    Resolve all memberships before writing, reject stale/foreign identities,
    and never overwrite a now-valid owner description. Replays are no-ops.
    """
    validated = _validated_entries(entries)
    changes: list[tuple[sqlite3.Row, str]] = []
    results: list[dict[str, Any]] = []
    for index, (station_id, key, name) in enumerate(validated):
        rows = list(_owned_links(conn, profile_id, station_id=station_id))
        if not rows or any(row["station_key"] != key for row in rows):
            raise UnavailableReviewEntry(index)
        pending = [row for row in rows if _missing(row)]
        changes.extend((row, name) for row in pending)
        valid = [
            row for row in rows if not _missing(row) and has_station_description(_snapshot(row))
        ]
        unrecoverable = [
            row for row in rows if not _missing(row) and not has_station_description(_snapshot(row))
        ]
        results.append(
            {
                "index": index,
                "station_id": station_id,
                "applied": _relation_counts(pending),
                "skipped_now_valid": _relation_counts(valid),
                "skipped_unrecoverable": _relation_counts(unrecoverable),
            }
        )
    for row, name in changes:
        _restore_link(conn, row, name)
    favorites = sum(row["kind"] == "favorite" for row, _ in changes)
    return {
        "status": "ok",
        "results": results,
        "favorites_restored": favorites,
        "playlist_entries_restored": len(changes) - favorites,
    }
