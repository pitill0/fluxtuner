# SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC
"""Daily public station suggestion without exposing stream details."""

from __future__ import annotations

import hashlib
import sqlite3
from datetime import UTC, date, datetime
from typing import Any
from urllib.parse import urlsplit


def _safe_directory_url(value: object) -> bool:
    """Conservatively exclude credential-bearing and parameterized stream URLs."""
    try:
        parsed = urlsplit(str(value or ""))
        return (
            parsed.scheme in {"http", "https"}
            and bool(parsed.hostname)
            and parsed.username is None
            and parsed.password is None
            and not parsed.query
            and not parsed.fragment
            and parsed.port != 0
        )
    except ValueError:
        return False


def eligible_public_station(row: sqlite3.Row) -> dict[str, Any] | None:
    """Check only the consenting owner's URLs and current catalog metadata."""
    from fluxtuner.core.discovery_provenance import verified_catalog_station
    from fluxtuner.core.stations import has_station_description, read_station_snapshot

    key = str(row["station_key"])
    if not _safe_directory_url(key):
        return None
    owner = read_station_snapshot(row["station_snapshot_json"], key)
    if owner is None or not has_station_description(owner):
        return None
    station = verified_catalog_station(key) or owner
    if not has_station_description(station):
        return None
    if not all(_safe_directory_url(station.get(field)) for field in ("url", "url_resolved")):
        return None
    return station


def public_featured_station(
    conn: sqlite3.Connection, *, as_of: date | None = None
) -> dict[str, object]:
    """Rotate over catalog stations and currently opted-in favorites, name only.

    An opt-in belongs to a favorite owned by an active, approved account.
    Revoking the last opt-in removes a custom station from the candidate set.
    A catalog identifier or opt-in alone is not a stream-health verification.
    """
    day = as_of if as_of is not None else datetime.now(UTC).date()
    chosen = featured_station_candidate(conn, as_of=day)
    if chosen is None:
        return {"station": None, "date_utc": day.isoformat()}
    return {"station": {"name": str(chosen["name"])}, "date_utc": day.isoformat()}


def published_station_candidates(
    conn: sqlite3.Connection, *, station_id: int | None = None
) -> list[dict[str, Any]]:
    """Resolve public metadata only from a consenting owner's favorite or catalog."""
    rows = conn.execute(
        """
        SELECT s.id, s.station_key, f.station_snapshot_json
        FROM public_station_opt_ins AS o
        JOIN favorites AS f ON f.id = o.favorite_id
        JOIN profiles AS p ON p.id = f.profile_id
        JOIN users AS u ON u.id = p.user_id
        JOIN stations AS s ON s.id = f.station_id
        WHERE u.is_active = 1 AND u.approval_status = 'approved'
          AND (? IS NULL OR s.id = ?)
        ORDER BY s.id, o.published_at, f.id
        """,
        (station_id, station_id),
    )
    candidates: dict[int, dict[str, Any]] = {}
    for row in rows:
        sid = int(row["id"])
        if sid in candidates:
            continue
        station = eligible_public_station(row)
        if station is None:
            continue
        candidates[sid] = {
            **station,
            "id": sid,
            "station_key": str(row["station_key"]),
        }
    return list(candidates.values())


def featured_station_candidate(conn: sqlite3.Connection, *, as_of: date) -> dict[str, Any] | None:
    """Return the current eligible candidate for this UTC day, server-side only."""
    if not isinstance(as_of, date) or isinstance(as_of, datetime):
        raise TypeError("as_of must be a date")
    eligible = published_station_candidates(conn)
    if not eligible:
        return None
    eligible.sort(key=lambda row: (str(row.get("stationuuid") or ""), int(row["id"])))
    seed = hashlib.sha256(as_of.isoformat().encode("ascii")).digest()
    return eligible[int.from_bytes(seed, "big") % len(eligible)]
