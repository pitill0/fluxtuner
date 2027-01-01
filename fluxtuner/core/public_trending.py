# SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC

"""Conservative public station momentum selection.

Activity thresholds and distinct-account checks reduce sparse-data exposure.
"""

from __future__ import annotations

import sqlite3
from datetime import UTC, date, datetime, timedelta

from fluxtuner.core.public_catalog_stats import catalog_stats_start, ranking_rows

MIN_RECENT_PLAYS = 10
MIN_DISTINCT_LISTENERS = 3
MIN_ACTIVE_DAYS = 3
MIN_ELIGIBLE_STATIONS = 3
PUBLIC_TREND_LIMIT = 3


def public_station_trends(
    conn: sqlite3.Connection, *, as_of: date | None = None
) -> dict[str, object]:
    """Return name-only trends for completed UTC days, without playback totals.

    ``as_of`` is the final day of the seven-day comparison window. A public
    caller should leave it unset to exclude the current incomplete UTC day.
    """
    final_day = as_of if as_of is not None else datetime.now(UTC).date() - timedelta(days=1)
    if not isinstance(final_day, date) or isinstance(final_day, datetime):
        raise TypeError("as_of must be a date")
    recent_start = final_day - timedelta(days=6)
    previous_start = recent_start - timedelta(days=7)
    next_day = final_day + timedelta(days=1)

    activation = catalog_stats_start()
    if activation > previous_start.isoformat():
        activation = "9999-12-31"
    rows, candidates = ranking_rows(
        conn,
        """
        SELECT
            s.id AS station_id,
            SUM(CASE WHEN daily.day_utc >= ? THEN daily.play_count ELSE 0 END)
                AS recent_plays,
            SUM(CASE WHEN daily.day_utc < ? THEN daily.play_count ELSE 0 END)
                AS previous_plays,
            COUNT(DISTINCT CASE WHEN daily.day_utc >= ? THEN daily.day_utc END)
                AS active_days,
            COUNT(DISTINCT CASE WHEN daily.day_utc >= ? THEN daily.user_id END)
                AS distinct_listeners
        FROM web_public_play_contributions AS daily
        JOIN stations AS s ON s.id = daily.station_id
        JOIN users AS listeners ON listeners.id = daily.user_id
        WHERE daily.day_utc >= ? AND daily.day_utc < ?
          AND listeners.is_active = 1
          AND listeners.approval_status = 'approved'
          AND NOT EXISTS (
              SELECT 1 FROM web_community_stats_opt_outs AS excluded
              WHERE excluded.user_id = listeners.id
          )
          AND /* eligibility */
        GROUP BY s.id
        HAVING recent_plays >= ? AND active_days >= ?
           AND distinct_listeners >= ?
           AND recent_plays > previous_plays
        ORDER BY
            (recent_plays - previous_plays) DESC,
            recent_plays DESC,
            s.id ASC
        """,
        (
            recent_start.isoformat(),
            recent_start.isoformat(),
            recent_start.isoformat(),
            recent_start.isoformat(),
            previous_start.isoformat(),
            next_day.isoformat(),
            MIN_RECENT_PLAYS,
            MIN_ACTIVE_DAYS,
            MIN_DISTINCT_LISTENERS,
        ),
        activation=activation,
        activation_position=6,
        play_alias="daily",
    )

    ranked = [dict(row) for row in rows if int(row["station_id"]) in candidates]
    ranked.sort(
        key=lambda row: (
            str(candidates[int(row["station_id"])]["name"]).casefold(),
            int(row["station_id"]),
        )
    )
    ranked.sort(
        key=lambda row: (
            int(row["recent_plays"]) - int(row["previous_plays"]),
            int(row["recent_plays"]),
        ),
        reverse=True,
    )
    names = [
        {"name": str(candidates[int(row["station_id"])]["name"])}
        for row in ranked[:PUBLIC_TREND_LIMIT]
    ]
    if len(names) < MIN_ELIGIBLE_STATIONS:
        names = []
    return {"stations": names, "period_end_utc": final_day.isoformat()}
