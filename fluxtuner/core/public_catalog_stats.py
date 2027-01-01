# SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC
"""Server-observed public catalog metadata for statistical rankings only."""

from __future__ import annotations

import logging
import os
import sqlite3
from datetime import UTC, date, datetime, timedelta
from typing import Any

from fluxtuner.core.discovery_provenance import verified_catalog_station
from fluxtuner.core.public_featured import _safe_directory_url, published_station_candidates
from fluxtuner.core.search_service import ProviderResult, validate_external_result
from fluxtuner.core.stations import has_station_description, station_key

MAX_OBSERVATIONS = 5000
MAX_BATCH = 150
OBSERVATION_TTL_DAYS = 7
ACTIVATION_ENV = "FLUXTUNER_WEB_CATALOG_STATS_FROM"


def catalog_stats_start() -> str:
    """Fail closed until the operator configures a prospective UTC start date."""
    value = os.environ.get(ACTIVATION_ENV, "")
    try:
        day = date.fromisoformat(value)
    except ValueError:
        return "9999-12-31"
    if day.isoformat() != value or day > datetime.now(UTC).date():
        return "9999-12-31"
    return value


def warn_catalog_stats_activation() -> None:
    """Warn once per Web worker startup about retrospective configuration."""
    value = os.environ.get(ACTIVATION_ENV, "")
    if not value:
        return
    try:
        day = date.fromisoformat(value)
    except ValueError:
        day = None
    if day is None or day.isoformat() != value:
        logging.getLogger(__name__).warning(
            "Invalid catalog statistics activation date; automatic rankings are disabled."
        )
    elif day <= datetime.now(UTC).date():
        logging.getLogger(__name__).warning(
            "Catalog statistics activation date is today or earlier; retained listening "
            "contributions may qualify. Verify the date is after user notice and the "
            "documented lawful basis. Do not move an approved activation date backwards."
        )


def safe_public_url(value: object) -> bool:
    return isinstance(value, str) and _safe_directory_url(value)


def _canonical_metadata(record: dict[str, Any]) -> dict[str, Any] | None:
    key = station_key(record)
    if key is None or not has_station_description(record):
        return None
    if not safe_public_url(key) or not all(
        safe_public_url(record.get(field)) for field in ("url", "url_resolved")
    ):
        return None
    name = str(record["name"]).strip()
    if not name or len(name) > 200:
        return None
    return {"station_key": key, "name": name, "tags": str(record.get("tags") or "")[:2048]}


def observe_radio_browser(
    conn: sqlite3.Connection, records: list[dict[str, Any]], *, now: datetime | None = None
) -> None:
    """Persist only a bounded server-provider batch; caller owns the transaction.

    Never call with client payloads, local/combined result metadata or history.
    No account, query, UUID, artwork URL or listening event is stored here.
    """
    if not conn.in_transaction:
        raise RuntimeError("Catalog observation requires a writer transaction.")
    current = now or datetime.now(UTC)
    stamp = current.isoformat()
    cutoff = (current - timedelta(days=OBSERVATION_TTL_DAYS)).isoformat()
    checked = validate_external_result(ProviderResult(records), MAX_BATCH, radio_browser=True)
    rows = []
    for record in checked.stations:
        item = _canonical_metadata(record)
        if item is not None:
            rows.append((item["station_key"], item["name"], item["tags"], stamp))
    conn.execute("DELETE FROM web_public_catalog_stations WHERE verified_at <= ?", (cutoff,))
    conn.executemany(
        """INSERT INTO web_public_catalog_stations(station_key,name,tags,verified_at)
           VALUES (?,?,?,?) ON CONFLICT(station_key) DO UPDATE SET
           name=excluded.name, tags=excluded.tags, verified_at=excluded.verified_at
           WHERE excluded.verified_at >= web_public_catalog_stations.verified_at""",
        rows,
    )
    conn.execute(
        """DELETE FROM web_public_catalog_stations WHERE station_key IN (
           SELECT station_key FROM web_public_catalog_stations
           ORDER BY verified_at DESC, station_key LIMIT -1 OFFSET ?)""",
        (MAX_OBSERVATIONS,),
    )


def _automatic_candidates(
    conn: sqlite3.Connection, ids: list[int], *, now: datetime
) -> dict[int, dict[str, Any]]:
    cutoff = (now - timedelta(days=OBSERVATION_TTL_DAYS)).isoformat()
    candidates: dict[int, dict[str, Any]] = {}
    for offset in range(0, len(ids), 400):
        batch = ids[offset : offset + 400]
        marks = ",".join("?" for _ in batch)
        rows = conn.execute(
            f"""SELECT s.id,s.station_key,c.name,c.tags
                FROM stations AS s LEFT JOIN web_public_catalog_stations AS c
                ON c.station_key=s.station_key AND c.verified_at>? AND c.verified_at<=?
                WHERE s.id IN ({marks})""",  # nosec B608 - placeholders only
            (cutoff, now.isoformat(), *batch),
        )
        for row in rows:
            key = str(row["station_key"])
            if not safe_public_url(key):
                continue
            # Independent radio and any registered local, bounded lookup.
            record = verified_catalog_station(key)
            item = _canonical_metadata(record) if record is not None else None
            if item is None and row["name"] is not None:
                item = {"station_key": key, "name": str(row["name"]), "tags": str(row["tags"])}
            if item is not None and item["station_key"] == key:
                # No automatic artwork or redeemable stream references.
                candidates[int(row["id"])] = {**item, "id": int(row["id"])}
    return candidates


def _explicit_candidates(conn: sqlite3.Connection, ids: set[int]) -> dict[int, dict[str, Any]]:
    if not ids:
        return {}
    return {
        int(item["id"]): item
        for item in published_station_candidates(conn)
        if int(item["id"]) in ids
        and all(safe_public_url(item.get(field)) for field in ("url", "url_resolved"))
        and safe_public_url(item.get("station_key"))
    }


_EXPLICIT = """EXISTS (
    SELECT 1 FROM public_station_opt_ins AS o
    JOIN favorites AS f ON f.id = o.favorite_id
    JOIN profiles AS p ON p.id = f.profile_id
    JOIN users AS u ON u.id = p.user_id
    WHERE f.station_id = s.id
      AND u.is_active = 1 AND u.approval_status = 'approved'
)"""


def ranking_rows(
    conn: sqlite3.Connection,
    sql: str,
    params: tuple[Any, ...],
    *,
    activation: str,
    activation_position: int,
    play_alias: str,
) -> tuple[list[sqlite3.Row], dict[int, dict[str, Any]]]:
    """Evaluate explicit and prospective automatic paths in one read snapshot.

    SQL templates are internal constants, never supplied by a request. Separate
    queries prevent an invalid/revoked opt-in from admitting historical plays
    to automatic rankings. Explicit candidates retain their existing metadata.
    """
    marker = "/* eligibility */"
    if sql.count(marker) != 1 or play_alias not in ("daily", "plays"):
        raise ValueError("Invalid internal ranking query.")
    own_snapshot = not conn.in_transaction
    if own_snapshot:
        conn.execute("BEGIN")
    try:
        explicit = conn.execute(sql.replace(marker, _EXPLICIT), params).fetchall()
        candidates = _explicit_candidates(conn, {int(row["station_id"]) for row in explicit})
        rows = [row for row in explicit if int(row["station_id"]) in candidates]
        if activation != "9999-12-31":
            automatic = conn.execute(
                sql.replace(marker, f"{play_alias}.day_utc >= ?"),
                (*params[:activation_position], activation, *params[activation_position:]),
            ).fetchall()
            ids = sorted({int(row["station_id"]) for row in automatic} - candidates.keys())
            verified = _automatic_candidates(conn, ids, now=datetime.now(UTC))
            rows.extend(row for row in automatic if int(row["station_id"]) in verified)
            candidates.update(verified)
        return rows, candidates
    finally:
        if own_snapshot:
            conn.rollback()
