# SPDX-License-Identifier: MIT
"""Trust boundary checks for the reviewed, packaged independent catalog."""

from pathlib import Path

import pytest

from fluxtuner.core import independent_catalog as catalog
from fluxtuner.core.catalog_index import CatalogIndex

GOOD = b"#EXTM3U\n#EXTINF:-1,Good FM\nhttps://good.example/live\n"


@pytest.mark.parametrize(
    "separator", ["\u2028", "\u2029", "\x85", "\x0b", "\x0c", "\x1c", "\x1d", "\x1e"]
)
def test_metadata_line_boundaries(separator: str) -> None:
    data = (
        "#EXTM3U\n# Note: maintained" + separator + "see website\n"
        "# Homepage: https://somafm.com/\n#EXTINF:-1,Groove Salad\nhttps://cdn.example.net/gs\n"
        "#EXTINF:-1,Good FM\nhttps://good.example/live\n"
    ).encode()
    assert [row["name"] for row in catalog.parse_independent_catalog(data).search()] == ["Good FM"]


@pytest.mark.parametrize(
    "entry",
    [
        "#EXTINF:-1,Groove\nhttps://ice1.soma.fm/gs\n",
        "#EXTINF:-1,Sοma FM\nhttps://relay.example/gs\n",
        "#EXTINF:-1,Sօma FM\nhttps://relay.example/gs\n",
        "#EXTINF:-1,So\u0301ma—F·M\nhttps://relay.example/gs\n",
        "#EXTINF:-1,Soma/F+M\nhttps://relay.example/gs\n",
        "#EXTINF:-1,Groove\nhttps://relay.example/%2573oma%252Efm/gs\n",
        "#EXTINF:-1,ＳｏｍａＦＭ Groove\nhttps://relay.example/gs\n",
        "#EXTINF:-1,Sоmа FM Groove\nhttps://relay.example/gs\n",
        "#EXTINF:-1,Groove\nhttps://relay.example/%73omafm/gs\n",
        '#EXTINF:-1 tvg-url="https://somafm.com",Groove\nhttps://relay.example/gs\n',
        "#  homepage :  https://SomaFM.com\n#EXTINF:-1,Groove\nhttps://relay.example/gs\n",
    ],
)
def test_restricted_variants(entry: str) -> None:
    assert len(catalog.parse_independent_catalog(GOOD + entry.encode())) == 1


@pytest.mark.parametrize(
    "host",
    [
        "127.0.0.1",
        "[64:ff9b::7f00:1]",
        "[64:ff9b:1::1]",
        "127.0.0.1.nip.io",
        "127-0-0-1.sslip.io",
        "localhost.localdomain",
        "169.254.169.254",
        "[::1]",
        "10.0.0.1",
        "192.168.1.1",
        "localhost.",
        "0x7f000001",
        "2130706433",
        "127.1",
        "0177.0.0.1",
        "server.local",
        "intranet",
        "[::ffff:127.0.0.1]",
        "224.0.0.1",
    ],
)
def test_internal_and_ambiguous_destinations(host: str) -> None:
    with pytest.raises(ValueError):
        CatalogIndex([{"name": "Probe", "url": f"http://{host}/live"}])


def test_small_fraction_invalid_rows() -> None:
    data = GOOD + b"".join(
        f"#EXTINF:-1,Station {i}\nhttps://good.example/{i}\n".encode() for i in range(60)
    )
    invalid = b"#EXTINF:-1,Duplicate\nhttps://good.example/live\n#EXTINF:-1,Bad\nftp://bad.example/live\n#EXTINF:-1,abc\xe2\x80\xaedef\nhttps://bad.example/live\n"
    assert len(catalog.parse_independent_catalog(data + invalid)) == 61
    with pytest.raises(ValueError):
        catalog.parse_independent_catalog(GOOD + invalid)


def test_production_factories_ignore_old_cache_and_network(monkeypatch, tmp_path: Path) -> None:
    def forbidden(*args, **kwargs):
        raise AssertionError("Network or old cache must not be used")

    monkeypatch.setattr("socket.getaddrinfo", forbidden)
    path = tmp_path / "old.m3u"
    path.write_bytes(GOOD)
    from fluxtuner.core.discovery_registry import BundledProvider
    from fluxtuner.core.search_service import SearchRequest

    outcome = BundledProvider().search(SearchRequest(limit=5000))
    assert len(outcome.stations) == 458 and outcome.status == "ok"
    assert all(row["name"] != "Good FM" for row in outcome.stations)
    assert path.read_bytes() == GOOD


def test_bundled_hash_is_enforced(monkeypatch) -> None:
    monkeypatch.setattr(catalog, "CATALOG_SHA256", "0" * 64)
    with pytest.raises(ValueError, match="integrity"):
        catalog.bundled_catalog_bytes()


def test_distributed_snapshot_has_no_restricted_records() -> None:
    data = catalog.bundled_catalog_bytes()
    records = list(catalog._catalog_records(data.decode().splitlines()[1:]))
    assert len(records) == 458
    assert not any(
        catalog._restricted(value)
        for name, stream, metadata in records
        for value in (name, stream, *metadata)
    )


@pytest.mark.parametrize(
    "value",
    [
        "soma%2525252Efm",
        "somαfm",
        "somɑfm",
        "ꜱomafm",
        "Ꮪomafm",
        "ꓢomafm",
        "soꓟafm",
        "sⲟmafm",
        "somaꞙm",
        "soma fμ",
        "sоmαfm",
        "soma%2525252573fm",
        "radiоmix",
    ],
)
def test_third_audit_restriction_variants(value: str) -> None:
    assert catalog._restricted(value)


@pytest.mark.parametrize(
    "host", ["nas.localdomain", "foo.traefik.me", "foo.localh.st", "foo.1u.ms", "１２７.０.０.１"]
)
def test_third_audit_static_destinations(host: str) -> None:
    with pytest.raises(ValueError):
        CatalogIndex([{"name": "Probe", "url": f"http://{host}/live"}])
