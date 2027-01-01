# SPDX-License-Identifier: MIT
#
# FluxTuner core storage remains MIT for local application use.
# Web/server-specific user, profile-ownership, login-attempt and session
# storage behavior in this file is additionally governed by LICENSE-WEB
# when used to operate, host, sell or monetize FluxTuner Web/server features.

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fluxtuner.core import stations as _stations
from fluxtuner.core import users as _users
from fluxtuner.paths import data_file

DB_FILE = data_file("fluxtuner.db")
DEFAULT_USER_NAME = "default"
DEFAULT_PROFILE_NAME = "default"
SCHEMA_MIGRATION_NAME = "schema_v6"
CURRENT_SCHEMA_VERSION = 18
APPROVAL_APPROVED = "approved"
APPROVAL_PENDING = "pending"
APPROVAL_REJECTED = "rejected"
APPROVAL_DISABLED = "disabled"
APPROVAL_STATUSES = {
    APPROVAL_APPROVED,
    APPROVAL_PENDING,
    APPROVAL_REJECTED,
    APPROVAL_DISABLED,
}


def utc_now() -> str:
    return datetime.now(UTC).isoformat()


def connect(db_path: Path | None = None) -> sqlite3.Connection:
    """Open a SQLite connection for FluxTuner library storage."""
    path = db_path or DB_FILE
    path.parent.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(db_path: Path | None = None) -> None:
    """Prepare the FluxTuner schema and default user/profile if needed."""
    with connect(db_path) as conn:
        stored_version = int(conn.execute("PRAGMA user_version").fetchone()[0])
        if stored_version != CURRENT_SCHEMA_VERSION:
            migrate_schema(conn)

        ensure_default_user(conn)
        ensure_default_profile(conn)
        conn.commit()


def _validate_supported_schema_version(stored_version: int) -> None:
    """Reject databases created by a newer FluxTuner release."""
    if stored_version > CURRENT_SCHEMA_VERSION:
        raise RuntimeError(
            "Database schema version "
            f"{stored_version} is newer than supported version "
            f"{CURRENT_SCHEMA_VERSION}."
        )


def migrate_schema(conn: sqlite3.Connection) -> None:
    """Upgrade a FluxTuner database to the current schema version."""
    if conn.in_transaction:
        raise RuntimeError("Schema migration requires an idle SQLite connection.")

    conn.execute("BEGIN IMMEDIATE")
    try:
        # Re-read the version only after acquiring the writer reservation.
        # A concurrent initializer may have completed the migration while this
        # connection was waiting for the lock.
        stored_version = int(conn.execute("PRAGMA user_version").fetchone()[0])

        _validate_supported_schema_version(stored_version)

        while stored_version < CURRENT_SCHEMA_VERSION:
            if stored_version == 0:
                create_schema(conn)
                ensure_user_approval_schema(conn)
                ensure_profile_user_schema(conn)

                # The retired password-change request flow stored password hashes
                # that no longer have any operational purpose. Clear them once
                # while upgrading pre-versioned databases.
                conn.execute("DELETE FROM web_password_change_requests")

                conn.execute(
                    """
                    INSERT OR IGNORE INTO schema_migrations (name, applied_at)
                    VALUES (?, ?)
                    """,
                    (SCHEMA_MIGRATION_NAME, utc_now()),
                )
                stored_version = 1
                conn.execute("PRAGMA user_version = 1")
                continue

            if stored_version == 1:
                conn.execute(
                    """
                    CREATE INDEX IF NOT EXISTS idx_web_login_attempts_attempted_at
                    ON web_login_attempts(attempted_at)
                    """
                )
                conn.execute(
                    """
                    CREATE INDEX IF NOT EXISTS idx_web_recovery_attempts_attempted_at
                    ON web_recovery_attempts(attempted_at)
                    """
                )
                stored_version = 2
                conn.execute("PRAGMA user_version = 2")
                continue

            if stored_version == 2:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS web_reauth_attempts (
                        id INTEGER PRIMARY KEY,
                        user_id INTEGER NOT NULL,
                        client_key TEXT NOT NULL,
                        status TEXT NOT NULL,
                        attempted_at TEXT NOT NULL,
                        expires_at TEXT NOT NULL,
                        FOREIGN KEY (user_id)
                            REFERENCES users(id) ON DELETE CASCADE,
                        CHECK (length(trim(client_key)) > 0),
                        CHECK (status IN ('pending', 'failed', 'succeeded'))
                    )
                    """
                )
                conn.execute(
                    """
                    CREATE INDEX IF NOT EXISTS idx_web_reauth_attempts_failed_window
                    ON web_reauth_attempts(user_id, status, attempted_at)
                    """
                )
                conn.execute(
                    """
                    CREATE INDEX IF NOT EXISTS idx_web_reauth_attempts_pending_lease
                    ON web_reauth_attempts(user_id, status, expires_at)
                    """
                )
                conn.execute(
                    """
                    CREATE INDEX IF NOT EXISTS idx_web_reauth_attempts_expires
                    ON web_reauth_attempts(expires_at)
                    """
                )
                stored_version = 3
                conn.execute("PRAGMA user_version = 3")
                continue

            if stored_version == 3:
                _create_station_provenance_schema(conn)
                stored_version = 4
                conn.execute("PRAGMA user_version = 4")
                continue

            if stored_version == 4:
                _create_remote_subscription_schema(conn)
                stored_version = 5
                conn.execute("PRAGMA user_version = 5")
                continue

            if stored_version == 5:
                _create_playlist_share_schema(conn)
                _create_playlist_share_triggers(conn)
                stored_version = 6
                conn.execute("PRAGMA user_version = 6")
                continue

            if stored_version == 6:
                _create_daily_play_counts_schema(conn)
                stored_version = 7
                conn.execute("PRAGMA user_version = 7")
                continue

            if stored_version == 7:
                _create_public_station_opt_ins_schema(conn)
                stored_version = 8
                conn.execute("PRAGMA user_version = 8")
                continue

            if stored_version == 8:
                _create_discovery_rate_limit_schema(conn)
                stored_version = 9
                conn.execute("PRAGMA user_version = 9")
                continue

            if stored_version == 9:
                conn.execute(
                    """
                    CREATE INDEX IF NOT EXISTS idx_favorites_station_id
                    ON favorites(station_id)
                    """
                )
                stored_version = 10
                conn.execute("PRAGMA user_version = 10")
                continue

            if stored_version in (10, 11, 12, 13, 14, 15, 16, 17):
                stored_version = _migrate_latest_schema(conn, stored_version)
                continue

            raise RuntimeError(f"Unsupported database schema version: {stored_version}.")

        conn.commit()
        return
    except Exception:
        conn.rollback()
        raise


def _ensure_publication_revoked(conn: sqlite3.Connection) -> None:
    favorite_columns = {row[1] for row in conn.execute("PRAGMA table_info(favorites)")}
    if "publication_revoked" not in favorite_columns:
        conn.execute(
            "ALTER TABLE favorites ADD COLUMN publication_revoked INTEGER NOT NULL DEFAULT 0"
        )


def _migrate_latest_schema(conn: sqlite3.Connection, version: int) -> int:
    """Apply one recent schema step inside the caller's migration transaction."""
    if version == 10:
        _create_public_play_contributions_schema(conn)
        conn.execute("PRAGMA user_version = 11")
        return 11
    if version == 11:
        columns = {row[1] for row in conn.execute("PRAGMA table_info(favorites)")}
        if "station_snapshot_json" not in columns:
            conn.execute("ALTER TABLE favorites ADD COLUMN station_snapshot_json TEXT")
        conn.execute("PRAGMA user_version = 12")
        return 12
    if version == 12:
        columns = {row[1] for row in conn.execute("PRAGMA table_info(playlist_stations)")}
        if "station_snapshot_json" not in columns:
            conn.execute("ALTER TABLE playlist_stations ADD COLUMN station_snapshot_json TEXT")
        _ensure_publication_revoked(conn)
        from fluxtuner.core.snapshot_migration import restore_legacy_snapshots

        restore_legacy_snapshots(conn)
        conn.execute("PRAGMA user_version = 13")
        return 13
    if version == 13:
        _ensure_publication_revoked(conn)
        conn.execute("PRAGMA user_version = 14")
        return 14
    if version == 14:
        columns = {row[1] for row in conn.execute("PRAGMA table_info(users)")}
        if "last_login_at" not in columns:
            conn.execute("ALTER TABLE users ADD COLUMN last_login_at TEXT")
        if "last_seen_at" not in columns:
            conn.execute("ALTER TABLE users ADD COLUMN last_seen_at TEXT")
        conn.execute("PRAGMA user_version = 15")
        return 15
    if version == 15:
        _create_podcast_schema(conn)
        conn.execute("PRAGMA user_version = 16")
        return 16
    if version == 16:
        _create_web_podcast_session_schema(conn)
        conn.execute("PRAGMA user_version = 17")
        return 17
    if version == 17:
        _create_community_stats_schema(conn)
        conn.execute("PRAGMA user_version = 18")
        return 18
    raise RuntimeError(f"Unsupported database schema version: {version}.")


def _execute_schema_script(
    conn: sqlite3.Connection,
    script: str,
) -> None:
    """Execute schema SQL without sqlite3.executescript() implicit commits."""
    pending = ""

    for line in script.splitlines(keepends=True):
        pending += line
        if not sqlite3.complete_statement(pending):
            continue

        statement = pending.strip()
        pending = ""
        if statement:
            conn.execute(statement)

    if pending.strip():
        raise RuntimeError("Schema SQL ended with an incomplete statement.")


def create_schema(conn: sqlite3.Connection) -> None:
    """Create all storage-foundation tables."""
    _execute_schema_script(
        conn,
        """
        CREATE TABLE IF NOT EXISTS schema_migrations (
            name TEXT PRIMARY KEY,
            applied_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY,
            username TEXT NOT NULL,
            display_name TEXT,
            password_hash TEXT,
            is_admin INTEGER NOT NULL DEFAULT 0,
            is_active INTEGER NOT NULL DEFAULT 1,
            approval_status TEXT NOT NULL DEFAULT 'approved',
            signup_note TEXT,
            reviewed_at TEXT,
            reviewed_by_user_id INTEGER,
            last_login_at TEXT,
            last_seen_at TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            CHECK (length(trim(username)) > 0),
            CHECK (is_admin IN (0, 1)),
            CHECK (is_active IN (0, 1)),
            CHECK (approval_status IN ('approved', 'pending', 'rejected', 'disabled'))
        );

        CREATE UNIQUE INDEX IF NOT EXISTS idx_users_username_nocase
        ON users(lower(username));

        CREATE TABLE IF NOT EXISTS profiles (
            id INTEGER PRIMARY KEY,
            user_id INTEGER NOT NULL,
            name TEXT NOT NULL,
            display_name TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
            CHECK (length(trim(name)) > 0)
        );
        CREATE TABLE IF NOT EXISTS web_sessions (
            id INTEGER PRIMARY KEY,
            user_id INTEGER NOT NULL,
            token_hash TEXT NOT NULL UNIQUE,
            created_at TEXT NOT NULL,
            last_seen_at TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            revoked_at TEXT,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
            CHECK (length(trim(token_hash)) > 0)
        );

        CREATE INDEX IF NOT EXISTS idx_web_sessions_user_id
        ON web_sessions(user_id);

        CREATE INDEX IF NOT EXISTS idx_web_sessions_expires_at
        ON web_sessions(expires_at);

        CREATE TABLE IF NOT EXISTS web_recovery_codes (
            id INTEGER PRIMARY KEY,
            user_id INTEGER NOT NULL,
            slot INTEGER NOT NULL,
            code_hash TEXT NOT NULL UNIQUE,
            created_at TEXT NOT NULL,
            used_at TEXT,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
            UNIQUE (user_id, slot),
            CHECK (slot > 0),
            CHECK (length(trim(code_hash)) > 0)
        );

        CREATE INDEX IF NOT EXISTS idx_web_recovery_codes_user_id
        ON web_recovery_codes(user_id);

        CREATE TABLE IF NOT EXISTS web_recovery_attempts (
            id INTEGER PRIMARY KEY,
            normalized_username TEXT NOT NULL,
            client_key TEXT NOT NULL,
            success INTEGER NOT NULL DEFAULT 0,
            attempted_at TEXT NOT NULL,
            CHECK (length(trim(normalized_username)) > 0),
            CHECK (length(trim(client_key)) > 0),
            CHECK (success IN (0, 1))
        );

        CREATE INDEX IF NOT EXISTS idx_web_recovery_attempts_lookup
        ON web_recovery_attempts(
            normalized_username,
            client_key,
            attempted_at
        );

        CREATE INDEX IF NOT EXISTS idx_web_recovery_attempts_attempted_at
        ON web_recovery_attempts(attempted_at);

        CREATE TABLE IF NOT EXISTS web_login_attempts (
            id INTEGER PRIMARY KEY,
            normalized_username TEXT NOT NULL,
            client_key TEXT NOT NULL,
            success INTEGER NOT NULL DEFAULT 0,
            attempted_at TEXT NOT NULL,
            CHECK (length(trim(normalized_username)) > 0),
            CHECK (length(trim(client_key)) > 0),
            CHECK (success IN (0, 1))
        );

        CREATE INDEX IF NOT EXISTS idx_web_login_attempts_lookup
        ON web_login_attempts(normalized_username, client_key, attempted_at);

        CREATE INDEX IF NOT EXISTS idx_web_login_attempts_attempted_at
        ON web_login_attempts(attempted_at);

        CREATE TABLE IF NOT EXISTS web_password_change_requests (
            id INTEGER PRIMARY KEY,
            user_id INTEGER NOT NULL,
            password_hash TEXT NOT NULL,
            note TEXT,
            status TEXT NOT NULL DEFAULT 'pending',
            created_at TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            resolved_at TEXT,
            resolved_by_user_id INTEGER,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
            FOREIGN KEY (resolved_by_user_id) REFERENCES users(id) ON DELETE SET NULL,
            CHECK (length(trim(password_hash)) > 0),
            CHECK (status IN ('pending', 'approved', 'rejected', 'expired'))
        );

        CREATE INDEX IF NOT EXISTS idx_web_password_change_requests_user_status
        ON web_password_change_requests(user_id, status);

        CREATE INDEX IF NOT EXISTS idx_web_password_change_requests_status_created
        ON web_password_change_requests(status, created_at DESC);

        CREATE TABLE IF NOT EXISTS stations (
            id INTEGER PRIMARY KEY,
            station_key TEXT NOT NULL UNIQUE,
            stationuuid TEXT,
            name TEXT NOT NULL,
            url TEXT NOT NULL,
            url_resolved TEXT,
            homepage TEXT,
            favicon TEXT,
            country TEXT,
            countrycode TEXT,
            language TEXT,
            tags TEXT,
            codec TEXT,
            bitrate INTEGER,
            metadata_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            CHECK (length(trim(station_key)) > 0),
            CHECK (length(trim(url)) > 0)
        );

        CREATE TABLE IF NOT EXISTS favorites (
            id INTEGER PRIMARY KEY,
            profile_id INTEGER NOT NULL,
            station_id INTEGER NOT NULL,
            custom_name TEXT,
            favorite_tags_json TEXT NOT NULL DEFAULT '[]',
            station_snapshot_json TEXT,
            publication_revoked INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE (profile_id, station_id),
            FOREIGN KEY (profile_id) REFERENCES profiles(id) ON DELETE CASCADE,
            FOREIGN KEY (station_id) REFERENCES stations(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS history_entries (
            id INTEGER PRIMARY KEY,
            profile_id INTEGER NOT NULL,
            station_id INTEGER NOT NULL,
            last_played_at TEXT NOT NULL,
            play_count INTEGER NOT NULL DEFAULT 1,
            station_snapshot_json TEXT NOT NULL,
            UNIQUE (profile_id, station_id),
            FOREIGN KEY (profile_id) REFERENCES profiles(id) ON DELETE CASCADE,
            FOREIGN KEY (station_id) REFERENCES stations(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS playlists (
            id INTEGER PRIMARY KEY,
            profile_id INTEGER NOT NULL,
            name TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY (profile_id) REFERENCES profiles(id) ON DELETE CASCADE,
            CHECK (length(trim(name)) > 0)
        );

        CREATE UNIQUE INDEX IF NOT EXISTS idx_playlists_profile_name_nocase
        ON playlists(profile_id, lower(name));

        CREATE TABLE IF NOT EXISTS playlist_stations (
            id INTEGER PRIMARY KEY,
            playlist_id INTEGER NOT NULL,
            station_id INTEGER NOT NULL,
            position INTEGER NOT NULL,
            station_snapshot_json TEXT,
            created_at TEXT NOT NULL,
            UNIQUE (playlist_id, station_id),
            FOREIGN KEY (playlist_id) REFERENCES playlists(id) ON DELETE CASCADE,
            FOREIGN KEY (station_id) REFERENCES stations(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS recordings (
            id INTEGER PRIMARY KEY,
            profile_id INTEGER NOT NULL,
            station_name TEXT NOT NULL,
            source_url TEXT NOT NULL,
            file_path TEXT NOT NULL UNIQUE,
            started_at TEXT NOT NULL,
            stopped_at TEXT NOT NULL,
            duration_seconds REAL NOT NULL,
            file_size INTEGER NOT NULL,
            status TEXT NOT NULL DEFAULT 'completed',
            created_at TEXT NOT NULL,
            FOREIGN KEY (profile_id) REFERENCES profiles(id) ON DELETE CASCADE,
            CHECK (length(trim(station_name)) > 0),
            CHECK (length(trim(source_url)) > 0),
            CHECK (length(trim(file_path)) > 0),
            CHECK (duration_seconds >= 0),
            CHECK (file_size >= 0),
            CHECK (length(trim(status)) > 0)
        );

        CREATE INDEX IF NOT EXISTS idx_recordings_profile_started_at
        ON recordings(profile_id, started_at DESC);

        CREATE INDEX IF NOT EXISTS idx_favorites_profile_id
        ON favorites(profile_id);

        CREATE INDEX IF NOT EXISTS idx_history_profile_last_played
        ON history_entries(profile_id, last_played_at DESC);

        CREATE INDEX IF NOT EXISTS idx_playlist_stations_playlist_position
        ON playlist_stations(playlist_id, position);
        """,
    )
    _create_station_provenance_schema(conn)
    _create_remote_subscription_schema(conn)
    _create_playlist_share_schema(conn)
    _create_public_station_opt_ins_schema(conn)
    _create_discovery_rate_limit_schema(conn)
    _create_community_stats_schema(conn)


def _create_community_stats_schema(conn: sqlite3.Connection) -> None:
    conn.execute(
        """CREATE TABLE IF NOT EXISTS web_community_stats_opt_outs (
            user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE
        )"""
    )
    conn.execute(
        """CREATE TABLE IF NOT EXISTS web_public_catalog_stations (
            station_key TEXT PRIMARY KEY NOT NULL,
            name TEXT NOT NULL,
            tags TEXT NOT NULL,
            verified_at TEXT NOT NULL
        )"""
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_web_public_catalog_verified "
        "ON web_public_catalog_stations(verified_at DESC, station_key)"
    )


def _create_public_play_contributions_schema(conn: sqlite3.Connection) -> None:
    """Bounded per-account contributions, separate from personal history."""
    _execute_schema_script(
        conn,
        """
        CREATE TABLE IF NOT EXISTS web_public_play_contributions (
            user_id INTEGER NOT NULL,
            station_id INTEGER NOT NULL,
            day_utc TEXT NOT NULL,
            play_count INTEGER NOT NULL DEFAULT 1,
            last_counted_at TEXT NOT NULL,
            PRIMARY KEY (user_id, station_id, day_utc),
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
            FOREIGN KEY (station_id) REFERENCES stations(id) ON DELETE CASCADE,
            CHECK (length(day_utc) = 10),
            CHECK (play_count BETWEEN 1 AND 12)
        );

        CREATE INDEX IF NOT EXISTS idx_web_public_plays_station_day
        ON web_public_play_contributions(station_id, day_utc);

        CREATE INDEX IF NOT EXISTS idx_web_public_plays_day
        ON web_public_play_contributions(day_utc);
        """,
    )


def _create_discovery_rate_limit_schema(conn: sqlite3.Connection) -> None:
    """One bounded rate-limit counter per account, deleted with that account."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS web_discovery_rate_limits (
            user_id INTEGER PRIMARY KEY,
            window_start TEXT NOT NULL,
            attempts INTEGER NOT NULL CHECK (attempts BETWEEN 1 AND 5),
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        )
        """
    )


def _create_station_provenance_schema(conn: sqlite3.Connection) -> None:
    """Create profile-scoped station provenance storage, without committing."""
    _execute_schema_script(
        conn,
        """
        CREATE TABLE IF NOT EXISTS station_sources (
            id INTEGER PRIMARY KEY,
            profile_id INTEGER NOT NULL,
            kind TEXT NOT NULL,
            source_ref TEXT NOT NULL,
            display_name TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY (profile_id)
                REFERENCES profiles(id) ON DELETE CASCADE,
            UNIQUE (profile_id, kind, source_ref),
            CHECK (
                kind IN ('local_collection', 'remote_collection', 'manual_entry')
            ),
            CHECK (
                length(source_ref) BETWEEN 1 AND 128
                AND length(trim(source_ref)) = length(source_ref)
            ),
            CHECK (
                display_name IS NULL
                OR length(display_name) BETWEEN 1 AND 120
            )
        );

        CREATE INDEX IF NOT EXISTS idx_station_sources_profile_kind
        ON station_sources(profile_id, kind);

        CREATE TABLE IF NOT EXISTS station_source_memberships (
            source_id INTEGER NOT NULL,
            station_id INTEGER NOT NULL,
            first_observed_at TEXT NOT NULL,
            last_observed_at TEXT NOT NULL,
            PRIMARY KEY (source_id, station_id),
            FOREIGN KEY (source_id)
                REFERENCES station_sources(id) ON DELETE CASCADE,
            FOREIGN KEY (station_id)
                REFERENCES stations(id) ON DELETE CASCADE
        );

        CREATE INDEX IF NOT EXISTS idx_station_source_memberships_station
        ON station_source_memberships(station_id);

        CREATE TABLE IF NOT EXISTS remote_import_receipts (
            token_hash TEXT PRIMARY KEY,
            user_id INTEGER NOT NULL,
            profile_id INTEGER NOT NULL,
            session_hash TEXT NOT NULL,
            payload_hash TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            consumed_at TEXT,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
            FOREIGN KEY (profile_id) REFERENCES profiles(id) ON DELETE CASCADE
        );

        CREATE INDEX IF NOT EXISTS idx_remote_import_receipts_expires
        ON remote_import_receipts(expires_at);
        """,
    )


def _create_remote_subscription_schema(conn: sqlite3.Connection) -> None:
    """Create profile-owned remote catalog state without committing."""
    _execute_schema_script(
        conn,
        """
        CREATE TABLE IF NOT EXISTS remote_catalog_subscriptions (
            source_id INTEGER PRIMARY KEY,
            profile_id INTEGER NOT NULL,
            catalog_url TEXT NOT NULL,
            etag TEXT,
            last_modified TEXT,
            revision INTEGER NOT NULL DEFAULT 1,
            refreshed_at TEXT,
            created_at TEXT NOT NULL,
            FOREIGN KEY (source_id)
                REFERENCES station_sources(id) ON DELETE CASCADE,
            FOREIGN KEY (profile_id)
                REFERENCES profiles(id) ON DELETE CASCADE,
            CHECK (length(trim(catalog_url)) > 0),
            CHECK (revision > 0)
        );

        CREATE UNIQUE INDEX IF NOT EXISTS idx_remote_catalog_profile_url
        ON remote_catalog_subscriptions(profile_id, catalog_url);

        CREATE TABLE IF NOT EXISTS remote_catalog_entries (
            source_id INTEGER NOT NULL,
            stream_url TEXT NOT NULL,
            name TEXT NOT NULL,
            position INTEGER NOT NULL,
            PRIMARY KEY (source_id, stream_url),
            UNIQUE (source_id, position),
            FOREIGN KEY (source_id)
                REFERENCES remote_catalog_subscriptions(source_id)
                ON DELETE CASCADE,
            CHECK (length(trim(stream_url)) > 0),
            CHECK (length(trim(name)) > 0),
            CHECK (position >= 0)
        );
        CREATE TABLE IF NOT EXISTS remote_catalog_refresh_receipts (
            token_hash TEXT PRIMARY KEY,
            user_id INTEGER NOT NULL,
            profile_id INTEGER NOT NULL,
            source_id INTEGER NOT NULL,
            revision INTEGER NOT NULL,
            session_hash TEXT NOT NULL,
            payload_hash TEXT NOT NULL,
            snapshot_bytes BLOB NOT NULL,
            pending_etag TEXT,
            pending_last_modified TEXT,
            expires_at TEXT NOT NULL,
            consumed_at TEXT,
            FOREIGN KEY (user_id) REFERENCES users(id)
                ON DELETE CASCADE,
            FOREIGN KEY (profile_id) REFERENCES profiles(id)
                ON DELETE CASCADE,
            FOREIGN KEY (source_id)
                REFERENCES remote_catalog_subscriptions(source_id)
                ON DELETE CASCADE,
            CHECK (revision > 0)
        );

        CREATE INDEX IF NOT EXISTS idx_remote_catalog_receipt_expiry
        ON remote_catalog_refresh_receipts(expires_at);

        """,
    )


def _create_podcast_schema(conn: sqlite3.Connection) -> None:
    """Create the profile-owned podcast schema inside the migration transaction."""
    _execute_schema_script(
        conn,
        """
        CREATE TABLE IF NOT EXISTS podcast_subscriptions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            profile_id INTEGER NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
            feed_url TEXT NOT NULL CHECK (length(feed_url) BETWEEN 1 AND 2048),
            title TEXT NOT NULL CHECK (length(title) BETWEEN 1 AND 4096),
            etag TEXT CHECK (length(etag) BETWEEN 1 AND 512),
            last_modified TEXT CHECK (length(last_modified) BETWEEN 1 AND 512),
            unsupported_items INTEGER NOT NULL DEFAULT 0 CHECK (unsupported_items BETWEEN 0 AND 10000),
            revision INTEGER NOT NULL DEFAULT 1 CHECK (revision > 0),
            refreshed_at TEXT NOT NULL,
            UNIQUE (profile_id, feed_url),
            UNIQUE (profile_id, id)
        );
        CREATE TABLE IF NOT EXISTS podcast_episodes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            profile_id INTEGER NOT NULL,
            subscription_id INTEGER NOT NULL,
            identity TEXT NOT NULL CHECK (length(identity) BETWEEN 1 AND 4101),
            guid TEXT CHECK (length(guid) BETWEEN 1 AND 4096),
            title TEXT NOT NULL CHECK (length(title) BETWEEN 1 AND 4096),
            enclosure_url TEXT NOT NULL CHECK (length(enclosure_url) BETWEEN 1 AND 2048),
            mime_type TEXT NOT NULL CHECK (length(mime_type) BETWEEN 1 AND 128),
            published TEXT CHECK (length(published) BETWEEN 1 AND 4096),
            duration_seconds INTEGER CHECK (duration_seconds BETWEEN 0 AND 2592000),
            present INTEGER NOT NULL DEFAULT 1 CHECK (present IN (0, 1)),
            feed_position INTEGER NOT NULL CHECK (feed_position >= 0),
            UNIQUE (profile_id, subscription_id, identity),
            UNIQUE (profile_id, id),
            FOREIGN KEY (profile_id, subscription_id)
                REFERENCES podcast_subscriptions(profile_id, id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS podcast_progress (
            profile_id INTEGER NOT NULL,
            episode_id INTEGER NOT NULL,
            position_seconds REAL NOT NULL DEFAULT 0 CHECK (position_seconds BETWEEN 0 AND 2592000),
            listened INTEGER NOT NULL DEFAULT 0 CHECK (listened IN (0, 1)),
            session_id TEXT,
            updated_at TEXT NOT NULL,
            PRIMARY KEY (profile_id, episode_id),
            FOREIGN KEY (profile_id, episode_id)
                REFERENCES podcast_episodes(profile_id, id) ON DELETE CASCADE
        );
        CREATE UNIQUE INDEX IF NOT EXISTS idx_podcast_active_session
            ON podcast_progress(profile_id) WHERE session_id IS NOT NULL;
        """,
    )


def _create_web_podcast_session_schema(conn: sqlite3.Connection) -> None:
    """Durable browser ownership and ordered events; no native schema changes."""
    _execute_schema_script(
        conn,
        """
        CREATE TABLE IF NOT EXISTS web_podcast_sessions (
            profile_id INTEGER PRIMARY KEY,
            episode_id INTEGER NOT NULL,
            web_session_id INTEGER NOT NULL REFERENCES web_sessions(id) ON DELETE CASCADE,
            token TEXT NOT NULL UNIQUE CHECK (length(token) = 32),
            position REAL NOT NULL CHECK (position BETWEEN 0 AND 2592000),
            resume REAL CHECK (resume BETWEEN 0 AND 2592000),
            duration REAL CHECK (duration BETWEEN 0 AND 2592000),
            last_sample REAL CHECK (last_sample BETWEEN 0 AND 2592000),
            resume_floor REAL CHECK (resume_floor BETWEEN 0 AND 2592000),
            manual_seek_target REAL CHECK (manual_seek_target BETWEEN 0 AND 2592000),
            last_saved_position REAL CHECK (last_saved_position BETWEEN 0 AND 2592000),
            last_write REAL NOT NULL CHECK (last_write >= 0),
            last_activity REAL NOT NULL CHECK (last_activity >= 0),
            seekable INTEGER NOT NULL DEFAULT 0 CHECK (seekable IN (0, 1)),
            pending_seek REAL CHECK (pending_seek BETWEEN 0 AND 2592000),
            pending_seek_seq INTEGER,
            last_seq INTEGER NOT NULL DEFAULT 0 CHECK (last_seq BETWEEN 0 AND 9007199254740991),
            last_event_hash TEXT CHECK (length(last_event_hash) = 64),
            last_reply_json TEXT CHECK (length(last_reply_json) <= 1024),
            closed INTEGER NOT NULL DEFAULT 0 CHECK (closed IN (0, 1)),
            FOREIGN KEY (profile_id, episode_id)
                REFERENCES podcast_episodes(profile_id, id) ON DELETE CASCADE,
            CHECK ((pending_seek IS NULL) = (pending_seek_seq IS NULL))
        );
        CREATE TABLE IF NOT EXISTS web_podcast_previews (
            profile_id INTEGER PRIMARY KEY REFERENCES profiles(id) ON DELETE CASCADE,
            web_session_id INTEGER NOT NULL REFERENCES web_sessions(id) ON DELETE CASCADE,
            token_hash TEXT NOT NULL UNIQUE CHECK (length(token_hash) = 64),
            snapshot BLOB NOT NULL CHECK (length(snapshot) BETWEEN 1 AND 8388608),
            created_at REAL NOT NULL,
            expires_at REAL NOT NULL CHECK (expires_at > created_at)
        );
        CREATE INDEX IF NOT EXISTS idx_web_podcast_previews_auth
            ON web_podcast_previews(web_session_id);
        CREATE TABLE IF NOT EXISTS web_podcast_network_limits (
            scope TEXT PRIMARY KEY,
            window_start REAL NOT NULL,
            attempts INTEGER NOT NULL CHECK (attempts BETWEEN 1 AND 30)
        );
        CREATE TRIGGER IF NOT EXISTS web_podcast_preview_revoke
        AFTER UPDATE OF revoked_at ON web_sessions
        WHEN NEW.revoked_at IS NOT NULL
        BEGIN
            DELETE FROM web_podcast_previews WHERE web_session_id = NEW.id;
        END;
        CREATE INDEX IF NOT EXISTS idx_web_podcast_sessions_auth
            ON web_podcast_sessions(web_session_id);
        CREATE INDEX IF NOT EXISTS idx_web_podcast_sessions_activity
            ON web_podcast_sessions(last_activity);
        CREATE TRIGGER IF NOT EXISTS web_podcast_session_delete
        AFTER DELETE ON web_podcast_sessions
        BEGIN
            UPDATE podcast_progress SET session_id = NULL
            WHERE profile_id = OLD.profile_id AND episode_id = OLD.episode_id
                AND session_id = OLD.token;
        END;
        CREATE TRIGGER IF NOT EXISTS web_podcast_session_revoke
        AFTER UPDATE OF revoked_at ON web_sessions
        WHEN NEW.revoked_at IS NOT NULL
        BEGIN
            DELETE FROM web_podcast_sessions WHERE web_session_id = NEW.id;
        END;
        """,
    )


def _column_names(conn: sqlite3.Connection, table_name: str) -> set[str]:
    columns = conn.execute(f"PRAGMA table_info({table_name})").fetchall()
    return {str(column["name"]) for column in columns}


def _validate_approval_status(status: str) -> str:
    return _users.validate_approval_status(status)


def active_for_approval_status(status: str) -> bool:
    """Return whether a user with the approval status may authenticate."""
    return _users.active_for_approval_status(status)


def ensure_user_approval_schema(conn: sqlite3.Connection) -> None:
    """Ensure web users have explicit approval-state metadata."""
    columns = _column_names(conn, "users")

    if "approval_status" not in columns:
        conn.execute(
            "ALTER TABLE users ADD COLUMN approval_status TEXT NOT NULL DEFAULT 'approved'"
        )
        columns.add("approval_status")

    if "signup_note" not in columns:
        conn.execute("ALTER TABLE users ADD COLUMN signup_note TEXT")
        columns.add("signup_note")

    if "reviewed_at" not in columns:
        conn.execute("ALTER TABLE users ADD COLUMN reviewed_at TEXT")
        columns.add("reviewed_at")

    if "reviewed_by_user_id" not in columns:
        conn.execute("ALTER TABLE users ADD COLUMN reviewed_by_user_id INTEGER")
        columns.add("reviewed_by_user_id")

    conn.execute(
        """
        UPDATE users
        SET approval_status = CASE
            WHEN is_active = 1 THEN ?
            ELSE ?
        END
        WHERE approval_status IS NULL OR trim(approval_status) = ''
        """,
        (APPROVAL_APPROVED, APPROVAL_DISABLED),
    )

    conn.execute(
        """
        UPDATE users
        SET is_active = CASE
            WHEN approval_status = ? THEN 1
            ELSE 0
        END
        WHERE approval_status IN (?, ?, ?, ?)
        """,
        (
            APPROVAL_APPROVED,
            APPROVAL_APPROVED,
            APPROVAL_PENDING,
            APPROVAL_REJECTED,
            APPROVAL_DISABLED,
        ),
    )


def normalize_username(username: str) -> str:
    """Normalize a username for storage and lookup."""
    return _users.normalize_username(username)


def user_from_row(row: sqlite3.Row) -> dict[str, Any]:
    """Return a public user dictionary from a SQLite row."""
    return _users.user_from_row(row)


def get_user_by_username(
    conn: sqlite3.Connection,
    username: str,
) -> dict[str, Any] | None:
    """Return a user by username using case-insensitive lookup."""
    return _users.get_user_by_username(conn, username)


def get_or_create_user(
    conn: sqlite3.Connection,
    username: str,
    *,
    display_name: str | None = None,
    password_hash: str | None = None,
    is_admin: bool = False,
    is_active: bool = True,
    approval_status: str | None = None,
    signup_note: str | None = None,
) -> int:
    """Return a user id, creating the user if needed."""
    return _users.get_or_create_user(
        conn,
        username,
        display_name=display_name,
        password_hash=password_hash,
        is_admin=is_admin,
        is_active=is_active,
        approval_status=approval_status,
        signup_note=signup_note,
    )


def ensure_default_user(conn: sqlite3.Connection | None = None) -> int:
    """Return the default web user id, creating it when needed."""
    if conn is None:
        init_db()
        with connect() as managed_conn:
            user_id = ensure_default_user(managed_conn)
            managed_conn.commit()
            return user_id

    user_id = get_or_create_user(
        conn,
        DEFAULT_USER_NAME,
        display_name="Default",
        is_admin=False,
        is_active=True,
    )

    conn.execute(
        """
        UPDATE users
        SET
            is_admin = 0,
            approval_status = ?,
            is_active = 1,
            updated_at = ?
        WHERE username = ?
          AND is_admin != 0
          AND (password_hash IS NULL OR password_hash = '')
        """,
        (APPROVAL_APPROVED, utc_now(), DEFAULT_USER_NAME),
    )

    return user_id


def create_pending_user(
    conn: sqlite3.Connection,
    username: str,
    *,
    password_hash: str,
    display_name: str | None = None,
    signup_note: str | None = None,
) -> int:
    """Create an inactive user pending administrator approval."""
    return _users.create_pending_user(
        conn,
        username,
        password_hash=password_hash,
        display_name=display_name,
        signup_note=signup_note,
    )


def set_user_approval_status(
    conn: sqlite3.Connection,
    user_id: int,
    status: str,
    *,
    reviewed_by_user_id: int | None = None,
) -> None:
    """Update a user's approval status and effective active flag."""
    _users.set_user_approval_status(
        conn,
        user_id,
        status,
        reviewed_by_user_id=reviewed_by_user_id,
    )


def list_users(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """Return all known users."""
    return _users.list_users(conn)


def delete_user(conn: sqlite3.Connection, user_id: int) -> bool:
    """Delete a user and all owned web data."""
    return _users.delete_user(conn, user_id)


def _profile_table_has_user_id(conn: sqlite3.Connection) -> bool:
    columns = conn.execute("PRAGMA table_info(profiles)").fetchall()
    return any(str(column["name"]) == "user_id" for column in columns)


def _ensure_no_duplicate_profile_names_for_user(
    conn: sqlite3.Connection,
    user_id: int,
) -> None:
    duplicates = conn.execute(
        """
        SELECT lower(name) AS normalized_name, COUNT(*) AS count
        FROM profiles
        WHERE user_id = ?
        GROUP BY lower(name)
        HAVING COUNT(*) > 1
        """,
        (user_id,),
    ).fetchall()

    if duplicates:
        duplicate_names = ", ".join(str(row["normalized_name"]) for row in duplicates)
        raise RuntimeError(
            "Cannot create profile ownership index because duplicate profile "
            f"names exist for the same user: {duplicate_names}"
        )


def ensure_profile_user_schema(conn: sqlite3.Connection) -> None:
    """Ensure profiles have user ownership and a per-user name constraint."""
    ensure_user_approval_schema(conn)
    default_user_id = ensure_default_user(conn)

    if not _profile_table_has_user_id(conn):
        conn.commit()
        conn.execute("PRAGMA foreign_keys = OFF")
        try:
            conn.execute(
                """
                CREATE TABLE profiles_new (
                    id INTEGER PRIMARY KEY,
                    user_id INTEGER NOT NULL,
                    name TEXT NOT NULL,
                    display_name TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
                    CHECK (length(trim(name)) > 0)
                )
                """
            )
            conn.execute(
                """
                INSERT INTO profiles_new (
                    id,
                    user_id,
                    name,
                    display_name,
                    created_at,
                    updated_at
                )
                SELECT
                    id,
                    ?,
                    name,
                    display_name,
                    created_at,
                    updated_at
                FROM profiles
                """,
                (default_user_id,),
            )
            conn.execute("DROP TABLE profiles")
            conn.execute("ALTER TABLE profiles_new RENAME TO profiles")
            conn.commit()
        finally:
            conn.execute("PRAGMA foreign_keys = ON")

    _ensure_no_duplicate_profile_names_for_user(conn, default_user_id)

    conn.execute(
        """
        CREATE UNIQUE INDEX IF NOT EXISTS idx_profiles_user_name_nocase
        ON profiles(user_id, lower(name))
        """
    )

    foreign_key_errors = conn.execute("PRAGMA foreign_key_check").fetchall()
    if foreign_key_errors:
        raise RuntimeError("Profile user migration left invalid foreign keys.")


def ensure_default_profile(
    conn: sqlite3.Connection | None = None,
    *,
    user_id: int | None = None,
) -> int:
    """Return the default profile id for a user, creating it when needed."""
    if conn is None:
        init_db()
        with connect() as managed_conn:
            profile_id = ensure_default_profile(managed_conn, user_id=user_id)
            managed_conn.commit()
            return profile_id

    resolved_user_id = user_id if user_id is not None else ensure_default_user(conn)

    row = conn.execute(
        """
        SELECT id FROM profiles
        WHERE user_id = ? AND lower(name) = lower(?)
        """,
        (resolved_user_id, DEFAULT_PROFILE_NAME),
    ).fetchone()

    if row is not None:
        return int(row["id"])

    now = utc_now()
    # The existence check and insertion share one SQLite write statement.
    # Legacy schemas may not yet have the case-insensitive unique index.
    conn.execute(
        """
        INSERT INTO profiles (
            user_id,
            name,
            display_name,
            created_at,
            updated_at
        )
        SELECT ?, ?, ?, ?, ?
        WHERE NOT EXISTS (
            SELECT 1 FROM profiles
            WHERE user_id = ? AND lower(name) = lower(?)
        )
        """,
        (
            resolved_user_id,
            DEFAULT_PROFILE_NAME,
            "Default",
            now,
            now,
            resolved_user_id,
            DEFAULT_PROFILE_NAME,
        ),
    )

    # A concurrent request may have created the profile after our initial read.
    # Resolve the canonical row rather than relying on lastrowid after a no-op.
    row = conn.execute(
        """
        SELECT id FROM profiles
        WHERE user_id = ? AND lower(name) = lower(?)
        """,
        (resolved_user_id, DEFAULT_PROFILE_NAME),
    ).fetchone()
    if row is None:
        raise RuntimeError("Could not create default profile.")

    return int(row["id"])


def get_default_profile_id() -> int:
    """Return the internal default profile id."""
    return ensure_default_profile()


def table_names(conn: sqlite3.Connection) -> set[str]:
    """Return user-defined SQLite table names."""
    rows = conn.execute(
        """
        SELECT name
        FROM sqlite_master
        WHERE type = 'table'
          AND name NOT LIKE 'sqlite_%'
        ORDER BY name
        """
    ).fetchall()
    return {str(row["name"]) for row in rows}


def public_activity_stats(
    conn: sqlite3.Connection,
    *,
    top_limit: int = 3,
) -> dict[str, Any]:
    """Return anonymous global activity stats safe for public display."""
    from fluxtuner.core.public_stats import public_activity_stats as _public_activity_stats

    return _public_activity_stats(conn, top_limit=top_limit)


# Compatibility wrappers for storage helpers that now live in domain modules.
# Keep these thin wrappers while older call sites and tests still import from db.py.


def station_metadata(station: dict[str, Any]) -> str:
    """Serialize a station dict for lossless-ish metadata preservation."""
    return _stations.station_metadata(station)


def upsert_station(conn: sqlite3.Connection, station: dict[str, Any]) -> int:
    """Insert or update a station and return its database id."""
    return _stations.upsert_station(conn, station)


def station_from_row(row: sqlite3.Row) -> dict[str, Any]:
    """Return a FluxTuner station dict from a stations row."""
    return _stations.station_from_row(row)


def get_station_by_key(conn: sqlite3.Connection, key: str) -> dict[str, Any] | None:
    """Load a station by FluxTuner station key."""
    return _stations.get_station_by_key(conn, key)


def normalize_favorite_tags(value: Any) -> list[str]:
    """Return normalized user-defined favorite tags."""
    from fluxtuner.core.favorites import normalize_favorite_tags as _normalize_favorite_tags

    return _normalize_favorite_tags(value)


def favorite_tags_to_json(value: Any) -> str:
    """Serialize favorite tags using the current FluxTuner normalization rules."""
    from fluxtuner.core.favorites import favorite_tags_to_json as _favorite_tags_to_json

    return _favorite_tags_to_json(value)


def favorite_from_row(row: sqlite3.Row) -> dict[str, Any]:
    """Return a favorite station dict from a joined favorite/station row."""
    from fluxtuner.core.favorites import favorite_from_row as _favorite_from_row

    return _favorite_from_row(row)


def list_favorites(
    conn: sqlite3.Connection,
    profile_id: int | None = None,
) -> list[dict[str, Any]]:
    """Return favorites for a profile as FluxTuner station dictionaries."""
    from fluxtuner.core.favorites import list_favorites as _list_favorites

    return _list_favorites(conn, profile_id=profile_id)


def add_favorite_record(
    conn: sqlite3.Connection,
    station: dict[str, Any],
    profile_id: int | None = None,
) -> bool:
    """Add a favorite for a profile.

    Returns False when the station is already a favorite.
    """
    from fluxtuner.core.favorites import add_favorite_record as _add_favorite_record

    return _add_favorite_record(conn, station, profile_id=profile_id)


def remove_favorite_record(
    conn: sqlite3.Connection,
    key: str,
    profile_id: int | None = None,
) -> bool:
    """Remove a favorite by station key or raw URL."""
    from fluxtuner.core.favorites import remove_favorite_record as _remove_favorite_record

    return _remove_favorite_record(conn, key, profile_id=profile_id)


def update_favorite_record(
    conn: sqlite3.Connection,
    key: str,
    *,
    custom_name: Any = ...,
    favorite_tags: Any = ...,
    profile_id: int | None = None,
) -> bool:
    """Update editable favorite metadata for a saved station."""
    from fluxtuner.core.favorites import update_favorite_record as _update_favorite_record

    return _update_favorite_record(
        conn,
        key,
        custom_name=custom_name,
        favorite_tags=favorite_tags,
        profile_id=profile_id,
    )


def replace_favorites(
    conn: sqlite3.Connection,
    favorites: list[dict[str, Any]],
    profile_id: int | None = None,
) -> None:
    """Replace all favorites for a profile with the provided station dictionaries."""
    from fluxtuner.core.favorites import replace_favorites as _replace_favorites

    _replace_favorites(conn, favorites, profile_id=profile_id)


def history_from_row(row: sqlite3.Row) -> dict[str, Any]:
    """Return a history station dict from a joined history/station row."""
    from fluxtuner.core.history import history_from_row as _history_from_row

    return _history_from_row(row)


def list_history(
    conn: sqlite3.Connection,
    *,
    limit: int = 100,
    profile_id: int | None = None,
) -> list[dict[str, Any]]:
    """Return profile history, newest first."""
    from fluxtuner.core.history import list_history as _list_history

    return _list_history(conn, limit=limit, profile_id=profile_id)


def add_history_record(
    conn: sqlite3.Connection,
    station: dict[str, Any],
    *,
    played_at: str | None = None,
    profile_id: int | None = None,
) -> None:
    """Insert or update one history entry for a station."""
    from fluxtuner.core.history import add_history_record as _add_history_record

    _add_history_record(conn, station, played_at=played_at, profile_id=profile_id)


def replace_history(
    conn: sqlite3.Connection,
    history: list[dict[str, Any]],
    *,
    limit: int = 100,
    profile_id: int | None = None,
) -> None:
    """Replace profile history with the provided station dictionaries."""
    from fluxtuner.core.history import replace_history as _replace_history

    _replace_history(conn, history, limit=limit, profile_id=profile_id)


def clear_history_records(
    conn: sqlite3.Connection,
    profile_id: int | None = None,
) -> None:
    """Clear profile history."""
    from fluxtuner.core.history import clear_history_records as _clear_history_records

    _clear_history_records(conn, profile_id=profile_id)


def _clean_playlist_name(name: str) -> str:
    from fluxtuner.core.playlists import _clean_playlist_name as _clean_playlist_name_impl

    return _clean_playlist_name_impl(name)


def _playlist_id(
    conn: sqlite3.Connection,
    name: str,
    profile_id: int,
) -> int | None:
    from fluxtuner.core.playlists import _playlist_id as _playlist_id_impl

    return _playlist_id_impl(conn, name, profile_id)


def _playlist_station_keys(
    conn: sqlite3.Connection,
    playlist_id: int,
) -> list[str]:
    from fluxtuner.core.playlists import (
        _playlist_station_keys as _playlist_station_keys_impl,
    )

    return _playlist_station_keys_impl(conn, playlist_id)


def list_playlists(
    conn: sqlite3.Connection,
    profile_id: int | None = None,
) -> list[dict[str, Any]]:
    """Return playlists using the public FluxTuner station_keys shape."""
    from fluxtuner.core.playlists import list_playlists as _list_playlists

    return _list_playlists(conn, profile_id=profile_id)


def get_playlist_record(
    conn: sqlite3.Connection,
    name: str,
    profile_id: int | None = None,
) -> dict[str, Any] | None:
    """Return one playlist using the public FluxTuner station_keys shape."""
    from fluxtuner.core.playlists import get_playlist_record as _get_playlist_record

    return _get_playlist_record(conn, name, profile_id=profile_id)


def create_playlist_record(
    conn: sqlite3.Connection,
    name: str,
    profile_id: int | None = None,
) -> bool:
    """Create a playlist, returning False if it already exists."""
    from fluxtuner.core.playlists import create_playlist_record as _create_playlist_record

    return _create_playlist_record(conn, name, profile_id=profile_id)


def delete_playlist_record(
    conn: sqlite3.Connection,
    name: str,
    profile_id: int | None = None,
) -> bool:
    """Delete a playlist by name."""
    from fluxtuner.core.playlists import delete_playlist_record as _delete_playlist_record

    return _delete_playlist_record(conn, name, profile_id=profile_id)


def add_station_to_playlist_record(
    conn: sqlite3.Connection,
    name: str,
    station: dict[str, Any],
    profile_id: int | None = None,
) -> bool:
    """Add a station key to a playlist, creating the playlist if needed."""
    from fluxtuner.core.playlists import (
        add_station_to_playlist_record as _add_station_to_playlist_record,
    )

    return _add_station_to_playlist_record(
        conn,
        name,
        station,
        profile_id=profile_id,
    )


def remove_station_from_playlist_record(
    conn: sqlite3.Connection,
    name: str,
    station: dict[str, Any],
    profile_id: int | None = None,
) -> bool:
    """Remove a station key from a playlist."""
    from fluxtuner.core.playlists import (
        remove_station_from_playlist_record as _remove_station_from_playlist_record,
    )

    return _remove_station_from_playlist_record(
        conn,
        name,
        station,
        profile_id=profile_id,
    )


def replace_playlists(
    conn: sqlite3.Connection,
    playlists: list[dict[str, Any]],
    profile_id: int | None = None,
) -> None:
    """Replace all playlists for a profile using the public station_keys shape."""
    from fluxtuner.core.playlists import replace_playlists as _replace_playlists

    _replace_playlists(conn, playlists, profile_id=profile_id)


# Profile storage helpers remain delegated here for compatibility.
# Default-profile bootstrap and schema migration logic intentionally stay above.


def normalize_profile_name(name: str) -> str:
    """Normalize a profile name for storage and lookup."""
    from fluxtuner.core import profiles as _profiles

    return _profiles.normalize_profile_name(name)


def get_profile_by_name(
    conn: sqlite3.Connection,
    name: str,
    *,
    user_id: int | None = None,
) -> dict[str, Any] | None:
    """Return a profile by name for a user."""
    from fluxtuner.core import profiles as _profiles

    return _profiles.get_profile_by_name(conn, name, user_id=user_id)


def get_or_create_profile(
    conn: sqlite3.Connection,
    name: str,
    *,
    display_name: str | None = None,
    user_id: int | None = None,
) -> int:
    """Return a profile id for a user, creating the profile if needed."""
    from fluxtuner.core import profiles as _profiles

    return _profiles.get_or_create_profile(
        conn,
        name,
        display_name=display_name,
        user_id=user_id,
    )


def list_profiles(
    conn: sqlite3.Connection,
    *,
    user_id: int | None = None,
) -> list[dict[str, Any]]:
    """Return known profiles, optionally scoped to a user."""
    from fluxtuner.core import profiles as _profiles

    return _profiles.list_profiles(conn, user_id=user_id)


def _create_daily_play_counts_schema(conn: sqlite3.Connection) -> None:
    """Create anonymous per-station UTC-day counters without user identifiers."""
    _execute_schema_script(
        conn,
        """
        CREATE TABLE IF NOT EXISTS station_daily_plays (
            station_id INTEGER NOT NULL,
            day_utc TEXT NOT NULL,
            play_count INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (station_id, day_utc),
            FOREIGN KEY (station_id) REFERENCES stations(id) ON DELETE CASCADE,
            CHECK (length(day_utc) = 10),
            CHECK (play_count >= 0)
        );

        CREATE INDEX IF NOT EXISTS idx_station_daily_plays_day
        ON station_daily_plays(day_utc);
        """,
    )


def _create_public_station_opt_ins_schema(conn: sqlite3.Connection) -> None:
    """Store opt-ins on owned favorites, never on globally shared stations."""
    _execute_schema_script(
        conn,
        """
        CREATE TABLE IF NOT EXISTS public_station_opt_ins (
            favorite_id INTEGER PRIMARY KEY,
            published_at TEXT NOT NULL,
            FOREIGN KEY (favorite_id) REFERENCES favorites(id) ON DELETE CASCADE,
            CHECK (length(trim(published_at)) > 0)
        );
        """,
    )


def _create_playlist_share_schema(conn: sqlite3.Connection) -> None:
    """Create the user-to-user recommendation schema without committing."""
    _execute_schema_script(
        conn,
        """
        CREATE TABLE IF NOT EXISTS playlist_shares (
            id INTEGER PRIMARY KEY,
            sender_user_id INTEGER NOT NULL,
            recipient_user_id INTEGER NOT NULL,
            source_profile_id INTEGER,
            kind TEXT NOT NULL,
            title TEXT NOT NULL,
            snapshot_json TEXT,
            status TEXT NOT NULL DEFAULT 'pending',
            created_at TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            resolved_at TEXT,

            FOREIGN KEY (sender_user_id)
                REFERENCES users(id) ON DELETE CASCADE,
            FOREIGN KEY (recipient_user_id)
                REFERENCES users(id) ON DELETE CASCADE,
            FOREIGN KEY (source_profile_id)
                REFERENCES profiles(id) ON DELETE SET NULL,

            CHECK (sender_user_id != recipient_user_id),
            CHECK (kind IN ('station', 'playlist')),
            CHECK (length(trim(title)) BETWEEN 1 AND 120),
            CHECK (
                snapshot_json IS NULL OR (
                    json_valid(snapshot_json) = 1
                    AND CASE
                        WHEN json_valid(snapshot_json) = 1
                        THEN json_type(snapshot_json) = 'object'
                        ELSE 0
                    END
                    AND length(CAST(snapshot_json AS BLOB))
                        BETWEEN 1 AND 1048576
                )
            ),
            CHECK (
                (
                    status = 'pending'
                    AND snapshot_json IS NOT NULL
                    AND resolved_at IS NULL
                )
                OR
                (
                    status IN ('accepted', 'rejected', 'expired')
                    AND snapshot_json IS NULL
                    AND resolved_at IS NOT NULL
                )
            )
        );

        CREATE INDEX IF NOT EXISTS idx_playlist_shares_inbox
        ON playlist_shares(recipient_user_id, status, created_at DESC);

        CREATE INDEX IF NOT EXISTS idx_playlist_shares_sent
        ON playlist_shares(sender_user_id, created_at DESC);

        CREATE INDEX IF NOT EXISTS idx_playlist_shares_expiry
        ON playlist_shares(status, expires_at);
        """,
    )


def _create_playlist_share_triggers(conn: sqlite3.Connection) -> None:
    """Install ownership triggers after legacy profile normalization."""
    conn.execute(
        """
        CREATE TRIGGER IF NOT EXISTS trg_playlist_shares_profile_insert
        BEFORE INSERT ON playlist_shares
        WHEN NEW.source_profile_id IS NOT NULL
         AND NOT EXISTS (
            SELECT 1 FROM profiles
            WHERE id = NEW.source_profile_id
              AND user_id = NEW.sender_user_id
         )
        BEGIN
            SELECT RAISE(ABORT, 'Source profile must belong to sender');
        END
        """
    )
    conn.execute(
        """
        CREATE TRIGGER IF NOT EXISTS trg_playlist_shares_profile_update
        BEFORE UPDATE OF source_profile_id, sender_user_id
        ON playlist_shares
        WHEN NEW.source_profile_id IS NOT NULL
         AND NOT EXISTS (
            SELECT 1 FROM profiles
            WHERE id = NEW.source_profile_id
              AND user_id = NEW.sender_user_id
         )
        BEGIN
            SELECT RAISE(ABORT, 'Source profile must belong to sender');
        END
        """
    )
