# SPDX-License-Identifier: MIT

"""Read-only in-memory index for screened external station collections."""

from __future__ import annotations

import ipaddress
import re
from collections.abc import Iterable, Mapping
from urllib.parse import urlsplit, urlunsplit

from fluxtuner.core.custom_stations import _validate_name, _validate_url
from fluxtuner.core.discovery_identity import matching_url
from fluxtuner.core.stations import station_bitrate, station_tags

MAX_CATALOG_ENTRIES = 5000
_NAT64_NETWORKS = (
    ipaddress.ip_network("64:ff9b::/96"),
    ipaddress.ip_network("64:ff9b:1::/48"),
)
_WILDCARD_DNS = (
    "nip.io",
    "sslip.io",
    "xip.io",
    "localtest.me",
    "lvh.me",
    "vcap.me",
    "traefik.me",
    "localh.st",
    "1u.ms",
)


def _blocked_hostname(host: str) -> bool:
    return host == "localhost.localdomain" or any(
        host == suffix or host.endswith("." + suffix) for suffix in _WILDCARD_DNS
    )


def validate_catalog_url(value: str) -> str:
    """Reject non-public literal and ambiguous numeric destinations without DNS."""
    url = _validate_url(value)
    parsed = urlsplit(url)
    host = (parsed.hostname or "").rstrip(".").lower()
    if not host.isascii():
        try:
            ascii_host = host.encode("idna").decode("ascii")
        except UnicodeError:
            raise ValueError("Invalid internationalized hostname.") from None
        authority = ascii_host + ("." if parsed.hostname and parsed.hostname.endswith(".") else "")
        if parsed.port is not None:
            authority += f":{parsed.port}"
        url = _validate_url(urlunsplit(parsed._replace(netloc=authority)))
        host = ascii_host
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        if (
            "." not in host
            or _blocked_hostname(host)
            or host.endswith(
                (".local", ".localhost", ".internal", ".lan", ".home", ".arpa", ".localdomain")
            )
            or re.fullmatch(r"(?:0x[0-9a-f]+|[0-9]+)(?:\.(?:0x[0-9a-f]+|[0-9]+))*", host)
            or not re.fullmatch(r"[a-z0-9-]+(?:\.[a-z0-9-]+)+", host)
        ):
            raise ValueError("Catalog destination is not a public hostname.") from None
    else:
        if (
            not address.is_global
            or address.is_multicast
            or any(address in network for network in _NAT64_NETWORKS)
            or getattr(address, "ipv4_mapped", None) is not None
        ):
            raise ValueError("Catalog destination is not a public address.")
    return url


class CatalogIndex:
    """Keep exact stream identity; do not resolve or contact any URL."""

    def __init__(self, rows: Iterable[Mapping[str, object]]) -> None:
        stations: dict[str, dict[str, object]] = {}
        for number, row in enumerate(rows, 1):
            if number > MAX_CATALOG_ENTRIES:
                raise ValueError("Catalog exceeds entry limit.")
            name, url = row.get("name"), row.get("url")
            if not isinstance(name, str) or not isinstance(url, str):
                raise ValueError("Catalog entry requires a name and URL.")
            name, url = _validate_name(name), validate_catalog_url(url)
            station: dict[str, object] = {"name": name, "url": url, "url_resolved": url}
            for field in ("country", "countrycode", "tags", "codec"):
                value = row.get(field)
                if isinstance(value, str) and len(value) <= 2048:
                    station[field] = value
            bitrate = row.get("bitrate")
            if type(bitrate) is int and bitrate >= 0:
                station["bitrate"] = bitrate
            stations.setdefault(url, station)
        self._stations = tuple(stations.values())
        self._by_identity: dict[str, dict[str, object]] = {}
        for url, station in stations.items():
            self._by_identity.setdefault(matching_url(url), station)

    def lookup(self, url: str) -> dict[str, object] | None:
        station = self._by_identity.get(matching_url(url))
        return dict(station) if station is not None else None

    def contains_url(self, url: str) -> bool:
        return self.lookup(url) is not None

    def __len__(self) -> int:
        return len(self._stations)

    @staticmethod
    def _rank(station: Mapping[str, object], query: str) -> int:
        name = " ".join(str(station["name"]).casefold().split())
        if not query or name == query:
            return 0
        if name.startswith(query):
            return 1
        if query in name:
            return 2
        if any(query in tag.casefold() for tag in station_tags(dict(station))):
            return 3
        return 4

    def search(
        self,
        query: str = "",
        country: str | None = None,
        min_bitrate: int | None = None,
        limit: int = 50,
        use_cache: bool = True,
    ) -> list[dict[str, object]]:
        """Search an existing snapshot; unknown metadata cannot satisfy filters."""
        needle = " ".join(query.casefold().split())
        country_key = country.strip().casefold() if country else ""
        ranked = []
        for station in self._stations:
            rank = self._rank(station, needle)
            if rank == 4:
                continue
            if country_key and not (
                country_key in str(station.get("country") or "").casefold()
                or country_key == str(station.get("countrycode") or "").casefold()
            ):
                continue
            if (
                min_bitrate is not None
                and min_bitrate > 0
                and station_bitrate(station) < min_bitrate
            ):
                continue
            ranked.append((rank, str(station["name"]).casefold(), str(station["url"]), station))
        ranked.sort(key=lambda item: item[:3])
        return [dict(item[3]) for item in ranked[: max(1, int(limit))]]
