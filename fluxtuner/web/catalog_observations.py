# SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC
"""Observe fresh Radio Browser results before local/remote search merging."""

from __future__ import annotations

import logging
import sqlite3
from contextlib import closing
from typing import Any

from fluxtuner.core import db
from fluxtuner.core.public_catalog_stats import observe_radio_browser

_LOG = logging.getLogger(__name__)


def persist_fresh_results(records: list[dict[str, Any]], diagnostics: dict[str, object]) -> None:
    sources = diagnostics.get("sources")
    if diagnostics.get("cache_hit") or not isinstance(sources, dict) or not sources:
        return
    if not all(isinstance(item, dict) and item.get("status") == "ok" for item in sources.values()):
        return
    if not records:
        return
    try:
        with closing(db.connect()) as conn, conn:
            conn.execute("PRAGMA busy_timeout=100")
            conn.execute("BEGIN IMMEDIATE")
            observe_radio_browser(conn, records)
    except (sqlite3.Error, ValueError, RuntimeError):
        # Search is still useful if the optional provenance store is unavailable.
        _LOG.debug("Public catalog observation unavailable")
