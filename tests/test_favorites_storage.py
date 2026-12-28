# SPDX-License-Identifier: MIT

from pathlib import Path

from fluxtuner.core import db, favorites


def patch_db_file(tmp_path: Path, monkeypatch) -> Path:
    db_file = tmp_path / "fluxtuner.db"
    monkeypatch.setattr(db, "DB_FILE", db_file)
    return db_file


def test_favorite_record_roundtrip(
    tmp_path: Path,
    monkeypatch,
) -> None:
    patch_db_file(tmp_path, monkeypatch)
    db.init_db()

    station = {
        "name": "Test Radio",
        "url": "https://example.com/stream",
        "url_resolved": "https://example.com/resolved",
        "custom_name": "My Test Radio",
        "favorite_tags": [" radio ", "test", "radio"],
    }

    with db.connect() as conn:
        added = favorites.add_favorite_record(conn, station)
        loaded = favorites.list_favorites(conn)

    assert added is True
    assert len(loaded) == 1
    assert loaded[0]["name"] == "Test Radio"
    assert loaded[0]["url"] == "https://example.com/stream"
    assert loaded[0]["url_resolved"] == "https://example.com/resolved"
    assert loaded[0]["custom_name"] == "My Test Radio"
    assert loaded[0]["favorite_tags"] == ["radio", "test"]


def test_add_favorite_record_avoids_duplicates(
    tmp_path: Path,
    monkeypatch,
) -> None:
    patch_db_file(tmp_path, monkeypatch)
    db.init_db()

    station = {
        "name": "Test Radio",
        "url": "https://example.com/stream",
    }

    with db.connect() as conn:
        first_added = favorites.add_favorite_record(conn, station)
        second_added = favorites.add_favorite_record(conn, station)
        loaded = favorites.list_favorites(conn)

    assert first_added is True
    assert second_added is False
    assert len(loaded) == 1


def test_remove_favorite_record_accepts_station_key_or_url(
    tmp_path: Path,
    monkeypatch,
) -> None:
    patch_db_file(tmp_path, monkeypatch)
    db.init_db()

    station = {
        "name": "Test Radio",
        "url": "https://example.com/stream",
        "url_resolved": "https://example.com/resolved",
    }

    with db.connect() as conn:
        favorites.add_favorite_record(conn, station)
        removed = favorites.remove_favorite_record(
            conn,
            "https://example.com/resolved",
        )
        loaded = favorites.list_favorites(conn)

    assert removed is True
    assert loaded == []


def test_update_favorite_record_changes_name_and_tags(
    tmp_path: Path,
    monkeypatch,
) -> None:
    patch_db_file(tmp_path, monkeypatch)
    db.init_db()

    station = {
        "name": "Test Radio",
        "url": "https://example.com/stream",
    }

    with db.connect() as conn:
        favorites.add_favorite_record(conn, station)
        changed = favorites.update_favorite_record(
            conn,
            "https://example.com/stream",
            custom_name="Custom Radio",
            favorite_tags=["news", " morning "],
        )
        loaded = favorites.list_favorites(conn)

    assert changed is True
    assert loaded[0]["custom_name"] == "Custom Radio"
    assert loaded[0]["favorite_tags"] == ["morning", "news"]


def test_replace_favorites_replaces_existing_favorites(
    tmp_path: Path,
    monkeypatch,
) -> None:
    patch_db_file(tmp_path, monkeypatch)
    db.init_db()

    original = {
        "name": "Original Radio",
        "url": "https://example.com/original",
    }
    replacement = {
        "name": "Replacement Radio",
        "url": "https://example.com/replacement",
    }

    with db.connect() as conn:
        favorites.add_favorite_record(conn, original)
        favorites.replace_favorites(conn, [replacement])
        loaded = favorites.list_favorites(conn)

    assert len(loaded) == 1
    assert loaded[0]["name"] == "Replacement Radio"
    assert loaded[0]["url"] == "https://example.com/replacement"


def test_replace_favorites_ignores_items_without_station_key(
    tmp_path: Path,
    monkeypatch,
) -> None:
    patch_db_file(tmp_path, monkeypatch)
    db.init_db()

    with db.connect() as conn:
        favorites.replace_favorites(
            conn,
            [
                {"name": "No URL"},
                {
                    "name": "Valid Radio",
                    "url": "https://example.com/valid",
                },
            ],
        )
        loaded = favorites.list_favorites(conn)

    assert len(loaded) == 1
    assert loaded[0]["name"] == "Valid Radio"


def test_favorite_tags_to_json_normalizes_tags() -> None:
    assert favorites.favorite_tags_to_json([" rock ", "jazz", "rock", ""]) == '["jazz", "rock"]'


def test_favorite_snapshots_are_profile_owned(tmp_path, monkeypatch):
    patch_db_file(tmp_path, monkeypatch)
    db.init_db()
    key = "https://radio.example/same-stream"
    with db.connect() as conn:
        first = db.ensure_default_profile(conn)
        second = db.get_or_create_profile(conn, "other")
        assert favorites.add_favorite_record(
            conn,
            {
                "name": "Private first",
                "url": "https://private.example/alias",
                "url_resolved": key,
                "homepage": "https://private.example/",
                "codec": "AAC",
            },
            first,
        )
        assert favorites.add_favorite_record(conn, {"name": "Second", "url": key}, second)
        one = favorites.list_favorites(conn, first)[0]
        two = favorites.list_favorites(conn, second)[0]
        assert one["station_id"] == two["station_id"]
        assert one["name"] == "Private first"
        assert one["homepage"] == "https://private.example/"
        assert two["name"] == "Second"
        assert two["url"] == two["url_resolved"] == key
        assert two["homepage"] == two["codec"] == ""
        # Even another write to the legacy shared row cannot change either snapshot.
        db.upsert_station(conn, {"name": "Shared replacement", "url": key})
        assert favorites.list_favorites(conn, first)[0] == one
        assert favorites.list_favorites(conn, second)[0] == two
        conn.execute(
            "UPDATE favorites SET station_snapshot_json = 'broken' WHERE profile_id = ?", (second,)
        )
        corrupt = favorites.list_favorites(conn, second)[0]
        assert corrupt["name"] == "Unknown station"
        assert corrupt["url_resolved"] == key


def test_schema_11_favorites_recover_local_owner_metadata(tmp_path, monkeypatch):
    path = patch_db_file(tmp_path, monkeypatch)
    db.init_db()
    key = "https://radio.example/legacy-stream"
    with db.connect() as conn:
        assert favorites.add_favorite_record(conn, {"name": "Legacy", "url": key})
        conn.execute("ALTER TABLE favorites DROP COLUMN station_snapshot_json")
        conn.execute("PRAGMA user_version = 11")
        conn.commit()
    db.init_db(path)
    db.init_db(path)
    with db.connect() as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == db.CURRENT_SCHEMA_VERSION
        assert conn.execute("SELECT station_snapshot_json FROM favorites").fetchone()[0] is not None
        assert favorites.list_favorites(conn)[0]["name"] == "Legacy"
        assert favorites.list_favorites(conn)[0]["url_resolved"] == key
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        second = db.get_or_create_profile(conn, "new")
        assert favorites.add_favorite_record(conn, {"name": "Own", "url": key}, second)
        assert favorites.list_favorites(conn, second)[0]["name"] == "Own"


def test_legacy_favorite_does_not_inherit_other_profile_metadata(tmp_path, monkeypatch):
    patch_db_file(tmp_path, monkeypatch)
    db.init_db()
    key = "https://radio.example/legacy-shared"
    with db.connect() as conn:
        first = db.ensure_default_profile(conn)
        second = db.get_or_create_profile(conn, "other")
        assert favorites.add_favorite_record(
            conn,
            {"name": "Private first", "url": key, "homepage": "https://private.example/"},
            first,
        )
        assert favorites.add_favorite_record(
            conn, {"name": "Second", "url": key, "custom_name": "My radio"}, second
        )
        conn.execute(
            "UPDATE favorites SET station_snapshot_json = NULL WHERE profile_id = ?", (second,)
        )
        saved = favorites.list_favorites(conn, second)[0]
        assert saved["name"] == "Unknown station"
        assert saved["homepage"] == ""
        assert saved["url_resolved"] == key
        assert favorites.favorite_display_name(saved) == "My radio"
        assert favorites.list_favorites(conn, first)[0]["name"] == "Private first"
