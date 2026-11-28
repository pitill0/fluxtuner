# SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC

from __future__ import annotations

from typing import Any
from urllib.parse import urlparse


def text_too_long(value: str | None, max_length: int) -> bool:
    return value is not None and len(value) > max_length


def is_supported_web_url(url: str) -> bool:
    try:
        parsed = urlparse(str(url or "").strip())
        return (
            parsed.scheme in {"http", "https"}
            and bool(parsed.netloc)
            and parsed.username is None
            and parsed.password is None
        )
    except ValueError:
        return False


def station_stream_url(station_data: dict[str, Any]) -> str:
    return str(station_data.get("url_resolved") or station_data.get("url") or "").strip()


def playlist_name(payload: dict[str, Any]) -> str:
    return str(payload.get("name") or "").strip()


def playlist_name_too_long(name: str, *, max_length: int = 120) -> bool:
    return len(name) > max_length


PLAYLIST_NAME_UNSAFE_DETAIL = "Playlist names cannot contain slashes or consist only of dots."


class UnsafeWebPlaylistName(ValueError):
    """The name cannot be represented safely in a web route."""


def is_routable_legacy_playlist_name(name: str) -> bool:
    clean = name.strip()
    return len(clean) >= 3 and not clean.strip(".")


def validate_web_playlist_name(name: str) -> None:
    clean = name.strip()
    if "/" in clean or (clean and not clean.strip(".")):
        raise UnsafeWebPlaylistName(PLAYLIST_NAME_UNSAFE_DETAIL)
