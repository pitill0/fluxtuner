# SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC
"""Daily public station suggestion without exposing stream details."""

from __future__ import annotations

import hashlib
import sqlite3
from datetime import UTC, date, datetime
from typing import Any
from urllib.parse import urlsplit

from fluxtuner.core.catalog_index import MAX_CATALOG_ENTRIES, validate_catalog_url
from fluxtuner.core.discovery_provenance import warn_catalog_failure
from fluxtuner.core.discovery_registry import source_ids
from fluxtuner.core.independent_catalog import BUNDLED_CATALOG
from fluxtuner.core.stations import has_station_description, station_key


def _safe_directory_url(value: object) -> bool:
    """Conservatively exclude credential-bearing and parameterized stream URLs."""
    try:
        url = str(value or "")
        if validate_catalog_url(url) != url:
            return False
        parsed = urlsplit(url)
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
    from fluxtuner.core.stations import read_station_snapshot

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
    """Rotate over opted-in favorites, falling back to the bundled catalog.

    An opt-in belongs to a favorite owned by an active, approved account.
    Revoking the last opt-in removes the community candidate.
    A catalog identifier or opt-in alone is not a stream-health verification.
    """
    day = as_of if as_of is not None else datetime.now(UTC).date()
    chosen = featured_station_candidate(conn, as_of=day)
    if chosen is None:
        return {"station": None, "date_utc": day.isoformat()}
    return {
        "station": {"name": str(chosen["name"])},
        "date_utc": day.isoformat(),
        **({"source": "independent"} if chosen.get("_featured_source") == "independent" else {}),
    }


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


def _bundled_station(record: dict[str, object]) -> dict[str, Any] | None:
    """Use only reviewed bundled fields, not private or third-party metadata."""
    key = station_key(record)
    if key is None or not has_station_description(record):
        return None
    if not all(_safe_directory_url(record.get(field)) for field in ("url", "url_resolved")):
        return None
    return {
        "name": record["name"],
        "url": record["url"],
        "url_resolved": record["url_resolved"],
        "station_key": key,
        "_featured_source": "independent",
    }


def independent_enabled() -> bool:
    return "independent" in source_ids()


def bundled_featured_candidate(as_of: date) -> dict[str, Any] | None:
    """Deterministic fallback from the verified immutable package snapshot."""
    if not independent_enabled():
        return None
    try:
        records = BUNDLED_CATALOG.search(limit=MAX_CATALOG_ENTRIES)
        eligible = []
        for record in records:
            row = _bundled_station(record)
            if row is not None and _revalidate_bundled_featured(row) is not None:
                eligible.append(row)
    except (OSError, ValueError, RuntimeError) as exc:
        warn_catalog_failure("independent", exc, bundled=True)
        return None
    if not eligible:
        return None
    eligible.sort(key=lambda row: (str(row["station_key"]), str(row["name"])))
    seed = hashlib.sha256(as_of.isoformat().encode("ascii")).digest()
    return eligible[int.from_bytes(seed, "big") % len(eligible)]


def revalidate_bundled_featured(selected: dict[str, Any]) -> dict[str, Any] | None:
    """Exact identity and reviewed name, using only the bundled catalog."""
    if not independent_enabled():
        return None
    return _revalidate_bundled_featured(selected)


def _revalidate_bundled_featured(selected: dict[str, Any]) -> dict[str, Any] | None:
    try:
        record = BUNDLED_CATALOG.lookup(str(selected["station_key"]))
    except (OSError, ValueError, RuntimeError) as exc:
        warn_catalog_failure("independent", exc, bundled=True)
        return None
    row = _bundled_station(record) if record is not None else None
    if row is None or row != selected:
        return None
    return row


def featured_station_candidate(conn: sqlite3.Connection, *, as_of: date) -> dict[str, Any] | None:
    """Return the current eligible candidate for this UTC day, server-side only."""
    if not isinstance(as_of, date) or isinstance(as_of, datetime):
        raise TypeError("as_of must be a date")
    eligible = published_station_candidates(conn)
    if not eligible:
        return bundled_featured_candidate(as_of)
    eligible.sort(key=lambda row: (str(row.get("stationuuid") or ""), int(row["id"])))
    seed = hashlib.sha256(as_of.isoformat().encode("ascii")).digest()
    return eligible[int.from_bytes(seed, "big") % len(eligible)]
