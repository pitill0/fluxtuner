# SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC
"""RSS policy over the existing protected conditional collection transport."""

from __future__ import annotations

import time
from dataclasses import dataclass, replace

from fluxtuner.core.podcast_rss import (
    AUDIO_TYPES,
    MAX_FEED_BYTES,
    PodcastFeed,
    PodcastFeedError,
    parse_podcast_feed,
)
from fluxtuner.network.contracts import MetadataFetchPolicy, StreamTargetResolver
from fluxtuner.network.network_policy import SystemStreamTargetResolver, validate_resolved_target
from fluxtuner.network.remote_station_collection import (
    _read_body,
    _read_exact,
    _read_line,
    fetch_conditional_remote_document,
)
from fluxtuner.network.transport import ProtectedHTTPTransport
from fluxtuner.network.urls import StreamTargetValidationError, normalize_stream_target

PODCAST_POLICY = MetadataFetchPolicy(
    allowed_schemes=frozenset({"https"}),
    max_redirects=4,
    connect_timeout_seconds=8.0,
    read_timeout_seconds=8.0,
    total_timeout_seconds=30.0,
)
RSS_TYPES = frozenset({"application/rss+xml", "application/xml", "text/xml"})
MAX_ENCLOSURE_HOSTS = 64


@dataclass(frozen=True, slots=True)
class PodcastSnapshot:
    feed_url: str
    feed: PodcastFeed | None  # None only for a validated HTTP 304
    etag: str | None = None
    last_modified: str | None = None


def _read_rss(body: object, headers: dict[str, str]) -> bytes:
    content_type = headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if content_type not in RSS_TYPES:
        raise PodcastFeedError("Unsupported RSS Content-Type.")
    return _read_body(body, headers, max_bytes=MAX_FEED_BYTES)


def validate_enclosure(url: str, resolver: StreamTargetResolver) -> None:
    """Public HTTPS prevalidation only; the eventual media client resolves again."""
    target = normalize_stream_target(url, PODCAST_POLICY)
    validate_resolved_target(target, resolver, PODCAST_POLICY)


def _validate_feed_enclosures(
    feed: PodcastFeed, resolver: StreamTargetResolver, deadline: float
) -> PodcastFeed:
    seen: set[tuple[str, int]] = set()
    accepted = []
    for episode in feed.episodes:
        try:
            target = normalize_stream_target(episode.enclosure_url, PODCAST_POLICY)
        except StreamTargetValidationError:
            continue
        accepted.append(episode)
        key = (target.hostname, target.port)
        if key in seen:
            continue
        if len(seen) >= MAX_ENCLOSURE_HOSTS:
            raise PodcastFeedError("Too many enclosure destinations in RSS feed.")
        if time.monotonic() >= deadline:
            raise PodcastFeedError("RSS enclosure validation budget exhausted.")
        validate_resolved_target(target, resolver, PODCAST_POLICY)
        seen.add(key)
    if time.monotonic() >= deadline:
        raise PodcastFeedError("RSS enclosure validation budget exhausted.")
    return replace(
        feed,
        episodes=tuple(accepted),
        unsupported_items=feed.unsupported_items + len(feed.episodes) - len(accepted),
    )


def fetch_podcast_feed(
    url: str,
    *,
    etag: str | None = None,
    last_modified: str | None = None,
    resolver: StreamTargetResolver | None = None,
    transport: ProtectedHTTPTransport | None = None,
) -> PodcastSnapshot:
    """Fetch one validated RSS snapshot or return a conditional not-modified result."""
    deadline = time.monotonic() + PODCAST_POLICY.total_timeout_seconds
    active_resolver = resolver or SystemStreamTargetResolver()
    target = normalize_stream_target(url, PODCAST_POLICY)
    result = fetch_conditional_remote_document(
        target.url,
        active_resolver,
        read_snapshot=_read_rss,
        etag=etag,
        last_modified=last_modified,
        policy=PODCAST_POLICY,
        transport=transport,
    )
    if result.status == 304:
        return PodcastSnapshot(target.url, None)
    if result.data is None:
        raise PodcastFeedError("RSS snapshot missing.")
    data = result.data
    feed = parse_podcast_feed(data[i : i + 65536] for i in range(0, len(data), 65536))
    feed = _validate_feed_enclosures(feed, active_resolver, deadline)
    return PodcastSnapshot(target.url, feed, result.etag, result.last_modified)


_MEDIA_PREFIX = 4096


def _chunked_media_prefix(body: object) -> bytes:
    remaining = [_MEDIA_PREFIX + 65536]
    output = bytearray()
    while len(output) < _MEDIA_PREFIX:
        token = _read_line(body, remaining).split(b";", 1)[0].strip()
        if not token or any(char not in b"0123456789abcdefABCDEF" for char in token):
            raise PodcastFeedError("Invalid media chunk framing.")
        size = int(token, 16)
        if size == 0:
            break
        take = min(size, _MEDIA_PREFIX - len(output))
        output.extend(_read_exact(body, take, remaining))
        if take == size and _read_exact(body, 2, remaining) != b"\r\n":
            raise PodcastFeedError("Invalid media chunk terminator.")
    return bytes(output)


def _media_format(data: bytes) -> str:
    # The forced demuxer remains the authoritative playback restriction. This
    # prefix test intentionally accepts only recognizable MP3, ADTS and MP4.
    if len(data) >= 12 and data[4:8] == b"ftyp":
        return "mov"
    if len(data) >= 4 and data[0] == 255 and data[1] & 0xF6 == 0xF0:
        return "aac"
    if len(data) >= 10 and data.startswith(b"ID3"):
        return "mp3"
    if len(data) >= 4 and data[0] == 255 and data[1] & 0xE0 == 0xE0 and data[1] & 6:
        return "mp3"
    raise PodcastFeedError("Media is not recognizable MP3, AAC or M4A audio.")


def _read_media_prefix(body: object, headers: dict[str, str]) -> bytes:
    content_type = headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if content_type not in AUDIO_TYPES | {"application/octet-stream", ""}:
        raise PodcastFeedError("Unsupported podcast media Content-Type.")
    if headers.get("content-encoding", "identity").strip().lower() not in ("", "identity"):
        raise PodcastFeedError("Compressed HTTP podcast media is unsupported.")
    transfer = headers.get("transfer-encoding", "").strip().lower()
    declared = headers.get("content-length")
    if transfer:
        if transfer != "chunked" or declared is not None:
            raise PodcastFeedError("Unsupported podcast media framing.")
        return _chunked_media_prefix(body)
    if declared is not None:
        if not declared.isascii() or not declared.isdecimal():
            raise PodcastFeedError("Invalid podcast media Content-Length.")
        count = min(int(declared), _MEDIA_PREFIX)
        return _read_exact(body, count, [_MEDIA_PREFIX])
    return body.read(_MEDIA_PREFIX)  # type: ignore[attr-defined]


def probe_podcast_media(
    url: str,
    *,
    resolver: StreamTargetResolver | None = None,
    transport: ProtectedHTTPTransport | None = None,
) -> str:
    """Revalidate all HTTPS hops and inspect a bounded prefix, never proxy media.

    The native player resolves the URL again; this is not DNS pinning for mpv.
    """
    result = fetch_conditional_remote_document(
        url,
        resolver or SystemStreamTargetResolver(),
        read_snapshot=_read_media_prefix,
        policy=PODCAST_POLICY,
        transport=transport,
    )
    return _media_format(result.data or b"")
