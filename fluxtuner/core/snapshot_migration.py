# SPDX-License-Identifier: MIT
"""Recover attributable descriptions during the unpublished schema upgrade."""

import sqlite3

from fluxtuner.core.stations import (
    favorite_station_snapshot,
    has_station_description,
    read_station_snapshot,
    station_from_row,
    station_key,
)


def _recover_snapshot(row: sqlite3.Row, local_only: bool) -> str | None:
    key = str(row["station_key"])
    fields = ("favorite_snapshot", "history_snapshot") if local_only else ("favorite_snapshot",)
    for field in fields:
        snapshot = read_station_snapshot(row[field], key)
        if snapshot is not None and has_station_description(snapshot):
            return favorite_station_snapshot(snapshot)
    if local_only:
        station = station_from_row(row)
        if station_key(station) == key and has_station_description(station):
            return favorite_station_snapshot(station)
    return None


def restore_legacy_snapshots(conn: sqlite3.Connection) -> None:
    """Recover descriptions without copying shared records across Web users."""
    users = conn.execute("SELECT username, password_hash FROM users").fetchall()
    local_only = (
        len(users) == 1
        and users[0][0] == "default"
        and not users[0][1]
        and conn.execute("SELECT 1 FROM web_login_attempts LIMIT 1").fetchone() is None
    )
    favorites = conn.execute(
        """
        SELECT s.*, f.id AS link_id, NULL AS favorite_snapshot,
               h.station_snapshot_json AS history_snapshot
        FROM favorites AS f JOIN stations AS s ON s.id = f.station_id
        LEFT JOIN history_entries AS h
          ON h.profile_id = f.profile_id AND h.station_id = s.id
        WHERE f.station_snapshot_json IS NULL
        """
    ).fetchall()
    for row in favorites:
        snapshot = _recover_snapshot(row, local_only)
        if snapshot is not None:
            conn.execute(
                "UPDATE favorites SET station_snapshot_json = ? WHERE id = ?",
                (snapshot, row["link_id"]),
            )
            # Old consent concerned the shared description. Do not silently
            # publish a different description recovered from personal history.
            shared = station_from_row(row)
            if (
                station_key(shared) != row["station_key"]
                or favorite_station_snapshot(shared) != snapshot
            ):
                conn.execute(
                    "UPDATE favorites SET publication_revoked = 1 WHERE id = ? "
                    "AND id IN (SELECT favorite_id FROM public_station_opt_ins)",
                    (row["link_id"],),
                )
                conn.execute(
                    "DELETE FROM public_station_opt_ins WHERE favorite_id = ?",
                    (row["link_id"],),
                )
    links = conn.execute(
        """
        SELECT s.*, ps.id AS link_id, f.station_snapshot_json AS favorite_snapshot,
               h.station_snapshot_json AS history_snapshot
        FROM playlist_stations AS ps JOIN stations AS s ON s.id = ps.station_id
        JOIN playlists AS p ON p.id = ps.playlist_id
        LEFT JOIN favorites AS f ON f.profile_id = p.profile_id AND f.station_id = s.id
        LEFT JOIN history_entries AS h ON h.profile_id = p.profile_id AND h.station_id = s.id
        WHERE ps.station_snapshot_json IS NULL
        """
    ).fetchall()
    for row in links:
        snapshot = _recover_snapshot(row, local_only)
        if snapshot is not None:
            conn.execute(
                "UPDATE playlist_stations SET station_snapshot_json = ? WHERE id = ?",
                (snapshot, row["link_id"]),
            )
    conn.execute(
        "UPDATE favorites SET publication_revoked = 1 WHERE station_snapshot_json IS NULL "
        "AND id IN (SELECT favorite_id FROM public_station_opt_ins)"
    )
    # Ambiguous legacy consent must not silently authorize a new description.
    conn.execute(
        "DELETE FROM public_station_opt_ins WHERE favorite_id IN "
        "(SELECT id FROM favorites WHERE station_snapshot_json IS NULL)"
    )
