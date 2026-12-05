# SPDX-License-Identifier: MIT
"""Shared, ordered discovery definitions for the desktop and Web applications."""

from __future__ import annotations

import logging
import os
from collections.abc import Callable
from dataclasses import dataclass
from threading import Lock
from typing import Any

from fluxtuner.core.discovery_identity import BUILTIN_DISCOVERY_IDS
from fluxtuner.core.independent_catalog import BUNDLED_CATALOG
from fluxtuner.core.search_service import (
    DiscoveryProvider,
    ProviderResult,
    SearchRequest,
    SearchResult,
    effective_provider_status,
)
from fluxtuner.core.stations import station_key


@dataclass(frozen=True, kw_only=True)
class DiscoverySource:
    id: str
    label: str
    label_key: str
    running_key: str
    factory: Callable[[], DiscoveryProvider] | None = None
    # Membership callbacks must use a bounded, local in-memory index; no I/O.
    lookup: Callable[[str], dict[str, object] | None] | None = None


class BundledProvider:
    def search(self, request: SearchRequest) -> ProviderResult:
        return ProviderResult(
            BUNDLED_CATALOG.search(
                request.query,
                request.country,
                request.min_bitrate,
                request.limit,
                request.use_cache,
            )
        )


@dataclass(frozen=True)
class _LazyProvider:
    factory: Callable[[], DiscoveryProvider]

    def search(self, request: SearchRequest) -> ProviderResult:
        # Construction belongs inside the service's fault-isolation boundary.
        return self.factory().search(request)


DISCOVERY_SOURCES = (
    DiscoverySource(
        id=BUILTIN_DISCOVERY_IDS[0],
        label="Radio Browser",
        label_key="shell.radio",
        running_key="search.running_radio",
    ),
    DiscoverySource(
        id=BUILTIN_DISCOVERY_IDS[1],
        label="Local library",
        label_key="search.local",
        running_key="search.running_local",
    ),
    DiscoverySource(
        id=BUILTIN_DISCOVERY_IDS[2],
        label="All sources",
        label_key="search.all",
        running_key="search.running_all",
    ),
    DiscoverySource(
        id="independent",
        label="Independent radio",
        label_key="search.independent",
        running_key="search.running_independent",
        factory=BundledProvider,
        lookup=BUNDLED_CATALOG.lookup,
    ),
)


def _registration_error(source: DiscoverySource, seen: set[str]) -> str | None:
    if not isinstance(source.id, str) or not source.id.strip():
        return "empty or invalid id"
    if source.id in BUILTIN_DISCOVERY_IDS and source.factory is not None:
        return "reserved id with factory"
    if source.id in seen:
        return "duplicate id"
    if source.factory is not None and not callable(source.factory):
        return "factory is not callable"
    if source.lookup is not None and not callable(source.lookup):
        return "lookup is not callable"
    return None


_REGISTRATION_WARNING_LOCK = Lock()
_REGISTRATION_WARNINGS: set[tuple[int, str, str]] = set()
_UNKNOWN_DISABLED_REPORTED = False


def _warn_registration(index: int, source_id: str, reason: str) -> None:
    key = (index, source_id, reason)
    with _REGISTRATION_WARNING_LOCK:
        if key in _REGISTRATION_WARNINGS:
            return
        _REGISTRATION_WARNINGS.add(key)
    logging.getLogger(__name__).warning(
        "Invalid discovery registration %d (id=%r) ignored: %s", index, source_id, reason
    )


def _warn_unknown_disabled() -> None:
    global _UNKNOWN_DISABLED_REPORTED
    with _REGISTRATION_WARNING_LOCK:
        if _UNKNOWN_DISABLED_REPORTED:
            return
        _UNKNOWN_DISABLED_REPORTED = True
    logging.getLogger(__name__).warning(
        "Unknown discovery source identifiers in FLUXTUNER_DISCOVERY_DISABLED ignored"
    )


def discovery_sources() -> tuple[DiscoverySource, ...]:
    """Single source of truth for selector ordering and catalog availability."""
    disabled = {
        item.strip()
        for item in os.environ.get("FLUXTUNER_DISCOVERY_DISABLED", "").split(",")
        if item.strip()
    }
    sources = []
    seen: set[str] = set()
    for index, source in enumerate(DISCOVERY_SOURCES):
        if not isinstance(source, DiscoverySource):
            _warn_registration(index, "<invalid>", "not a DiscoverySource")
            continue
        reason = _registration_error(source, seen)
        if reason is not None:
            _warn_registration(index, str(source.id), reason)
            continue
        seen.add(source.id)
        if source.factory is None or source.id not in disabled:
            sources.append(source)
    if disabled - seen:
        _warn_unknown_disabled()
    return tuple(sources)


def source_ids() -> tuple[str, ...]:
    return tuple(source.id for source in discovery_sources())


def catalog_providers() -> dict[str, DiscoveryProvider]:
    return {
        source.id: _LazyProvider(source.factory)
        for source in discovery_sources()
        if source.factory is not None
    }


def provider_warnings(result: SearchResult) -> str:
    labels = {source.id: source.label for source in discovery_sources()}
    messages = {
        "stale": "cached catalog (update failed or pending)",
        "error": "unavailable",
        "partial_error": "partially unavailable",
    }
    warnings = [
        f"{labels.get(source, source)}: {messages[status]}"
        for source, status in effective_provider_status(result).items()
        if status in messages
    ]
    legacy_count = getattr(result, "filtered_count", 0)
    filtered = getattr(result, "filtered_by_provider", None) or (
        {"radio-browser": legacy_count} if legacy_count else {}
    )
    warnings.extend(
        f"{labels[source]}: unsupported or invalid results filtered"
        for source, count in filtered.items()
        if source in labels and count > 0
    )
    return " · ".join(warnings)


def discovery_result_stations(result: SearchResult) -> list[dict[str, Any]]:
    """Project search observations onto copies, never mutate provider records."""
    observations = getattr(result, "source_observations", None) or {}
    stations = []
    for station in result.stations:
        item = dict(station)
        item.pop("discovery_sources", None)
        item.pop("catalog_memberships", None)
        key = station_key(station)
        if key is not None and key in observations:
            item["discovery_sources"] = list(observations[key])
        stations.append(item)
    return stations


def discovery_labels(station: dict[str, Any], field: str) -> str:
    """Display registered labels only; never render arbitrary source IDs."""
    values = station.get(field)
    if not isinstance(values, (list, tuple)):
        return ""
    return ", ".join(source.label for source in discovery_sources() if source.id in values)


def discovery_details(station: dict[str, Any]) -> str:
    found = discovery_labels(station, "discovery_sources")
    membership = discovery_labels(station, "catalog_memberships")
    return "\n".join(
        text
        for text in (
            f"Found in: {found}" if found else "",
            f"Catalog membership: {membership}" if membership else "",
        )
        if text
    )
