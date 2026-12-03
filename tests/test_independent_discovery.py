import sqlite3
from contextlib import closing

from fluxtuner.core import search_service
from fluxtuner.core.catalog_index import CatalogIndex
from fluxtuner.core.search_service import ProviderResult, SearchRequest, SearchService


class CatalogDouble:
    def __init__(self, backend):
        self.backend = backend

    def search(self, request):
        return ProviderResult(
            self.backend(
                request.query,
                request.country,
                request.min_bitrate,
                request.limit,
                request.use_cache,
            )
        )


def test_independent_only_and_filters() -> None:
    index = CatalogIndex(
        [
            {"name": "Jazz", "url": "https://example.org/jazz", "country": "Spain", "bitrate": 128},
            {"name": "Jazz Two", "url": "https://example.org/two"},
        ]
    )

    def unexpected(*_args):
        raise AssertionError("Radio Browser must not be queried")

    service = SearchService(
        backend=unexpected, providers={"independent": CatalogDouble(index.search)}
    )
    result = service.search(
        SearchRequest(query=" jazz ", country=" Spain ", min_bitrate=128, source="independent")
    )
    assert result.provider_status.get("independent", "not_queried") == "ok"
    assert result.total_found == 1
    assert result.source_observations == {"https://example.org/jazz": ("independent",)}
    assert result.stations[0]["name"] == "Jazz"
    empty = service.search(SearchRequest(query="missing", source="independent"))
    assert empty.stations == []
    assert empty.provider_status.get("independent", "not_queried") == "ok"


def test_unconfigured_independent_is_not_success() -> None:
    import pytest

    with pytest.raises(ValueError, match="Unknown"):
        SearchService().search(SearchRequest(source="independent"))


def test_combined_preserves_local_and_all_observations(monkeypatch) -> None:
    shared = "https://example.org/shared"
    monkeypatch.setattr(
        search_service,
        "search_local_stations",
        lambda *_a, **_kw: [{"name": "Local Jazz", "url": shared}],
    )
    index = CatalogIndex(
        [
            {"name": "Jazz", "url": shared},
            {"name": "Jazz Independent", "url": "https://example.org/independent"},
        ]
    )
    with closing(sqlite3.connect(":memory:")) as conn:
        service = SearchService(
            backend=lambda *_a: [{"name": "Remote Jazz", "url": shared}],
            providers={"independent": CatalogDouble(index.search)},
            local_connection=conn,
            profile_id=1,
        )
        result = service.search(SearchRequest(query="jazz", source="all"))
    assert result.total_found == 2
    assert result.provider_status.get("independent", "not_queried") == "ok"
    assert result.source_observations == {
        shared: ("local", "radio-browser", "independent"),
        "https://example.org/independent": ("independent",),
    }
    assert next(item for item in result.stations if item["url"] == shared)["name"] == "Local Jazz"


def test_independent_failure_isolated(monkeypatch) -> None:
    monkeypatch.setattr(
        search_service,
        "search_local_stations",
        lambda *_a, **_kw: [{"name": "Local", "url": "https://example.org/local"}],
    )
    calls = []

    def failing(*args):
        calls.append(args)
        raise TypeError("unexpected provider failure")

    with closing(sqlite3.connect(":memory:")) as conn:
        service = SearchService(
            backend=lambda *_a: [{"name": "Remote", "url": "https://example.org/remote"}],
            providers={"independent": CatalogDouble(failing)},
            local_connection=conn,
            profile_id=1,
        )
        for source in ("radio-browser", "local"):
            assert (
                service.search(SearchRequest(source=source)).provider_status.get(
                    "independent", "not_queried"
                )
                == "not_queried"
            )
        assert not calls
        result = service.search(SearchRequest(source="all", limit=2, use_cache=False))
        assert result.provider_status.get("independent", "not_queried") == "error"
        assert result.total_found == 2
        assert calls == [("", None, None, 4, False)]
        assert (
            service.search(SearchRequest(source="independent")).provider_status.get(
                "independent", "not_queried"
            )
            == "error"
        )
