# SPDX-License-Identifier: MIT
"""Bulk legacy description review must never turn shared metadata into ownership."""

from fluxtuner.core import db, favorites, history
from fluxtuner.core import description_recovery as recovery
from fluxtuner.core.profiles import get_or_create_profile
from fluxtuner.core.stations import favorite_station_snapshot, read_station_snapshot
from fluxtuner.web.security import CSRF_HEADER_NAME

ENDPOINT = "/api/library/description-recovery"
PASSWORD = "correct horse battery staple"


def _login(client, username):
    response = client.post("/api/auth/login", json={"username": username, "password": PASSWORD})
    assert response.status_code == 200
    return {CSRF_HEADER_NAME: response.json()["csrf_token"]}


def _entry(row, name):
    return {"station_id": row["station_id"], "station_key": row["station_key"], "name": name}


def _legacy(conn):
    conn.execute("ALTER TABLE favorites DROP COLUMN station_snapshot_json")
    conn.execute("ALTER TABLE playlist_stations DROP COLUMN station_snapshot_json")
    conn.execute("PRAGMA user_version=11")
    conn.commit()


def test_legacy_bulk_review_across_favorites_and_playlists(web_library, monkeypatch):
    client, users = web_library
    alice, bob = users["alice"][1], users["bob"][1]
    key = "https://shared.example/live"
    only = "https://playlist.example/live"
    other = "https://alice.example/private"
    monkeypatch.setattr(recovery, "verified_catalog_station", lambda _key: None)
    with db.connect() as conn:
        db.add_favorite_record(conn, {"name": "Alice private", "url": key}, alice)
        db.add_favorite_record(conn, {"name": "Bob original", "url": key}, bob)
        for playlist in ("Mix", "Evening"):
            db.add_station_to_playlist_record(
                conn, playlist, {"name": "Bob original", "url": key}, bob
            )
        db.add_station_to_playlist_record(
            conn, "Mix", {"name": "Playlist original", "url": only}, bob
        )
        db.add_favorite_record(conn, {"name": "Only Alice", "url": other}, alice)
        history.add_history_record(
            conn,
            {
                "name": "Echo <img src=x>",
                "url": key,
                "homepage": "https://secret.example",
                "tags": "private",
            },
            profile_id=bob,
        )
        history.add_history_record(conn, {"name": "Alice history", "url": key}, profile_id=alice)
        conn.execute("UPDATE favorites SET custom_name='Alice custom' WHERE profile_id=?", (alice,))
        _legacy(conn)
    db.init_db()
    headers = _login(client, "bob")
    first = client.get(ENDPOINT)
    assert first.status_code == 200
    assert first.headers["cache-control"] == "no-store"
    data = first.json()
    assert data["profile_id"] == bob
    rows = {r["station_key"]: r for r in data["entries"]}
    assert set(rows) == {key, only}
    assert rows[key]["favorite"] is True and rows[key]["playlist_entries"] == 2
    assert rows[key]["suggested_name"] == "Echo <img src=x>"
    assert rows[key]["suggestion_source"] == "history"
    assert rows[only]["favorite"] is False and rows[only]["playlist_entries"] == 1
    assert rows[only]["suggested_name"] is None
    assert not any(
        secret in first.text
        for secret in (
            "Alice private",
            "Alice history",
            "Alice custom",
            other,
            "secret.example",
            "Bob original",
            "Playlist original",
        )
    )
    with db.connect() as conn:
        assert favorites.list_favorites(conn, bob)[0]["description_missing"]
        # Save an independently valid playlist snapshot after preview. It must win
        # over a stale bulk review, even though it refers to the same station.
        conn.execute(
            "UPDATE playlist_stations SET station_snapshot_json=? WHERE playlist_id IN "
            "(SELECT id FROM playlists WHERE profile_id=? AND name='Evening')",
            (
                favorite_station_snapshot(
                    {"name": "Newer playlist name", "url": key, "tags": "jazz"}
                ),
                bob,
            ),
        )
        conn.execute("UPDATE favorites SET publication_revoked=1 WHERE profile_id=?", (bob,))
        conn.commit()
        before = conn.execute(
            "SELECT id,profile_id,station_id,custom_name,favorite_tags_json,created_at FROM favorites ORDER BY id"
        ).fetchall()
        before_playlists = conn.execute(
            "SELECT id,playlist_id,station_id,position,created_at FROM playlist_stations ORDER BY id"
        ).fetchall()
        history_before = conn.execute("SELECT * FROM history_entries ORDER BY id").fetchall()
        shared_before = conn.execute("SELECT * FROM stations ORDER BY id").fetchall()
    payload = {
        "profile_id": bob,
        "entries": [_entry(rows[key], "Bob confirmed"), _entry(rows[only], "Playlist confirmed")],
    }
    assert client.put(ENDPOINT, json=payload).status_code == 403
    response = client.put(ENDPOINT, json=payload, headers=headers)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["status"] == "ok"
    assert result["favorites_restored"] == 1
    assert result["playlist_entries_restored"] == 2
    assert result["results"][0] == {
        "index": 0,
        "station_id": rows[key]["station_id"],
        "applied": {"favorites": 1, "playlist_entries": 1},
        "skipped_now_valid": {"favorites": 0, "playlist_entries": 1},
        "skipped_unrecoverable": {"favorites": 0, "playlist_entries": 0},
    }
    replay = client.put(ENDPOINT, json=payload, headers=headers).json()
    assert replay["status"] == "ok"
    assert replay["favorites_restored"] == replay["playlist_entries_restored"] == 0
    assert all(r["applied"] == {"favorites": 0, "playlist_entries": 0} for r in replay["results"])
    assert replay["results"][0]["skipped_now_valid"] == {"favorites": 1, "playlist_entries": 2}
    assert client.get(ENDPOINT).json()["entries"] == []
    saved = client.get("/api/favorites").json()["stations"][0]
    assert (
        saved["name"] == "Bob confirmed" and not saved["published"] and saved["publication_revoked"]
    )
    assert not saved["homepage"] and not saved["tags"]
    with db.connect() as conn:
        assert (
            before
            == conn.execute(
                "SELECT id,profile_id,station_id,custom_name,favorite_tags_json,created_at FROM favorites ORDER BY id"
            ).fetchall()
        )
        assert (
            before_playlists
            == conn.execute(
                "SELECT id,playlist_id,station_id,position,created_at FROM playlist_stations ORDER BY id"
            ).fetchall()
        )
        assert (
            history_before == conn.execute("SELECT * FROM history_entries ORDER BY id").fetchall()
        )
        assert shared_before == conn.execute("SELECT * FROM stations ORDER BY id").fetchall()
        assert conn.execute("SELECT COUNT(*) FROM public_station_opt_ins").fetchone()[0] == 0
        assert all(r["description_missing"] for r in favorites.list_favorites(conn, alice))
        snapshots = {
            (r["name"], r["station_key"]): read_station_snapshot(
                r["station_snapshot_json"], r["station_key"]
            )
            for r in conn.execute(
                "SELECT p.name,s.station_key,ps.station_snapshot_json FROM playlist_stations ps JOIN playlists p ON p.id=ps.playlist_id JOIN stations s ON s.id=ps.station_id WHERE p.profile_id=?",
                (bob,),
            )
        }
        assert snapshots[("Evening", key)]["name"] == "Newer playlist name"
        assert snapshots[("Evening", key)]["tags"] == "jazz"
        assert snapshots[("Mix", key)]["name"] == "Bob confirmed"
        assert snapshots[("Mix", only)]["name"] == "Playlist confirmed"
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert not conn.execute("PRAGMA foreign_key_check").fetchall()
    assert {s["name"] for s in client.get("/api/playlists/Mix/stations").json()["stations"]} == {
        "Bob confirmed",
        "Playlist confirmed",
    }
    assert client.get("/api/playlists/Mix/export/m3u").status_code == 200


def test_review_rejects_foreign_stale_and_invalid_entries_atomically(web_library, monkeypatch):
    client, users = web_library
    alice, bob = users["alice"][1], users["bob"][1]
    monkeypatch.setattr(recovery, "verified_catalog_station", lambda _key: None)
    with db.connect() as conn:
        other = get_or_create_profile(conn, "other", user_id=users["bob"][0])
        for owner, key in ((alice, "alice"), (bob, "bob"), (other, "other")):
            db.add_favorite_record(
                conn, {"name": "Unknown station", "url": f"https://{key}.example/live"}, owner
            )
        conn.commit()
        foreign = conn.execute(
            "SELECT station_id FROM favorites WHERE profile_id=?", (alice,)
        ).fetchone()[0]
    assert client.get(ENDPOINT).status_code == 401
    assert client.put(ENDPOINT, json={}).status_code == 401
    headers = _login(client, "bob")
    current = client.get(ENDPOINT).json()["entries"]
    assert len(current) == 1
    other_row = client.get(ENDPOINT + "?profile=other").json()["entries"][0]
    good = _entry(current[0], "Confirmed")
    foreign_entry = {
        "station_id": foreign,
        "station_key": "https://alice.example/live",
        "name": "Wrong",
    }
    for invalid in (foreign_entry, _entry(other_row, "Wrong"), {**good, "station_id": 9999}):
        assert (
            client.put(
                ENDPOINT, json={"profile_id": bob, "entries": [good, invalid]}, headers=headers
            ).status_code
            == 404
        )
        assert client.get(ENDPOINT).json()["entries"] == current
    assert (
        client.put(
            ENDPOINT,
            json={
                "profile_id": bob,
                "entries": [{**good, "station_key": "https://wrong.example/live"}],
            },
            headers=headers,
        ).status_code
        == 404
    )
    for entries in (
        [],
        [good, good],
        [{**good, "name": "Unknown station"}],
        [{**good, "name": " UNKNOWN "}],
        [{**good, "name": "N/A"}],
        [{**good, "name": "HTTPS://private.example/live?token=secret"}],
        [{**good, "name": "bad\nname"}],
        [{**good, "homepage": "https://secret.example"}],
        [{**good, "station_id": True}],
        [good] * 101,
    ):
        assert (
            client.put(
                ENDPOINT, json={"profile_id": bob, "entries": entries}, headers=headers
            ).status_code
            == 400
        )
    assert (
        client.put(
            ENDPOINT, json={"profile_id": other, "entries": [good]}, headers=headers
        ).status_code
        == 400
    )
    assert client.get(ENDPOINT + "?profile=missing").status_code == 404
    assert client.get(ENDPOINT).json()["entries"] == current
    assert (
        client.put(
            ENDPOINT, json={"profile_id": bob, "entries": [good]}, headers=headers
        ).status_code
        == 200
    )
    assert len(client.get(ENDPOINT + "?profile=other").json()["entries"]) == 1


def test_review_preserves_placeholder_fields_and_skips_corrupt_snapshots(web_library, monkeypatch):
    client, users = web_library
    bob = users["bob"][1]
    key = "https://placeholder.example/live"
    bad = "https://damaged.example/live"
    monkeypatch.setattr(recovery, "verified_catalog_station", lambda _key: None)
    with db.connect() as conn:
        db.add_favorite_record(
            conn,
            {
                "name": "Unknown station",
                "url": key,
                "homepage": "https://owner.example",
                "codec": "AAC",
                "bitrate": 128,
            },
            bob,
        )
        db.add_favorite_record(conn, {"name": "Unknown station", "url": bad}, bob)
        conn.execute(
            "UPDATE favorites SET station_snapshot_json='broken' WHERE station_id=(SELECT id FROM stations WHERE station_key=?)",
            (bad,),
        )
        conn.commit()
    headers = _login(client, "bob")
    rows = client.get(ENDPOINT).json()["entries"]
    assert [r["station_key"] for r in rows] == [key]
    result = client.put(
        ENDPOINT,
        json={"profile_id": bob, "entries": [_entry(rows[0], "Recovered name")]},
        headers=headers,
    )
    assert result.status_code == 200
    with db.connect() as conn:
        snapshot = next(s for s in favorites.list_favorites(conn, bob) if s["url"] == key)
        assert snapshot["name"] == "Recovered name"
        assert snapshot["homepage"] == "https://owner.example"
        assert snapshot["codec"] == "AAC" and snapshot["bitrate"] == 128
        assert (
            conn.execute(
                "SELECT station_snapshot_json FROM favorites WHERE station_id=(SELECT id FROM stations WHERE station_key=?)",
                (bad,),
            ).fetchone()[0]
            == "broken"
        )


def test_review_pagination_and_verified_suggestion_sources(web_library, monkeypatch):
    client, users = web_library
    bob = users["bob"][1]
    monkeypatch.setattr(recovery, "MAX_REVIEW_ENTRIES", 2)
    monkeypatch.setattr(
        recovery,
        "verified_catalog_station",
        lambda key: {"name": "Public FM"} if key.endswith("/public") else None,
    )
    with db.connect() as conn:
        for path in ("public", "owner", "conflict", "none"):
            key = "https://radio.example/" + path
            db.add_favorite_record(conn, {"name": "Unknown station", "url": key}, bob)
        for playlist, name in (
            ("Own", "Owner FM"),
            ("Conflict one", "First"),
            ("Conflict two", "Second"),
        ):
            path = "owner" if playlist == "Own" else "conflict"
            db.add_station_to_playlist_record(
                conn, playlist, {"name": name, "url": "https://radio.example/" + path}, bob
            )
        conn.commit()
    _login(client, "bob")
    page = client.get(ENDPOINT).json()
    assert len(page["entries"]) == 2 and page["next_after"] is not None
    assert [(r["suggestion_source"], r["suggested_name"]) for r in page["entries"]] == [
        ("public_catalog", "Public FM"),
        ("owner", "Owner FM"),
    ]
    next_page = client.get(ENDPOINT + f"?after={page['next_after']}").json()
    assert len(next_page["entries"]) == 2 and next_page["next_after"] is None
    assert [r["suggested_name"] for r in next_page["entries"]] == [None, None]


def test_subscribed_catalog_hints_require_exact_identity_and_profile(web_library, monkeypatch):
    client, users = web_library
    alice, bob = users["alice"][1], users["bob"][1]
    key = "https://shared.example/stream"
    monkeypatch.setattr(recovery, "verified_catalog_station", lambda _key: None)
    with db.connect() as conn:
        db.add_favorite_record(conn, {"name": "Unknown station", "url": key}, bob)
        now = db.utc_now()
        for profile, name, stream in ((alice, "Alice catalog", key), (bob, "Wrong URL", key + "/")):
            source = conn.execute(
                "INSERT INTO station_sources(profile_id,kind,source_ref,created_at,updated_at) VALUES(?,'remote_collection','fixture',?,?)",
                (profile, now, now),
            ).lastrowid
            conn.execute(
                "INSERT INTO remote_catalog_subscriptions(source_id,profile_id,catalog_url,created_at) VALUES(?,?,?,?)",
                (source, profile, f"https://catalog.example/{profile}", now),
            )
            conn.execute(
                "INSERT INTO remote_catalog_entries(source_id,stream_url,name,position) VALUES(?,?,?,0)",
                (source, stream, name),
            )
        conn.commit()
    _login(client, "bob")
    row = client.get(ENDPOINT).json()["entries"][0]
    assert row["suggested_name"] is None
    with db.connect() as conn:
        conn.execute(
            "UPDATE remote_catalog_entries SET stream_url=?, name='Bob catalog' WHERE source_id IN (SELECT source_id FROM remote_catalog_subscriptions WHERE profile_id=?)",
            (key, bob),
        )
        conn.commit()
    row = client.get(ENDPOINT).json()["entries"][0]
    assert row["suggested_name"] == "Bob catalog"
    assert row["suggestion_source"] == "own_catalog"


def test_batch_row_errors_are_atomic_and_do_not_disclose_membership(web_library, monkeypatch):
    client, users = web_library
    bob = users["bob"][1]
    alice = users["alice"][1]
    monkeypatch.setattr(recovery, "verified_catalog_station", lambda _key: None)
    with db.connect() as conn:
        for path in ("one", "two"):
            db.add_favorite_record(
                conn, {"name": "Unknown station", "url": f"https://row.example/{path}"}, bob
            )
        db.add_favorite_record(
            conn, {"name": "Unknown station", "url": "https://foreign.example/live"}, alice
        )
        conn.commit()
        foreign = conn.execute(
            "SELECT station_id FROM favorites WHERE profile_id=?", (alice,)
        ).fetchone()[0]
    headers = _login(client, "bob")
    one, two = client.get(ENDPOINT).json()["entries"]
    good = _entry(one, "Good FM")
    for invalid in ("Unknown station", "bad\tname", "a" * 201, "bad\u202ename"):
        response = client.put(
            ENDPOINT,
            json={"profile_id": bob, "entries": [good, _entry(two, invalid)]},
            headers=headers,
        )
        assert response.status_code == 400
        assert response.json()["detail"] == {"code": "invalid", "index": 1}
        assert len(client.get(ENDPOINT).json()["entries"]) == 2
    with db.connect() as conn:
        conn.execute(
            "DELETE FROM favorites WHERE profile_id=? AND station_id=?", (bob, two["station_id"])
        )
        conn.commit()
    for stale in (
        _entry(two, "Stale"),
        {**good, "station_id": foreign},
        {**good, "station_id": 2**63 - 1},
    ):
        response = client.put(
            ENDPOINT, json={"profile_id": bob, "entries": [good, stale]}, headers=headers
        )
        assert response.status_code == 404
        assert response.json()["detail"] == {"code": "unavailable", "index": 1}
        assert client.get(ENDPOINT).json()["entries"] == [one]
    response = client.put(ENDPOINT, json={"profile_id": bob, "entries": [good]}, headers=headers)
    assert response.status_code == 200
    assert response.json()["results"][0]["applied"] == {"favorites": 1, "playlist_entries": 0}
    assert client.get(ENDPOINT).json()["entries"] == []
