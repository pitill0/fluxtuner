# SPDX-License-Identifier: MIT
"""Current verified catalog metadata, independent of stored observations."""

from __future__ import annotations

import logging
from threading import Lock
from time import monotonic
from typing import Any

from fluxtuner.core.discovery_identity import matching_url
from fluxtuner.core.discovery_registry import discovery_sources
from fluxtuner.core.independent_catalog import BUNDLED_CATALOG
from fluxtuner.core.search_service import ProviderResult, validate_external_result
from fluxtuner.core.stations import station_key

_LOG = logging.getLogger(__name__)
_SLOW_LOCK = Lock()
_SLOW_REPORTED: set[str] = set()
_FAILURE_REPORTED: set[tuple[str, str]] = set()


def warn_catalog_failure(source_id: str, exc: Exception, *, bundled: bool) -> None:
    """Report a catalog failure once per process without exposing exception details."""
    # The immutable bundled catalog cannot recover within this process.
    kind = "bundled" if bundled else type(exc).__name__
    with _SLOW_LOCK:
        key = (source_id, kind)
        if key in _FAILURE_REPORTED:
            return
        _FAILURE_REPORTED.add(key)
    if bundled:
        _LOG.warning(
            "Bundled catalog unavailable (integrity or loading failure); repair or reinstall FluxTuner"
        )
    else:
        _LOG.warning("Catalog lookup %s unavailable: %s", source_id, kind)


def _warn_slow(source_id: str, elapsed: float) -> None:
    with _SLOW_LOCK:
        if source_id in _SLOW_REPORTED:
            return
        _SLOW_REPORTED.add(source_id)
    _LOG.warning("Catalog lookup %s exceeded 20 ms budget (%.1f ms)", source_id, elapsed * 1000)


def verified_catalog_station(key: str) -> dict[str, Any] | None:
    """Use only catalog-owned fields for a verified playable identity."""
    sources: list[str] = []
    canonical: dict[str, object] | None = None
    for source in discovery_sources():
        if source.lookup is None:
            continue
        try:
            if source.lookup == BUNDLED_CATALOG.lookup:
                BUNDLED_CATALOG.prepare_lookup()
            started = monotonic()
            record = source.lookup(key)
            elapsed = monotonic() - started
            if elapsed > 0.02:
                _warn_slow(source.id, elapsed)
            if record is None:
                continue
            checked = validate_external_result(ProviderResult([record]), 1)
            if not checked.stations:
                continue
            record = checked.stations[0]
            record_key = station_key(record)
            if record_key is None or matching_url(record_key) != matching_url(key):
                continue
        except Exception as exc:
            warn_catalog_failure(source.id, exc, bundled=source.lookup == BUNDLED_CATALOG.lookup)
            continue
        sources.append(source.id)
        if canonical is None:
            canonical = record
    if canonical is None:
        return None
    # Never carry arbitrary shared metadata into a verified presentation.
    result: dict[str, Any] = {
        field: canonical.get(field, "")
        for field in (
            "stationuuid",
            "name",
            "homepage",
            "favicon",
            "country",
            "countrycode",
            "language",
            "tags",
            "codec",
            "content_type",
            "content-type",
            "mime_type",
            "mimetype",
        )
    }
    result["bitrate"] = canonical.get("bitrate", 0)
    result["url"] = key
    result["url_resolved"] = key
    result["catalog_memberships"] = sources
    return result
