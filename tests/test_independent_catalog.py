import pytest

from fluxtuner.core.independent_catalog import IndependentCatalog, parse_independent_catalog
from fluxtuner.core.search_service import SearchRequest, SearchService

GOOD = b"#EXTM3U\n#EXTINF:-1,Jazz\nhttps://example.org/jazz\n"


def test_screening():
    data = GOOD + b"# Homepage: https://somafm.com\n#EXTINF:-1,Other\nhttps://example.org/other\n"
    assert len(parse_independent_catalog(data)) == 1
    for invalid in (b"", b"<html>", b"#EXTM3U\n#EXTINF:-1,Broken\n", GOOD + GOOD):
        with pytest.raises(ValueError):
            parse_independent_catalog(invalid)


@pytest.mark.parametrize("header", [b"#EXTM3UBAD", b"#EXTM3U extra", b"", b"#EXTM3U\x00"])
def test_rejects_malformed_catalog_header(header: bytes) -> None:
    with pytest.raises(ValueError):
        parse_independent_catalog(header + b"\n#EXTINF:-1,Jazz\nhttps://example.org/jazz\n")


def test_catalog_header_bom_and_crlf() -> None:
    assert len(parse_independent_catalog(b"\xef\xbb\xbf" + GOOD.replace(b"\n", b"\r\n"))) == 1


def test_snapshot_loaded_once(monkeypatch):
    from fluxtuner.core import independent_catalog

    calls = []

    def read():
        calls.append(True)
        return GOOD

    monkeypatch.setattr(independent_catalog, "bundled_catalog_bytes", read)
    catalog = IndependentCatalog()
    assert catalog.search()[0]["name"] == "Jazz"
    assert catalog.search_with_status(use_cache=False)[1] is False
    assert calls == [True]


def test_corruption_fails_closed_without_retries(monkeypatch):
    from fluxtuner.core import independent_catalog

    calls = []

    def read():
        calls.append(True)
        raise TypeError("unexpected reader failure")

    monkeypatch.setattr(independent_catalog, "bundled_catalog_bytes", read)
    from fluxtuner.core import discovery_registry

    monkeypatch.setattr(discovery_registry, "BUNDLED_CATALOG", IndependentCatalog())
    service = SearchService(providers={"independent": discovery_registry.BundledProvider()})
    for _ in range(3):
        assert (
            service.search(SearchRequest(source="independent")).provider_status.get(
                "independent", "not_queried"
            )
            == "error"
        )
    assert calls == [True]
