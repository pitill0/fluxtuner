# SPDX-License-Identifier: MIT

"""Verified, immutable independent station catalog."""

from __future__ import annotations

import hashlib
import logging
import re
import threading
import unicodedata
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import unquote

from fluxtuner.core.catalog_index import CatalogIndex, validate_catalog_url
from fluxtuner.core.custom_stations import _validate_name
from fluxtuner.core.m3u_import import (
    MAX_FILE_BYTES,
    MAX_STATIONS,
    _extinf_name,
    _validated_m3u_lines,
)

CATALOG_SHA256 = "887e072005a1898106e8ca40b72791b3b42a9d95c84667d898b1fa3e7118bc5b"
_CONFUSABLES = str.maketrans(
    {
        "ѕ": "s",
        "о": "o",
        "м": "m",
        "а": "a",
        "ғ": "f",
        "ο": "o",
        "օ": "o",
        "α": "a",
        "μ": "m",
        "ɑ": "a",
        "ꜱ": "s",
        "ꮪ": "s",
        "ꓢ": "s",
        "ꓟ": "m",
        "ⲟ": "o",
        "ꞙ": "f",
    }
)
_LOG = logging.getLogger(__name__)


def _restricted(value: str) -> bool:
    # Bound decoding work; reject the known brand across common obfuscations.
    for _ in range(3):
        decoded = unquote(value)
        if decoded == value:
            break
        value = decoded
    if re.search(r"%[0-9a-fA-F]{2}", value):
        return True
    normalized = unicodedata.normalize("NFKD", value.casefold())
    # Reject mixed-alphabet words in future reviewed catalog inputs. Ordinary
    # multilingual descriptions separated into words remain valid.
    for word in re.findall(r"[^\W\d_]+", normalized):
        scripts = {unicodedata.name(char, "").split(" ")[0] for char in word if char.isalpha()}
        if "LATIN" in scripts and len(scripts) > 1:
            return True
    compact = re.sub(r"[^a-z0-9]", "", normalized.translate(_CONFUSABLES))
    return "somafm" in compact


def _catalog_records(lines: list[str]) -> Iterator[tuple[str, str, tuple[str, ...]]]:
    """Consume metadata and stream together, with the same physical line boundaries."""
    metadata: list[str] = []
    name: str | None = None
    for raw in lines:
        line = raw.strip()
        if not line:
            continue
        if line.startswith("#"):
            metadata.append(line)
            if line.upper().startswith("#EXTINF:"):
                if name is not None:
                    yield "", "", ()
                try:
                    name = _extinf_name(line)
                except ValueError:
                    name = ""
            continue
        yield name or "", line, tuple(metadata)
        metadata.clear()
        name = None
    if name is not None:
        yield "", "", ()


def parse_independent_catalog(data: bytes) -> CatalogIndex:
    """Validate complete records and reject snapshots with over 5% malformed rows."""
    lines = _validated_m3u_lines(data)
    if not lines or lines[0].strip() != "#EXTM3U":
        raise ValueError("Invalid independent catalog header.")
    rows: list[dict[str, object]] = []
    seen: set[str] = set()
    invalid = total = 0
    for name, stream, metadata in _catalog_records(lines[1:]):
        total += 1
        if total > MAX_STATIONS:
            raise ValueError("Independent catalog exceeds entry limit.")
        if any(_restricted(value) for value in (name, stream, *metadata)):
            continue
        try:
            url = validate_catalog_url(stream)
            title = _validate_name(name)
            if url in seen:
                raise ValueError("Duplicate stream.")
        except ValueError:
            invalid += 1
            continue
        seen.add(url)
        rows.append({"name": title, "url": url})
    if invalid:
        _LOG.warning("Independent catalog rejected %d of %d records", invalid, total)
    if not rows or invalid * 20 > total:
        raise ValueError(
            "Independent catalog has no eligible stations or too many invalid entries."
        )
    return CatalogIndex(rows)


def bundled_catalog_bytes() -> bytes:
    path = Path(__file__).with_name("catalog_data") / "recommended.m3u"
    with path.open("rb") as handle:
        data = handle.read(MAX_FILE_BYTES + 1)
    if hashlib.sha256(data).hexdigest() != CATALOG_SHA256:
        raise ValueError("Bundled independent catalog integrity check failed.")
    return data


class IndependentCatalog:
    """Load the reviewed snapshot once; never access network or user cache."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._index: CatalogIndex | None = None
        self._failed = False

    def _snapshot(self) -> CatalogIndex:
        with self._lock:
            if self._failed:
                raise RuntimeError("Bundled independent catalog unavailable.")
            if self._index is None:
                try:
                    self._index = parse_independent_catalog(bundled_catalog_bytes())
                except Exception:
                    # Immutable package data cannot recover until the installation is repaired.
                    self._failed = True
                    raise
            return self._index

    def prepare_lookup(self) -> None:
        """Load immutable package data outside the membership lookup budget."""
        self._snapshot()

    def lookup(self, url: str) -> dict[str, object] | None:
        return self._snapshot().lookup(url)

    def contains_url(self, url: str) -> bool:
        return self._snapshot().contains_url(url)

    def search(
        self,
        query: str = "",
        country: str | None = None,
        min_bitrate: int | None = None,
        limit: int = 50,
        use_cache: bool = True,
    ) -> list[dict[str, object]]:
        return self._snapshot().search(query, country, min_bitrate, limit, use_cache)

    def search_with_status(
        self,
        query: str = "",
        country: str | None = None,
        min_bitrate: int | None = None,
        limit: int = 50,
        use_cache: bool = True,
    ) -> tuple[list[dict[str, object]], bool]:
        return self.search(query, country, min_bitrate, limit, use_cache), False


# One immutable snapshot per process, shared by every profile.
BUNDLED_CATALOG = IndependentCatalog()
