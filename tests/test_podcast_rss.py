# SPDX-License-Identifier: MIT
from __future__ import annotations

import pytest

from fluxtuner.core import podcast_rss as rss


def document(items: bytes, title: bytes = b"Test feed") -> bytes:
    return (
        b'<rss xmlns:i="http://www.itunes.com/dtds/podcast-1.0.dtd" xmlns:x="urn:foreign">'
        b"<channel><title>" + title + b"</title>" + items + b"</channel></rss>"
    )


def item(guid: bytes = b"episode", url: bytes = b"https://media.example/one.mp3") -> bytes:
    return (
        b"<item><title>Episode</title><guid>" + guid + b"</guid>"
        b'<enclosure type="audio/mpeg" url="' + url + b'"/>'
        b"<i:duration>1:23</i:duration><x:guid>fake</x:guid></item>"
    )


def test_incremental_parse_preserves_opaque_identity():
    payload = document(item(b" AbC "))
    feed = rss.parse_podcast_feed(payload[i : i + 1] for i in range(len(payload)))
    assert feed.title == "Test feed"
    assert feed.episodes[0].identity == "guid: AbC "
    assert feed.episodes[0].duration_seconds == 83
    assert feed.unsupported_items == 0


def test_fallback_exact_url_and_missing_fields():
    feed = rss.parse_podcast_feed(
        [
            document(
                b'<item><enclosure url="https://media.example/a?x=1" type="audio/x-m4a"/></item>'
            )
        ]
    )
    episode = feed.episodes[0]
    assert episode.identity == "url:https://media.example/a?x=1"
    assert episode.title == "Untitled episode"
    assert episode.duration_seconds is None


def test_unsupported_items_are_explicit():
    feed = rss.parse_podcast_feed(
        [
            document(
                item(b"http", b"http://media.example/a.mp3")
                + item(b"playlist", b"https://media.example/a.m3u8")
                + item()
            )
        ]
    )
    assert feed.unsupported_items == 2
    assert len(feed.episodes) == 1


@pytest.mark.parametrize(
    "payload",
    [
        b'<rss xmlns="urn:not-rss"><channel/></rss>',
        b"<rss><channel>",
        b'<!DOCTYPE rss [<!ENTITY x SYSTEM "file:///etc/passwd">]><rss><channel/></rss>',
        b"<rss><channel/><channel/></rss>",
        document(item() + item()),
        document(item(b"", b"https://media.example/a") * 2),
        document(b"<item><guid>a</guid><guid>b</guid></item>"),
        document(
            b'<item><enclosure type="audio/mpeg" url="https://media.example/a"/><enclosure type="audio/mp4" url="https://media.example/b"/></item>'
        ),
        document(b"<x>" * 65 + b"</x>" * 65),
        document(b"<item><title>" + b"x" * (rss.MAX_FIELD + 1) + b"</title></item>"),
        document(b"<item/>" * (rss.MAX_ITEMS + 1)),
        document(b"<item><title><b>Nested</b></title></item>"),
    ],
)
def test_rejects_malformed_ambiguous_or_unbounded(payload):
    with pytest.raises(rss.PodcastFeedError):
        rss.parse_podcast_feed([payload])


def test_byte_limit_before_parser(monkeypatch):
    monkeypatch.setattr(rss, "MAX_FEED_BYTES", 16)
    with pytest.raises(rss.PodcastFeedError, match="byte limit"):
        rss.parse_podcast_feed([document(item())])


def test_element_limit(monkeypatch):
    monkeypatch.setattr(rss, "MAX_ELEMENTS", 4)
    with pytest.raises(rss.PodcastFeedError, match="structural limit"):
        rss.parse_podcast_feed([document(item())])


def test_encoding_and_namespaces():
    data = b'<?xml version="1.0" encoding="ISO-8859-1"?>' + document(item(), b"caf\xe9")
    assert rss.parse_podcast_feed([data]).title == "café"


@pytest.mark.parametrize(
    "url",
    [
        b"https://u:p@media.example/a.mp3",
        b"https://media.example:bad/a",
        b"https://media.example/a#fragment",
        b"https://media.example:0/a",
    ],
)
def test_bad_enclosure_does_not_reject_other_episodes(url):
    feed = rss.parse_podcast_feed([document(item(b"bad", url) + item(b"good"))])
    assert feed.unsupported_items == 1
    assert [episode.identity for episode in feed.episodes] == ["guid:good"]
