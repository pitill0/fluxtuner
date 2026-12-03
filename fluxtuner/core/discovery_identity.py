# SPDX-License-Identifier: MIT
"""Conservative matching for discovery; never change persisted or playable URLs."""

from __future__ import annotations

from dataclasses import dataclass, field
from urllib.parse import urlsplit, urlunsplit

from fluxtuner.core.stations import station_key

Station = dict[str, object]
BUILTIN_DISCOVERY_IDS = ("radio-browser", "local", "all")


def matching_url(url: str) -> str:
    """Normalize only URL components with equivalent HTTP request semantics."""
    try:
        parsed = urlsplit(url)
        host = parsed.hostname
        if parsed.scheme not in ("http", "https") or not host:
            return url
        if parsed.username is not None or parsed.password is not None:
            return url
        port = parsed.port
    except ValueError:
        return url
    if any(ord(char) < 32 or ord(char) == 127 for char in url):
        return url
    head, fragment_marker, fragment = url.partition("#")
    if head.endswith("?") or (fragment_marker and not fragment) or parsed.netloc.endswith(":"):
        return url
    if ":" in host:
        host = f"[{host}]"
    default_port = 80 if parsed.scheme == "http" else 443
    if port is not None and port != default_port:
        host = f"{host}:{port}"
    return urlunsplit((parsed.scheme, host, parsed.path or "/", parsed.query, parsed.fragment))


@dataclass
class _Group:
    station: Station
    key: str
    sources: set[str] = field(default_factory=set)


def merge_discovery_batches(
    batches: list[tuple[str, list[Station]]],
) -> tuple[list[Station], dict[str, list[str]]]:
    """Merge only equivalent playable identities, preserving the first URL."""
    groups: dict[str, _Group] = {}
    source_order = {source: index for index, (source, _) in enumerate(batches)}
    for source, stations in batches:
        for station in stations:
            key = station_key(station)
            if key is None:
                continue
            identity = matching_url(key)
            group = groups.get(identity)
            if group is None:
                group = groups[identity] = _Group(dict(station), key)
            else:
                # Supplement playback hints only, never identity or private fields.
                for name in (
                    "codec",
                    "bitrate",
                    "content_type",
                    "content-type",
                    "mime_type",
                    "mimetype",
                ):
                    if not group.station.get(name) and station.get(name):
                        group.station[name] = station[name]
            group.sources.add(source)
    return (
        [group.station for group in groups.values()],
        {
            group.key: sorted(group.sources, key=source_order.__getitem__)
            for group in groups.values()
        },
    )
