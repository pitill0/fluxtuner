# SPDX-License-Identifier: MIT
"""Synthetic provider used exclusively by discovery acceptance tests."""

from fluxtuner.core import discovery_registry
from fluxtuner.core.discovery_registry import DiscoverySource
from fluxtuner.core.search_service import ProviderResult, SearchRequest

SOURCE = "community-test"
LABEL = "Community Test Radio"
URL = "https://community.example.org/live"
NAME = "Community Test Jazz"


class CommunityProvider:
    def search(self, request: SearchRequest) -> ProviderResult:
        if request.query == "failure":
            raise RuntimeError("synthetic provider failure")
        if request.query == "empty":
            return ProviderResult([])
        rows = [{"name": NAME, "url": URL, "codec": "MP3", "bitrate": 128}]
        if request.query in ("partial", "filtered"):
            rows.append({"name": "Invalid", "url": "javascript:alert(1)"})
        if request.query == "partial":
            return ProviderResult(rows, "partial_error")
        return ProviderResult(rows, "stale" if request.query == "stale" else "ok")


def lookup(key):
    return {"name": NAME, "url": URL} if key == URL else None


def extended_sources():
    return (
        *discovery_registry.DISCOVERY_SOURCES,
        DiscoverySource(
            id=SOURCE,
            label=LABEL,
            label_key="search.community_test",
            running_key="search.running_community_test",
            factory=CommunityProvider,
            lookup=lookup,
        ),
    )
