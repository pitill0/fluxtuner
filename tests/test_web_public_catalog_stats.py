# SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC
"""Verified public metadata is not an implicit publication of a user's library."""

from datetime import UTC, datetime, timedelta

from test_web_public_stats_api import create_user, csrf_headers, login, make_client

from fluxtuner.core import db
from fluxtuner.core.public_catalog_stats import observe_radio_browser
from fluxtuner.core.public_stats import public_activity_stats
from fluxtuner.web import catalog_observations


def _record(name="Canonical Radio", url="https://radio.example.com/live"):
    return {"name": name, "url": url, "url_resolved": url, "tags": "jazz"}


def _seed(conn, station, users, days):
    sid = db.upsert_station(conn, station)
    for day in days:
        for user in users:
            conn.execute(
                "INSERT INTO web_public_play_contributions VALUES (?,?,?,?,?)",
                (user, sid, day.isoformat(), 1, day.isoformat() + "T12:00:00+00:00"),
            )
    return sid


def test_catalog_ranking_is_prospective_canonical_and_opt_out(tmp_path, monkeypatch):
    client = make_client(tmp_path, monkeypatch)
    users = [create_user(name) for name in ("alice", "bob", "carol")]
    today = datetime.now(UTC).date()
    old = today - timedelta(days=1)
    monkeypatch.setenv("FLUXTUNER_WEB_CATALOG_STATS_FROM", today.isoformat())
    with db.connect() as conn:
        _seed(conn, _record("Personal nickname"), users, [old])
        conn.commit()
        conn.execute("BEGIN IMMEDIATE")
        observe_radio_browser(conn, [_record()])
        conn.commit()
        assert public_activity_stats(conn)["top_stations"] == []
        _seed(conn, _record("Another private nickname"), users, [today])
        conn.commit()
        assert public_activity_stats(conn)["top_stations"] == [
            {"name": "Canonical Radio", "play_count": 3}
        ]
        assert conn.execute("SELECT count(*) FROM public_station_opt_ins").fetchone()[0] == 0
    csrf = login(client, "alice")
    assert (
        client.put(
            "/api/auth/community-stats", json={"enabled": False}, headers=csrf_headers(csrf)
        ).status_code
        == 200
    )
    assert client.get("/api/public/stats").json()["top_stations"] == []
    with db.connect() as conn:
        assert conn.execute("SELECT count(*) FROM web_public_catalog_stations").fetchone()[0] == 1


def test_catalog_observations_reject_unsafe_and_expired_records(tmp_path, monkeypatch):
    make_client(tmp_path, monkeypatch)
    users = [create_user(name) for name in ("alice", "bob", "carol")]
    today = datetime.now(UTC).date()
    monkeypatch.setenv("FLUXTUNER_WEB_CATALOG_STATS_FROM", today.isoformat())
    with db.connect() as conn:
        _seed(conn, _record(), users, [today])
        conn.commit()
        conn.execute("BEGIN IMMEDIATE")
        observe_radio_browser(conn, [_record()], now=datetime.now(UTC) - timedelta(days=8))
        observe_radio_browser(
            conn,
            [
                _record(url="http://192.168.1.1/radio"),
                _record(url="https://radio.example.com/live?token=secret"),
                _record(url="https://user:pass@radio.example.com/live"),
            ],
        )
        conn.commit()
        assert conn.execute("SELECT count(*) FROM web_public_catalog_stations").fetchone()[0] == 0
        assert public_activity_stats(conn)["top_stations"] == []


def test_only_fresh_server_results_are_observed(tmp_path, monkeypatch):
    make_client(tmp_path, monkeypatch)
    records = [_record()]
    catalog_observations.persist_fresh_results(
        records, {"cache_hit": True, "sources": {"name": {"status": "ok"}}}
    )
    catalog_observations.persist_fresh_results(
        records, {"sources": {"name": {"status": "http_error"}}}
    )
    with db.connect() as conn:
        assert conn.execute("SELECT count(*) FROM web_public_catalog_stations").fetchone()[0] == 0
    catalog_observations.persist_fresh_results(records, {"sources": {"name": {"status": "ok"}}})
    with db.connect() as conn:
        assert (
            conn.execute("SELECT name FROM web_public_catalog_stations").fetchone()[0]
            == "Canonical Radio"
        )


def test_client_stationuuid_is_not_catalog_provenance(tmp_path, monkeypatch):
    client = make_client(tmp_path, monkeypatch)
    users = [create_user(name) for name in ("alice", "bob", "carol")]
    today = datetime.now(UTC).date()
    monkeypatch.setenv("FLUXTUNER_WEB_CATALOG_STATS_FROM", today.isoformat())
    station = {**_record(), "stationuuid": "forged"}
    for username in ("alice", "bob", "carol"):
        csrf = login(client, username)
        assert (
            client.post("/api/history", json=station, headers=csrf_headers(csrf)).status_code == 200
        )
        assert client.post("/api/auth/logout", headers=csrf_headers(csrf)).status_code == 200
    with db.connect() as conn:
        assert len(users) == 3
        assert conn.execute("SELECT count(*) FROM web_public_catalog_stations").fetchone()[0] == 0
        assert public_activity_stats(conn)["top_stations"] == []


def test_catalog_trends_genres_and_complete_comparison(tmp_path, monkeypatch):
    from fluxtuner.core.public_genres import public_popular_genres
    from fluxtuner.core.public_trending import public_station_trends

    make_client(tmp_path, monkeypatch)
    users = [create_user(name) for name in ("alice", "bob", "carol")]
    today = datetime.now(UTC).date()
    end = today - timedelta(days=1)
    monkeypatch.setenv("FLUXTUNER_WEB_CATALOG_STATS_FROM", (end - timedelta(days=13)).isoformat())
    records = [_record(f"Radio {i}", f"https://radio.example.com/{i}") for i in range(3)]
    with db.connect() as conn:
        for record in records:
            _seed(conn, record, users, [end - timedelta(days=i) for i in range(4)])
        conn.commit()
        conn.execute("BEGIN IMMEDIATE")
        observe_radio_browser(conn, records)
        conn.commit()
        assert len(public_station_trends(conn, as_of=end)["stations"]) == 3
        assert public_popular_genres(conn, as_of=end)["genres"] == [{"name": "Jazz"}]
        monkeypatch.setenv(
            "FLUXTUNER_WEB_CATALOG_STATS_FROM", (end - timedelta(days=3)).isoformat()
        )
        assert public_station_trends(conn, as_of=end)["stations"] == []


def test_invalid_opt_in_never_admits_old_automatic_plays(tmp_path, monkeypatch):
    make_client(tmp_path, monkeypatch)
    users = [create_user(name) for name in ("alice", "bob", "carol")]
    today = datetime.now(UTC).date()
    monkeypatch.setenv("FLUXTUNER_WEB_CATALOG_STATS_FROM", today.isoformat())
    station = _record()
    with db.connect() as conn:
        sid = _seed(conn, station, users, [today - timedelta(days=1), today])
        profile = db.ensure_default_profile(conn, user_id=users[0])
        db.add_favorite_record(conn, station, profile_id=profile)
        favorite = conn.execute(
            "SELECT id FROM favorites WHERE station_id=? AND profile_id=?", (sid, profile)
        ).fetchone()[0]
        conn.execute("UPDATE favorites SET station_snapshot_json=NULL WHERE id=?", (favorite,))
        conn.execute("INSERT INTO public_station_opt_ins VALUES (?,?)", (favorite, db.utc_now()))
        conn.commit()
        conn.execute("BEGIN IMMEDIATE")
        observe_radio_browser(conn, [station])
        conn.commit()
        assert public_activity_stats(conn)["top_stations"] == [
            {"name": "Canonical Radio", "play_count": 3}
        ]
        monkeypatch.delenv("FLUXTUNER_WEB_CATALOG_STATS_FROM", raising=False)
        assert public_activity_stats(conn)["top_stations"] == []


def test_web_search_observes_provider_not_local_metadata(tmp_path, monkeypatch):
    from fluxtuner.core import search_service
    from fluxtuner.web import library

    client = make_client(tmp_path, monkeypatch)
    create_user("alice")
    csrf = login(client, "alice")
    canonical = _record()
    private = _record("Personal nickname")
    assert (
        client.post("/api/favorites", json=private, headers=csrf_headers(csrf)).status_code == 200
    )

    def provider(*_args, **_kwargs):
        return [canonical], {"sources": {"name": {"status": "ok"}}, "cache_hit": False}

    monkeypatch.setattr(library, "search_stations_filtered_debug", provider)
    monkeypatch.setattr(search_service, "search_stations_filtered_debug", provider)
    assert client.get("/api/search?q=radio&source=radio-browser").status_code == 200
    with db.connect() as conn:
        assert (
            conn.execute("SELECT name FROM web_public_catalog_stations").fetchone()[0]
            == "Canonical Radio"
        )
        conn.execute("DELETE FROM web_public_catalog_stations")
        conn.commit()
    assert client.get("/api/search?q=radio&source=all").status_code == 200
    with db.connect() as conn:
        assert (
            conn.execute("SELECT name FROM web_public_catalog_stations").fetchone()[0]
            == "Canonical Radio"
        )


def test_observation_capacity_and_expiry_at_read(tmp_path, monkeypatch):
    from fluxtuner.core import public_catalog_stats

    make_client(tmp_path, monkeypatch)
    users = [create_user(name) for name in ("alice", "bob", "carol")]
    today = datetime.now(UTC).date()
    monkeypatch.setenv("FLUXTUNER_WEB_CATALOG_STATS_FROM", today.isoformat())
    monkeypatch.setattr(public_catalog_stats, "MAX_OBSERVATIONS", 2)
    records = [_record(f"Radio {i}", f"https://radio.example.com/{i}") for i in range(3)]
    with db.connect() as conn:
        for record in records:
            _seed(conn, record, users, [today])
        conn.commit()
        conn.execute("BEGIN IMMEDIATE")
        observe_radio_browser(conn, records)
        conn.commit()
        assert conn.execute("SELECT count(*) FROM web_public_catalog_stations").fetchone()[0] == 2
        assert len(public_activity_stats(conn)["top_stations"]) == 2
        conn.execute(
            "UPDATE web_public_catalog_stations SET verified_at=?",
            ((datetime.now(UTC) - timedelta(days=8)).isoformat(),),
        )
        conn.commit()
        assert public_activity_stats(conn)["top_stations"] == []


def test_independent_catalog_uses_verified_lookup(tmp_path, monkeypatch):
    from fluxtuner.core.independent_catalog import BUNDLED_CATALOG
    from fluxtuner.core.public_catalog_stats import safe_public_url

    make_client(tmp_path, monkeypatch)
    users = [create_user(name) for name in ("alice", "bob", "carol")]
    today = datetime.now(UTC).date()
    monkeypatch.setenv("FLUXTUNER_WEB_CATALOG_STATS_FROM", today.isoformat())
    monkeypatch.delenv("FLUXTUNER_DISCOVERY_DISABLED", raising=False)
    station = next(
        item
        for item in BUNDLED_CATALOG.search(limit=5000)
        if all(safe_public_url(item.get(field)) for field in ("url", "url_resolved"))
    )
    with db.connect() as conn:
        _seed(conn, {**station, "name": "Personal nickname"}, users, [today])
        conn.commit()
        assert public_activity_stats(conn)["top_stations"] == [
            {"name": station["name"], "play_count": 3}
        ]
