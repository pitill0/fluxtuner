# SPDX-License-Identifier: MIT
"""User-visible schema upgrade and owner-scoped publication regressions."""

import json
from dataclasses import replace

from fluxtuner.core import db, discovery_registry, favorites, history, manual_playlists
from fluxtuner.core.discovery_registry import DiscoverySource
from fluxtuner.core.favorite_export import resolve_favorite_entries
from fluxtuner.core.local_station_search import search_local_stations
from fluxtuner.core.playlist_export import resolve_playlist_entries
from fluxtuner.core.public_featured import published_station_candidates
from fluxtuner.core.public_station_visibility import set_station_publication
from fluxtuner.core.stations import read_station_snapshot
from fluxtuner.web.security import CSRF_HEADER_NAME


def _legacy_schema(conn):
    conn.execute("ALTER TABLE favorites DROP COLUMN station_snapshot_json")
    conn.execute("ALTER TABLE playlist_stations DROP COLUMN station_snapshot_json")
    conn.execute("PRAGMA user_version = 11")
    conn.commit()


def test_upgrade_preserves_desktop_descriptions_and_playlist_only_members(tmp_path, monkeypatch):
    path = tmp_path / "fluxtuner.db"
    monkeypatch.setattr(db, "DB_FILE", path)
    monkeypatch.setattr(favorites, "FAVORITES_FILE", tmp_path / "favorites.json")
    monkeypatch.setattr(favorites, "LEGACY_FAVORITES_FILE", tmp_path / "old-favorites.json")
    monkeypatch.setattr(manual_playlists, "PLAYLISTS_FILE", tmp_path / "playlists.json")
    monkeypatch.setattr(manual_playlists, "LEGACY_PLAYLISTS_FILE", tmp_path / "old-playlists.json")
    db.init_db(path)
    station = {
        "name": "Radio Paradise",
        "url": "https://radio.example/live",
        "tags": "jazz",
        "codec": "AAC",
        "bitrate": 320,
    }
    playlist_only = {"name": "Local FM", "url": "http://192.168.1.20/live", "codec": "MP3"}
    with db.connect(path) as conn:
        profile = db.ensure_default_profile(conn)
        user = db.ensure_default_user(conn)
        db.add_favorite_record(conn, station, profile)
        db.add_station_to_playlist_record(conn, "Morning", station, profile)
        db.add_station_to_playlist_record(conn, "Morning", playlist_only, profile)
        _legacy_schema(conn)
    db.init_db(path)
    db.init_db(path)
    with db.connect(path) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == db.CURRENT_SCHEMA_VERSION
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert not conn.execute("PRAGMA foreign_key_check").fetchall()
        saved = favorites.list_favorites(conn, profile)[0]
        assert (saved["name"], saved["tags"], saved["codec"], saved["bitrate"]) == (
            "Radio Paradise",
            "jazz",
            "AAC",
            320,
        )
        assert (
            search_local_stations(conn, profile_id=profile, query="jazz")[0]["name"]
            == "Radio Paradise"
        )
        assert [
            x.name for x in resolve_favorite_entries(conn, user_id=user, profile_id=profile)
        ] == ["Radio Paradise"]
        assert [
            x.name
            for x in resolve_playlist_entries(
                conn, user_id=user, profile_id=profile, playlist_name="Morning"
            )
        ] == ["Radio Paradise", "Local FM"]
    assert [x["name"] for x in manual_playlists.get_playlist_stations("Morning")] == [
        "Radio Paradise",
        "Local FM",
    ]


def test_upgrade_rejects_web_history_echo_and_shared_first_writer(web_library):
    client, users = web_library
    key = "https://radio.example/shared"
    with db.connect() as conn:
        alice, bob = users["alice"][1], users["bob"][1]
        db.add_favorite_record(
            conn, {"name": "Private Alice", "url": key, "_web_untrusted": True}, alice
        )
        db.add_favorite_record(conn, {"name": "Bob Jazz", "url": key, "_web_untrusted": True}, bob)
        history.add_history_record(
            conn,
            {
                "name": "Private Alice",
                "url": key,
                "tags": "jazz",
                "homepage": "https://evil.example/login",
                "_web_untrusted": True,
            },
            profile_id=bob,
        )
        db.add_station_to_playlist_record(
            conn, "Mix", {"name": "Bob Jazz", "url": key, "_web_untrusted": True}, bob
        )
        station_id = conn.execute(
            "SELECT id FROM stations WHERE station_key = ?", (key,)
        ).fetchone()[0]
        # Emulate old publication consent before the snapshot columns existed.
        conn.execute(
            "INSERT INTO public_station_opt_ins(favorite_id,published_at) SELECT id,? FROM favorites",
            (db.utc_now(),),
        )
        _legacy_schema(conn)
    db.init_db()
    with db.connect() as conn:
        assert favorites.list_favorites(conn, alice)[0]["name"] == "Unknown station"
        saved = favorites.list_favorites(conn, bob)[0]
        assert saved["name"] == "Unknown station"
        assert saved["description_missing"] and saved["publication_revoked"]
        assert not saved.get("homepage")
        assert search_local_stations(conn, profile_id=bob, query="jazz") == []
        assert published_station_candidates(conn) == []
        assert conn.execute("SELECT COUNT(*) FROM public_station_opt_ins").fetchone()[0] == 0
        assert favorites.edit_favorite_description(conn, bob, station_id, "Bob Jazz", "")
        assert not favorites.edit_favorite_description(conn, bob, station_id, "Bob Jazz", "")
        set_station_publication(
            conn, user_id=users["bob"][0], profile_id=bob, station_id=station_id, published=True
        )
        assert [x["name"] for x in published_station_candidates(conn)] == ["Bob Jazz"]
        assert not favorites.list_favorites(conn, bob)[0]["publication_revoked"]
        conn.commit()
    headers = {
        CSRF_HEADER_NAME: client.post(
            "/api/auth/login",
            json={"username": "alice", "password": "correct horse battery staple"},
        ).json()["csrf_token"]
    }
    payload = client.get("/api/favorites").json()
    assert payload["description_review_count"] == 1
    assert payload["stations"][0]["description_missing"] is True
    assert "unverified_history_name" not in payload["stations"][0]
    assert (
        client.put(
            f"/api/stations/{station_id}/publication", json={"published": True}, headers=headers
        ).status_code
        == 409
    )
    restored = client.post(
        "/api/stations/custom", json={"name": "Alice confirmed", "url": key}, headers=headers
    )
    assert restored.status_code == 200 and restored.json()["added"] is True
    assert client.get("/api/favorites").json()["stations"][0]["name"] == "Alice confirmed"
    assert client.get("/api/favorites").json()["stations"][0]["publication_eligible"] is True
    assert (
        client.put(
            f"/api/stations/{station_id}/publication", json={"published": True}, headers=headers
        ).status_code
        == 200
    )
    response = client.put(
        f"/api/favorites/{station_id}/description",
        json={"name": "Alice corrected", "homepage": "https://alice.example"},
        headers=headers,
    )
    assert response.status_code == 200 and response.json()["changed"] is True
    saved = client.get("/api/favorites").json()["stations"][0]
    assert saved["name"] == "Alice corrected" and not saved["published"]
    assert saved["homepage"] == "https://alice.example"
    with db.connect() as conn:
        assert favorites.list_favorites(conn, bob)[0]["name"] == "Bob Jazz"
        assert conn.execute("SELECT COUNT(*) FROM favorites").fetchone()[0] == 2


def test_first_writer_cannot_block_other_publishers(web_library):
    client, users = web_library
    key = "https://radio.example/shared"
    with db.connect() as conn:
        mallory = db.get_or_create_user(conn, "mallory", password_hash="fixture")
        profile = db.ensure_default_profile(conn, user_id=mallory)
        db.add_favorite_record(
            conn,
            {
                "name": "Poison",
                "url": "https://user:pw@evil.example/x?track=1",
                "url_resolved": key,
                "_web_untrusted": True,
            },
            profile,
        )
        station_id = conn.execute(
            "SELECT id FROM stations WHERE station_key = ?", (key,)
        ).fetchone()[0]
        conn.commit()
    for username in ("alice", "bob"):
        headers = {
            CSRF_HEADER_NAME: client.post(
                "/api/auth/login",
                json={"username": username, "password": "correct horse battery staple"},
            ).json()["csrf_token"]
        }
        assert (
            client.post(
                "/api/favorites", json={"name": username, "url": key}, headers=headers
            ).status_code
            == 200
        )
        assert client.get("/api/favorites").json()["stations"][0]["publication_eligible"] is True
        assert (
            client.put(
                f"/api/stations/{station_id}/publication", json={"published": True}, headers=headers
            ).status_code
            == 200
        )
    with db.connect() as conn:
        assert [x["name"] for x in published_station_candidates(conn)] == ["alice"]
        set_station_publication(
            conn,
            user_id=users["alice"][0],
            profile_id=users["alice"][1],
            station_id=station_id,
            published=False,
        )
        assert [x["name"] for x in published_station_candidates(conn)] == ["bob"]
        assert (
            conn.execute("SELECT url FROM stations WHERE id = ?", (station_id,))
            .fetchone()[0]
            .startswith("https://user:pw@")
        )


def test_catalog_preserves_private_supplements_and_snapshot_types(tmp_path, monkeypatch):
    key = "https://radio.example/shared"
    source: DiscoverySource = next(s for s in discovery_registry.DISCOVERY_SOURCES if s.lookup)
    monkeypatch.setattr(
        discovery_registry,
        "DISCOVERY_SOURCES",
        (
            replace(
                source,
                lookup=lambda _: {
                    "name": "Canonical",
                    "url": key,
                    "tags": "catalog",
                    "codec": "MP3",
                },
            ),
        ),
    )
    path = tmp_path / "library.db"
    db.init_db(path)
    with db.connect(path) as conn:
        profile = db.ensure_default_profile(conn)
        db.add_favorite_record(
            conn,
            {
                "name": "Owner",
                "url": key,
                "tags": "mine",
                "homepage": "https://mine.example",
                "codec": "AAC",
                "bitrate": 128,
            },
            profile,
        )
        item = favorites.list_favorites(conn, profile)[0]
        assert (item["name"], item["tags"], item["homepage"], item["codec"], item["bitrate"]) == (
            "Canonical",
            "catalog,mine",
            "https://mine.example",
            "MP3",
            128,
        )
        assert (
            search_local_stations(conn, profile_id=profile, query="mine")[0]["name"] == "Canonical"
        )
        monkeypatch.setattr(discovery_registry, "DISCOVERY_SOURCES", ())
        assert favorites.list_favorites(conn, profile)[0]["name"] == "Owner"
    normalized = read_station_snapshot(
        json.dumps(
            {
                "url": key,
                "name": 42,
                "tags": ["jazz", 7],
                "bitrate": "abc",
                "homepage": [],
                "catalog_memberships": ["fake"],
            }
        ),
        key,
    )
    assert normalized is not None
    assert normalized["name"] == "Unknown station"
    assert normalized["tags"] == "jazz"
    assert normalized["bitrate"] == 0
    assert normalized["homepage"] == ""
    assert "catalog_memberships" not in normalized


def test_upgrade_revokes_consent_even_when_history_matches_shared_row(tmp_path):
    path = tmp_path / "library.db"
    db.init_db(path)
    station = {"name": "Consented Jazz", "url": "https://jazz.example/live", "tags": "jazz"}
    with db.connect(path) as conn:
        user = db.get_or_create_user(conn, "owner", password_hash="fixture")
        profile = db.ensure_default_profile(conn, user_id=user)
        db.add_favorite_record(conn, station, profile)
        history.add_history_record(conn, station, profile_id=profile)
        station_id = conn.execute("SELECT id FROM stations").fetchone()[0]
        set_station_publication(
            conn, user_id=user, profile_id=profile, station_id=station_id, published=True
        )
        _legacy_schema(conn)
    db.init_db(path)
    with db.connect(path) as conn:
        assert published_station_candidates(conn) == []
        saved = favorites.list_favorites(conn, profile)[0]
        assert saved["description_missing"] and saved["publication_revoked"]


def test_history_suggestion_is_private_untrusted_and_never_automatically_saved(web_library):
    from fluxtuner.core.profiles import get_or_create_profile
    from fluxtuner.web import library

    client, users = web_library
    key = "https://radio.example/same-stream"
    alice, bob = users["alice"][1], users["bob"][1]
    with db.connect() as conn:
        other = get_or_create_profile(conn, "other", user_id=users["bob"][0])
        for profile in (alice, bob, other):
            db.add_favorite_record(conn, {"name": "Unknown station", "url": key}, profile)
        history.add_history_record(
            conn,
            {
                "name": "Mallory echo <img src=x>",
                "url": key,
                "homepage": "https://evil.example/login",
            },
            profile_id=bob,
        )
        history.add_history_record(conn, {"name": "Alice private", "url": key}, profile_id=alice)
        history.add_history_record(
            conn, {"name": "Wrong identity", "url": key + "/"}, profile_id=other
        )
        _legacy_schema(conn)
    db.init_db()
    headers = {
        CSRF_HEADER_NAME: client.post(
            "/api/auth/login",
            json={"username": "bob", "password": "correct horse battery staple"},
        ).json()["csrf_token"]
    }
    assert client.get("/api/dashboard").json()["user"]["description_review_count"] == 1
    for _ in range(2):
        data = client.get("/api/favorites").json()
        assert data["description_review_count"] == 1
        row = data["stations"][0]
        assert row["unverified_history_name"] == "Mallory echo <img src=x>"
        assert row["name"] == "Unknown station" and row["owner_name"] in ("", "Unknown station")
        assert not row["homepage"] and not row["published"] and not row["publication_eligible"]
        assert "evil.example" not in str(row) and "Alice private" not in str(row)
    # Reproduce the actual card playback before restoring the description.
    card = {k: v for k, v in row.items() if k != "unverified_history_name"}
    for _ in range(2):
        response = client.post("/api/history", json=card, headers=headers)
        assert response.status_code == 200
        current = client.get("/api/favorites").json()["stations"][0]
        assert current["unverified_history_name"] == "Mallory echo <img src=x>"
        assert current["description_missing"] and not current["published"]
        assert not current["homepage"]
    played = client.get("/api/history").json()["stations"][0]
    assert played["name"] == "Mallory echo <img src=x>"
    assert played["play_count"] == 3 and not played.get("homepage")
    other_data = library.favorites_payload(user_id=users["bob"][0], profile_name="other")
    assert "unverified_history_name" not in other_data["stations"][0]
    assert (
        library.favorites_payload(user_id=users["alice"][0], profile_name="default")["stations"][0][
            "unverified_history_name"
        ]
        == "Alice private"
    )
    assert "Mallory echo" not in client.get("/api/favorites/export/m3u").text
    with db.connect() as conn:
        assert not search_local_stations(conn, profile_id=bob, query="Mallory echo")
        assert not published_station_candidates(conn)
        assert favorites.list_favorites(conn, bob)[0]["description_missing"]
    response = client.put(
        f"/api/favorites/{row['station_id']}/description",
        json={"name": "Reviewed by Bob", "homepage": ""},
        headers=headers,
    )
    assert response.status_code == 200 and response.json()["changed"]
    data = client.get("/api/favorites").json()
    assert not data.get("description_review_count")
    assert not client.get("/api/dashboard").json()["user"].get("description_review_count")
    assert data["stations"][0]["name"] == "Reviewed by Bob"
    assert "unverified_history_name" not in data["stations"][0]
    assert not data["stations"][0]["published"]
    assert (
        library.favorites_payload(user_id=users["alice"][0], profile_name="default")[
            "description_review_count"
        ]
        == 1
    )


def test_playlist_history_hint_remains_private_and_display_only(web_library):
    from fluxtuner.web import library

    client, users = web_library
    key = "https://radio.example/private-history"
    no_hint = "https://radio.example/no-history"
    known = "https://radio.example/known"
    for user in ("alice", "bob"):
        profile = users[user][1]
        with db.connect() as conn:
            for name, url in (("Unknown station", key), ("Unknown station", no_hint)):
                db.add_station_to_playlist_record(conn, "Mix", {"name": name, "url": url}, profile)
            db.add_station_to_playlist_record(
                conn, "Mix", {"name": "Owner FM", "url": known}, profile
            )
            history.add_history_record(
                conn,
                {"name": f"{user} private", "url": key, "homepage": "https://private.example"},
                profile_id=profile,
            )
            history.add_history_record(
                conn, {"name": "Not owner FM", "url": known}, profile_id=profile
            )
            conn.commit()
    client.post(
        "/api/auth/login",
        json={"username": "bob", "password": "correct horse battery staple"},
    )
    payload = client.get("/api/playlists/Mix/stations").json()
    rows = {row["url"]: row for row in payload["stations"]}
    assert rows[key]["name"] == "Unknown station"
    assert rows[key]["unverified_history_name"] == "bob private"
    assert not rows[key]["homepage"]
    assert "unverified_history_name" not in rows[no_hint]
    assert rows[known]["name"] == "Owner FM"
    assert "unverified_history_name" not in rows[known]
    assert "alice private" not in str(payload)
    alice = library.playlist_stations_payload("Mix", user_id=users["alice"][0], profile_name=None)
    assert alice["stations"][0]["unverified_history_name"] == "alice private"
    with db.connect() as conn:
        assert not published_station_candidates(conn)
        entries = resolve_playlist_entries(
            conn, user_id=users["bob"][0], profile_id=users["bob"][1], playlist_name="Mix"
        )
        assert all("private" not in entry.name for entry in entries)


def test_old_history_labels_survive_new_plays_and_reject_invalid_names(web_library):
    from fluxtuner.web import library

    client, users = web_library
    bob = users["bob"][1]
    old = "https://radio.example/old?tracking=1"
    playlist_only = "https://radio.example/playlist-only-old"
    invalid = {
        "https://radio.example/placeholder": "Unknown",
        "https://radio.example/credential": "https://private.example/live?token=secret",
    }
    with db.connect() as conn:
        for key in (old, *invalid):
            db.add_favorite_record(conn, {"name": "Unknown station", "url": key}, bob)
        for key in (old, playlist_only, *invalid):
            db.add_station_to_playlist_record(
                conn, "Mix", {"name": "Unknown station", "url": key}, bob
            )
        for key, name in (
            (old, "Old heard"),
            (playlist_only, "Old playlist heard"),
            *invalid.items(),
        ):
            history.add_history_record(
                conn,
                {"name": name, "url": key},
                profile_id=bob,
                played_at="2025-01-01T00:00:00+00:00",
            )
        for i in range(120):
            history.add_history_record(
                conn,
                {"name": f"Recent {i}", "url": f"https://new.example/{i}"},
                profile_id=bob,
                played_at="2026-01-01T00:00:00+00:00",
            )
        conn.commit()
    client.post(
        "/api/auth/login",
        json={"username": "bob", "password": "correct horse battery staple"},
    )
    recent = library.history_payload(user_id=users["bob"][0], profile_name=None, limit=100)
    assert all(row["url"] != old for row in recent["stations"])
    fav = {row["url"]: row for row in client.get("/api/favorites").json()["stations"]}
    playlist = {
        row["url"]: row for row in client.get("/api/playlists/Mix/stations").json()["stations"]
    }
    assert fav[old]["unverified_history_name"] == "Old heard"
    assert playlist[old]["unverified_history_name"] == "Old heard"
    assert playlist[playlist_only]["unverified_history_name"] == "Old playlist heard"
    assert fav[old]["description_missing"] and not fav[old]["url_publishable"]
    assert not fav[old]["publication_eligible"] and not fav[old]["published"]
    for key in invalid:
        assert "unverified_history_name" not in fav[key]
        assert "unverified_history_name" not in playlist[key]
    entries = client.get("/api/library/description-recovery").json()["entries"]
    review = {row["station_key"]: row for row in entries}
    assert review[old]["suggested_name"] == "Old heard"
    assert review[playlist_only]["suggested_name"] == "Old playlist heard"
    assert all(review[key]["suggested_name"] is None for key in invalid)


def test_history_label_coverage_at_scale(web_library):
    from time import perf_counter

    from fluxtuner.core.stations import favorite_station_snapshot
    from fluxtuner.web import library

    _, users = web_library
    uid, profile = users["bob"]
    count = 3002
    with db.connect() as conn:
        for i in range(count):
            key = f"https://scale.example/{i}"
            db.add_favorite_record(conn, {"name": "Unknown station", "url": key}, profile)
            history.add_history_record(conn, {"name": f"Heard {i}", "url": key}, profile_id=profile)
        # A foreign history observation must never supply a label.
        history.add_history_record(
            conn,
            {"name": "Other profile", "url": "https://scale.example/0"},
            profile_id=users["alice"][1],
        )
        conn.commit()
        original = conn.execute(
            "SELECT id, station_snapshot_json FROM favorites ORDER BY id"
        ).fetchall()
        # Explicitly exercise corrupted identity in a historical snapshot.
        conn.execute(
            """UPDATE history_entries SET station_snapshot_json=? WHERE profile_id=?
            AND station_id=(SELECT id FROM stations WHERE station_key=?)""",
            (
                favorite_station_snapshot(
                    {"name": "Wrong identity", "url": "https://wrong.example"}
                ),
                profile,
                "https://scale.example/0",
            ),
        )
        conn.commit()
        history_before = conn.execute("SELECT * FROM history_entries ORDER BY id").fetchall()
    started = perf_counter()
    payload = library.favorites_payload(user_id=uid, profile_name=None)
    elapsed = perf_counter() - started
    rows = {row["url"]: row for row in payload["stations"]}
    assert len(rows) == count
    assert "unverified_history_name" not in rows["https://scale.example/0"]
    assert all(
        rows[f"https://scale.example/{i}"]["unverified_history_name"] == f"Heard {i}"
        for i in range(1, count)
    )
    assert all(
        row["description_missing"] and not row["publication_eligible"] for row in rows.values()
    )
    with db.connect() as conn:
        current = conn.execute(
            "SELECT id, station_snapshot_json FROM favorites ORDER BY id"
        ).fetchall()
        assert current == original
        assert (
            conn.execute("SELECT * FROM history_entries ORDER BY id").fetchall() == history_before
        )
    print(
        f"PASS scale: {count - 1}/{count} valid labels; "
        f"one mismatched identity rejected; {elapsed:.3f}s"
    )
