# SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC
"""Shared, on-demand podcast discovery; no subscription or playback side effects."""

from __future__ import annotations

import ipaddress
import json
import os
import time
import unicodedata
from dataclasses import dataclass
from enum import StrEnum
from threading import Lock
from typing import Protocol
from urllib.parse import urlencode

from fluxtuner.network.contracts import (
    MetadataFetchPolicy,
    NetworkAddressScope,
    StreamTargetResolver,
)
from fluxtuner.network.network_policy import (
    StreamTargetBlockedError,
    StreamTargetResolutionError,
    SystemStreamTargetResolver,
    classify_network_address,
    validate_resolved_target,
)
from fluxtuner.network.remote_station_collection import RemoteCollectionError, _read_body
from fluxtuner.network.transport import (
    MetadataResponseError,
    MetadataTransportError,
    ProtectedHTTPTransport,
)
from fluxtuner.network.urls import StreamTargetValidationError, normalize_stream_target

MAX_RESULTS = 20
MAX_ROWS = 100
MAX_RESPONSE_BYTES = 512 * 1024
APPLE_ENDPOINT = "https://itunes.apple.com/search"
DISCOVERY_POLICY = MetadataFetchPolicy(
    allowed_schemes=frozenset({"https"}),
    max_redirects=0,
    connect_timeout_seconds=3.0,
    read_timeout_seconds=3.0,
    total_timeout_seconds=8.0,
)
JSON_TYPES = frozenset({"application/json", "text/javascript", "application/javascript"})


class SearchStatus(StrEnum):
    OK = "ok"
    DISABLED = "disabled"
    RATE_LIMITED = "rate_limited"
    UNAVAILABLE = "unavailable"
    INVALID_RESPONSE = "invalid_response"


def _safe_text(value: object, limit: int) -> str | None:
    if not isinstance(value, str) or len(value) > limit:
        return None
    if any(
        unicodedata.category(char) in {"Cc", "Cs"}
        or char in {"\u061c", "\u200e", "\u200f"}
        or "\u202a" <= char <= "\u202e"
        or "\u2066" <= char <= "\u2069"
        for char in value
    ):
        return None
    return value.strip() or None


@dataclass(frozen=True, slots=True)
class SearchRequest:
    query: str
    country: str
    limit: int = MAX_RESULTS

    def __post_init__(self) -> None:
        query = _safe_text(self.query, 120)
        if query is None or len(query) < 2:
            raise ValueError("Invalid podcast search query.")
        if not (
            isinstance(self.country, str)
            and len(self.country) == 2
            and self.country.isascii()
            and self.country.isalpha()
        ):
            raise ValueError("Invalid podcast search country code.")
        if type(self.limit) is not int or not 1 <= self.limit <= MAX_RESULTS:
            raise ValueError("Invalid podcast search limit.")
        object.__setattr__(self, "query", query)
        object.__setattr__(self, "country", self.country.upper())


@dataclass(frozen=True, slots=True)
class SearchHit:
    provider: str
    title: str
    author: str
    feed_url: str


@dataclass(frozen=True, slots=True)
class SearchResult:
    hits: tuple[SearchHit, ...]
    status: SearchStatus
    filtered_count: int = 0


@dataclass(frozen=True, slots=True)
class CatalogRow:
    """Provider mapping only; values are untrusted until shared normalization."""

    title: object
    author: object
    feed_url: object


class CatalogProvider(Protocol):
    @property
    def provider_id(self) -> str: ...

    def fetch(self, request: SearchRequest) -> tuple[CatalogRow, ...]: ...


class ProviderFailure(Exception):
    """Only a stable status crosses the provider boundary."""

    def __init__(self, status: SearchStatus) -> None:
        self.status = status
        super().__init__(status.value)


def _feed_candidate(value: object) -> str | None:
    if not isinstance(value, str) or len(value) > DISCOVERY_POLICY.max_url_length:
        return None
    if any(char.isspace() or unicodedata.category(char) in {"Cc", "Cs", "Cf"} for char in value):
        return None
    if "#" in value or "\\" in value:
        return None
    try:
        target = normalize_stream_target(value, DISCOVERY_POLICY)
    except (StreamTargetValidationError, UnicodeError):
        return None
    host = target.hostname
    try:
        ipaddress.ip_address(host)
    except ValueError:
        # Reject single labels, local namespaces and ambiguous numeric IP spellings.
        if (
            "." not in host
            or host.endswith((".localhost", ".local", ".internal", ".lan", ".home", ".home.arpa"))
            or host.rsplit(".", 1)[-1].isdigit()
        ):
            return None
    else:
        if classify_network_address(host) is not NetworkAddressScope.GLOBAL:
            return None
    return target.url


def _normalize_hit(row: CatalogRow, provider: str) -> SearchHit | None:
    title = _safe_text(row.title, 512)
    url = _feed_candidate(row.feed_url)
    if title is None or url is None:
        return None
    author = _safe_text(row.author, 512) or ""
    return SearchHit(provider, title, author, url)


def search_podcasts(request: SearchRequest, provider: CatalogProvider | None) -> SearchResult:
    """Search one explicitly selected provider. No fallback, DNS of hits or auto-follow."""
    if provider is None:
        return SearchResult((), SearchStatus.DISABLED)
    try:
        rows = provider.fetch(request)
    except ProviderFailure as exc:
        return SearchResult((), exc.status)
    if len(rows) > MAX_ROWS:
        return SearchResult((), SearchStatus.INVALID_RESPONSE)
    hits: list[SearchHit] = []
    seen: set[str] = set()
    for row in rows:
        hit = _normalize_hit(row, provider.provider_id)
        if hit is None or hit.feed_url in seen or len(hits) >= request.limit:
            continue
        hits.append(hit)
        seen.add(hit.feed_url)
    return SearchResult(tuple(hits), SearchStatus.OK, len(rows) - len(hits))


def _reject_json_constant(value: str) -> None:
    raise ValueError("Non-standard JSON constant.")


def _apple_rows(data: bytes) -> tuple[CatalogRow, ...]:
    try:
        payload = json.loads(data.decode("utf-8"), parse_constant=_reject_json_constant)
    except (ValueError, RecursionError):
        raise ProviderFailure(SearchStatus.INVALID_RESPONSE) from None
    if not isinstance(payload, dict):
        raise ProviderFailure(SearchStatus.INVALID_RESPONSE)
    rows = payload.get("results")
    count = payload.get("resultCount")
    if (
        not isinstance(rows, list)
        or type(count) is not int
        or count != len(rows)
        or len(rows) > MAX_ROWS
    ):
        raise ProviderFailure(SearchStatus.INVALID_RESPONSE)
    return tuple(
        CatalogRow(row.get("collectionName"), row.get("artistName"), row.get("feedUrl"))
        if isinstance(row, dict) and row.get("kind") == "podcast"
        else CatalogRow(None, None, None)
        for row in rows
    )


class ApplePodcastProvider:
    """Fixed-endpoint Apple Search adapter; retains no upstream metadata."""

    provider_id = "apple"

    def __init__(
        self,
        *,
        resolver: StreamTargetResolver | None = None,
        transport: ProtectedHTTPTransport | None = None,
    ) -> None:
        self._resolver = resolver or SystemStreamTargetResolver()
        self._transport = transport or ProtectedHTTPTransport()

    def fetch(self, request: SearchRequest) -> tuple[CatalogRow, ...]:
        query = urlencode(
            {
                "term": request.query,
                "media": "podcast",
                "entity": "podcast",
                "country": request.country,
                "limit": request.limit,
            }
        )
        target = normalize_stream_target(f"{APPLE_ENDPOINT}?{query}", DISCOVERY_POLICY)
        start = time.monotonic()
        try:
            addresses = validate_resolved_target(target, self._resolver, DISCOVERY_POLICY)
            remaining = DISCOVERY_POLICY.total_timeout_seconds - (time.monotonic() - start)
            if remaining <= 0:
                raise ProviderFailure(SearchStatus.UNAVAILABLE)
            response = self._transport.request(target, addresses[0], DISCOVERY_POLICY, remaining)
            try:
                if response.status == 429:
                    raise ProviderFailure(SearchStatus.RATE_LIMITED)
                if response.status != 200:
                    raise ProviderFailure(SearchStatus.UNAVAILABLE)
                content_type = (
                    response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
                )
                if content_type not in JSON_TYPES:
                    raise ProviderFailure(SearchStatus.INVALID_RESPONSE)
                data = _read_body(response.body, response.headers, max_bytes=MAX_RESPONSE_BYTES)
            finally:
                response.close()
        except (MetadataResponseError, RemoteCollectionError):
            raise ProviderFailure(SearchStatus.INVALID_RESPONSE) from None
        except (
            MetadataTransportError,
            StreamTargetResolutionError,
            StreamTargetBlockedError,
            OSError,
        ):
            raise ProviderFailure(SearchStatus.UNAVAILABLE) from None
        return _apple_rows(data)


def configured_provider_ids() -> tuple[str, ...]:
    """Discovery is opt-in until provider release review is complete."""
    if os.environ.get("FLUXTUNER_PODCAST_DISCOVERY_APPLE") == "1":
        return ("apple",)
    return ()


def configured_provider(provider_id: str) -> CatalogProvider | None:
    if provider_id != "apple":
        raise ValueError("Unknown podcast catalog.")
    return ApplePodcastProvider() if provider_id in configured_provider_ids() else None


_NATIVE_SPACING_SECONDS = 6.0
_native_slot = Lock()
_native_last_attempt: dict[str, float] = {}


def search_native(request: SearchRequest, provider_id: str) -> SearchResult:
    """One physical catalog request per process; no waiting, retries or I/O on denial."""
    provider = configured_provider(provider_id)
    if provider is None:
        return SearchResult((), SearchStatus.DISABLED)
    if not _native_slot.acquire(blocking=False):
        return SearchResult((), SearchStatus.RATE_LIMITED)
    try:
        now = time.monotonic()
        last = _native_last_attempt.get(provider_id)
        if last is not None and now - last < _NATIVE_SPACING_SECONDS:
            return SearchResult((), SearchStatus.RATE_LIMITED)
        _native_last_attempt[provider_id] = now
        return search_podcasts(request, provider)
    finally:
        _native_slot.release()


def native_search_message(result: SearchResult) -> str:
    """Stable plain-text messages for the existing native podcast panels."""
    if result.status is SearchStatus.OK:
        return (
            f"{len(result.hits)} podcasts found. Select a result, then preview its RSS."
            if result.hits
            else "No podcasts found."
        )
    return {
        SearchStatus.DISABLED: "Podcast catalog disabled.",
        SearchStatus.RATE_LIMITED: "Podcast catalog busy or rate limited. Try again later.",
        SearchStatus.UNAVAILABLE: "Podcast catalog unavailable.",
        SearchStatus.INVALID_RESPONSE: "Invalid podcast catalog response.",
    }[result.status]
