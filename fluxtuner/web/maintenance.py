# SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC

from __future__ import annotations

import logging
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from threading import Lock
from time import monotonic

from fluxtuner.core import db, history, recovery_codes, share_lifecycle
from fluxtuner.web import (
    auth,
    discovery_rate_limits,
    podcast_admission,
    podcast_playback,
    reauth_attempts,
)

logger = logging.getLogger(__name__)

AUTH_ATTEMPT_RETENTION_SECONDS = 24 * 60 * 60
AUTH_MAINTENANCE_INTERVAL_SECONDS = 60 * 60

_auth_maintenance_lock = Lock()
_last_auth_maintenance_monotonic: float | None = None


@dataclass(frozen=True)
class AuthMaintenanceResult:
    expired_sessions: int
    old_login_attempts: int
    old_recovery_attempts: int
    old_reauth_attempts: int = 0
    expired_refresh_receipts: int = 0
    expired_recommendations: int = 0
    purged_recommendations: int = 0
    stale_discovery_limits: int = 0
    purged_public_play_contributions: int = 0


def run_auth_maintenance(
    *,
    now: datetime | None = None,
) -> AuthMaintenanceResult:
    with db.connect() as conn:
        expired_sessions = auth.purge_expired_sessions(
            conn,
            now=now,
        )
        old_login_attempts = auth.purge_old_login_attempts(
            conn,
            now=now,
            window_seconds=AUTH_ATTEMPT_RETENTION_SECONDS,
        )
        old_recovery_attempts = recovery_codes.purge_old_recovery_attempts(
            conn,
            now=now,
            window_seconds=AUTH_ATTEMPT_RETENTION_SECONDS,
        )
        old_reauth_attempts = reauth_attempts.purge_old_reauth_attempts(
            conn,
            now=now,
            window_seconds=AUTH_ATTEMPT_RETENTION_SECONDS,
        )
        stale_discovery_limits = discovery_rate_limits.purge_stale_limits(conn, now=now)
        purged_public_play_contributions = history.purge_old_public_play_contributions(
            conn,
            now=now,
        )
        expired_refresh_receipts = conn.execute(
            "DELETE FROM remote_catalog_refresh_receipts WHERE expires_at < ?",
            ((now or datetime.now(UTC)).isoformat(),),
        ).rowcount
        podcast_playback.purge_stale(conn, now=now)
        stamp = (now or datetime.now(UTC)).timestamp()
        conn.execute(
            "DELETE FROM web_podcast_previews WHERE expires_at<=? OR created_at>?", (stamp, stamp)
        )
        conn.execute(
            "DELETE FROM web_podcast_network_limits WHERE window_start<=?",
            (stamp - podcast_admission.WINDOW_SECONDS,),
        )
        conn.commit()

    # The recommendation lifecycle owns its transaction. Run it after
    # authentication maintenance commits, using an independent connection.
    try:
        with closing(db.connect()) as share_conn:
            expired_recommendations = share_lifecycle.expire_shares(
                share_conn,
                now=now,
                batch_size=share_lifecycle.MAX_EXPIRY_BATCH,
            )
    except Exception:
        # Recommendation cleanup is optional maintenance. Never make
        # startup or authentication depend on its availability.
        # Preserve the traceback for operational diagnosis.
        logger.exception("Recommendation expiry maintenance failed")
        expired_recommendations = 0

    try:
        with closing(db.connect()) as share_conn:
            purged_recommendations = share_lifecycle.purge_old_shares(
                share_conn,
                now=now,
                batch_size=share_lifecycle.MAX_EXPIRY_BATCH,
            )
    except Exception:
        logger.exception("Recommendation history purge failed")
        purged_recommendations = 0

    return AuthMaintenanceResult(
        expired_sessions=expired_sessions,
        old_login_attempts=old_login_attempts,
        old_recovery_attempts=old_recovery_attempts,
        old_reauth_attempts=old_reauth_attempts,
        expired_refresh_receipts=expired_refresh_receipts,
        expired_recommendations=expired_recommendations,
        purged_recommendations=purged_recommendations,
        stale_discovery_limits=stale_discovery_limits,
        purged_public_play_contributions=purged_public_play_contributions,
    )


def run_auth_maintenance_if_due(
    *,
    now: datetime | None = None,
    monotonic_now: float | None = None,
) -> bool:
    global _last_auth_maintenance_monotonic

    current_monotonic = monotonic() if monotonic_now is None else monotonic_now

    with _auth_maintenance_lock:
        last_run = _last_auth_maintenance_monotonic
        if (
            last_run is not None
            and current_monotonic - last_run < AUTH_MAINTENANCE_INTERVAL_SECONDS
        ):
            return False

        run_auth_maintenance(now=now)
        _last_auth_maintenance_monotonic = current_monotonic
        return True
