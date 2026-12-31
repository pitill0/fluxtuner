# SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC
"""Bounded podcast network admission; never release a permit on await cancellation."""

from __future__ import annotations

import math
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from threading import BoundedSemaphore

from fluxtuner.web import auth

WINDOW_SECONDS = 60
USER_LIMIT = 6
INSTANCE_LIMIT = 30
PHYSICAL_LIMIT = 2
CATALOG_SPACING_SECONDS = 6
_slots = BoundedSemaphore(PHYSICAL_LIMIT)


class AdmissionDenied(ValueError):
    """The request may be retried later, not queued by this service."""


@contextmanager
def physical_slot() -> Iterator[None]:
    """Called in the synchronous worker, held until physical I/O returns."""
    if not _slots.acquire(blocking=False):
        raise AdmissionDenied("Podcast network service is busy.")
    try:
        yield
    finally:
        _slots.release()


def admit(conn: sqlite3.Connection, user_id: int, *, now: float | None = None) -> None:
    """Caller holds a short writer transaction; both counters commit together."""
    if not conn.in_transaction:
        raise RuntimeError("Podcast admission requires a transaction.")
    stamp = auth.utc_now().timestamp() if now is None else now
    counters = []
    for scope, limit in (("instance", INSTANCE_LIMIT), (f"user:{user_id}", USER_LIMIT)):
        row = conn.execute(
            "SELECT window_start, attempts FROM web_podcast_network_limits WHERE scope=?", (scope,)
        ).fetchone()
        if row is not None and stamp - row["window_start"] < WINDOW_SECONDS:
            start, attempts = row["window_start"], row["attempts"]
        else:
            start, attempts = stamp, 0
        if attempts >= limit:
            raise AdmissionDenied("Podcast network request limit reached.")
        counters.append((scope, start, attempts + 1))
    conn.executemany(
        """INSERT INTO web_podcast_network_limits(scope, window_start, attempts) VALUES (?, ?, ?)
        ON CONFLICT(scope) DO UPDATE SET window_start=excluded.window_start, attempts=excluded.attempts""",
        counters,
    )


def admit_catalog(
    conn: sqlite3.Connection, user_id: int, provider_id: str, *, now: float | None = None
) -> None:
    """Reserve shared quota and catalog spacing in the same writer transaction."""
    if not conn.in_transaction:
        raise RuntimeError("Podcast admission requires a transaction.")
    if provider_id != "apple":
        raise ValueError("Unknown podcast catalog.")
    stamp = auth.utc_now().timestamp() if now is None else now
    if not math.isfinite(stamp):
        raise AdmissionDenied("Podcast network service is busy.")
    scope = "catalog:apple"
    row = conn.execute(
        "SELECT window_start FROM web_podcast_network_limits WHERE scope=?", (scope,)
    ).fetchone()
    # Do not replenish on wall-clock reversal.
    if row is not None and stamp - row["window_start"] < CATALOG_SPACING_SECONDS:
        raise AdmissionDenied("Podcast network request limit reached.")
    admit(conn, user_id, now=stamp)
    conn.execute(
        """INSERT INTO web_podcast_network_limits(scope, window_start, attempts) VALUES (?, ?, 1)
        ON CONFLICT(scope) DO UPDATE SET window_start=excluded.window_start, attempts=1""",
        (scope, stamp),
    )
