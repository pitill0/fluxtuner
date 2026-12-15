# SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC

"""Minimal, local Web activity; independent of session renewal timestamps."""

from __future__ import annotations

import logging
import math
import os
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta
from typing import Any

from fluxtuner.core import db
from fluxtuner.web import auth
from fluxtuner.web.security import session_absolute_max_age

logger = logging.getLogger(__name__)
INTERVAL_SECONDS = 600
RECENT_SECONDS = 900
HEARTBEAT_PATH = "/api/auth/heartbeat"
AGE_HEADER = "X-FluxTuner-Activity-Age"


def enabled() -> bool:
    return os.getenv("FLUXTUNER_WEB_ACTIVITY_ENABLED", "true").strip().lower() not in {
        "0",
        "false",
        "no",
        "off",
    }


def client_interval() -> int:
    return INTERVAL_SECONDS if enabled() else 0


def is_activity_path(path: str) -> bool:
    if path == HEARTBEAT_PATH or path == "/api/auth/me":
        return True
    return path.startswith("/api/") and not (
        path.startswith(("/api/public/", "/api/auth/", "/api/setup/"))
        or path in {"/api/health", "/api/admin/activity"}
    )


def _parse_timestamp(value: str | None) -> datetime | None:
    try:
        return auth.parse_datetime(value) if value else None
    except (TypeError, ValueError, OverflowError):
        return None


def is_due(last_seen: str | None, *, now: datetime | None = None) -> bool:
    seen = _parse_timestamp(last_seen)
    current = now or auth.utc_now()
    return seen is None or seen > current or seen <= current - timedelta(seconds=INTERVAL_SECONDS)


def age_seconds(last_seen: str | None, *, now: datetime | None = None) -> int | None:
    seen = _parse_timestamp(last_seen)
    current = now or auth.utc_now()
    if seen is None or seen > current:
        return None
    return math.ceil((current - seen).total_seconds())


def record(token: str, user_id: int, *, login: bool = False) -> str | None:
    """Return the persisted timestamp, or None when recording cannot be confirmed."""
    if not enabled():
        return None
    try:
        with closing(db.connect()) as conn:
            conn.execute("PRAGMA busy_timeout = 100")
            with conn:
                conn.execute("BEGIN IMMEDIATE")
                now = auth.utc_now()
                user = auth.get_session_user(
                    conn,
                    token,
                    now=now,
                    absolute_max_age_seconds=session_absolute_max_age(),
                )
                if user is None or int(user["id"]) != user_id:
                    return None
                timestamp = auth.encode_datetime(now)
                if login:
                    conn.execute(
                        """UPDATE users SET last_login_at = ?, last_seen_at = ? WHERE id = ?""",
                        (timestamp, timestamp, user_id),
                    )
                elif is_due(user.get("last_seen_at"), now=now):
                    conn.execute(
                        "UPDATE users SET last_seen_at = ? WHERE id = ?", (timestamp, user_id)
                    )
                else:
                    seen = user.get("last_seen_at")
                    return seen if isinstance(seen, str) else None
                return timestamp
    except (sqlite3.Error, OSError, ValueError):
        # Never turn a successful login or library request into an activity failure.
        logger.warning("Web activity recording failed", exc_info=True)
        return None


def snapshot(conn: sqlite3.Connection, *, now: datetime | None = None) -> dict[str, Any]:
    current = now or auth.utc_now()
    tracking = enabled()
    rows = conn.execute(
        """SELECT id, created_at, is_active, approval_status, last_login_at, last_seen_at
        FROM users WHERE password_hash IS NOT NULL AND length(trim(password_hash)) > 0"""
    ).fetchall()
    result: dict[str, Any] = {
        "enabled": tracking,
        "as_of": auth.encode_datetime(current),
        "recent_seconds": RECENT_SECONDS,
        "registered": len(rows),
        "interval_seconds": client_interval(),
        "new_24h": 0,
        "new_7d": 0,
        "new_30d": 0,
        "active_15m": 0 if tracking else None,
        "active_24h": 0 if tracking else None,
        "active_7d": 0 if tracking else None,
        "active_30d": 0 if tracking else None,
        "users": [],
    }
    for row in rows:
        created = _parse_timestamp(row["created_at"])
        if created is not None:
            for key, days in (("24h", 1), ("7d", 7), ("30d", 30)):
                if current - timedelta(days=days) <= created <= current:
                    result[f"new_{key}"] += 1
        if not tracking:
            continue
        last_seen = row["last_seen_at"]
        active = bool(row["is_active"]) and row["approval_status"] == db.APPROVAL_APPROVED
        seen = _parse_timestamp(last_seen)
        recent = bool(
            active and seen and current - timedelta(seconds=RECENT_SECONDS) <= seen <= current
        )
        result["users"].append(
            {
                "user_id": row["id"],
                "last_login_at": row["last_login_at"],
                "last_seen_at": last_seen,
                "recent": recent,
            }
        )
        # Longer windows describe registered users observed in those periods,
        # including accounts subsequently disabled; recent requires active status.
        if recent:
            result["active_15m"] += 1
        if seen is not None:
            for key, period in (("24h", 86400), ("7d", 604800), ("30d", 2592000)):
                if current - timedelta(seconds=period) <= seen <= current:
                    result[f"active_{key}"] += 1
    return result
