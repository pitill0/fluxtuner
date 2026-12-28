# SPDX-License-Identifier: MIT
"""Bounded RSS parsing for podcast snapshots; no network or persistence."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import NoReturn
from urllib.parse import urlsplit
from xml.parsers import expat

MAX_FEED_BYTES = 32 * 1024 * 1024
MAX_ITEMS = 10_000
MAX_FIELD = 4096
MAX_ELEMENTS = 250_000
ITUNES_DURATION = "http://www.itunes.com/dtds/podcast-1.0.dtd duration"
AUDIO_TYPES = frozenset(
    {"audio/mpeg", "audio/mp3", "audio/mp4", "audio/x-m4a", "audio/m4a", "audio/aac"}
)
PLAYLIST_SUFFIXES = (".m3u", ".m3u8", ".pls", ".xspf", ".asx")


class PodcastFeedError(ValueError):
    """Invalid, unsupported or ambiguous podcast snapshot."""


@dataclass(frozen=True, slots=True)
class PodcastEpisode:
    identity: str
    guid: str | None
    title: str
    enclosure_url: str
    mime_type: str
    published: str | None
    duration_seconds: int | None


@dataclass(frozen=True, slots=True)
class PodcastFeed:
    title: str
    episodes: tuple[PodcastEpisode, ...]
    unsupported_items: int


def _duration(value: str) -> int | None:
    parts = value.split(":")
    if not 1 <= len(parts) <= 3 or any(
        not p.isascii() or not p.isdecimal() or len(p) > 8 for p in parts
    ):
        return None
    numbers = [int(p) for p in parts]
    if any(n >= 60 for n in numbers[1:]):
        return None
    seconds = 0
    for number in numbers:
        seconds = seconds * 60 + number
    return seconds if seconds <= 30 * 86400 else None


def _supported_enclosure(url: str, mime: str) -> bool:
    if any(ord(char) < 33 or ord(char) == 127 for char in url):
        return False
    try:
        parsed = urlsplit(url)
        port = parsed.port
    except ValueError:
        return False
    return (
        mime in AUDIO_TYPES
        and parsed.scheme.lower() == "https"
        and bool(parsed.hostname)
        and parsed.username is None
        and parsed.password is None
        and not parsed.fragment
        and (port is None or port > 0)
        and not parsed.path.lower().endswith(PLAYLIST_SUFFIXES)
    )


class _FeedParser:
    def __init__(self) -> None:
        self.stack: list[str] = []
        self.channel_count = 0
        self.item_count = 0
        self.nodes = 0
        self.field: str | None = None
        self.parts: list[str] = []
        self.field_size = 0
        self.channel_fields: dict[str, str] = {}
        self.item: dict[str, str] = {}
        self.enclosures: list[tuple[str, str]] = []
        self.episodes: list[PodcastEpisode] = []
        self.identities: set[str] = set()
        self.unsupported = 0

    def start(self, name: str, attrs: dict[str, str] | list[str]) -> None:
        if not isinstance(attrs, dict):
            raise PodcastFeedError("Unexpected XML attribute representation.")
        self.nodes += 1
        if self.nodes > MAX_ELEMENTS or len(self.stack) >= 64:
            raise PodcastFeedError("RSS structural limit exceeded.")
        if self.field is not None:
            raise PodcastFeedError("Nested markup in RSS scalar field.")
        self.stack.append(name)
        if len(self.stack) == 1 and name != "rss":
            raise PodcastFeedError("Expected RSS root.")
        if self.stack == ["rss", "channel"]:
            self.channel_count += 1
            if self.channel_count != 1:
                raise PodcastFeedError("Duplicate RSS channel.")
        if self.stack == ["rss", "channel", "item"]:
            self.item_count += 1
            if self.item_count > MAX_ITEMS:
                raise PodcastFeedError("Too many podcast items.")
            self.item = {}
            self.enclosures = []
        if self.stack == ["rss", "channel", "title"]:
            self.begin_field(name)
        if self.stack[:3] == ["rss", "channel", "item"] and len(self.stack) == 4:
            if name in {"guid", "title", "pubDate", ITUNES_DURATION}:
                self.begin_field(name)
            elif name == "enclosure":
                self.add_enclosure(attrs)

    def begin_field(self, name: str) -> None:
        self.field = name
        self.parts = []
        self.field_size = 0

    def add_enclosure(self, attrs: dict[str, str]) -> None:
        url = attrs.get("url", "")
        mime = attrs.get("type", "").strip().lower()
        if len(url) > 2048 or len(mime) > 128 or len(self.enclosures) >= 16:
            raise PodcastFeedError("RSS enclosure limit exceeded.")
        self.enclosures.append((url, mime))

    def text(self, value: str) -> None:
        if self.field is not None:
            self.field_size += len(value)
            if self.field_size > MAX_FIELD:
                raise PodcastFeedError("RSS scalar field too large.")
            self.parts.append(value)

    def end(self, name: str) -> None:
        if self.field == name:
            fields = self.channel_fields if len(self.stack) == 3 else self.item
            if name in fields:
                raise PodcastFeedError("Duplicate RSS scalar field.")
            fields[name] = "".join(self.parts)
            self.field = None
            self.parts = []
        if self.stack == ["rss", "channel", "item"]:
            self.finish_item()
        self.stack.pop()

    def finish_item(self) -> None:
        supported = [
            (url, mime) for url, mime in self.enclosures if _supported_enclosure(url, mime)
        ]
        guid = self.item.get("guid")
        if guid is not None and not guid.strip():
            guid = None
        # Reject ambiguous GUIDs even when an item has no playable enclosure.
        if guid is not None:
            self.add_identity("guid:" + guid)
        if not supported:
            self.unsupported += 1
            return
        if len(supported) != 1:
            raise PodcastFeedError("Ambiguous podcast enclosures.")
        url, mime = supported[0]
        identity = "guid:" + guid if guid is not None else "url:" + url
        if guid is None:
            self.add_identity(identity)
        self.episodes.append(
            PodcastEpisode(
                identity=identity,
                guid=guid,
                title=self.item.get("title", "").strip() or "Untitled episode",
                enclosure_url=url,
                mime_type=mime,
                published=self.item.get("pubDate", "").strip() or None,
                duration_seconds=_duration(self.item.get(ITUNES_DURATION, "").strip()),
            )
        )

    def add_identity(self, identity: str) -> None:
        if identity in self.identities:
            raise PodcastFeedError("Duplicate episode identity.")
        self.identities.add(identity)

    def result(self) -> PodcastFeed:
        title = self.channel_fields.get("title", "").strip()
        if self.channel_count != 1 or not title:
            raise PodcastFeedError("RSS channel title is required.")
        return PodcastFeed(title, tuple(self.episodes), self.unsupported)


def _forbidden(*_args: object) -> NoReturn:
    raise PodcastFeedError("DTD and entity declarations are forbidden.")


def parse_podcast_feed(chunks: Iterable[bytes]) -> PodcastFeed:
    """Parse only selected fields, bounded before each Expat call."""
    state = _FeedParser()
    parser = expat.ParserCreate(namespace_separator=" ")
    parser.StartElementHandler = state.start
    parser.EndElementHandler = state.end
    parser.CharacterDataHandler = state.text
    parser.StartDoctypeDeclHandler = _forbidden
    parser.EntityDeclHandler = _forbidden
    parser.ExternalEntityRefHandler = _forbidden
    size = 0
    try:
        for chunk in chunks:
            size += len(chunk)
            if size > MAX_FEED_BYTES:
                raise PodcastFeedError("RSS byte limit exceeded.")
            parser.Parse(chunk, False)
        parser.Parse(b"", True)
    except expat.ExpatError as exc:
        raise PodcastFeedError("Malformed RSS XML.") from exc
    return state.result()
