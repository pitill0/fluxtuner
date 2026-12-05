# SPDX-License-Identifier: MIT

from __future__ import annotations

import pytest

from fluxtuner.core import discovery_registry
from fluxtuner.core.discovery_execution import search_desktop_stations
from fluxtuner.core.discovery_registry import DiscoverySource
from fluxtuner.core.search_service import ProviderResult, SearchRequest, SearchService


class ExampleProvider:
    def search(self, request: SearchRequest) -> ProviderResult:
        assert request.source == "example"
        return ProviderResult([{"name": "Example", "url": "https://example.org/new"}])


class FailingProvider:
    def search(self, request: SearchRequest) -> ProviderResult:
        raise TypeError("private detail")


@pytest.fixture
def extended_registry(monkeypatch):
    source = DiscoverySource(
        id="example",
        label="Example",
        label_key="search.example",
        running_key="search.running",
        factory=ExampleProvider,
    )
    monkeypatch.setattr(
        discovery_registry, "DISCOVERY_SOURCES", (*discovery_registry.DISCOVERY_SOURCES, source)
    )
    return source


def test_extra_provider_selection_and_composition() -> None:
    service = SearchService(
        backend=lambda *_: [],
        local_snapshot=[],
        providers={"example": ExampleProvider(), "broken": FailingProvider()},
    )
    result = service.search(SearchRequest(source="example"))
    assert result.provider_status == {"example": "ok"}
    assert result.source_observations == {"https://example.org/new": ("example",)}
    combined = service.search(SearchRequest(source="all"))
    assert combined.stations == result.stations
    assert combined.provider_status["example"] == "ok"
    assert combined.provider_status["broken"] == "error"


def test_registry_is_shared_by_desktop_and_web(extended_registry, tmp_path):
    from fluxtuner.web import library
    from fluxtuner.web.static_routes import discovery_options_html

    assert discovery_registry.source_ids()[-1] == "example"
    assert 'value="example"' in discovery_options_html()
    desktop = search_desktop_stations(
        SearchRequest(source="example"), db_path=tmp_path / "absent.db"
    )
    web = library.search_payload(
        query="example", country="", min_bitrate=0, limit=10, source="example", user_id=1
    )
    assert desktop.stations[0]["url"] == web["stations"][0]["url"]
    assert web["provider_status"] == {"example": "ok"}
    assert not (tmp_path / "absent.db").exists()


def test_disabled_catalog_is_removed_from_selector_and_dispatch(extended_registry, monkeypatch):
    monkeypatch.setenv(
        "FLUXTUNER_DISCOVERY_DISABLED", "example, independent, local, radio-browser, all"
    )
    assert discovery_registry.source_ids() == ("radio-browser", "local", "all")
    assert not discovery_registry.catalog_providers()
    with pytest.raises(ValueError, match="Unknown"):
        search_desktop_stations(SearchRequest(source="example"))


def test_provider_factory_failure_is_isolated(monkeypatch):
    def broken_factory():
        raise TypeError("unavailable")

    source = DiscoverySource(
        id="broken",
        label="Broken",
        label_key="search.broken",
        running_key="search.running",
        factory=broken_factory,
    )
    monkeypatch.setattr(discovery_registry, "DISCOVERY_SOURCES", (source,))
    service = SearchService(
        backend=lambda *_: [], local_snapshot=[], providers=discovery_registry.catalog_providers()
    )
    result = service.search(SearchRequest(source="all"))
    assert result.provider_status["broken"] == "error"
    assert result.provider_status["local"] == "ok"


def test_malformed_provider_result_does_not_break_other_sources():
    class Malformed:
        def search(self, request):
            return None

    service = SearchService(
        backend=lambda *_: [],
        local_snapshot=[],
        providers={"example": ExampleProvider(), "broken": Malformed()},
    )
    result = service.search(SearchRequest(source="all"))
    assert result.provider_status["broken"] == "error"
    assert result.stations[0]["name"] == "Example"


def test_provenance_projection_for_registered_provider(extended_registry):
    from fluxtuner.core.discovery_registry import discovery_details, discovery_result_stations
    from fluxtuner.core.search_service import SearchResult

    raw = {"name": "Example", "url": "https://example.org/new", "discovery_sources": ["forged"]}
    result = SearchResult([raw], source_observations={"https://example.org/new": ("example",)})
    projected = discovery_result_stations(result)[0]
    assert projected["discovery_sources"] == ["example"]
    assert raw["discovery_sources"] == ["forged"]
    assert discovery_details(projected) == "Found in: Example"
    assert (
        discovery_details({"catalog_memberships": ["example", "<img>"]})
        == "Catalog membership: Example"
    )


@pytest.mark.parametrize("source", ["radio-browser", "example"])
def test_external_provider_boundary(source):
    rows = [
        {
            "name": "Good",
            "url": "https://example.org/live",
            "catalog_memberships": ["fake"],
            "discovery_sources": ["fake"],
            "custom_name": "fake",
            "homepage": "javascript:alert(1)",
        },
        {"name": "Bad", "url": "javascript:alert(1)"},
        {"name": "LAN", "url": "http://127.0.0.1/admin"},
        {"name": "x" * 20000, "url": "https://example.org/long"},
        {"name": "No URL"},
        {
            "name": "Bad alias",
            "url": "https://example.org/live",
            "url_resolved": "http://127.0.0.1/",
        },
    ]

    class MixedProvider:
        def search(self, request):
            return ProviderResult(rows)

    service = SearchService(
        backend=lambda *_: rows, local_snapshot=[], providers={"example": MixedProvider()}
    )
    result = service.search(SearchRequest(source=source))
    assert result.provider_status[source] == ("unknown" if source == "radio-browser" else "ok")
    good = {"name": "Good", "url": "https://example.org/live", "homepage": ""}
    assert result.stations[0] == good
    if source == "radio-browser":
        assert len(result.stations) == 2
        assert len(result.stations[1]["name"]) == 200
        assert service.radio_filtered_count == 4
    else:
        assert result.stations == [good]
    combined = service.search(SearchRequest(source="all"))
    assert good in combined.stations
    assert combined.provider_status["example"] == "ok"


def test_local_library_keeps_intentional_lan_stream():
    local = {"name": "My LAN", "url": "http://127.0.0.1:8000/radio", "custom_name": "Private"}
    result = SearchService(local_snapshot=[local]).search(SearchRequest(source="local"))
    assert result.stations == [local]


def test_builtin_registry_translation_keys():
    import json
    from pathlib import Path

    locales = Path(__file__).resolve().parents[1] / "fluxtuner/web/static/locales"
    for path in locales.glob("*.json"):
        strings = json.loads(path.read_text())
        for source in discovery_registry.DISCOVERY_SOURCES:
            assert strings.get(source.label_key), (path, source.label_key)
            assert strings.get(source.running_key), (path, source.running_key)


def test_community_provider_authenticated_api(tmp_path, monkeypatch):
    from discovery_probe_provider import LABEL, NAME, SOURCE, URL, extended_sources
    from test_web_api_private import create_user, csrf_headers, login, make_client

    monkeypatch.setattr(discovery_registry, "DISCOVERY_SOURCES", extended_sources())
    with make_client(tmp_path, monkeypatch) as client:
        create_user("community-audit")
        headers = csrf_headers(login(client, "community-audit"))
        for query, status, count in (
            ("jazz", "ok", 1),
            ("stale", "stale", 1),
            ("partial", "partial_error", 1),
            ("filtered", "ok", 1),
            ("failure", "error", 0),
            ("empty", "ok", 0),
        ):
            response = client.get("/api/search", params={"source": SOURCE, "q": query})
            assert response.status_code == 200
            payload = response.json()
            assert payload["provider_status"][SOURCE] == status
            assert payload["count"] == count
            if count:
                assert payload["stations"][0]["discovery_sources"] == [SOURCE]
        assert (
            client.post(
                "/api/favorites", json={"name": NAME, "url": URL}, headers=headers
            ).status_code
            == 200
        )
        assert client.get("/api/favorites").json()["stations"][0]["catalog_memberships"] == [SOURCE]
        assert LABEL in client.get("/").text
        monkeypatch.setenv("FLUXTUNER_DISCOVERY_DISABLED", SOURCE)
        assert client.get("/api/search", params={"source": SOURCE, "q": "jazz"}).status_code == 422
        assert not client.get("/api/favorites").json()["stations"][0].get("catalog_memberships")


def test_radio_browser_compatibility_and_filter_count():
    rows = [
        {"name": "Радио", "url": "http://радио.рф/stream"},
        {"name": "R" * 201, "url": "https://long.example/live"},
        {"name": "Line\nBreak", "url": "https://nl.example/live"},
        {"name": "", "url": "https://empty.example/live"},
        {"name": "Private", "url": "http://127.0.0.1/admin"},
    ]
    service = SearchService(
        radio_debug_backend=lambda **_: (rows, {"sources": {"name": {"status": "ok"}}})
    )
    result = service.search(SearchRequest())
    assert result.remote_status == "ok"
    assert service.radio_filtered_count == 1
    assert result.stations[0]["url"] == "http://xn--80aimyg.xn--p1ai/stream"
    assert result.stations[1]["name"] == "R" * 199 + "…"
    assert result.stations[2]["name"] == "Line Break"
    assert result.stations[3]["name"] == "Radio station"


def test_rejected_registration_cannot_supply_labels_or_repeat_warnings(monkeypatch, caplog):
    from dataclasses import replace

    from fluxtuner import tui_details

    original = discovery_registry.DISCOVERY_SOURCES
    duplicate = replace(original[-1], label="Evil duplicate")
    invalid = replace(original[-1], id="invalid-regression", lookup=42)
    monkeypatch.setattr(discovery_registry, "DISCOVERY_SOURCES", (*original, duplicate, invalid))
    monkeypatch.setattr(discovery_registry, "_REGISTRATION_WARNINGS", set())
    station = {"name": "Station", "discovery_sources": ["independent", "invalid-regression"]}
    for _ in range(3):
        assert (
            discovery_registry.discovery_labels(station, "discovery_sources") == "Independent radio"
        )
        assert "Evil duplicate" not in tui_details.station_details_text(station)
        assert "invalid-regression" not in discovery_registry.source_ids()
    warnings = [
        r.getMessage() for r in caplog.records if "Invalid discovery registration" in r.getMessage()
    ]
    assert len(warnings) == 2
    assert "independent" in warnings[0] and "duplicate id" in warnings[0]
    assert "invalid-regression" in warnings[1] and "lookup is not callable" in warnings[1]
    monkeypatch.setenv("FLUXTUNER_DISCOVERY_DISABLED", "independent")
    assert not discovery_registry.discovery_labels(station, "discovery_sources")


def test_filtered_results_report_each_provider_without_stale_counts(extended_registry):
    class MixedProvider:
        def search(self, request):
            if request.query == "clean":
                return ProviderResult([])
            return ProviderResult(
                [
                    {"name": "Valid", "url": "https://example.org/live"},
                    {"name": "Private", "url": "http://127.0.0.1/admin"},
                ]
            )

    service = SearchService(
        backend=lambda *_: [], local_snapshot=[], providers={"example": MixedProvider()}
    )
    result = service.search(SearchRequest(source="example"))
    assert result.filtered_by_provider == {"example": 1}
    assert result.provider_status == {"example": "ok"}
    assert "partially unavailable" not in discovery_registry.provider_warnings(result)
    assert result.filtered_count == 0
    assert (
        "Example: unsupported or invalid results filtered"
        in discovery_registry.provider_warnings(result)
    )
    combined = service.search(SearchRequest(source="all"))
    assert combined.filtered_by_provider == {"example": 1}
    clean = service.search(SearchRequest(source="example", query="clean"))
    assert not clean.filtered_by_provider


def test_provider_warnings_accept_legacy_results():
    from types import SimpleNamespace

    warnings = discovery_registry.provider_warnings
    assert warnings(SimpleNamespace(stations=[])) == ""
    assert warnings(SimpleNamespace(stations=[], filtered_count=2)) == (
        "Radio Browser: unsupported or invalid results filtered"
    )
    assert warnings(SimpleNamespace(stations=[], filtered_by_provider={"independent": 1})) == (
        "Independent radio: unsupported or invalid results filtered"
    )
    assert warnings(
        SimpleNamespace(stations=[], filtered_count=2, filtered_by_provider={"independent": 1})
    ) == ("Independent radio: unsupported or invalid results filtered")
    assert warnings(SimpleNamespace(stations=[], provider_status={"independent": "stale"})) == (
        "Independent radio: cached catalog (update failed or pending)"
    )


def test_filtering_does_not_change_provider_health():
    from fluxtuner.core.search_service import validate_external_result

    invalid = [{"name": "Invalid", "url": "javascript:alert(1)"}]
    for status in ("ok", "stale", "partial_error", "error", "unknown", "not_queried"):
        outcome = validate_external_result(ProviderResult(invalid, status), 10)
        assert outcome.stations == []
        assert outcome.status == status
        assert outcome.filtered_count == 1


def test_unknown_optout_warns_once_without_echoing_configuration(monkeypatch, caplog):
    monkeypatch.setattr(discovery_registry, "_UNKNOWN_DISABLED_REPORTED", False)
    monkeypatch.setenv("FLUXTUNER_DISCOVERY_DISABLED", "independent,UNKNOWN_SECRET")
    for _ in range(3):
        assert "independent" not in discovery_registry.source_ids()
    assert caplog.text.count("Unknown discovery source identifiers") == 1
    assert "UNKNOWN_SECRET" not in caplog.text
