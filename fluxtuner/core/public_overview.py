# SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC
"""Name-only community discovery and coarse, anonymous weekly activity."""

from __future__ import annotations

import hashlib
import sqlite3
from datetime import UTC, date, datetime, timedelta
from typing import Any

from fluxtuner.core.public_featured import published_station_candidates

MIN_WEEK_LISTENERS = 3


def public_overview(conn: sqlite3.Connection, *, as_of: date | None = None) -> dict[str, Any]:
    """Use explicit publication consent for names; never expose listening identities.

    Weekly totals cover seven completed UTC days across the whole instance.
    Suppress the whole weekly block below the distinct-account threshold.
    Community picks are independent of listening activity and are not rankings.
    """
    final_day = as_of if as_of is not None else datetime.now(UTC).date() - timedelta(days=1)
    if not isinstance(final_day, date) or isinstance(final_day, datetime):
        raise TypeError("as_of must be a date")
    start = final_day - timedelta(days=6)
    end = final_day + timedelta(days=1)
    row = conn.execute(
        """
        SELECT COALESCE(SUM(daily.play_count), 0) AS plays,
               COUNT(DISTINCT daily.station_id) AS stations,
               COUNT(DISTINCT daily.day_utc) AS active_days,
               COUNT(DISTINCT daily.user_id) AS listeners
        FROM web_public_play_contributions AS daily
        JOIN users AS u ON u.id = daily.user_id
        WHERE daily.day_utc >= ? AND daily.day_utc < ?
          AND daily.play_count > 0
          AND u.is_active = 1 AND u.approval_status = 'approved'
          AND NOT EXISTS (
              SELECT 1 FROM web_community_stats_opt_outs AS excluded
              WHERE excluded.user_id = u.id
          )
        """,
        (start.isoformat(), end.isoformat()),
    ).fetchone()
    week = None
    if int(row["listeners"]) >= MIN_WEEK_LISTENERS:
        week = {key: int(row[key]) for key in ("plays", "stations", "active_days")}

    names = {str(item["name"]).strip() for item in published_station_candidates(conn)}
    ordered = sorted(
        (name for name in names if name),
        key=lambda name: (hashlib.sha256(f"{end.isoformat()}:{name}".encode()).digest(), name),
    )
    return {
        "community_picks": [{"name": name} for name in ordered[:3]],
        "week": week,
    }
