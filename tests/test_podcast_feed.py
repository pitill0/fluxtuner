# SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC
from __future__ import annotations

import socket
from io import BytesIO

import pytest

from fluxtuner.core.podcast_rss import PodcastFeedError
from fluxtuner.network import podcast_feed
from fluxtuner.network.contracts import ResolvedAddress
from fluxtuner.network.network_policy import StreamTargetBlockedError, classify_network_address
from fluxtuner.network.remote_station_collection import RemoteCollectionError
from fluxtuner.network.transport import ProtectedHTTPResponse
from fluxtuner.network.urls import StreamTargetValidationError

RSS = b'<rss><channel><title>Test</title><item><guid>1</guid><enclosure url="https://media.example/a.mp3" type="audio/mpeg"/></item></channel></rss>'


class Resolver:
    def __init__(self, blocked=()):
        self.blocked = blocked
        self.calls = []

    def resolve(self, hostname, port):
        self.calls.append((hostname, port))
        public = ResolvedAddress(
            hostname, port, socket.AF_INET, "8.8.8.8", classify_network_address("8.8.8.8")
        )
        if hostname in self.blocked:
            private = ResolvedAddress(
                hostname,
                port,
                socket.AF_INET6,
                "::ffff:127.0.0.1",
                classify_network_address("::ffff:127.0.0.1"),
            )
            return (public, private)
        return (public,)


class Transport:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []

    def request(
        self, target, address, policy, timeout, *, if_none_match=None, if_modified_since=None
    ):
        self.calls.append((target.hostname, address.address, if_none_match, if_modified_since))
        assert timeout > 0
        assert policy.allowed_schemes == frozenset({"https"})
        return self.responses.pop(0)


def response(status=200, data=RSS, **headers):
    return ProtectedHTTPResponse(
        status, {"content-type": "application/rss+xml", **headers}, BytesIO(data)
    )


def test_fetch_reuses_pinned_transport_and_checks_enclosures():
    reply = response(etag='"v1"')
    resolver = Resolver()
    transport = Transport(reply)
    result = podcast_feed.fetch_podcast_feed(
        "https://feed.example/rss", resolver=resolver, transport=transport
    )
    assert result.feed.episodes[0].identity == "guid:1"
    assert result.etag == '"v1"'
    assert resolver.calls == [("feed.example", 443), ("media.example", 443)]
    assert transport.calls == [("feed.example", "8.8.8.8", None, None)]
    assert reply.body.closed


def test_redirect_does_not_forward_or_persist_validators():
    first = response(302, location="https://cdn.example/feed")
    second = response(etag='"cdn"')
    transport = Transport(first, second)
    result = podcast_feed.fetch_podcast_feed(
        "https://feed.example/rss", etag='"old"', resolver=Resolver(), transport=transport
    )
    assert result.feed_url == "https://feed.example/rss"
    assert result.etag is None
    assert transport.calls == [
        ("feed.example", "8.8.8.8", '"old"', None),
        ("cdn.example", "8.8.8.8", None, None),
    ]
    assert first.body.closed and second.body.closed


def test_304_requires_validators():
    result = podcast_feed.fetch_podcast_feed(
        "https://feed.example/rss",
        etag='"old"',
        resolver=Resolver(),
        transport=Transport(response(304)),
    )
    assert result.feed is None
    with pytest.raises(RemoteCollectionError, match="Unexpected HTTP 304"):
        podcast_feed.fetch_podcast_feed(
            "https://feed.example/rss", resolver=Resolver(), transport=Transport(response(304))
        )


@pytest.mark.parametrize("blocked", ["feed.example", "cdn.example", "media.example"])
def test_any_private_resolution_blocks_snapshot(blocked):
    transport = Transport(response(302, location="https://cdn.example/rss"), response())
    with pytest.raises(StreamTargetBlockedError):
        podcast_feed.fetch_podcast_feed(
            "https://feed.example/rss", resolver=Resolver((blocked,)), transport=transport
        )
    assert (
        len(transport.calls) == {"feed.example": 0, "cdn.example": 1, "media.example": 2}[blocked]
    )


def test_http_and_downgrade_rejected():
    transport = Transport(response(302, location="http://feed.example/rss"))
    with pytest.raises(StreamTargetValidationError):
        podcast_feed.fetch_podcast_feed(
            "http://feed.example/rss", resolver=Resolver(), transport=transport
        )
    assert not transport.calls
    with pytest.raises(StreamTargetValidationError):
        podcast_feed.fetch_podcast_feed(
            "https://feed.example/rss", resolver=Resolver(), transport=transport
        )
    assert len(transport.calls) == 1


def test_redirect_count_bounded():
    transport = Transport(*(response(302, location="/again") for _ in range(5)))
    with pytest.raises(RemoteCollectionError, match="redirect"):
        podcast_feed.fetch_podcast_feed(
            "https://feed.example/rss", resolver=Resolver(), transport=transport
        )
    assert len(transport.calls) == 5


@pytest.mark.parametrize(
    "headers", [{"content-type": "text/html"}, {"content-type": "audio/x-mpegurl"}]
)
def test_content_type_rejected(headers):
    with pytest.raises(PodcastFeedError, match="Content-Type"):
        podcast_feed.fetch_podcast_feed(
            "https://feed.example/rss",
            resolver=Resolver(),
            transport=Transport(response(**headers)),
        )


@pytest.mark.parametrize(
    "headers",
    [
        {"content-length": str(32 * 1024 * 1024 + 1)},
        {"content-encoding": "gzip"},
        {"transfer-encoding": "chunked", "content-length": "4"},
    ],
)
def test_framing_and_size_rejected(headers):
    with pytest.raises(RemoteCollectionError):
        podcast_feed.fetch_podcast_feed(
            "https://feed.example/rss",
            resolver=Resolver(),
            transport=Transport(response(**headers)),
        )


def test_chunked_rss():
    body = f"{len(RSS):x}\r\n".encode() + RSS + b"\r\n0\r\n\r\n"
    result = podcast_feed.fetch_podcast_feed(
        "https://feed.example/rss",
        resolver=Resolver(),
        transport=Transport(response(data=body, **{"transfer-encoding": "chunked"})),
    )
    assert result.feed.title == "Test"


def test_partial_http_snapshot_rejected():
    with pytest.raises(RemoteCollectionError, match="HTTP 206"):
        podcast_feed.fetch_podcast_feed(
            "https://feed.example/rss", resolver=Resolver(), transport=Transport(response(206))
        )


def test_bad_normalized_enclosure_counts_as_unsupported():
    bad = b'<item><guid>bad</guid><enclosure url="https://-invalid.example/a.mp3" type="audio/mpeg"/></item>'
    data = RSS.replace(b"</channel>", bad + b"</channel>")
    result = podcast_feed.fetch_podcast_feed(
        "https://feed.example/rss", resolver=Resolver(), transport=Transport(response(data=data))
    )
    assert result.feed.unsupported_items == 1
    assert [e.identity for e in result.feed.episodes] == ["guid:1"]


@pytest.mark.parametrize(
    ("prefix", "content_type", "expected"),
    [
        (b"ID3" + bytes(32), "audio/mpeg", "mp3"),
        (b"\x00\x00\x00\x18ftypM4A " + bytes(32), "audio/x-m4a", "mov"),
        (b"\xff\xf1\x50\x80" + bytes(32), "audio/aac", "aac"),
    ],
)
def test_media_prefix_uses_protected_transport(prefix, content_type, expected):
    reply = response(data=prefix + bytes(10000), **{"content-type": content_type})
    resolver = Resolver()
    transport = Transport(reply)
    assert (
        podcast_feed.probe_podcast_media(
            "https://media.example/a", resolver=resolver, transport=transport
        )
        == expected
    )
    assert resolver.calls == [("media.example", 443)]
    assert reply.body.closed


def test_playlist_disguised_as_mp3_is_rejected():
    reply = response(
        data=b"#EXTM3U\nhttps://media.example/a.mp3\n", **{"content-type": "audio/mpeg"}
    )
    with pytest.raises(PodcastFeedError, match="not recognizable"):
        podcast_feed.probe_podcast_media(
            "https://media.example/play?fmt=m3u8", resolver=Resolver(), transport=Transport(reply)
        )
    assert reply.body.closed


def test_media_redirect_revalidates_destination():
    reply = response(302, location="https://private.example/a")
    with pytest.raises(StreamTargetBlockedError):
        podcast_feed.probe_podcast_media(
            "https://media.example/a",
            resolver=Resolver(("private.example",)),
            transport=Transport(reply),
        )
    assert reply.body.closed


def test_media_prefix_chunked_does_not_need_entire_file():
    # Deliberately omit the tail: only the bounded initial 4096 bytes are read.
    data = b"100000\r\nID3" + bytes(4093)
    reply = response(data=data, **{"content-type": "audio/mpeg", "transfer-encoding": "chunked"})
    assert (
        podcast_feed.probe_podcast_media(
            "https://media.example/a", resolver=Resolver(), transport=Transport(reply)
        )
        == "mp3"
    )
    assert reply.body.closed
