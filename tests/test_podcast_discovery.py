from __future__ import annotations

import io
import json
import socket
from dataclasses import asdict
from urllib.parse import parse_qs, urlsplit

import pytest

from fluxtuner.network.contracts import NetworkAddressScope, ResolvedAddress
from fluxtuner.network.podcast_discovery import (
    DISCOVERY_POLICY,
    MAX_RESPONSE_BYTES,
    ApplePodcastProvider,
    CatalogRow,
    ProviderFailure,
    SearchRequest,
    SearchStatus,
    search_podcasts,
)
from fluxtuner.network.transport import MetadataTransportError, ProtectedHTTPResponse


class Resolver:
    def __init__(self, blocked=False):
        self.calls = []
        self.blocked = blocked

    def resolve(self, hostname, port):
        self.calls.append((hostname, port))
        return (
            ResolvedAddress(
                hostname,
                port,
                socket.AF_INET,
                "127.0.0.1" if self.blocked else "8.8.8.8",
                NetworkAddressScope.LOOPBACK if self.blocked else NetworkAddressScope.GLOBAL,
            ),
        )


class Transport:
    def __init__(self, body=b"", status=200, headers=None, error=False):
        self.body = io.BytesIO(body)
        self.status = status
        self.headers = {"content-type": "application/json"} if headers is None else headers
        self.calls = []
        self.error = error

    def request(self, target, address, policy, remaining):
        self.calls.append((target, address, policy, remaining))
        if self.error:
            raise MetadataTransportError("private query must not escape")
        return ProtectedHTTPResponse(self.status, self.headers, self.body)


def apple_data(*rows):
    return json.dumps({"resultCount": len(rows), "results": rows}).encode()


def row(url="https://podcast.example/feed?x=1", **overrides):
    return {
        "kind": "podcast",
        "collectionName": "Title",
        "artistName": "Author",
        "feedUrl": url,
        "artworkUrl100": "https://artwork.example/image",
        **overrides,
    }


def search(body, *, status=200, headers=None, blocked=False, error=False, request=None):
    resolver = Resolver(blocked)
    transport = Transport(body, status, headers, error)
    result = search_podcasts(
        request or SearchRequest("linux", "es"),
        ApplePodcastProvider(resolver=resolver, transport=transport),
    )
    return result, resolver, transport


def test_fixed_endpoint_and_only_selected_fields():
    result, resolver, transport = search(
        apple_data(row()), request=SearchRequest("linux & café", "es", 3)
    )
    assert result.status == SearchStatus.OK
    assert asdict(result.hits[0]) == {
        "provider": "apple",
        "title": "Title",
        "author": "Author",
        "feed_url": "https://podcast.example/feed?x=1",
    }
    assert resolver.calls == [("itunes.apple.com", 443)]
    assert len(transport.calls) == 1
    target, address, policy, remaining = transport.calls[0]
    parsed = urlsplit(target.url)
    assert (parsed.scheme, parsed.hostname, parsed.path) == ("https", "itunes.apple.com", "/search")
    assert parse_qs(parsed.query) == {
        "term": ["linux & café"],
        "media": ["podcast"],
        "entity": ["podcast"],
        "country": ["ES"],
        "limit": ["3"],
    }
    assert address.address == "8.8.8.8"
    assert policy == DISCOVERY_POLICY and policy.max_redirects == 0
    assert 0 < remaining <= policy.total_timeout_seconds
    assert transport.body.closed


def test_deduplication_preserves_query_order_and_limit():
    result, _, _ = search(
        apple_data(
            row("https://PODCAST.example:443/feed?x=1"),
            row("https://podcast.example/feed?x=1"),
            row("https://podcast.example/feed?x=2"),
            row("https://podcast.example/feed?x=3"),
        ),
        request=SearchRequest("linux", "ES", 2),
    )
    assert [h.feed_url for h in result.hits] == [
        "https://podcast.example/feed?x=1",
        "https://podcast.example/feed?x=2",
    ]
    assert result.filtered_count == 2


@pytest.mark.parametrize(
    "url",
    [
        "http://podcast.example/feed",
        "https://127.0.0.1/feed",
        "https://[::1]/feed",
        "https://[::ffff:127.0.0.1]/feed",
        "https://10.0.0.1/feed",
        "https://169.254.1.1/feed",
        "https://224.0.0.1/feed",
        "https://host.local/feed",
        "https://localhost/feed",
        "https://127.1/feed",
        "https://user@podcast.example/feed",
        "https://podcast.example/feed#fragment",
        "https://podcast.example/feed#",
        "https://podcast.example/feed x",
        "https://podcast.example:0/feed",
        "https://podcast.example\\feed",
        "https://podcast.example/\ud800",
        None,
    ],
)
def test_unsafe_feed_is_filtered_without_resolving_it(url):
    result, resolver, _ = search(apple_data(row(url)))
    assert result.status == SearchStatus.OK
    assert result.hits == () and result.filtered_count == 1
    assert resolver.calls == [("itunes.apple.com", 443)]


@pytest.mark.parametrize(
    ("query", "country", "limit"),
    [
        ("", "ES", 20),
        ("x", "ES", 20),
        ("x" * 121, "ES", 20),
        ("foo\nbar", "ES", 20),
        ("foo", "ESP", 20),
        ("foo", "éS", 20),
        ("foo", "ES", True),
        ("foo", "ES", 0),
        ("foo", "ES", 21),
    ],
)
def test_bad_request(query, country, limit):
    with pytest.raises(ValueError):
        SearchRequest(query, country, limit)


@pytest.mark.parametrize(
    "body",
    [
        b"not-json",
        b"callback({})",
        b"[]",
        b'{"resultCount":1,"results":[]}',
        b'{"resultCount":true,"results":[]}',
        b'{"resultCount":0,"results":{} }',
        b'{"resultCount":0,"results":[],"x":NaN}',
        b"[" * 1500 + b"]" * 1500,
        b"\xff",
        apple_data(*[row()] * 101),
    ],
)
def test_malformed_provider_document(body):
    result, _, transport = search(body)
    assert result.status == SearchStatus.INVALID_RESPONSE
    assert result.hits == () and transport.body.closed


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (301, SearchStatus.UNAVAILABLE),
        (403, SearchStatus.UNAVAILABLE),
        (429, SearchStatus.RATE_LIMITED),
        (500, SearchStatus.UNAVAILABLE),
    ],
)
def test_http_failure_does_not_follow_or_retry(status, expected):
    result, _, transport = search(b"", status=status)
    assert result.status == expected and not result.hits
    assert len(transport.calls) == 1 and transport.body.closed


@pytest.mark.parametrize(
    ("body", "headers"),
    [
        (b"x" * (MAX_RESPONSE_BYTES + 1), {"content-type": "application/json"}),
        (b"", {"content-type": "application/json", "content-length": str(MAX_RESPONSE_BYTES + 1)}),
        (b"{}", {"content-type": "application/json", "content-length": "10"}),
        (b"{}", {"content-type": "application/json", "content-encoding": "gzip"}),
        (b"<html>", {"content-type": "text/html"}),
    ],
)
def test_body_bounds_and_content_type(body, headers):
    result, _, transport = search(body, headers=headers)
    assert result.status == SearchStatus.INVALID_RESPONSE
    assert transport.body.closed


def test_chunked_json_and_javascript_content_type():
    data = apple_data(row())
    wire = f"{len(data):x}\r\n".encode() + data + b"\r\n0\r\n\r\n"
    result, _, _ = search(
        wire,
        headers={"content-type": "text/javascript; charset=utf-8", "transfer-encoding": "chunked"},
    )
    assert result.status == SearchStatus.OK and len(result.hits) == 1


def test_blocked_resolution_never_connects():
    result, resolver, transport = search(apple_data(row()), blocked=True)
    assert result.status == SearchStatus.UNAVAILABLE
    assert len(resolver.calls) == 1 and transport.calls == []


def test_transport_error_is_redacted():
    result, _, transport = search(b"", error=True)
    assert result.status == SearchStatus.UNAVAILABLE
    assert "private" not in repr(result)
    assert len(transport.calls) == 1


def test_empty_disabled_and_provider_failure_are_distinct():
    request = SearchRequest("linux", "ES")
    result, _, _ = search(apple_data())
    assert result.status == SearchStatus.OK and result.hits == ()
    assert search_podcasts(request, None).status == SearchStatus.DISABLED

    class Failed:
        provider_id = "synthetic"

        def fetch(self, request):
            raise ProviderFailure(SearchStatus.UNAVAILABLE)

    assert search_podcasts(request, Failed()).status == SearchStatus.UNAVAILABLE


def test_synthetic_provider_uses_same_normalization():
    class Synthetic:
        provider_id = "synthetic"

        def fetch(self, request):
            return (
                CatalogRow("  Another catalog ", None, "https://example.org/feed"),
                CatalogRow("Bad", "Author", "http://example.org/feed"),
                CatalogRow("Duplicate", "", "https://example.org/feed"),
            )

    result = search_podcasts(SearchRequest("linux", "ES"), Synthetic())
    assert result.status == SearchStatus.OK and result.filtered_count == 2
    assert asdict(result.hits[0]) == {
        "provider": "synthetic",
        "title": "Another catalog",
        "author": "",
        "feed_url": "https://example.org/feed",
    }


def test_invalid_metadata_and_wrong_kind():
    result, _, _ = search(
        apple_data(
            row(collectionName="bad\nname"),
            row(collectionName="bad\u202e"),
            row(kind="song"),
            row(artistName={"unexpected": True}),
        )
    )
    assert result.status == SearchStatus.OK and result.filtered_count == 3
    assert result.hits[0].author == ""
