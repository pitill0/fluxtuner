import pytest

from fluxtuner.core.catalog_index import CatalogIndex


def test_exact_identity_rank_filters_and_copy():
    index = CatalogIndex(
        [
            {"name": "Jazz", "url": "https://example.org/a"},
            {"name": "Duplicate", "url": "https://example.org/a"},
            {"name": "Jazz FM", "url": "https://example.org/b", "country": "Spain", "bitrate": 128},
            {"name": "Other", "url": "https://example.org/c", "tags": "jazz"},
            {"name": "Jazz", "url": "http://example.org/a"},
        ]
    )
    assert len(index) == 4
    assert [s["url"] for s in index.search("jazz")] == [
        "http://example.org/a",
        "https://example.org/a",
        "https://example.org/b",
        "https://example.org/c",
    ]
    assert len(index.search("jazz", country="Spain", min_bitrate=128)) == 1
    assert len(index.search("jazz", min_bitrate=128)) == 1
    assert len(index.search(limit=1)) == 1
    index.search()[0]["name"] = "Changed"
    assert all(s["name"] != "Changed" for s in index.search())


@pytest.mark.parametrize(
    "url", ["file:///etc/passwd", "https://u:p@example.org/a", "https://example.org/a b"]
)
def test_invalid_url(url):
    with pytest.raises(ValueError):
        CatalogIndex([{"name": "Station", "url": url}])


def test_entry_limit():
    with pytest.raises(ValueError, match="entry limit"):
        CatalogIndex({"name": "Station", "url": "https://example.org/a"} for _ in range(5001))
