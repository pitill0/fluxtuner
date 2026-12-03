# SPDX-License-Identifier: MIT

import pytest

from fluxtuner.core.discovery_identity import matching_url, merge_discovery_batches


@pytest.mark.parametrize(
    "left,right",
    [
        ("HTTPS://EXAMPLE.org:443/live", "https://example.org/live"),
        ("http://EXAMPLE.org:80", "http://example.org/"),
        ("http://[2001:db8::1]:80/radio", "http://[2001:db8::1]/radio"),
    ],
)
def test_equivalent_http_urls(left, right):
    assert matching_url(left) == matching_url(right)


@pytest.mark.parametrize(
    "left,right",
    [
        ("http://example.org/live", "https://example.org/live"),
        ("https://example.org/live", "https://example.org/live/"),
        ("https://example.org/live?x=1&y=2", "https://example.org/live?y=2&x=1"),
        ("https://User@example.org/live", "https://user@example.org/live"),
        ("https://example.org:8443/live", "https://example.org/live"),
        ("https://example.org/live?", "https://example.org/live"),
        ("https://example.org/live#", "https://example.org/live"),
    ],
)
def test_distinct_http_urls_are_not_conflated(left, right):
    assert matching_url(left) != matching_url(right)


def test_conflicting_aliases_keep_distinct_playback():
    local = {"name": "Local", "url": "https://EXAMPLE.org:443/a", "custom_name": "My station"}
    radio = {
        "name": "Radio",
        "url": "https://example.org/b",
        "url_resolved": "https://example.org/c",
    }
    catalog = {
        "name": "Catalog",
        "url": "https://example.org/a",
        "url_resolved": "https://example.org/b",
    }
    stations, observations = merge_discovery_batches(
        [
            ("local", [local]),
            ("radio-browser", [radio]),
            ("independent", [catalog]),
        ]
    )
    assert stations == [local, radio, catalog]
    assert observations == {
        local["url"]: ["local"],
        radio["url_resolved"]: ["radio-browser"],
        catalog["url_resolved"]: ["independent"],
    }


def test_equivalent_playable_keys_supplement_hints_without_aliases():
    first = {"name": "First", "url": "https://EXAMPLE.org:443/live", "bitrate": 0}
    second = {
        "name": "Second",
        "url": "https://example.org/alias",
        "url_resolved": "https://example.org/live",
        "codec": "AAC",
        "bitrate": 128,
    }
    stations, observations = merge_discovery_batches([("a", [first]), ("b", [second])])
    assert stations == [{**first, "codec": "AAC", "bitrate": 128}]
    assert observations == {first["url"]: ["a", "b"]}
    assert first["bitrate"] == 0
