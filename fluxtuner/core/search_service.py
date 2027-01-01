from __future__ import annotations

import logging
import sqlite3
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from typing import Literal, Protocol, cast

from fluxtuner.core.api import (
    search_stations_filtered,
    search_stations_filtered_debug,
)
from fluxtuner.core.catalog_index import validate_catalog_url
from fluxtuner.core.compatibility import filter_supported_stations
from fluxtuner.core.custom_stations import (
    MAX_NAME_LENGTH,
    _has_controls,
    _has_unsafe_bidi_controls,
    _validate_name,
)
from fluxtuner.core.discovery_identity import BUILTIN_DISCOVERY_IDS, merge_discovery_batches
from fluxtuner.core.favorites import favorite_display_name
from fluxtuner.core.local_station_search import search_local_stations
from fluxtuner.core.stations import station_key, station_tags
from fluxtuner.players.capabilities import PlayerCapabilities

Station = dict[str, object]
_LOG = logging.getLogger(__name__)


class StationSearchBackend(Protocol):
    def __call__(
        self,
        query: str,
        country: str | None = None,
        min_bitrate: int | None = None,
        limit: int = 50,
        use_cache: bool = True,
    ) -> list[dict[str, object]]: ...


@dataclass(frozen=True)
class SearchRequest:
    query: str = ""
    country: str | None = None
    min_bitrate: int | None = None
    limit: int = 50
    use_cache: bool = True
    source: str = "radio-browser"


ProviderStatus = Literal["ok", "stale", "partial_error", "error", "unknown", "not_queried"]
RemoteStatus = Literal["ok", "partial_error", "error", "unknown", "not_queried"]


@dataclass(frozen=True)
class ProviderResult:
    stations: list[Station]
    status: ProviderStatus = "ok"
    filtered_count: int = 0


class DiscoveryProvider(Protocol):
    def search(self, request: SearchRequest) -> ProviderResult: ...


@dataclass(frozen=True)
class _CallableProvider:
    handler: Callable[[SearchRequest], ProviderResult]

    def search(self, request: SearchRequest) -> ProviderResult:
        return self.handler(request)


@dataclass(frozen=True)
class SearchResult:
    stations: list[dict[str, object]]
    total_found: int = 0
    unsupported_count: int = 0
    source_observations: dict[str, tuple[str, ...]] | None = None
    remote_status: RemoteStatus = "unknown"
    provider_status: Mapping[str, ProviderStatus] = field(default_factory=dict)
    filtered_count: int = 0
    filtered_by_provider: Mapping[str, int] = field(default_factory=dict)


def effective_provider_status(result: SearchResult) -> Mapping[str, ProviderStatus]:
    """Support older SearchResult producers while consumers migrate to the map."""
    statuses = getattr(result, "provider_status", None)
    if statuses:
        return statuses
    return {
        "radio-browser": getattr(result, "remote_status", "unknown"),
    }


_EXTERNAL_TEXT_FIELDS = (
    "stationuuid",
    "country",
    "countrycode",
    "tags",
    "codec",
    "language",
    "content_type",
    "content-type",
    "mime_type",
    "mimetype",
)


def _validate_stream_fields(raw: dict[str, object], clean: Station) -> None:
    for field_name in ("url", "url_resolved"):
        value = raw.get(field_name)
        if value is not None and value != "":
            if not isinstance(value, str):
                raise ValueError("Invalid station URL.")
            clean[field_name] = validate_catalog_url(value)
        elif field_name in raw:
            clean[field_name] = ""
    if not station_key(clean):
        raise ValueError("Missing playable URL.")


def _radio_name(name: str) -> str:
    clean = "".join(
        " " if _has_controls(char) or _has_unsafe_bidi_controls(char) else char for char in name
    ).strip()
    if len(clean) > MAX_NAME_LENGTH:
        clean = clean[: MAX_NAME_LENGTH - 1] + "…"
    return clean or "Radio station"


def _external_station(raw: object, *, radio_browser: bool = False) -> Station:
    """Validate external results without contacting streams or trusting provenance."""
    if not isinstance(raw, dict):
        raise ValueError("Invalid discovery station.")
    name = raw.get("name")
    if not isinstance(name, str):
        raise ValueError("Missing station name.")
    clean: Station = {"name": _radio_name(name) if radio_browser else _validate_name(name)}
    _validate_stream_fields(raw, clean)
    for field_name in ("homepage", "favicon"):
        value = raw.get(field_name)
        if isinstance(value, str) and value:
            try:
                clean[field_name] = validate_catalog_url(value)
            except ValueError:
                clean[field_name] = ""
        elif field_name in raw:
            clean[field_name] = ""
    for field_name in _EXTERNAL_TEXT_FIELDS:
        value = raw.get(field_name)
        if (
            isinstance(value, str)
            and len(value) <= 2048
            and not _has_controls(value)
            and not _has_unsafe_bidi_controls(value)
        ):
            clean[field_name] = value
    bitrate = raw.get("bitrate")
    if type(bitrate) is int and 0 <= bitrate <= 100000:
        clean["bitrate"] = bitrate
    return clean


def validate_external_result(
    outcome: ProviderResult, limit: int, *, radio_browser: bool = False
) -> ProviderResult:
    stations: list[Station] = []
    rejected = max(0, len(outcome.stations) - limit)
    for raw in outcome.stations[:limit]:
        try:
            stations.append(_external_station(raw, radio_browser=radio_browser))
        except ValueError:
            rejected += 1
    # Record validation and provider availability are independent diagnostics.
    # A successful response may contain zero eligible records; a genuine
    # provider failure still retains its explicitly reported status.
    return ProviderResult(stations, outcome.status, rejected)


def local_snapshot_for_profile(
    conn: sqlite3.Connection, profile_id: int, request: SearchRequest
) -> list[Station]:
    """Capture local results before external discovery starts."""
    limit = max(1, int(request.limit))
    return search_local_stations(
        conn,
        profile_id=profile_id,
        query=request.query.strip(),
        country=request.country.strip() if request.country else None,
        min_bitrate=max(0, int(request.min_bitrate)) if request.min_bitrate is not None else None,
        limit=limit + min(limit, 50),
    )


class SearchService:
    """Shared station search service used by UI entry points."""

    def __init__(
        self,
        backend: StationSearchBackend | None = None,
        capabilities: PlayerCapabilities | None = None,
        local_connection: sqlite3.Connection | None = None,
        profile_id: int | None = None,
        local_snapshot: list[Station] | None = None,
        providers: Mapping[str, DiscoveryProvider] | None = None,
        radio_debug_backend: Callable[..., tuple[list[Station], dict[str, object]]] | None = None,
        radio_observer: Callable[[list[Station], dict[str, object]], None] | None = None,
    ) -> None:
        self._uses_default_backend = backend is None
        self._radio_debug_backend = radio_debug_backend
        self._radio_observer = radio_observer
        self.radio_diagnostics: dict[str, object] = {}
        self.radio_filtered_count = 0
        self._filtered_by_provider: dict[str, int] = {}
        self._backend = backend if backend is not None else search_stations_filtered
        self._capabilities = capabilities
        self._local_connection = local_connection
        self._profile_id = profile_id
        self._local_snapshot = local_snapshot
        extras = dict(providers or {})
        if any(not key or key in BUILTIN_DISCOVERY_IDS for key in extras):
            raise ValueError("Invalid or reserved discovery provider ID.")
        self._providers: dict[str, DiscoveryProvider] = {
            "local": _CallableProvider(self._local_provider),
            "radio-browser": _CallableProvider(self._radio_provider),
            **extras,
        }

    def search(self, request: SearchRequest) -> SearchResult:
        self.radio_diagnostics = {}
        self.radio_filtered_count = 0
        self._filtered_by_provider = {}
        request = replace(
            request,
            query=request.query.strip(),
            country=request.country.strip() if request.country else None,
            min_bitrate=self._normalize_min_bitrate(request.min_bitrate),
            limit=max(1, int(request.limit)),
        )
        if request.source not in self._providers and request.source != "all":
            raise ValueError("Unknown station discovery source.")
        if request.source in ("local", "all"):
            self._require_local_context()
        if request.source == "all":
            return self._search_combined(request)

        outcome = self._query_provider(request.source, request)
        stations, total_found, unsupported_count = self._supported(outcome.stations)
        observations: dict[str, tuple[str, ...]] | None = None
        if request.source not in ("local", "radio-browser"):
            observations = {
                key: (request.source,)
                for station in stations
                if (key := station_key(station)) is not None
            }
        return self._result(
            stations,
            total_found,
            unsupported_count,
            observations,
            {request.source: outcome.status},
        )

    def _require_local_context(self) -> None:
        if self._local_snapshot is None and (
            self._local_connection is None or self._profile_id is None
        ):
            raise ValueError("Local discovery requires a connection and profile.")

    def _local_provider(self, request: SearchRequest) -> ProviderResult:
        if self._local_snapshot is not None:
            return ProviderResult(self._local_snapshot)
        if self._local_connection is None or self._profile_id is None:
            raise ValueError("Local discovery requires a connection and profile.")
        return ProviderResult(
            search_local_stations(
                self._local_connection,
                profile_id=self._profile_id,
                query=request.query,
                country=request.country,
                min_bitrate=request.min_bitrate,
                limit=request.limit,
            )
        )

    def _radio_provider(self, request: SearchRequest) -> ProviderResult:
        args = (
            request.query,
            request.country,
            request.min_bitrate,
            request.limit,
            request.use_cache,
        )
        if self._radio_debug_backend is not None:
            stations, diagnostics = self._radio_debug_backend(
                query=request.query,
                country=request.country,
                min_bitrate=request.min_bitrate,
                limit=request.limit,
                use_cache=request.use_cache,
            )
        elif request.source == "all" and self._uses_default_backend:
            stations, diagnostics = search_stations_filtered_debug(*args)
        else:
            return ProviderResult(self._backend(*args), "unknown")
        self.radio_diagnostics = diagnostics
        if self._radio_observer is not None:
            self._radio_observer(stations, diagnostics)
        return ProviderResult(stations, self._remote_status(diagnostics))

    def _query_provider(self, source: str, request: SearchRequest) -> ProviderResult:
        # Local library entries are user-owned and may intentionally use LAN URLs.
        if source == "local":
            return self._providers[source].search(request)
        try:
            outcome = self._providers[source].search(
                request if source == "radio-browser" else replace(request, source=source)
            )
            if not isinstance(outcome, ProviderResult) or not isinstance(outcome.stations, list):
                raise TypeError("Invalid discovery provider result.")
            if outcome.status not in (
                "ok",
                "stale",
                "partial_error",
                "error",
                "unknown",
                "not_queried",
            ):
                raise ValueError("Invalid discovery provider status.")
            checked = validate_external_result(
                outcome, request.limit, radio_browser=source == "radio-browser"
            )
            if checked.filtered_count:
                self._filtered_by_provider[source] = checked.filtered_count
            if source == "radio-browser":
                self.radio_filtered_count = checked.filtered_count
            return checked
        except Exception as exc:
            _LOG.warning("Discovery provider %s failed: %s", source, type(exc).__name__)
            return ProviderResult([], "error")

    def _supported(self, stations: list[Station]) -> tuple[list[Station], int, int]:
        total = len(stations)
        if self._capabilities is not None:
            stations = filter_supported_stations(stations, self._capabilities)
        return stations, total, total - len(stations)

    def _result(
        self,
        stations: list[Station],
        total: int,
        unsupported: int,
        observations: dict[str, tuple[str, ...]] | None,
        statuses: Mapping[str, ProviderStatus],
    ) -> SearchResult:
        remote = statuses.get("radio-browser", "unknown")
        return SearchResult(
            stations,
            total,
            unsupported,
            observations,
            remote_status=cast(RemoteStatus, "unknown" if remote == "stale" else remote),
            provider_status=dict(statuses),
            filtered_count=self.radio_filtered_count,
            filtered_by_provider=dict(self._filtered_by_provider),
        )

    @staticmethod
    def _combined_rank(station: Station, query: str) -> int:
        """Use the same relevance tiers for local and remote stations."""
        needle = " ".join(query.casefold().split())
        if not needle:
            return 0

        name = " ".join(favorite_display_name(station).casefold().split())
        if name == needle:
            return 0
        if name.startswith(needle):
            return 1
        if needle in name:
            return 2

        tags = station_tags(station)
        favorite_tags = station.get("favorite_tags")
        if isinstance(favorite_tags, list):
            tags.extend(str(tag) for tag in favorite_tags)

        if any(needle in " ".join(tag.casefold().split()) for tag in tags):
            return 3
        return 4

    def _search_combined(self, request: SearchRequest) -> SearchResult:
        """Compose registered sources in priority order, without persisting results."""
        limit = request.limit
        expanded = replace(request, limit=limit + min(limit, 50))
        outcomes = {source: self._query_provider(source, expanded) for source in self._providers}
        batches = [(source, outcome.stations) for source, outcome in outcomes.items()]
        ordered, observations = self._merge_batches(batches, request.query)
        ordered, total_found, unsupported_count = self._supported(ordered)
        selected = ordered[:limit]
        return self._result(
            selected,
            total_found,
            unsupported_count,
            {
                key: tuple(observations[key])
                for station in selected
                if (key := station_key(station)) is not None
            },
            {source: outcome.status for source, outcome in outcomes.items()},
        )

    def _merge_batches(
        self, batches: list[tuple[str, list[Station]]], query: str
    ) -> tuple[list[Station], dict[str, list[str]]]:
        stations, observations = merge_discovery_batches(batches)

        ordered = sorted(
            stations,
            key=lambda station: (
                self._combined_rank(station, query),
                favorite_display_name(station).casefold(),
                station_key(station) or "",
            ),
        )

        return ordered, observations

    @staticmethod
    def _remote_status(
        diagnostics: dict[str, object],
    ) -> Literal["ok", "partial_error", "error", "unknown", "not_queried"]:
        """Classify actual HTTP outcomes without equating cache hits with success."""
        if diagnostics.get("cache_hit"):
            return "unknown"

        sources = diagnostics.get("sources")
        if not isinstance(sources, dict) or not sources:
            return "not_queried"

        statuses = [detail.get("status") for detail in sources.values() if isinstance(detail, dict)]
        if not statuses or any(
            not isinstance(status, str)
            or status
            not in {
                "ok",
                "request_error",
                "http_error",
                "invalid_json",
                "unexpected_payload",
            }
            for status in statuses
        ):
            return "unknown"

        successes = sum(status == "ok" for status in statuses)
        if successes == len(statuses):
            return "ok"
        if successes:
            return "partial_error"
        return "error"

    @staticmethod
    def _normalize_min_bitrate(value: int | None) -> int | None:
        if value is None:
            return None
        return max(0, int(value))


def search_stations(
    query: str,
    *,
    country: str | None = None,
    min_bitrate: int | None = None,
    limit: int = 50,
    use_cache: bool = True,
    service: SearchService | None = None,
) -> list[dict[str, object]]:
    """Convenience wrapper for simple callers."""
    active_service = service or SearchService()
    result = active_service.search(
        SearchRequest(
            query=query,
            country=country,
            min_bitrate=min_bitrate,
            limit=limit,
            use_cache=use_cache,
        )
    )
    return result.stations
