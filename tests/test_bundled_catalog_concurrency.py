"""Independent searches share one immutable index within a process."""

from concurrent.futures import ThreadPoolExecutor
from threading import Lock

from fluxtuner.core import independent_catalog


def test_concurrent_initialization(monkeypatch) -> None:
    calls = []
    lock = Lock()

    def read():
        with lock:
            calls.append(True)
        return b"#EXTM3U\n#EXTINF:-1,Jazz\nhttps://example.org/jazz\n"

    monkeypatch.setattr(independent_catalog, "bundled_catalog_bytes", read)
    catalog = independent_catalog.IndependentCatalog()
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda _: catalog.search(), range(16)))
    assert all(result == results[0] for result in results)
    assert results[0][0]["name"] == "Jazz"
    assert calls == [True]
