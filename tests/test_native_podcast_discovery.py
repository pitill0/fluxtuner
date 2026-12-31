"""Native admission shares a physical permit and monotonic catalog pacing."""

from threading import Event, Thread
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from fluxtuner.network import podcast_discovery as discovery
from fluxtuner.network.podcast_discovery import (
    CatalogRow,
    SearchRequest,
    SearchStatus,
    search_native,
)


@pytest.fixture
def catalog(monkeypatch):
    monkeypatch.setattr(discovery, "_native_last_attempt", {})
    monkeypatch.setenv("FLUXTUNER_PODCAST_DISCOVERY_APPLE", "1")
    provider = Mock(provider_id="apple")
    provider.fetch.return_value = (CatalogRow("Example", "Author", "https://example.org/rss"),)
    monkeypatch.setattr(discovery, "ApplePodcastProvider", lambda: provider)
    return provider


def test_native_disabled_never_fetches(catalog, monkeypatch):
    monkeypatch.delenv("FLUXTUNER_PODCAST_DISCOVERY_APPLE")
    assert search_native(SearchRequest("linux", "ES"), "apple").status is SearchStatus.DISABLED
    catalog.fetch.assert_not_called()
    assert not discovery._native_last_attempt


def test_native_pacing_is_shared_and_monotonic(catalog, monkeypatch):
    clock = Mock(return_value=100.0)
    monkeypatch.setattr(discovery, "time", SimpleNamespace(monotonic=clock))
    request = SearchRequest("linux", "ES")
    assert search_native(request, "apple").status is SearchStatus.OK
    clock.return_value = 105.9
    assert search_native(request, "apple").status is SearchStatus.RATE_LIMITED
    clock.return_value = 99.0
    assert search_native(request, "apple").status is SearchStatus.RATE_LIMITED
    clock.return_value = 106.0
    assert search_native(request, "apple").status is SearchStatus.OK
    assert catalog.fetch.call_count == 2


def test_native_failed_fetch_still_reserves_interval(catalog, monkeypatch):
    monkeypatch.setattr(discovery, "time", SimpleNamespace(monotonic=lambda: 10.0))
    catalog.fetch.side_effect = discovery.ProviderFailure(SearchStatus.UNAVAILABLE)
    request = SearchRequest("linux", "ES")
    assert search_native(request, "apple").status is SearchStatus.UNAVAILABLE
    assert search_native(request, "apple").status is SearchStatus.RATE_LIMITED
    catalog.fetch.assert_called_once()


def test_native_physical_permit_lasts_until_worker_returns(catalog, monkeypatch):
    clock = Mock(return_value=10.0)
    monkeypatch.setattr(discovery, "time", SimpleNamespace(monotonic=clock))
    entered, release = Event(), Event()
    results = []

    def fetch(_request):
        entered.set()
        assert release.wait(5)
        return ()

    catalog.fetch.side_effect = fetch
    request = SearchRequest("linux", "ES")
    worker = Thread(target=lambda: results.append(search_native(request, "apple")), daemon=True)
    worker.start()
    try:
        assert entered.wait(5)
        clock.return_value = 20.0
        assert search_native(request, "apple").status is SearchStatus.RATE_LIMITED
        catalog.fetch.assert_called_once()
    finally:
        release.set()
        worker.join(5)
    assert not worker.is_alive()
    assert results[0].status is SearchStatus.OK
    assert search_native(request, "apple").status is SearchStatus.OK


def test_native_unknown_provider_is_rejected(catalog):
    with pytest.raises(ValueError, match="Unknown podcast catalog"):
        search_native(SearchRequest("linux", "ES"), "unknown")
    catalog.fetch.assert_not_called()


@pytest.mark.parametrize("status", list(SearchStatus))
def test_native_status_messages_are_plain_and_distinct(status):
    message = discovery.native_search_message(discovery.SearchResult((), status))
    assert message and "https://" not in message
    if status is SearchStatus.OK:
        assert message == "No podcasts found."
    else:
        assert message != "No podcasts found."
