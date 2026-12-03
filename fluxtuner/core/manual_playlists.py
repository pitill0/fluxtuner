# SPDX-License-Identifier: MIT

from __future__ import annotations

import json
import secrets
from pathlib import Path
from typing import Any

from fluxtuner.core import db
from fluxtuner.core.favorites import (
    favorite_display_name,
    favorite_station_from_row,
    load_favorites,
)
from fluxtuner.core.profiles import resolve_profile_id
from fluxtuner.core.stations import station_key
from fluxtuner.logging_config import get_logger
from fluxtuner.paths import data_file, migrate_legacy_file

logger = get_logger(__name__)

LEGACY_PLAYLISTS_FILE = Path.home() / ".fluxtuner_playlists.json"
PLAYLISTS_FILE = data_file("playlists.json")
PLAYLISTS_JSON_MIGRATION = "playlists_json_v1"


def _db_path() -> Path:
    """Return the SQLite DB path next to the current playlists file.

    Tests patch PLAYLISTS_FILE directly. Deriving the DB path from it keeps the
    SQLite-backed implementation isolated in the same tmp directory.
    """
    return PLAYLISTS_FILE.parent / "fluxtuner.db"


def _normalize_station_keys(keys: Any) -> list[str]:
    if not isinstance(keys, list):
        return []

    unique_keys: list[str] = []
    seen: set[str] = set()

    for key in keys:
        clean_key = str(key).strip()
        if clean_key and clean_key not in seen:
            unique_keys.append(clean_key)
            seen.add(clean_key)

    return unique_keys


def _read_json_playlists() -> list[dict[str, Any]]:
    if not PLAYLISTS_FILE.exists():
        return []

    try:
        data = json.loads(PLAYLISTS_FILE.read_text(encoding="utf-8"))
    except OSError:
        logger.warning("Could not read playlists data; returning empty playlists", exc_info=True)
        return []
    except json.JSONDecodeError:
        logger.warning("Invalid playlists JSON; returning empty playlists", exc_info=True)
        return []

    if not isinstance(data, list):
        return []

    return [normalize_playlist(item) for item in data if isinstance(item, dict)]


def _migration_applied(conn, name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM schema_migrations WHERE name = ?",
        (name,),
    ).fetchone()
    return row is not None


def _mark_migration_applied(conn, name: str) -> None:
    conn.execute(
        """
        INSERT OR IGNORE INTO schema_migrations (name, applied_at)
        VALUES (?, ?)
        """,
        (name, db.utc_now()),
    )


def _ensure_playlists_db() -> None:
    """Create SQLite storage and migrate existing JSON playlists once."""
    migrate_legacy_file(LEGACY_PLAYLISTS_FILE, PLAYLISTS_FILE)

    db_path = _db_path()

    with db.connect(db_path) as conn:
        stored_version = int(conn.execute("PRAGMA user_version").fetchone()[0])

    if stored_version != db.CURRENT_SCHEMA_VERSION:
        db.init_db(db_path)

    with db.connect(db_path) as conn:
        if _migration_applied(conn, PLAYLISTS_JSON_MIGRATION):
            return

        playlists = _read_json_playlists()
        if playlists:
            db.replace_playlists(conn, playlists)

        _mark_migration_applied(conn, PLAYLISTS_JSON_MIGRATION)
        conn.commit()


def load_playlists(
    *,
    profile_id: int | None = None,
    profile_name: str | None = None,
    user_id: int | None = None,
) -> list[dict[str, Any]]:
    _ensure_playlists_db()

    with db.connect(_db_path()) as conn:
        active_profile_id = resolve_profile_id(
            conn,
            profile_id=profile_id,
            profile_name=profile_name,
            user_id=user_id,
        )
        return [
            normalize_playlist(item)
            for item in db.list_playlists(conn, profile_id=active_profile_id)
        ]


def save_playlists(
    playlists: list[dict[str, Any]],
    *,
    profile_id: int | None = None,
    profile_name: str | None = None,
    user_id: int | None = None,
) -> None:
    _ensure_playlists_db()

    normalized = [
        normalize_playlist(item) for item in playlists if str(item.get("name", "")).strip()
    ]

    with db.connect(_db_path()) as conn:
        active_profile_id = resolve_profile_id(
            conn,
            profile_id=profile_id,
            profile_name=profile_name,
            user_id=user_id,
        )
        db.replace_playlists(conn, normalized, profile_id=active_profile_id)
        conn.commit()


def normalize_playlist(playlist: dict[str, Any]) -> dict[str, Any]:
    name = str(playlist.get("name") or "").strip()
    station_keys = _normalize_station_keys(playlist.get("station_keys", []))
    return {"name": name, "station_keys": station_keys}


def get_playlist(
    name: str,
    *,
    profile_id: int | None = None,
    profile_name: str | None = None,
    user_id: int | None = None,
) -> dict[str, Any] | None:
    clean_name = name.strip().lower()
    if not clean_name:
        return None

    _ensure_playlists_db()

    with db.connect(_db_path()) as conn:
        active_profile_id = resolve_profile_id(
            conn,
            profile_id=profile_id,
            profile_name=profile_name,
            user_id=user_id,
        )
        playlist = db.get_playlist_record(conn, clean_name, profile_id=active_profile_id)

    return normalize_playlist(playlist) if playlist else None


def create_playlist(
    name: str,
    *,
    profile_id: int | None = None,
    profile_name: str | None = None,
    user_id: int | None = None,
) -> bool:
    clean_name = name.strip()
    if not clean_name:
        return False

    _ensure_playlists_db()

    with db.connect(_db_path()) as conn:
        active_profile_id = resolve_profile_id(
            conn,
            profile_id=profile_id,
            profile_name=profile_name,
            user_id=user_id,
        )
        created = db.create_playlist_record(conn, clean_name, profile_id=active_profile_id)
        conn.commit()
        return created


def delete_playlist(
    name: str,
    *,
    profile_id: int | None = None,
    profile_name: str | None = None,
    user_id: int | None = None,
) -> bool:
    clean_name = name.strip()
    if not clean_name:
        return False

    _ensure_playlists_db()

    with db.connect(_db_path()) as conn:
        active_profile_id = resolve_profile_id(
            conn,
            profile_id=profile_id,
            profile_name=profile_name,
            user_id=user_id,
        )
        removed = db.delete_playlist_record(conn, clean_name, profile_id=active_profile_id)
        conn.commit()
        return removed


def add_station_to_playlist(
    name: str,
    station: dict[str, Any],
    *,
    profile_id: int | None = None,
    profile_name: str | None = None,
    user_id: int | None = None,
) -> bool:
    clean_name = name.strip()
    key = station_key(station)
    if not clean_name or not key:
        return False

    _ensure_playlists_db()

    with db.connect(_db_path()) as conn:
        active_profile_id = resolve_profile_id(
            conn,
            profile_id=profile_id,
            profile_name=profile_name,
            user_id=user_id,
        )
        added = db.add_station_to_playlist_record(
            conn,
            clean_name,
            station,
            profile_id=active_profile_id,
        )
        conn.commit()
        return added


def remove_station_from_playlist(
    name: str,
    station: dict[str, Any],
    *,
    profile_id: int | None = None,
    profile_name: str | None = None,
    user_id: int | None = None,
) -> bool:
    clean_name = name.strip()
    key = station_key(station)
    if not clean_name or not key:
        return False

    _ensure_playlists_db()

    with db.connect(_db_path()) as conn:
        active_profile_id = resolve_profile_id(
            conn,
            profile_id=profile_id,
            profile_name=profile_name,
            user_id=user_id,
        )
        changed = db.remove_station_from_playlist_record(
            conn,
            clean_name,
            station,
            profile_id=active_profile_id,
        )
        conn.commit()
        return changed


class PlaylistNotFoundError(LookupError):
    """The requested playlist does not exist in the selected profile."""


def get_playlist_stations(
    name: str,
    *,
    profile_id: int | None = None,
    profile_name: str | None = None,
    user_id: int | None = None,
    require_exists: bool = False,
) -> list[dict[str, Any]]:
    playlist = get_playlist(name, profile_id=profile_id, profile_name=profile_name, user_id=user_id)
    if not playlist:
        if require_exists:
            raise PlaylistNotFoundError(name)
        return []

    favorites = load_favorites(profile_id=profile_id, profile_name=profile_name, user_id=user_id)
    favorite_map = {station_key(item): item for item in favorites if station_key(item)}
    if all(key in favorite_map for key in playlist["station_keys"]):
        return [favorite_map[key] for key in playlist["station_keys"]]
    with db.connect(_db_path()) as conn:
        active_profile_id = resolve_profile_id(
            conn, profile_id=profile_id, profile_name=profile_name, user_id=user_id
        ) or db.ensure_default_profile(conn)
        rows = conn.execute(
            """
            SELECT s.*, ps.station_snapshot_json FROM playlist_stations AS ps
            JOIN playlists AS p ON p.id = ps.playlist_id
            JOIN stations AS s ON s.id = ps.station_id
            WHERE p.profile_id = ? AND lower(p.name) = lower(?)
            ORDER BY ps.position, ps.id
            """,
            (active_profile_id, playlist["name"]),
        ).fetchall()
        return [
            favorite_map[str(row["station_key"])]
            if str(row["station_key"]) in favorite_map
            else favorite_station_from_row(row)
            for row in rows
        ]


def random_from_playlist(
    name: str,
    *,
    profile_id: int | None = None,
    profile_name: str | None = None,
    user_id: int | None = None,
) -> dict[str, Any] | None:
    stations = get_playlist_stations(
        name,
        profile_id=profile_id,
        profile_name=profile_name,
        user_id=user_id,
    )
    if not stations:
        return None
    return secrets.choice(stations)


def playlist_counts(
    *,
    profile_id: int | None = None,
    profile_name: str | None = None,
    user_id: int | None = None,
) -> list[tuple[str, int]]:
    return [
        (
            item["name"],
            len(
                get_playlist_stations(
                    item["name"],
                    profile_id=profile_id,
                    profile_name=profile_name,
                    user_id=user_id,
                )
            ),
        )
        for item in load_playlists(
            profile_id=profile_id, profile_name=profile_name, user_id=user_id
        )
    ]


def summarize_playlist(
    name: str,
    limit: int = 6,
    *,
    profile_id: int | None = None,
    profile_name: str | None = None,
    user_id: int | None = None,
) -> str:
    stations = get_playlist_stations(
        name,
        profile_id=profile_id,
        profile_name=profile_name,
        user_id=user_id,
    )
    names = [favorite_display_name(item) for item in stations[:limit]]
    preview = "\n".join(f"• {item}" for item in names) if names else "No stations yet."
    extra = "" if len(stations) <= limit else f"\n… and {len(stations) - limit} more"
    return f"{preview}{extra}"
