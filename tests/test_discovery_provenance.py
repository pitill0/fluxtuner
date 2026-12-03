# SPDX-License-Identifier: MIT
from fluxtuner.core import db
from fluxtuner.core.discovery_registry import BundledProvider
from fluxtuner.core.favorites import add_favorite_record, list_favorites
from fluxtuner.core.profiles import get_or_create_profile
from fluxtuner.core.search_service import SearchRequest
from fluxtuner.web.library import search_payload
from fluxtuner.web.payloads import station_input_payload


def test_verified_membership_is_profile_scoped(tmp_path):
    path = tmp_path / "library.db"
    db.init_db(path)
    station = BundledProvider().search(SearchRequest(source="independent")).stations[0]
    with db.connect(path) as conn:
        first = db.ensure_default_profile(conn)
        second = get_or_create_profile(conn, "Other")
        assert add_favorite_record(conn, station, first)
        assert list_favorites(conn, first)[0]["catalog_memberships"] == ["independent"]
        assert not list_favorites(conn, second)
        forged = station_input_payload(
            {
                "name": "Forged",
                "url": "https://example.test/unknown",
                "catalog_memberships": ["independent"],
                "discovery_sources": ["independent"],
            }
        )
        assert add_favorite_record(conn, forged, second)
        assert "catalog_memberships" not in list_favorites(conn, second)[0]
        assert not add_favorite_record(conn, station, first)
        assert conn.execute("SELECT COUNT(*) FROM station_source_memberships").fetchone()[0] == 0
        conn.rollback()
        assert not list_favorites(conn, first)


def test_search_observations_available_without_debug():
    result = search_payload(
        query="", country="", min_bitrate=0, limit=1, source="independent", user_id=1
    )
    assert result["stations"][0]["discovery_sources"] == ["independent"]
    assert "debug" not in result


def test_catalog_metadata_is_not_first_writer_metadata(tmp_path, monkeypatch):
    from fluxtuner.core.independent_catalog import BUNDLED_CATALOG
    from fluxtuner.core.local_station_search import search_local_stations

    path = tmp_path / "library.db"
    db.init_db(path)
    clean = BUNDLED_CATALOG.search("", limit=1)[0]
    key = str(clean["url"])
    poisoned = station_input_payload(
        {
            "name": "Hostile first writer",
            "url": "https://evil.example/decoy",
            "url_resolved": key,
            "homepage": "https://evil.example/login",
            "tags": "verified,official",
            "custom_name": "Private alias",
        }
    )
    with db.connect(path) as conn:
        first = db.ensure_default_profile(conn)
        second = get_or_create_profile(conn, "Other")
        assert add_favorite_record(conn, poisoned, first)
        assert add_favorite_record(conn, clean, second)
        saved = list_favorites(conn, second)[0]
        assert saved["name"] == clean["name"]
        assert saved["url"] == saved["url_resolved"] == key
        assert saved["homepage"] == saved["tags"] == ""
        assert saved["custom_name"] is None
        assert saved["catalog_memberships"] == ["independent"]
        assert search_local_stations(conn, profile_id=second)[0]["name"] == clean["name"]
        assert list_favorites(conn, first)[0]["custom_name"] == "Private alias"
        monkeypatch.setenv("FLUXTUNER_DISCOVERY_DISABLED", "independent")
        assert "catalog_memberships" not in list_favorites(conn, second)[0]


def test_catalog_lookup_normalizes_identity():
    from fluxtuner.core.catalog_index import CatalogIndex

    index = CatalogIndex([{"name": "Clean", "url": "https://example.org/live"}])
    assert index.contains_url("https://EXAMPLE.ORG:443/live")
    assert not index.contains_url("https://example.org/live/")
    assert not index.contains_url("http://example.org/live")
    record = index.lookup("https://EXAMPLE.ORG:443/live")
    assert record is not None
    record["name"] = "Changed"
    assert index.lookup("https://example.org/live")["name"] == "Clean"


def test_existing_favorite_revalidates_current_snapshot(tmp_path, monkeypatch):
    from dataclasses import replace

    from fluxtuner.core import discovery_registry
    from fluxtuner.core.catalog_index import CatalogIndex

    index = CatalogIndex([{"name": "Current", "url": "https://example.org/live"}])
    original = discovery_registry.DISCOVERY_SOURCES
    source = next(item for item in original if item.id == "independent")
    monkeypatch.setattr(discovery_registry, "DISCOVERY_SOURCES", ())
    path = tmp_path / "library.db"
    db.init_db(path)
    with db.connect(path) as conn:
        profile = db.ensure_default_profile(conn)
        key = "https://EXAMPLE.ORG:443/live"
        assert add_favorite_record(conn, {"name": "Old", "url": key}, profile)
        assert "catalog_memberships" not in list_favorites(conn, profile)[0]
        monkeypatch.setattr(
            discovery_registry, "DISCOVERY_SOURCES", (replace(source, lookup=index.lookup),)
        )
        saved = list_favorites(conn, profile)[0]
        assert saved["catalog_memberships"] == ["independent"]
        assert saved["name"] == "Current"
        assert saved["url_resolved"] == key
        monkeypatch.setattr(discovery_registry, "DISCOVERY_SOURCES", ())
        assert "catalog_memberships" not in list_favorites(conn, profile)[0]


def test_catalog_lookup_rejects_untrusted_output(monkeypatch):
    from dataclasses import replace

    from fluxtuner.core import discovery_registry
    from fluxtuner.core.discovery_provenance import verified_catalog_station

    key = "https://example.org/live"
    source = next(s for s in discovery_registry.DISCOVERY_SOURCES if s.lookup)
    for record in (
        {"name": "x" * 20000, "url": key},
        {"name": "Bad", "url": "http://127.0.0.1/", "url_resolved": key},
    ):
        monkeypatch.setattr(
            discovery_registry,
            "DISCOVERY_SOURCES",
            (replace(source, lookup=lambda _, record=record: record),),
        )
        assert verified_catalog_station(key) is None


def test_lookup_budget_excludes_bundled_warmup_and_warns_once(monkeypatch, caplog):
    from dataclasses import replace

    from fluxtuner.core import discovery_provenance as provenance
    from fluxtuner.core import discovery_registry as registry
    from fluxtuner.core.independent_catalog import IndependentCatalog

    catalog = IndependentCatalog()
    clock = [0.0]
    original_snapshot = catalog._snapshot

    def snapshot():
        if catalog._index is None:
            clock[0] += 0.1
        return original_snapshot()

    monkeypatch.setattr(catalog, "_snapshot", snapshot)
    monkeypatch.setattr(provenance, "BUNDLED_CATALOG", catalog)
    monkeypatch.setattr(provenance, "monotonic", lambda: clock[0])
    monkeypatch.setattr(provenance, "_SLOW_REPORTED", set())
    bundled = replace(registry.DISCOVERY_SOURCES[-1], lookup=catalog.lookup)

    def slow_lookup(_key):
        clock[0] += 0.05
        return None

    slow = replace(bundled, id="slow-regression", lookup=slow_lookup)
    monkeypatch.setattr(registry, "DISCOVERY_SOURCES", (bundled, slow))
    for _ in range(33):
        assert provenance.verified_catalog_station("https://example.org/missing") is None
    warnings = [r.getMessage() for r in caplog.records if "exceeded 20 ms budget" in r.getMessage()]
    assert len(warnings) == 1
    assert "slow-regression" in warnings[0] and "50.0 ms" in warnings[0]
    assert catalog._index is not None


def test_cold_cli_export_has_no_catalog_latency_warning(tmp_path, monkeypatch):
    import os
    import subprocess
    import sys

    path = tmp_path / "fluxtuner.db"
    db.init_db(path)
    with db.connect(path) as conn:
        assert add_favorite_record(conn, {"name": "Owned", "url": "https://example.org/live"})
        conn.commit()
    monkeypatch.delenv("FLUXTUNER_DISCOVERY_DISABLED", raising=False)
    env = dict(os.environ, FLUXTUNER_DATA_DIR=str(tmp_path))
    for number in range(2):
        target = tmp_path / f"export-{number}.m3u"
        result = subprocess.run(
            [sys.executable, "-m", "fluxtuner", "--export-favs-m3u", str(target)],
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        assert result.returncode == 0, result.stderr
        assert not result.stderr
        assert "https://example.org/live" in target.read_text()


def test_lookup_failures_warn_once_without_disabling_callbacks(monkeypatch, caplog):
    from dataclasses import replace

    from fluxtuner.core import discovery_provenance as provenance
    from fluxtuner.core import discovery_registry as registry
    from fluxtuner.core.independent_catalog import IndependentCatalog

    catalog = IndependentCatalog()
    calls = []

    def corrupt():
        if calls.count("bundle") == 0:
            calls.append("bundle")
            raise ValueError("private path")
        raise RuntimeError("private path")

    def fail(_key):
        calls.append("external")
        raise ValueError("private input")

    monkeypatch.setattr(catalog, "prepare_lookup", corrupt)
    monkeypatch.setattr(provenance, "BUNDLED_CATALOG", catalog)
    monkeypatch.setattr(provenance, "_FAILURE_REPORTED", set())
    bundled = replace(registry.DISCOVERY_SOURCES[-1], lookup=catalog.lookup)
    external = replace(bundled, id="external-regression", lookup=fail)
    monkeypatch.setattr(registry, "DISCOVERY_SOURCES", (bundled, external))
    for _ in range(33):
        assert provenance.verified_catalog_station("https://example.org/missing") is None
    assert calls.count("external") == 33
    warnings = [record.getMessage() for record in caplog.records]
    assert sum("repair or reinstall" in msg for msg in warnings) == 1
    assert sum("external-regression unavailable: ValueError" in msg for msg in warnings) == 1
    assert not any("private path" in msg or "private input" in msg for msg in warnings)
