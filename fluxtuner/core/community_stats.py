# SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC
"""Account-wide opt-out from bounded public listening contributions."""

from __future__ import annotations

import sqlite3


def community_stats_enabled(conn: sqlite3.Connection, user_id: int) -> bool:
    return (
        conn.execute(
            "SELECT 1 FROM web_community_stats_opt_outs WHERE user_id = ?", (user_id,)
        ).fetchone()
        is None
    )


def set_community_stats_enabled(conn: sqlite3.Connection, user_id: int, enabled: bool) -> None:
    """Caller holds a writer reservation and owns the transaction."""
    if not conn.in_transaction or type(enabled) is not bool:
        raise ValueError("Invalid community statistics transaction.")
    if enabled:
        conn.execute("DELETE FROM web_community_stats_opt_outs WHERE user_id = ?", (user_id,))
    else:
        conn.execute(
            "INSERT OR IGNORE INTO web_community_stats_opt_outs(user_id) VALUES (?)", (user_id,)
        )
        # Do not recreate these rows from personal history upon re-enabling.
        conn.execute("DELETE FROM web_public_play_contributions WHERE user_id = ?", (user_id,))
